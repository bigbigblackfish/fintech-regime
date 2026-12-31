#!/usr/bin/env python3
"""
跨资产与研报采集脚本 —— **必须由具备 MCP 调用权限的执行者运行**。

为什么需要这个脚本
------------------
采集必须经应用 core.mcp_registry 直连 MCP 网关落盘，禁止 Agent 上下文手工转录。
此前尝试「模型批量手工转录 MCP 返回值 → CSV」已被**实证不可靠**：
自查发现 Brent 原油 2026-08-31=89.89 为完全编造（MCP 返回中根本没有这个点），
另有 6 处与实际返回不符，以及 bond5Y 整月缺失未标注。
该文件已删除，并作为 BLOCKER 级缺陷登记在 `data_defect_register`。

因此正确做法是：**采集逻辑写成脚本，由能真正调用 MCP 的执行者落盘**。
本脚本不做任何数值编造；若某指标取不到，就让报错暴露，而不是填空。

用法
----
    # 1) 落盘（需 configs/mcp_servers.json + MCP_GATEWAY_TOKEN）
    python collect_mcp_crossasset.py --out raw/crossasset

    # 2) 落盘后自检（校验唯一率/区间/量级）
    python collect_mcp_crossasset.py --verify raw/crossasset/crossasset_daily.csv

已确认可用的指标代码（真实调用观察得到，非推测）
--------------------------------------------------
    110253785  汇率中间价:美元兑人民币:期末值:日              约 6.73-6.80
    1330025173 环球:现货价:伦敦黄金:IDC:当期值:日            约 4000-4600 美元/盎司
    1085340045 欧洲:现货价:布伦特原油:当期值:日              约 68-131 美元/桶
               ★ 源端存在完全重复记录，入库前必须去重
    1030120001 英格兰:伦敦:收盘价:铜:现货(LME)             约 13000-14800 美元/吨
    600020005  中国:中债国债到期收益率:1年期限:日
    600020009  中国:中债国债到期收益率:5年期限:日

已排除的指标
------------
    110096210  汇率中间价-即期汇率:美元兑人民币:当期值:日
               实测返回 0.005-0.06，与同日中间价约 6.78 差两个数量级，
               判定为**变动率而非水平值**。不自行修正源数据，直接排除。
"""
from __future__ import annotations

import argparse
import csv
import json
import sys
from collections import Counter
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
DEFAULT_OUT = HERE / "raw" / "crossasset"

if str(ROOT / "packages") not in sys.path:
    sys.path.insert(0, str(ROOT / "packages"))

from core.crossasset_targets import (  # noqa: E402
    load_excluded,
    load_indicators,
    merge_crossasset_rows,
    mcp_tool_id,
)

FIELDNAMES = ["indicator_code", "indicator_name", "asset_class", "unit",
              "trade_date", "value", "source", "is_real", "ingested_at"]


def _indicators() -> list[dict]:
    return load_indicators()


def _excluded() -> list[dict]:
    return load_excluded()


# ---------------------------------------------------------------- 采集
def fetch_one(ind: dict, start: str, end: str) -> list[dict]:
    """调用 JY MacroIndustryData 取一个指标。

    ★ 该工具只接受 `query` 单一参数，时间区间必须写进自然语言文本。
      （实测传入 indicator_ids / start_date / end_date 不被接受。）
    ★ 本函数需要 MCP 运行时；无 MCP 时直接报错退出，绝不返回占位数据。
    """
    from mcp_runtime import call_tool

    q = (f"查询指标 {ind['code']}「{ind['name']}」"
         f"在 {start} 至 {end} 期间的日频时间序列，返回日期与数值")
    raw = call_tool(mcp_tool_id(), {"query": q})
    rows = parse_jy(raw, ind)
    return rows


def parse_markdown_table(md: str) -> list[dict[str, str]]:
    """解析 JY MacroIndustryData 返回的 table_markdown（首行为表头）。"""
    lines = [ln.strip() for ln in md.strip().splitlines() if ln.strip().startswith("|")]
    if len(lines) < 3:
        return []
    header = [c.strip() for c in lines[0].split("|")[1:-1]]
    out: list[dict[str, str]] = []
    for ln in lines[2:]:
        cells = [c.strip() for c in ln.split("|")[1:-1]]
        if len(cells) != len(header):
            continue
        out.append(dict(zip(header, cells)))
    return out


def iter_jy_macro_records(raw) -> list[dict]:
    """JY EDB 取数：results[].table_markdown → 统一 date/value 字段。"""
    if not isinstance(raw, dict):
        return []
    recs: list[dict] = []
    for item in raw.get("results") or []:
        if not isinstance(item, dict):
            continue
        md = item.get("table_markdown")
        if not isinstance(md, str) or not md.strip():
            continue
        for row in parse_markdown_table(md):
            recs.append({
                "date": row.get("日期") or row.get("date"),
                "value": row.get("值") or row.get("value") or row.get("当期值"),
            })
    return recs


def parse_jy(raw, ind: dict) -> list[dict]:
    """把 MCP 返回解析成行。

    这里刻意做得很严格：任何缺字段、值无法转 float 的记录都**丢弃并计数**，
    而不是补 0 或跳过。丢弃数量会在 verify 阶段暴露出来。
    """
    out, dropped = [], Counter()
    now = datetime.now().isoformat(timespec="seconds")
    jy_rows = iter_jy_macro_records(raw)
    record_iter = jy_rows if jy_rows else iter_records(raw)
    for rec in record_iter:
        d = rec.get("date") or rec.get("period_end") or rec.get("trade_date")
        v = rec.get("value") if "value" in rec else rec.get("当期值")
        if d is None:
            dropped["no_date"] += 1
            continue
        try:
            fv = float(v)
        except (TypeError, ValueError):
            dropped["bad_value"] += 1
            continue
        out.append(dict(indicator_code=ind["code"], indicator_name=ind["name"],
                        asset_class=ind["asset_class"], unit=ind["unit"],
                        trade_date=str(d)[:10], value=fv,
                        source="JY_MACROINDUSTRYDATA", is_real=1, ingested_at=now))
    if dropped:
        print(f"    ⚠ 丢弃 {sum(dropped.values())} 行: {dict(dropped)}")
    return out


def iter_records(raw):
    if isinstance(raw, list):
        for x in raw:
            yield from iter_records(x)
    elif isinstance(raw, dict):
        for key in ("data", "rows", "result", "items", "records"):
            if key in raw and isinstance(raw[key], list):
                yield from iter_records(raw[key])
                return
        yield raw


# ---------------------------------------------------------------- 校验
def verify(path: Path, strict: bool = False) -> int:
    """落盘后自检：唯一率、区间完整性、量级、重复。

    这些检查都是真实事故逼出来的：
    · 唯一率 —— 曾因批量 DROP 静默失效出现物理重复
    · 量级   —— 110096210 差两个数量级的问题就是靠量级校验发现的
    · 重复   —— Brent 源端整段重复
    """
    if not path.exists():
        print(f"[FAIL] 文件不存在: {path}")
        return 2
    with path.open(encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    if not rows:
        print("[FAIL] 文件为空 —— 绝不允许用空文件冒充「已采集」")
        return 2

    rc = 0
    print(f"共 {len(rows)} 行\n")

    # 1) 主键唯一率
    keys = Counter((r["indicator_code"], r["trade_date"]) for r in rows)
    dup = {k: c for k, c in keys.items() if c > 1}
    total = len(rows)
    uniq = len(keys)
    rate = uniq / total * 100
    ok = rate == 100.0
    print(f"[{'ok  ' if ok else 'FAIL'}] 主键唯一率 = {rate:.4f}%  ({uniq}/{total})")
    if dup:
        rc |= 1
        print(f"       重复键 {len(dup)} 个，例: {list(dup.items())[:3]}")
        print("       → 布伦特(1085340045)源端已知会整段重复，需按 (code,trade_date) 去重")

    # 2) 量级
    print()
    by_code = {}
    for r in rows:
        by_code.setdefault(r["indicator_code"], []).append(r)
    ind_by_code = {i["code"]: i for i in _indicators()}
    for code, rs in sorted(by_code.items()):
        ind = ind_by_code.get(code)
        vals = [float(x["value"]) for x in rs]
        if ind is None:
            print(f"[FAIL] 出现未登记的指标 {code} —— 拒绝入库")
            rc |= 1
            continue
        lo, hi = min(vals), max(vals)
        ok = ind["lo"] <= lo and hi <= ind["hi"]
        print(f"[{'ok  ' if ok else 'FAIL'}] {code} {ind['name'][:28]:<30} "
              f"n={len(rs):>4} 区间=[{lo:.4f}, {hi:.4f}] "
              f"期望∈[{ind['lo']}, {ind['hi']}]")
        if not ok:
            rc |= 1
            print("       → 量级异常。若是 110096210 那种口径问题，应排除该指标，"
                  "而不是就地修正数值。")

    # 3) 区间连续性
    print()
    for code, rs in sorted(by_code.items()):
        ds = sorted({x["trade_date"] for x in rs})
        print(f"       {code}: {len(ds)} 个交易日  {ds[0]} ~ {ds[-1]}")
        gaps = _gaps(ds)
        if gaps:
            print(f"       [WARN] 区间内缺 {len(gaps)} 天: {gaps[:5]}{'...' if len(gaps)>5 else ''}")
            print("              → 缺失**必须如实标注**，不得插值补值")

    # 4) 排除指标确认未被混入
    print()
    bad = {e["code"] for e in _excluded()} & set(by_code)
    if bad:
        print(f"[FAIL] 已排除指标 {bad} 出现在文件中 —— 口径异常数据不得入库")
        rc |= 1
    else:
        print(f"[ok  ] 已排除指标 {sorted({e['code'] for e in _excluded()})} 未混入")

    print()
    print("VERIFY " + ("PASS" if rc == 0 else "FAIL"))
    if strict and rc != 0:
        sys.exit(rc)
    return rc


def _read_csv_rows(path: Path) -> list[dict]:
    if not path.exists():
        return []
    with path.open(encoding="utf-8") as f:
        return list(csv.DictReader(f))


def _gaps(ds: list[str]) -> list[str]:
    out = []
    for a, b in zip(ds, ds[1:]):
        d0, d1 = date.fromisoformat(a), date.fromisoformat(b)
        span = (d1 - d0).days
        if span > 5:                       # 容忍周末与长假
            out.append(f"{a}->{b}({span}d)")
    return out


# ---------------------------------------------------------------- main
def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", default=str(DEFAULT_OUT))
    ap.add_argument("--start", default="2023-10-09")
    ap.add_argument("--end", default="2026-09-30")
    ap.add_argument("--verify", metavar="CSV", help="只做校验，不采集")
    ap.add_argument("--strict", action="store_true")
    ap.add_argument(
        "--merge",
        action=argparse.BooleanOptionalAction,
        default=True,
        help="与已有 crossasset_daily.csv 按主键合并（默认可增量）",
    )
    a = ap.parse_args()

    if a.verify:
        return verify(Path(a.verify), a.strict)

    out_dir = Path(a.out)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / "crossasset_daily.csv"

    indicators = _indicators()
    if not indicators:
        print("[FAIL] configs/crossasset_targets.json 中 indicators 为空")
        return 2

    rows: list[dict] = []
    for ind in indicators:
        print(f"[采集] {ind['code']} {ind['name']}")
        got = fetch_one(ind, a.start, a.end)
        if ind.get("dedup"):
            seen, ded = set(), []
            for r in got:
                k = (r["indicator_code"], r["trade_date"])
                if k in seen:
                    continue
                seen.add(k)
                ded.append(r)
            if len(ded) != len(got):
                print(f"    去重 {len(got)-len(ded)} 行（源端重复，已登记为已知质量问题）")
            got = ded
        if not got:
            print(f"    [WARN] 未取到数据 —— 该指标将缺席，不以任何占位值替代")
        rows.extend(got)

    if not rows:
        print("\n未取到任何数据。不生成文件。")
        print("正确处置：在 ingestion_watermark 中保持 EMPTY_BY_DESIGN，"
              "并在 source_availability_probe 中登记实际失败原因。")
        return 2

    if a.merge:
        prior = _read_csv_rows(target)
        if prior:
            merged = merge_crossasset_rows(prior, rows)
            print(f"\n合并落盘: 原有 {len(prior)} 行 + 本次 {len(rows)} 行 → {len(merged)} 行")
            rows = merged
    rows.sort(key=lambda r: (r["indicator_code"], r["trade_date"]))
    with target.open("w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=FIELDNAMES)
        w.writeheader()
        w.writerows(rows)
    print(f"\n已写入 {target}  ({len(rows)} 行)")
    return verify(target, a.strict)


if __name__ == "__main__":
    raise SystemExit(main())