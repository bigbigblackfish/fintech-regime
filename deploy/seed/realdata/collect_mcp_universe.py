#!/usr/bin/env python3
"""按分批计划拉取沪深300、科创50成分股和指数日频。

成分先各自取全，再按代码并集取行情，重叠标的只请求一次。
磁盘上还没有的标的从 2023-10-09 补到结束日。已经有行情的标的只取增量窗口。
每次 quote 的估算行数不超过 4500，并在返回后立刻把 CSV 落盘。

用法
----
    python collect_mcp_universe.py --plan
    python collect_mcp_universe.py --fetch --incremental-start 2026-10-01 --end 2026-10-08
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import logging
import re
import sys
import time
from datetime import date, timedelta
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
RAW = HERE / "raw"
QUOTE_DIR = RAW / "quotes"
MANIFEST = RAW / "universe_manifest.json"

if str(ROOT / "packages") not in sys.path:
    sys.path.insert(0, str(ROOT / "packages"))
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

from core.universe_batches import (  # noqa: E402
    HISTORY_START,
    MIN_CONSTITUENTS,
    QuoteBatch,
    assert_complete_list,
    build_coverage_plan,
    plan_quote_batches,
    union_symbols,
)
from index_meta_loader import load_index_meta  # noqa: E402

log = logging.getLogger("collect_mcp_universe")


def _say(msg: str) -> None:
    """进度仍走 stdout（pipeline 读行刷新 job.message），同时进 logging。"""
    text = str(msg).strip()
    print(text, flush=True)
    log.info("%s", text)


POOLS = (
    ("HS300", ("沪深300",), "000300.SH"),
    # 板块名是「上证科创板50成份指数」。关键词「科创50」搜不到。
    ("STAR50", ("科创板50", "上证科创板50成份"), "000688.SH"),
)
TOOL_BLOCK = "mcp__http-service-gangtise__block_constituents"
TOOL_QUOTE = "mcp__http-service-gangtise__quote"
CODE_RE = re.compile(r"\b\d{6}\.(?:SH|SZ)\b")
SECTOR_RE = re.compile(r"（(\d{7,})）|(?:sector_id|block_id|plate_id)[^\d]{0,12}(\d{7,})")
ANNOUNCED_RE = re.compile(r"共\s*(\d+)\s*(?:只|行)")


def _call(tool_id: str, arguments: dict):
    if str(HERE) not in sys.path:
        sys.path.insert(0, str(HERE))
    from mcp_runtime import call_tool

    return call_tool(tool_id, arguments)


def _download_text(url: str) -> str:
    import httpx

    response = httpx.get(url, timeout=120.0, follow_redirects=True)
    response.raise_for_status()
    return response.text


def extract_codes(raw) -> list[str]:
    """正文通常只有前后样例。有下载链接时以下载文件里的代码为准。"""
    url = find_download_url(raw)
    if url:
        return union_symbols(CODE_RE.findall(_download_text(url)))
    text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
    return union_symbols(CODE_RE.findall(text))


def extract_sector_ids(raw) -> list[str]:
    found: list[str] = []

    def walk(node) -> None:
        if isinstance(node, dict):
            for key, value in node.items():
                if str(key).lower() in {"sector_id", "block_id", "plate_id"} and value not in (None, ""):
                    found.append(str(value).strip())
                else:
                    walk(value)
        elif isinstance(node, list):
            for item in node:
                walk(item)

    walk(raw)
    text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
    for left, right in SECTOR_RE.findall(text):
        found.append(left or right)
    return union_symbols(found)


def _saved_constituents(pool: str) -> list[str]:
    name = "hs300_constituents.csv" if pool == "HS300" else "star50_constituents.csv"
    path = RAW / name
    if not path.is_file():
        return []
    with path.open(encoding="utf-8", newline="") as fh:
        return union_symbols(
            (row.get("security_code") or "").strip()
            for row in csv.DictReader(fh)
        )


def _preview_fallback(pool: str, raw, codes: list[str]) -> list[str] | None:
    """接口把全表收成前后样例、且没有下载链接时，沿用已落盘的完整名单。

    不把样例写回文件。没有已核验的完整文件时仍拒绝，避免用不完整名单拉行情。
    """
    floor = MIN_CONSTITUENTS[pool]
    if len(union_symbols(codes)) >= floor or find_download_url(raw):
        return None
    text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
    announced = [int(n) for n in ANNOUNCED_RE.findall(text)]
    if not announced or max(announced) < floor:
        return None
    saved = _saved_constituents(pool)
    if len(saved) < floor:
        return None
    print(
        f"[warn] {pool} 接口只回了样例 {len(union_symbols(codes))} 只，"
        f"正文写明共 {max(announced)} 只；沿用已落盘完整名单 {len(saved)} 只",
        flush=True,
    )
    return saved


def fetch_constituents(pool: str, keywords: tuple[str, ...], index_symbol: str) -> list[str]:
    last_error = ""
    for keyword in keywords:
        raw = _call(TOOL_BLOCK, {"keyword": keyword, "top": 10})
        text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
        if "未找到" in text and "成分股" not in text:
            last_error = text.strip()
            continue
        codes = [c for c in extract_codes(raw) if c != index_symbol]
        if len(codes) < MIN_CONSTITUENTS[pool]:
            sector_ids = extract_sector_ids(raw)
            if not sector_ids:
                last_error = f"{keyword} 只返回 {len(codes)} 只，且没有板块 ID"
                continue
            raw = _call(TOOL_BLOCK, {"sector_id": sector_ids[0]})
            codes = [c for c in extract_codes(raw) if c != index_symbol]
        kept = _preview_fallback(pool, raw, codes)
        if kept is not None:
            return kept
        assert_complete_list(pool, codes)
        return codes
    raise RuntimeError(last_error or f"{pool} 没有取到完整成分")


def write_constituents(pool: str, symbols: list[str]) -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    name = "hs300_constituents.csv" if pool == "HS300" else "star50_constituents.csv"
    path = RAW / name
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=["security_code"])
        writer.writeheader()
        for symbol in symbols:
            writer.writerow({"security_code": symbol})


def _iter_quote_rows(directory: Path):
    if not directory.is_dir():
        return
    for path in directory.glob("*.csv"):
        with path.open(encoding="utf-8", newline="") as fh:
            reader = csv.DictReader(fh)
            if not reader.fieldnames or "security_code" not in reader.fieldnames:
                continue
            for row in reader:
                yield row


def symbols_on_disk(directory: Path) -> set[str]:
    found: set[str] = set()
    for row in _iter_quote_rows(directory):
        code = (row.get("security_code") or "").strip().upper()
        if code:
            found.add(code)
    return found


def max_date_on_disk(directory: Path) -> date | None:
    latest: str | None = None
    for row in _iter_quote_rows(directory):
        raw = (row.get("date") or "")[:10]
        if len(raw) == 10 and (latest is None or raw > latest):
            latest = raw
    return date.fromisoformat(latest) if latest else None


def find_download_url(raw) -> str | None:
    if isinstance(raw, str):
        match = re.search(r"https?://\S+", raw)
        if not match:
            return None
        return match.group(0).rstrip(").,]}>\"'")
    if isinstance(raw, dict):
        for key in ("url", "download_url", "csv_url", "file_url", "href"):
            value = raw.get(key)
            if isinstance(value, str) and value.startswith("http"):
                return value
        for value in raw.values():
            found = find_download_url(value)
            if found:
                return found
    if isinstance(raw, list):
        for item in raw:
            found = find_download_url(item)
            if found:
                return found
    return None


def _csv_text(raw) -> str | None:
    if isinstance(raw, str) and "security_code" in raw:
        return raw
    if isinstance(raw, dict):
        for value in raw.values():
            found = _csv_text(value)
            if found:
                return found
    if isinstance(raw, list):
        for item in raw:
            found = _csv_text(item)
            if found:
                return found
    return None


def _markdown_table(text: str) -> str | None:
    """行情接口现在把日 K 放在 Markdown 表里，不再给 CSV 文件。"""
    import io

    lines = [ln.strip() for ln in text.splitlines() if ln.strip().startswith("|")]
    if len(lines) < 2:
        return None

    def cells(line: str) -> list[str]:
        return [part.strip() for part in line.strip().strip("|").split("|")]

    header = cells(lines[0])
    if "security_code" not in header:
        return None
    body = []
    for line in lines[1:]:
        vals = cells(line)
        if not vals or all(set(part) <= {"-", ""} for part in vals):
            continue
        if len(vals) != len(header):
            continue
        body.append(vals)
    if not body:
        return None
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(header)
    writer.writerows(body)
    return buf.getvalue()


def materialize_csv(raw, dest: Path) -> int:
    """把 quote 返回写成 CSV。行数超过 10000 时拒绝留下可能被截断的文件。"""
    import httpx

    source = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
    if "展示前" in source:
        raise RuntimeError("quote 只返回了前后样例，没有完整文件，拒绝落盘。")
    url = find_download_url(raw)
    if url:
        response = httpx.get(url, timeout=120.0, follow_redirects=True)
        response.raise_for_status()
        text = response.text
    else:
        text = _csv_text(raw)
        if text and (not text.splitlines() or "security_code" not in text.splitlines()[0]):
            text = _markdown_table(text)
    if not text or "security_code" not in text.splitlines()[0]:
        raise RuntimeError("quote 返回里没有可落盘的 CSV。未写入占位行情。")
    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) - 1 > 10000:
        raise RuntimeError(f"{dest.name} 有 {len(lines) - 1} 行，超过单次上限，拒绝落盘。")
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    return len(lines) - 1


def skipped_codes(raw) -> set[str]:
    """行情接口会跳过存托凭证等不支持日K的代码，并在正文里点名。"""
    text = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
    found: set[str] = set()
    for match in re.finditer(r"已跳过：[^。\n]*", text):
        found.update(CODE_RE.findall(match.group(0)))
    return found


def assert_batch_complete(dest: Path, batch: QuoteBatch, ignore: set[str] | None = None) -> int:
    """新上市标的行数会少于全程估算。每只代码都要出现，且日期要铺到本批结束日。"""
    ignored = ignore or set()
    spans: dict[str, list[str]] = {}
    rows = 0
    with dest.open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            rows += 1
            code = (row.get("security_code") or "").strip().upper()
            day = (row.get("date") or "")[:10]
            if not code or len(day) != 10:
                continue
            span = spans.setdefault(code, [day, day])
            if day < span[0]:
                span[0] = day
            if day > span[1]:
                span[1] = day
    floor = (batch.end - timedelta(days=7)).isoformat()
    missing = [code for code in batch.symbols if code not in spans and code not in ignored]
    short = [code for code, span in spans.items() if span[1] < floor]
    if missing or short:
        dest.unlink(missing_ok=True)
        raise RuntimeError(
            f"{dest.name} 未铺到 {batch.end.isoformat()}。"
            f"缺代码 {missing}，收尾过早 {short}。未保留该文件。"
        )
    return rows


def batch_path(batch: QuoteBatch) -> Path:
    # 文件名带上本批代码，避免下一轮缺口变少时序号重排，误跳过另一批的旧文件。
    token = f"{batch.symbols[0]}_{batch.symbols[-1]}_{len(batch.symbols)}"
    return QUOTE_DIR / (
        f"univ_{batch.pool.lower()}_{token}_{batch.start:%Y%m%d}_{batch.end:%Y%m%d}.csv"
    )


def batch_source_path(batch: QuoteBatch, source: str) -> Path:
    """每个数据源单独一个文件，不把 12 列与 13 列写进同一张表。"""
    base = batch_path(batch)
    tag = source.strip().lower() or "unknown"
    return base.with_name(f"{base.stem}_{tag}{base.suffix}")


def batch_source_files(batch: QuoteBatch) -> list[Path]:
    base = batch_path(batch)
    found = []
    if base.is_file():
        found.append(base)
    found.extend(sorted(base.parent.glob(f"{base.stem}_*.csv")))
    # 去重并保持稳定顺序
    seen: set[Path] = set()
    out: list[Path] = []
    for path in found:
        if path in seen:
            continue
        seen.add(path)
        out.append(path)
    return out


def write_manifest(payload: dict) -> None:
    RAW.mkdir(parents=True, exist_ok=True)
    MANIFEST.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")


def nominal_plan(end: date) -> list[QuoteBatch]:
    """没有成分清单时，用 300 与 50 的名义规模展示批次，不写成覆盖合同。"""
    equity = [f"{i:06d}.SH" for i in range(1, 301)] + [f"{i:06d}.SH" for i in range(301, 351)]
    indices = list(load_index_meta())
    return plan_quote_batches(equity, HISTORY_START, end, pool="EQUITY_BACKFILL", adjust_mode="forward") + (
        plan_quote_batches(indices, HISTORY_START, end, pool="INDEX_BACKFILL", adjust_mode="none")
    )


def _join_csv(parts: list[str]) -> str:
    """同一数据源的多段表按列名对齐后拼接。禁止把不同源的表头混在一起。"""
    tables: list[tuple[list[str], list[list[str]]]] = []
    for part in parts:
        lines = [ln for ln in part.splitlines() if ln.strip()]
        if len(lines) < 2:
            continue
        parsed = list(csv.reader(lines))
        if not parsed:
            continue
        tables.append((parsed[0], parsed[1:]))
    if not tables:
        return ""
    names: list[str] = []
    seen: set[str] = set()
    for header, _rows in tables:
        for name in header:
            if name not in seen:
                seen.add(name)
                names.append(name)
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(names)
    for header, rows in tables:
        index = {name: pos for pos, name in enumerate(header)}
        for row in rows:
            writer.writerow([
                row[index[name]] if name in index and index[name] < len(row) else ""
                for name in names
            ])
    return buf.getvalue()


def _quote_csv(
    symbols: list[str], start: date, end: date, adjust: str, *, kind: str = "index_daily",
) -> tuple[str, set[str]]:
    """只取 gangtise。空结果或失败返回空表，由调用方按源单独降级，不在此拼其他源。"""
    if not symbols or start > end:
        return "", set()
    try:
        raw = _call(TOOL_QUOTE, {
            "securities": ",".join(symbols),
            "data_type": "daily",
            "adjust_mode": adjust,
            "start_date": start.isoformat(),
            "end_date": end.isoformat(),
        })
    except RuntimeError as exc:
        noted = skipped_codes(str(exc))
        remain = [s for s in symbols if s not in noted]
        if not noted or len(remain) == len(symbols):
            print(f"empty-gangtise {start.isoformat()}..{end.isoformat()} {str(exc)[:120]}", flush=True)
            return "", set()
        print(f"retry without {','.join(sorted(noted))}", flush=True)
        if not remain:
            return "", noted
        text, more = _quote_csv(remain, start, end, adjust, kind=kind)
        return text, noted | more
    source = raw if isinstance(raw, str) else json.dumps(raw, ensure_ascii=False)
    if "展示前" in source:
        if len(symbols) > 1:
            mid_n = len(symbols) // 2
            print(f"split symbols {len(symbols)} {start.isoformat()}..{end.isoformat()}", flush=True)
            left, skipped_left = _quote_csv(symbols[:mid_n], start, end, adjust, kind=kind)
            right, skipped_right = _quote_csv(symbols[mid_n:], start, end, adjust, kind=kind)
            time.sleep(0.2)
            return _join_csv([left, right]), skipped_left | skipped_right
        if start >= end:
            raise RuntimeError("quote 单日仍只有样例，拒绝落盘。")
        mid = start + timedelta(days=(end - start).days // 2)
        if mid >= end:
            raise RuntimeError("quote 只返回了前后样例，没有完整文件，拒绝落盘。")
        print(f"split {start.isoformat()}..{end.isoformat()} at {mid.isoformat()}", flush=True)
        left, skipped_left = _quote_csv(symbols, start, mid, adjust, kind=kind)
        right, skipped_right = _quote_csv(symbols, mid + timedelta(days=1), end, adjust, kind=kind)
        time.sleep(0.2)
        return _join_csv([left, right]), skipped_left | skipped_right
    if find_download_url(raw):
        text = _download_text(find_download_url(raw))
    else:
        text = _markdown_table(source)
    if not text or "security_code" not in text.splitlines()[0]:
        print(
            f"empty GANGTISE {start.isoformat()}..{end.isoformat()} "
            f"{source[:120].replace(chr(10), ' ')}",
            flush=True,
        )
        return "", set()
    return text if text.endswith("\n") else text + "\n", set()


def _quote_kind(pool: str) -> str:
    return "index_daily" if pool.upper().startswith("INDEX") else "equity_daily"


def warehouse_behind(end: date) -> dict[str, list[tuple[str, date]]]:
    """库内还没到结束日、且仍属活跃跟踪池的股票和指数。退市/长期停更不进队列。"""
    from update_orchestrator import ch
    from core.base_catalog import _BAR_WHERE, warehouse_active_having

    sql = (
        "SELECT asset_type, symbol, toString(max(trade_date)) FROM dwd.bar_daily "
        f"WHERE {_BAR_WHERE} GROUP BY asset_type, symbol "
        f"{warehouse_active_having(end)} "
        "FORMAT TabSeparated "
        "SETTINGS max_memory_usage = 250000000, max_threads = 1"
    )
    found: dict[str, list[tuple[str, date]]] = {"EQUITY": [], "INDEX": []}
    for line in ch(sql).splitlines():
        asset, symbol, day = line.split("\t")
        if asset in found:
            found[asset].append((symbol.strip().upper(), date.fromisoformat(day[:10])))
    return found


def _merge_last_dates(paths: list[Path]) -> dict[str, str]:
    from core.mcp_fallback import csv_last_dates

    last: dict[str, str] = {}
    for path in paths:
        if not path.is_file():
            continue
        for code, day in csv_last_dates(path.read_text(encoding="utf-8")).items():
            if day > last.get(code, ""):
                last[code] = day
    return last


def _symbols_short(symbols: list[str], last: dict[str, str], end: date) -> list[str]:
    floor = end.isoformat()
    return [s.strip().upper() for s in symbols if s.strip() and last.get(s.strip().upper(), "") < floor]


def _write_source_csv(batch: QuoteBatch, source: str, text: str, *, tag: str = "") -> int:
    from core.mcp_fallback import csv_last_dates

    lines = [ln for ln in text.splitlines() if ln.strip()]
    if len(lines) < 2 or "security_code" not in lines[0]:
        return 0
    if len(lines) - 1 > 10000:
        _say(f"{tag} gap-oversize {source} rows={len(lines) - 1}".strip())
        return 0
    dest = batch_source_path(batch, source)
    dest.parent.mkdir(parents=True, exist_ok=True)
    dest.write_text(text if text.endswith("\n") else text + "\n", encoding="utf-8")
    last = csv_last_dates(text)
    end_s = batch.end.isoformat()
    reached = [s for s in batch.symbols if last.get(s.strip().upper(), "") >= end_s]
    tip_last = max(last.values()) if last else ""
    if reached and len(reached) == len(batch.symbols):
        reach_note = f"已到截止日 {end_s}"
    elif tip_last:
        reach_note = (
            f"本源末笔={tip_last}（未铺满截止日 {end_s}；"
            f"到截止 {len(reached)}/{len(batch.symbols)}，其余多为退市/停牌后无行情）"
        )
    else:
        reach_note = f"无有效日期列（未铺到截止日 {end_s}）"
    _say(
        f"{tag} saved source={source} rows={len(lines) - 1} {reach_note} file={dest.name}".strip(),
    )
    return 1


def _fetch_one_fallback(
    symbols: list[str], start: date, end: date, *, kind: str, source: str, tag: str = "",
) -> str:
    from core.mcp_config import load_mcp_servers_merged
    from core.mcp_fallback import quote_csv_one_source
    from core.mcp_http_client import call_tool_http

    servers = load_mcp_servers_merged()

    def call(server: str, tool: str, arguments: dict):
        return call_tool_http(server, tool, arguments, servers)

    def on_progress(done: int, total: int, symbol: str) -> None:
        # 心跳只走 stdout，避免 logging 刷屏。
        print(
            f"{tag} fallback {source} {done}/{total} {start.isoformat()}..{end.isoformat()} "
            f"now={symbol}".strip(),
            flush=True,
        )

    text, attempts = quote_csv_one_source(
        symbols, start, end, call,
        source=source, available_servers=set(servers), kind=kind,
        on_progress=on_progress,
    )
    failed = [a["source"] for a in attempts if not a.get("ok")]
    ok = sum(1 for a in attempts if a.get("ok"))
    if failed:
        _say(f"{tag} fallback {source} miss={len(failed)} ok={ok}".strip())
    if text:
        _say(
            f"{tag} fallback {source} filled {start.isoformat()}..{end.isoformat()} "
            f"ok={ok}".strip(),
        )
    return text


def _fetch_mx_batch(symbols: list[str], start: date, end: date, *, tag: str) -> str:
    """妙想批量 + 掉标单查补漏。批量一次覆盖全池，缺失股逐只补两轮。"""
    from core.mcp_config import load_mcp_servers_merged
    from core.mcp_fallback import quote_csv_mx_batch
    from core.mcp_http_client import call_tool_http

    servers = load_mcp_servers_merged()

    def call(server: str, tool: str, arguments: dict):
        return call_tool_http(server, tool, arguments, servers)

    def on_progress(done: int, total: int, symbol: str) -> None:
        print(f"{tag} mx-fill {done}/{total} {symbol}".strip(), flush=True)

    text, attempts = quote_csv_mx_batch(
        symbols, start, end, call, kind="equity_daily", on_progress=on_progress,
    )
    ok = sum(1 for a in attempts if a.get("ok"))
    miss = sum(1 for a in attempts if not a.get("ok"))
    _say(f"{tag} mx batch ok={ok} miss={miss}".strip())
    if text:
        _say(f"{tag} mx filled {start.isoformat()}..{end.isoformat()}".strip())
    return text


def _equity_chain_sources() -> list[str]:
    """股票日线按登记表的启用顺序。表空或读不到时仍是冈底斯、Wind、天软。"""
    from core.source_chain import enabled_source_codes

    return enabled_source_codes("equity_daily")


def _fetch_equity_chain(batch: QuoteBatch, *, tag: str) -> tuple[int, list[str]]:
    """整段换源。第一个写出非空表的源落盘后结束，不把下一源拼进来。"""
    symbols = list(batch.symbols)
    for source in _equity_chain_sources():
        _say(
            f"{tag} chain {source} {len(symbols)} "
            f"{batch.start.isoformat()}..{batch.end.isoformat()}".strip(),
        )
        try:
            if source == "GANGTISE":
                text, _skipped = _quote_csv(
                    symbols, batch.start, batch.end, batch.adjust_mode, kind="equity_daily",
                )
            elif source == "MX":
                text = _fetch_mx_batch(symbols, batch.start, batch.end, tag=tag)
            elif source in {"WIND", "TINYSOFT"}:
                text = _fetch_one_fallback(
                    symbols, batch.start, batch.end,
                    kind="equity_daily", source=source, tag=tag,
                )
            else:
                _say(f"{tag} chain-skip {source}".strip())
                continue
        except Exception:  # noqa: BLE001 — 单源失败换成下一源，不把地址写进日志
            _say(f"{tag} chain-failed {source}".strip())
            text = ""
        if text:
            saved = _write_source_csv(batch, source, text, tag=tag)
            last = _merge_last_dates(batch_source_files(batch))
            return saved, _symbols_short(symbols, last, batch.end)
    return 0, symbols


def fetch_warehouse_batch(
    batch: QuoteBatch, *, no_resume: bool, tag: str = "",
) -> tuple[int, list[str]]:
    """每个数据源独立落盘。股票日线按登记链整段换源；指数仍先主源再补缺口。"""
    from core.mcp_fallback import fallback_source_names

    kind = _quote_kind(batch.pool)
    if kind == "equity_daily":
        symbols = list(batch.symbols)
        existing = batch_source_files(batch)
        last = _merge_last_dates(existing)
        if existing and not no_resume and not _symbols_short(symbols, last, batch.end):
            _say(f"{tag} skip sources={len(existing)}".strip())
            return 0, []
        return _fetch_equity_chain(batch, tag=tag)
    symbols = list(batch.symbols)
    existing = batch_source_files(batch)
    last = _merge_last_dates(existing)
    if existing and not no_resume and not _symbols_short(symbols, last, batch.end):
        _say(f"{tag} skip sources={len(existing)}".strip())
        return 0, []

    saved = 0
    _say(
        f"{tag} fetch GANGTISE {len(symbols)} "
        f"{batch.start.isoformat()}..{batch.end.isoformat()}".strip(),
    )
    # 1) 主源 gangtise：有多少写多少，先完整落盘，再谈降级。
    try:
        text, _skipped = _quote_csv(
            symbols, batch.start, batch.end, batch.adjust_mode, kind=kind,
        )
    except Exception as exc:  # noqa: BLE001 — 单源失败不拖垮整批
        _say(f"{tag} quote-failed GANGTISE {exc}".strip())
        text = ""
    if text:
        saved += _write_source_csv(batch, "GANGTISE", text, tag=tag)
        last = _merge_last_dates(batch_source_files(batch))
    elif not text:
        _say(
            f"{tag} empty GANGTISE {len(symbols)} "
            f"{batch.start.isoformat()}..{batch.end.isoformat()}".strip(),
        )

    short = _symbols_short(symbols, last, batch.end)
    # 2) 缺口代码按源依次单独处理，绝不与上一源拼进同一文件。
    for source in fallback_source_names(kind):
        if not short:
            break
        _say(
            f"{tag} fallback {source} 0/{len(short)} "
            f"{batch.start.isoformat()}..{batch.end.isoformat()}".strip(),
        )
        try:
            extra = _fetch_one_fallback(
                short, batch.start, batch.end, kind=kind, source=source, tag=tag,
            )
        except Exception as exc:  # noqa: BLE001
            _say(f"{tag} fallback-failed {source} {exc}".strip())
            extra = ""
        if extra:
            saved += _write_source_csv(batch, source, extra, tag=tag)
            last = _merge_last_dates(batch_source_files(batch))
            short = _symbols_short(symbols, last, batch.end)

    if short:
        _say(f"{tag} gap {len(short)} {','.join(short[:8])}".strip())
    elif saved == 0 and not existing:
        _say(f"{tag} gap-all {len(symbols)}".strip())
        return 0, list(symbols)
    return saved, short


def warehouse_main(end: date, *, no_resume: bool) -> int:
    behind = warehouse_behind(end)
    batches: list[QuoteBatch] = []
    for asset, pool, adjust in (
        ("EQUITY", "EQUITY_WAREHOUSE", "forward"),
        ("INDEX", "INDEX_WAREHOUSE", "none"),
    ):
        groups: dict[date, list[str]] = {}
        for symbol, last in behind[asset]:
            start = last + timedelta(days=1)
            if start <= end:
                groups.setdefault(start, []).append(symbol)
        for start, symbols in sorted(groups.items()):
            batches.extend(plan_quote_batches(
                symbols, start, end, pool=pool, adjust_mode=adjust,
            ))
    _say(
        f"warehouse equity={len(behind['EQUITY'])} index={len(behind['INDEX'])} "
        f"batches={len(batches)} end={end.isoformat()}",
    )
    gaps: list[str] = []
    saved = 0
    for i, batch in enumerate(batches, start=1):
        tag = f"warehouse {i}/{len(batches)}"
        kind = "指数" if batch.pool.upper().startswith("INDEX") else "股票"
        _say(
            f"{tag} {batch.pool} {kind} {len(batch.symbols)} "
            f"{batch.start.isoformat()}..{batch.end.isoformat()}",
        )
        wrote, short = fetch_warehouse_batch(batch, no_resume=no_resume, tag=tag)
        saved += wrote
        gaps.extend(short)
        time.sleep(0.5)
    report = {
        "saved": saved,
        "gap_symbols": len(set(gaps)),
        "equity_behind": len(behind["EQUITY"]),
        "index_behind": len(behind["INDEX"]),
    }
    (RAW / "warehouse_report.json").write_text(
        json.dumps(report, ensure_ascii=False), encoding="utf-8",
    )
    _say(json.dumps(report, ensure_ascii=False))
    return 0


def main() -> int:
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(name)s %(levelname)s %(message)s",
        stream=sys.stdout,
        force=True,
    )
    parser = argparse.ArgumentParser(description="分批拉取沪深300、科创50与指数日频")
    parser.add_argument("--plan", action="store_true", help="只打印批次，不调用行情接口")
    parser.add_argument("--fetch", action="store_true", help="调用 MCP 并落盘")
    parser.add_argument("--end", default=date.today().isoformat())
    parser.add_argument("--history-start", default=HISTORY_START.isoformat())
    parser.add_argument("--incremental-start", default="")
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument(
        "--warehouse", action="store_true",
        help="按 ClickHouse 存量里未到结束日的股票和指数补增量",
    )
    args = parser.parse_args()
    if args.warehouse:
        if not args.end:
            raise SystemExit("warehouse 需要 --end")
        return warehouse_main(date.fromisoformat(args.end), no_resume=args.no_resume)
    if not args.plan and not args.fetch:
        args.plan = True

    history_start = date.fromisoformat(args.history_start)
    history_end = date.fromisoformat(args.end)
    incremental = date.fromisoformat(args.incremental_start) if args.incremental_start else None

    if args.plan and not args.fetch:
        batches = nominal_plan(history_end)
        print(json.dumps({
            "mode": "nominal",
            "note": "名义规模：沪深300按300只、科创50按50只、指数按指数主数据。真实名单以 --fetch 为准。",
            "batches": len(batches),
            "max_estimated_rows": max(b.estimated_rows for b in batches),
        }, ensure_ascii=False))
        return 0

    pools: dict[str, list[str]] = {}
    for pool, keywords, index_symbol in POOLS:
        symbols = fetch_constituents(pool, keywords, index_symbol)
        write_constituents(pool, symbols)
        pools[pool] = symbols
        time.sleep(0.5)
    equity = union_symbols(pools["HS300"], pools["STAR50"])
    indices = list(load_index_meta())
    covered = symbols_on_disk(QUOTE_DIR)
    disk_end = max_date_on_disk(QUOTE_DIR)
    if incremental is not None and disk_end is not None and incremental <= disk_end:
        incremental = disk_end + timedelta(days=1)
    if incremental is None:
        incremental = history_end + timedelta(days=1)
        # 没有传入增量起点时，已覆盖标的本轮不重复取历史。
    batches = build_coverage_plan(
        equity,
        indices,
        history_start=history_start,
        history_end=history_end,
        incremental_start=incremental if incremental <= history_end else None,
        covered=covered,
    )
    print(
        f"equity={len(equity)} index={len(indices)} covered={len(covered)} batches={len(batches)}",
        flush=True,
    )
    write_manifest({
        "history_start": history_start.isoformat(),
        "history_end": history_end.isoformat(),
        "pools": {k: v for k, v in pools.items()},
        "equity_symbols": equity,
        "index_symbols": indices,
        "batches": [b.as_dict() for b in batches],
        "quote_unsupported": [],
    })
    saved = 0
    unsupported: list[str] = []
    for batch in batches:
        dest = batch_path(batch)
        if dest.is_file() and not args.no_resume:
            try:
                assert_batch_complete(dest, batch)
            except RuntimeError:
                pass
            else:
                print(f"skip {dest.name}")
                continue
        text, skipped = _quote_csv(list(batch.symbols), batch.start, batch.end, batch.adjust_mode)
        unsupported.extend(sorted(skipped))
        if not text or (skipped and set(batch.symbols) <= skipped):
            print(f"skip-unsupported {','.join(batch.symbols)}", flush=True)
            continue
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if len(lines) - 1 > 10000:
            raise RuntimeError(f"{dest.name} 有 {len(lines) - 1} 行，超过单次上限，拒绝落盘。")
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_text(text, encoding="utf-8")
        present = set()
        with dest.open(encoding="utf-8", newline="") as fh:
            for row in csv.DictReader(fh):
                code = (row.get("security_code") or "").strip().upper()
                if code:
                    present.add(code)
        missing = [code for code in batch.symbols if code not in present and code not in skipped]
        if missing:
            print(f"refill {','.join(missing)}", flush=True)
            extra, more = _quote_csv(missing, batch.start, batch.end, batch.adjust_mode)
            skipped |= more
            unsupported.extend(sorted(more))
            extra_rows = [ln for ln in extra.splitlines()[1:] if ln.strip()]
            if extra_rows:
                with dest.open("a", encoding="utf-8") as fh:
                    fh.write("\n".join(extra_rows) + "\n")
        rows = assert_batch_complete(dest, batch, skipped)
        saved += 1
        print(f"saved {dest.name} rows={rows} estimated={batch.estimated_rows}", flush=True)
        time.sleep(0.5)
    manifest = json.loads(MANIFEST.read_text(encoding="utf-8-sig"))
    manifest["quote_unsupported"] = union_symbols(unsupported)
    write_manifest(manifest)
    print(json.dumps({
        "equity": len(equity),
        "batches": len(batches),
        "saved": saved,
        "quote_unsupported": manifest["quote_unsupported"],
    }, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
