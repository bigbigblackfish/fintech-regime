#!/usr/bin/env python3
"""采集公众号社媒，以及研报、公告、财报 PDF。

微信群工具实测返回无权访问，本脚本只记录该结论，不写入群消息。
正文 PDF 从工具给出的临时链接下载，校验文件头后写入 MinIO。
元数据进 MySQL。不把新闻表 channel=research 的行迁进来。
"""
from __future__ import annotations

import hashlib
import io
import os
import re
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import unquote, urlparse

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(HERE))

from core.adapters import document_row_to_record  # noqa: E402
from core.mcp_config import ensure_repo_env  # noqa: E402

ensure_repo_env()

from mcp_runtime import call_tool  # noqa: E402
from core.news_body import keep_full_text  # noqa: E402
from sentiment import score_one  # noqa: E402

GANGTISE = "mcp__http-service-gangtise__"
JY_REPORT = "mcp__http-service-JY__FinancialResearchReport"
# 前端表格大约一屏。每次只拉这个数量，同一窗口重复执行会按主键覆盖。
SAMPLE = {"social": 12, "announcement": 4, "filing": 4, "report": 8}
BUCKET = "regime-raw"
# 公众号检索拒绝过长的历史窗口。近 7 日已实测可返回。
SOCIAL_FLOOR = date.today() - timedelta(days=6)
FILING_FLOOR = date(2026, 8, 1)
ANN_FLOOR = date(2026, 9, 1)
REPORT_FLOOR = date(2026, 10, 1)

BLOCK_SPLIT = re.compile(r"\n---\n")
FIELD_RE = re.compile(r"^([^：\n]{1,20})：(.*)$")
SUMMARY_RE = re.compile(r'摘要："""(.*?)"""', re.S)
JOB_RE = re.compile(r"job_id:\s*`([^`]+)`")
FILE_RE = re.compile(r"附件:\s*`([^`]+)`\s*下载链接[^:：]*[:：]\s*(https://\S+)")
SYMBOL_RE = re.compile(r"\(([0-9A-Za-z]{4,10}\.[A-Z]{2,4})\)")
MD_URL_RE = re.compile(r"(https://\S+?\.md)")


def _mysql():
    import pymysql

    return pymysql.connect(
        host=os.environ.get("MYSQL_HOST", "127.0.0.1"),
        port=int(os.environ.get("MYSQL_PORT", "3306")),
        user=os.environ["MYSQL_USER"],
        password=os.environ["MYSQL_PASSWORD"],
        database=os.environ.get("MYSQL_DATABASE", "regime"),
        charset="utf8mb4",
        autocommit=False,
    )


def _minio():
    from minio import Minio

    endpoint = os.environ.get("MINIO_ENDPOINT") or f"127.0.0.1:{os.environ.get('MINIO_API_PORT', '9002')}"
    client = Minio(
        endpoint,
        access_key=os.environ["MINIO_USER"],
        secret_key=os.environ["MINIO_PASSWORD"],
        secure=False,
    )
    if not client.bucket_exists(BUCKET):
        client.make_bucket(BUCKET)
    return client


def _window(conn, dataset: str, target: str, floor: date) -> tuple[str, str] | None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT DATE_FORMAT(last_period_end,'%%Y-%%m-%%d'), status "
            "FROM ingestion_watermark WHERE dataset=%s AND target=%s",
            (dataset, target),
        )
        row = cur.fetchone()
    start = floor
    if row and row[1] == "OK" and row[0]:
        start = datetime.strptime(row[0], "%Y-%m-%d").date() + timedelta(days=1)
    end = date.today()
    if start > end:
        return None
    return start.isoformat(), end.isoformat()


def _call(name: str, arguments: dict) -> str:
    raw = call_tool(GANGTISE + name, arguments)
    if isinstance(raw, str):
        return raw
    raise RuntimeError(f"{name} 返回了非文本: {type(raw).__name__}")


def _finish_download(text: str) -> str:
    match = JOB_RE.search(text)
    if not match:
        return text
    job_id = match.group(1)
    last = text
    for _ in range(40):
        if _pdf_files(last):
            return last
        if "failed" in last.lower() and "job_id" not in last:
            return last
        time.sleep(3)
        last = _call("get_job_result", {"job_id": job_id})
    return last


def _parse_blocks(text: str) -> list[dict]:
    rows = []
    for chunk in BLOCK_SPLIT.split(text):
        if "标题：" not in chunk or "file-id：" not in chunk:
            continue
        rec: dict[str, str] = {}
        for line in chunk.splitlines():
            found = FIELD_RE.match(line.strip())
            if found and found.group(1) != "摘要":
                rec[found.group(1)] = found.group(2).strip()
        summary = SUMMARY_RE.search(chunk)
        if summary:
            rec["摘要"] = summary.group(1).strip()
        if rec.get("标题") and rec.get("file-id"):
            rows.append(rec)
    return rows


def _norm_name(value: str) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]", "", unquote(value))


def _pair(blocks: list[dict], files: list[tuple[str, str]]) -> list[tuple[dict, str]]:
    paired: list[tuple[dict, str]] = []
    used: set[int] = set()
    for block in blocks:
        title = _norm_name(block.get("标题", ""))
        hit = None
        for i, (name, _url) in enumerate(files):
            if i in used:
                continue
            norm = _norm_name(name)
            probe = title[:10]
            if probe and (probe in norm or norm[:10] in title):
                hit = i
                break
        if hit is None:
            continue
        used.add(hit)
        paired.append((block, files[hit][1]))
    if len(paired) < min(len(blocks), len(files)):
        # 标题和文件名差一个标点时，按返回顺序补上还没配上的。
        for block, (name, url) in zip(blocks, files):
            if url in {u for _, u in paired}:
                continue
            if any(b is block for b, _ in paired):
                continue
            paired.append((block, url))
    return paired


def _pdf_files(text: str) -> list[tuple[str, str]]:
    found = []
    for name, url in FILE_RE.findall(text):
        path = urlparse(url).path
        if path.lower().endswith(".pdf"):
            found.append((name, url))
    return found


def _download_pdf(url: str) -> bytes:
    import httpx

    with httpx.Client(timeout=120, follow_redirects=True) as client:
        response = client.get(url)
        response.raise_for_status()
        body = response.content
    if not body.startswith(b"%PDF") or len(body) < 1024:
        raise RuntimeError(f"不是 PDF 或过小: {len(body)} {url[:80]}")
    return body


def _parse_time(value: str) -> datetime:
    value = value.strip()
    for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%d"):
        try:
            return datetime.strptime(value, fmt)
        except ValueError:
            continue
    raise ValueError(f"无法解析时间: {value}")


def _symbol(rec: dict) -> str | None:
    blob = " ".join(rec.get(k, "") for k in ("所属证券", "标题", "摘要"))
    match = SYMBOL_RE.search(blob)
    return match.group(1) if match else None


def _put_pdf(client, key: str, body: bytes) -> None:
    client.put_object(
        BUCKET, key, io.BytesIO(body), len(body), content_type="application/pdf",
    )


def _watermark(cur, dataset: str, target: str, when: date | None, count: int, status: str, note: str) -> None:
    cur.execute(
        "REPLACE INTO ingestion_watermark "
        "(dataset, target, last_period_end, last_run_at, row_count, status, note) "
        "VALUES (%s, %s, %s, NOW(), %s, %s, %s)",
        (dataset, target, when, count, status, note[:255]),
    )


def _spans(start: date, end: date, days: int = 6):
    cur = start
    while cur <= end:
        hi = min(end, cur + timedelta(days=days))
        yield cur.isoformat(), hi.isoformat()
        cur = hi + timedelta(days=1)


def load_social(conn, start: str, end: str) -> int:
    text = _call("official_account", {
        "keyword": "A股",
        "start_date": start,
        "end_date": end,
        "limit": SAMPLE["social"],
        "search_type": 1,
        "rank_type": 2,
    })
    if "TIME_RANGE_EXCEEDED" in text or "超出时间范围" in text:
        s, e = date.fromisoformat(start), date.fromisoformat(end)
        if s >= e:
            raise RuntimeError(text[:300])
        mid = s + (e - s) // 2
        return (
            load_social(conn, s.isoformat(), mid.isoformat())
            + load_social(conn, (mid + timedelta(days=1)).isoformat(), e.isoformat())
        )
    if "无权访问" in text or "RESOURCE_NO_PERMISSION" in text:
        raise RuntimeError(text[:300])
    extra = MD_URL_RE.search(text)
    if extra and "仅展示前" in text:
        import httpx
        with httpx.Client(timeout=60, follow_redirects=True) as http:
            full = http.get(extra.group(1))
            full.raise_for_status()
            text = full.text
    rows = _parse_blocks(text)
    if not rows and "未找到" in text:
        return 0
    if not rows:
        raise RuntimeError("公众号返回无法解析: " + text[:240])
    n = 0
    with conn.cursor() as cur:
        for rec in rows:
            doc_id = "social-" + rec["file-id"]
            published = _parse_time(rec["文件时间"])
            title = rec["标题"][:512]
            summary = keep_full_text(rec.get("摘要"))
            cur.execute(
                "INSERT INTO ods_news "
                "(doc_id, title, summary, publish_time, available_at, source_name, "
                "channel, category, entities, url, content_ref, data_class) "
                "VALUES (%s,%s,%s,%s,%s,%s,'social',%s,%s,%s,'','PUBLIC') "
                "ON DUPLICATE KEY UPDATE title=VALUES(title), summary=VALUES(summary)",
                (
                    doc_id, title, summary, published, published,
                    (rec.get("公众号") or "")[:64],
                    (rec.get("文章类型") or "")[:32],
                    (rec.get("所属板块") or "")[:2000],
                    (rec.get("网络连接") or "")[:1024],
                ),
            )
            scored = score_one(title, summary)
            cur.execute(
                "INSERT INTO ods_news_sentiment "
                "(doc_id, sentiment_score, sentiment_label, positive_hits, negative_hits, "
                "negator_count, matched_terms, sentiment_method) "
                "VALUES (%s,%s,%s,%s,%s,%s,%s,'dict-cn-fin-v1') "
                "ON DUPLICATE KEY UPDATE sentiment_score=VALUES(sentiment_score), "
                "sentiment_label=VALUES(sentiment_label)",
                (
                    doc_id, scored["sentiment_score"], scored["sentiment_label"],
                    scored["positive_hits"], scored["negative_hits"],
                    scored["negator_count"], scored["matched_terms"],
                ),
            )
            n += 1
    conn.commit()
    return n


def _excerpt(text: str, n: int = 280) -> str:
    return re.sub(r"\s+", " ", text or "").strip()[:n]


def _save_document(cur, fields: dict) -> None:
    """先通过文档模型，再写入元数据表。行情条不接收这类记录。"""
    try:
        doc = document_row_to_record(fields)
    except ValueError as exc:
        raise RuntimeError(str(exc)) from exc
    cur.execute(
        "INSERT INTO ods_document "
        "(doc_id, doc_type, title, excerpt, symbol, event_time, available_at, "
        "bucket, object_key, byte_size, content_type, source_tool, source_name, "
        "source_file_id, data_class) "
        "VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s)",
        (
            doc.doc_id, doc.doc_type.value, doc.title[:512], doc.excerpt[:1000],
            doc.symbol, doc.event_time, doc.available_at, doc.bucket, doc.object_key,
            doc.byte_size, doc.content_type, doc.source_tool, doc.source_name[:128],
            doc.source_file_id, doc.data_class.value,
        ),
    )


def _parse_jy_report(md: str) -> dict:
    head, _, body = md.partition("原文：")
    rec = {"原文": body.strip()}
    for part in re.split(r"[；;]\s*", head):
        if "：" not in part:
            continue
        key, value = part.split("：", 1)
        rec[key.strip()] = value.strip().rstrip("；;")
    return rec


def load_jy_reports(conn, store, start: str, end: str) -> int:
    """研报文本固定走聚源。国内卖方 PDF 下载无权限，这里只存原文。"""
    from mcp_runtime import call_tool

    raw = call_tool(JY_REPORT, {
        "query": (
            f"检索{start}至{end}的券商研报，最多{SAMPLE['report']}篇，"
            "每篇返回报告标题、撰写时间、撰写机构、证券简称和原文"
        ),
    })
    if not isinstance(raw, dict):
        raise RuntimeError("聚源研报返回不是结构化结果")
    results = raw.get("results") or []
    n = 0
    with conn.cursor() as cur:
        for item in results[: SAMPLE["report"]]:
            if not isinstance(item, dict):
                continue
            rec = _parse_jy_report(item.get("table_markdown") or "")
            title = (rec.get("报告标题") or item.get("title") or "").strip()
            body = rec.get("原文") or ""
            if not title or not body:
                continue
            doc_id = "jyrep-" + hashlib.sha1(title.encode("utf-8")).hexdigest()[:16]
            event = _parse_time(rec.get("撰写时间") or end)
            cur.execute("SELECT 1 FROM ods_document WHERE doc_id=%s", (doc_id,))
            if cur.fetchone():
                n += 1
                continue
            payload = (
                f"标题：{title}\n机构：{rec.get('撰写机构','')}\n"
                f"时间：{rec.get('撰写时间','')}\n\n{body}\n"
            ).encode("utf-8")
            key = f"report/text/{event:%Y/%m}/{doc_id}.md"
            store.put_object(
                BUCKET, key, io.BytesIO(payload), len(payload),
                content_type="text/markdown",
            )
            symbol = _symbol({"标题": title, "摘要": rec.get("证券简称") or ""})
            _save_document(cur, {
                "doc_id": doc_id,
                "doc_type": "REPORT",
                "title": title,
                "excerpt": _excerpt(body),
                "symbol": symbol,
                "event_time": event,
                "available_at": event,
                "bucket": BUCKET,
                "object_key": key,
                "byte_size": len(payload),
                "content_type": "text/markdown",
                "source_tool": "FinancialResearchReport",
                "source_name": rec.get("撰写机构") or "",
                "source_file_id": doc_id,
                "data_class": "RESTRICTED",
            })
            n += 1
    conn.commit()
    return n


def note_wechat(conn) -> str:
    text = _call("wechat_message", {
        "keyword": "市场",
        "start_time": "2026-10-01 00:00:00",
        "end_time": date.today().isoformat() + " 23:59:59",
    })
    denied = "无权访问" in text or "RESOURCE_NO_PERMISSION" in text
    with conn.cursor() as cur:
        if denied:
            _watermark(
                cur, "ods_news", "WECHAT", None, 0, "EMPTY_BY_DESIGN",
                "wechat_message 返回 RESOURCE_NO_PERMISSION，群消息未采集",
            )
            conn.commit()
            return "wechat denied"
        rows = _parse_blocks(text)
        _watermark(
            cur, "ods_news", "WECHAT", None, len(rows), "FAILED",
            "wechat_message 有返回但未按公众号通道入库，需单独解析",
        )
        conn.commit()
    return f"wechat unexpected {len(text)}"


def _store_abstracts(conn, store, spec: dict, blocks: list[dict]) -> int:
    """研报全文下载无权限时，只把检索接口已经返回的摘要写入对象存储。"""
    n = 0
    with conn.cursor() as cur:
        for block in blocks[: spec["keep"]]:
            file_id = block["file-id"]
            doc_id = spec["prefix"] + file_id
            cur.execute("SELECT 1 FROM ods_document WHERE doc_id=%s", (doc_id,))
            if cur.fetchone():
                n += 1
                continue
            event = _parse_time(block["文件时间"])
            body = (
                "全文 PDF 无下载权限。以下为检索接口返回的摘要，不是研报原文。\n\n"
                f"标题：{block.get('标题','')}\n"
                f"时间：{block.get('文件时间','')}\n"
                f"作者：{block.get('作者','')}\n"
                f"机构：{block.get('来源机构','')}\n\n"
                f"{block.get('摘要','')}\n"
            ).encode("utf-8")
            key = f"{spec['folder']}/{event:%Y/%m}/{file_id}.md"
            store.put_object(
                BUCKET, key, io.BytesIO(body), len(body), content_type="text/markdown",
            )
            _save_document(cur, {
                "doc_id": doc_id,
                "doc_type": spec["doc_type"],
                "title": block["标题"],
                "excerpt": _excerpt(block.get("摘要") or ""),
                "symbol": _symbol(block),
                "event_time": event,
                "available_at": event,
                "bucket": BUCKET,
                "object_key": key,
                "byte_size": len(body),
                "content_type": "text/markdown",
                "source_tool": spec["tool"],
                "source_name": block.get("来源机构") or "",
                "source_file_id": file_id,
                "data_class": spec["data_class"],
            })
            n += 1
    conn.commit()
    return n


def load_docs(conn, store, spec: dict, start: str, end: str) -> int:
    args = {
        "start_date": start,
        "end_date": end,
        "limit": spec["limit"],
        "search_type": 1,
        "rank_type": 2,
        "download": True,
        "download_types": "pdf",
    }
    args.update(spec["args"])
    text = _call(spec["tool"], args)
    if "TIME_RANGE_EXCEEDED" in text or "超出时间范围" in text:
        s, e = date.fromisoformat(start), date.fromisoformat(end)
        if s >= e:
            raise RuntimeError(text[:300])
        mid = s + (e - s) // 2
        return (
            load_docs(conn, store, spec, s.isoformat(), mid.isoformat())
            + load_docs(conn, store, spec, (mid + timedelta(days=1)).isoformat(), e.isoformat())
        )
    text = _finish_download(text)
    if "未找到" in text and "file-id" not in text:
        return 0
    blocks = _parse_blocks(text)
    files = _pdf_files(text)
    if blocks and not files and "API_NOT_AUTHORIZED" in text:
        return _store_abstracts(conn, store, spec, blocks)
    if not blocks or not files:
        raise RuntimeError(
            spec["target"] + f" 没有同时拿到条目和 PDF blocks={len(blocks)} files={len(files)} tail="
            + text[-400:].replace("\n", " ")
        )
    paired = _pair(blocks, files)
    if spec.get("skip_english"):
        local = [p for p in paired if "英文" not in p[0].get("标题", "")]
        if local:
            paired = local
    paired = paired[: spec["keep"]]
    if not paired:
        raise RuntimeError(spec["target"] + " PDF 未能与条目对齐")
    n = 0
    latest = None
    with conn.cursor() as cur:
        for block, url in paired:
            file_id = block["file-id"]
            doc_id = spec["prefix"] + file_id
            cur.execute("SELECT 1 FROM ods_document WHERE doc_id=%s", (doc_id,))
            event = _parse_time(block["文件时间"])
            latest = event.date() if latest is None else max(latest, event.date())
            if cur.fetchone():
                n += 1
                continue
            body = _download_pdf(url)
            key = f"{spec['folder']}/{event:%Y/%m}/{file_id}.pdf"
            _put_pdf(store, key, body)
            _save_document(cur, {
                "doc_id": doc_id,
                "doc_type": spec["doc_type"],
                "title": block["标题"],
                "excerpt": _excerpt(block.get("摘要") or block.get("标题") or ""),
                "symbol": _symbol(block),
                "event_time": event,
                "available_at": event,
                "bucket": BUCKET,
                "object_key": key,
                "byte_size": len(body),
                "content_type": "application/pdf",
                "source_tool": spec["tool"],
                "source_name": block.get("来源") or block.get("来源机构") or "",
                "source_file_id": file_id,
                "data_class": spec["data_class"],
            })
            n += 1
    conn.commit()
    return n


SPECS = [
    {
        "target": "FILING",
        "tool": "announcement",
        "args": {"keyword": "半年度报告", "category_list": "103910207"},
        "floor": FILING_FLOOR,
        "limit": SAMPLE["filing"],
        "keep": SAMPLE["filing"],
        "skip_english": True,
        "prefix": "filing-",
        "folder": "filing",
        "doc_type": "FILING",
        "data_class": "PUBLIC",
        "note": "财务报告 PDF 已写入 regime-raw",
    },
    {
        "target": "ANNOUNCEMENT",
        "tool": "announcement",
        "args": {"keyword": "公告"},
        "floor": ANN_FLOOR,
        "limit": SAMPLE["announcement"],
        "keep": SAMPLE["announcement"],
        "skip_english": False,
        "prefix": "ann-",
        "folder": "announcement",
        "doc_type": "ANNOUNCEMENT",
        "data_class": "PUBLIC",
        "note": "公告 PDF 已写入 regime-raw",
    },
    {
        "target": "REPORT",
        "tool": "report",
        "args": {"keyword": "A股策略"},
        "floor": REPORT_FLOOR,
        "limit": 3,
        "keep": 3,
        "skip_english": False,
        "prefix": "report-",
        "folder": "report",
        "doc_type": "REPORT",
        "data_class": "RESTRICTED",
        "note": "研报 PDF 已写入 regime-raw，分级 RESTRICTED",
    },
]


def _refresh_marks(conn) -> None:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT COUNT(*), DATE(MAX(publish_time)) FROM ods_news WHERE channel='social'"
        )
        n, latest = cur.fetchone()
        if n:
            _watermark(cur, "ods_news", "SOCIAL", latest, int(n), "OK", "公众号 official_account 已入库")
        for doc_type, target, note in (
            ("FILING", "FILING", "财务报告 PDF 已写入 regime-raw"),
            ("ANNOUNCEMENT", "ANNOUNCEMENT", "公告 PDF 已写入 regime-raw"),
            ("REPORT", "REPORT", "研报文本走聚源原文；国内卖方 PDF 无下载权限"),
        ):
            cur.execute(
                "SELECT COUNT(*), DATE(MAX(event_time)) FROM ods_document WHERE doc_type=%s",
                (doc_type,),
            )
            cnt, when = cur.fetchone()
            if cnt:
                _watermark(cur, "ods_document", target, when, int(cnt), "OK", note)
    conn.commit()


def _doc_count(conn, doc_type: str) -> int:
    with conn.cursor() as cur:
        cur.execute("SELECT COUNT(*) FROM ods_document WHERE doc_type=%s", (doc_type,))
        return int(cur.fetchone()[0])


def _recent(days: int) -> tuple[str, str]:
    end = date.today()
    return (end - timedelta(days=days)).isoformat(), end.isoformat()


def main() -> int:
    """每次都拉最近展示窗口，不因为水位已到今天就跳过。已有主键直接跳过下载。"""
    conn = _mysql()
    store = _minio()
    try:
        social_lo, social_hi = _recent(1)
        social_n = load_social(conn, social_lo, social_hi)
        counts = []
        windows = {"FILING": 14, "ANNOUNCEMENT": 3, "REPORT": 1}
        for spec in SPECS:
            if spec["target"] == "REPORT":
                continue
            lo, hi = _recent(windows[spec["target"]])
            counts.append(f"{spec['target']}={load_docs(conn, store, spec, lo, hi)}")
        lo, hi = _recent(1)
        counts.append(f"REPORT={load_jy_reports(conn, store, lo, hi)}")
        _refresh_marks(conn)
        print(f"social={social_n} " + " ".join(counts))
    finally:
        conn.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
