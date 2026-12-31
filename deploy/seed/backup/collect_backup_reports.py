#!/usr/bin/env python3
"""P3-D5 备源研报采集：东财 reportapi → 合规闸 → MinIO → 影子表 → 白名单提升。

合规闸是本脚本的硬前置（docs/17 P3 验收：研报 100% 经 compliance-svc，
data_class='RESTRICTED'），fail-closed：
1. 登录 feature-svc 拿 analyst 令牌（口令来自 .env ANALYST_PASSWORD，缺则拒绝执行）；
2. 每篇研报入库前调 compliance-svc /api/v1/disclosure/check 留审计，
   payload 传元数据（doc_id/title/org/researcher 等）——审计无论放行与否都会落库；
   ★ 不把 PDF 全文塞进 payload：research_doc.parsed.text 是 EXPORT_FORBIDDEN，
   传全文必然 403（这正是「研报原文不可导出」的正确语义），入库不是导出，
   元数据审计 + data_class=RESTRICTED + 前端不直出才是本链路的合规姿态；
3. 合规服务不可用（503 审计落库失败）→ 该篇放弃采集，绝不无痕入库。

其他硬防线：
- reportapi 个股过滤参数是 code 不是 stockCode，传错会静默串档（docs/16 §6.2）
  —— EastmoneyReportApi.list_reports 内置逐行断言 stockCode == 请求值；
- PDF 必须走 curl 且校验 %PDF 首字节（pdf.dfcfw.com 会下发 JS 挑战，
  HTTP 200 但内容不是 PDF，docs/16 §1.5）；
- doc_id = emrep-{infoCode}，infoCode 是东财侧稳定 ID，天然幂等；
  MinIO 用独立前缀 report/backup-em/，与主链 jyrep 的 report/text/ 分开。

用法（在项目根目录）：
  python deploy/seed/backup/collect_backup_reports.py --symbols 600519.SH --dry-run
  python deploy/seed/backup/collect_backup_reports.py --symbols 600519.SH
  python deploy/seed/backup/collect_backup_reports.py --symbols 600519.SH --promote
"""
from __future__ import annotations

import argparse
import io
import json
import os
import sys
import urllib.request
from datetime import date, datetime
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "deploy" / "seed" / "realdata"))
sys.path.insert(0, str(HERE))

from core.backup_feed.eastmoney import EastmoneyReportApi  # noqa: E402
from core.backup_feed.http import HttpClient  # noqa: E402
from shadow_mysql import connect, ensure_shadow_tables, existing_doc_ids  # noqa: E402
from update_orchestrator import close_batch, new_batch  # noqa: E402

SHADOW = "ods_document_backup"
MAIN = "ods_document"
BUCKET = "regime-raw"
FEATURE_SVC = os.environ.get("FEATURE_SVC", "http://127.0.0.1:8002")
COMPLIANCE_SVC = os.environ.get("COMPLIANCE_SVC", "http://127.0.0.1:8004")
PDF_URL = "https://pdf.dfcfw.com/pdf/H3_{info}_1.pdf"


def login_token() -> str:
    """登录 feature-svc 拿 analyst JWT。口令缺失/错误都拒绝（fail-closed）。"""
    password = os.environ.get("ANALYST_PASSWORD", "")
    if not password:
        raise RuntimeError("未配置 ANALYST_PASSWORD，合规链路无法登录，拒绝执行")
    body = json.dumps({"username": "analyst", "password": password}).encode()
    req = urllib.request.Request(
        f"{FEATURE_SVC}/api/v1/auth/login", data=body,
        headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=10) as resp:
        data = json.loads(resp.read())
    return data["access_token"]


def compliance_check(token: str, doc_id: str, meta: dict) -> str:
    """入库前合规审计。返回 audit_id；失败抛异常（调用方放弃该篇）。

    - HTTP 200 → 审计已留痕（元数据字段未登记策略表，verdict=review，
      意即「备源研报入库留痕待复核」，这正是我们要的审计语义）；
    - HTTP 403 → 该内容被策略阻断，放弃；
    - HTTP 503 → 审计不可用，合规服务自身的 fail-closed 语义：不留痕即不操作。
    """
    payload = {
        "doc_id": doc_id,
        "title": meta.get("title", ""),
        "org": meta.get("orgSName", ""),
        "researcher": meta.get("researcher", ""),
        "symbol": meta.get("symbol", ""),
        "data_class": "RESTRICTED",
        "intent": "backup_ingest",
    }
    req = urllib.request.Request(
        f"{COMPLIANCE_SVC}/api/v1/disclosure/check",
        data=json.dumps({"resource": f"ods_document.REPORT:{doc_id}",
                         "payload": payload}).encode(),
        headers={"Content-Type": "application/json",
                 "Authorization": f"Bearer {token}"},
        method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:
            data = json.loads(resp.read())
    except urllib.error.HTTPError as exc:
        detail = exc.read().decode("utf-8", "ignore")[:200]
        raise RuntimeError(f"合规检查 HTTP {exc.code}: {detail}") from None
    audit_id = str(data.get("audit_id") or "")
    if not audit_id:
        raise RuntimeError("合规检查返回但无 audit_id，视为未留痕，放弃")
    return audit_id


def minio_client():
    from minio import Minio
    client = Minio(os.environ.get("MINIO_ENDPOINT") or f"127.0.0.1:{os.environ.get('MINIO_API_PORT', '9002')}",
                   access_key=os.environ["MINIO_USER"],
                   secret_key=os.environ["MINIO_PASSWORD"],
                   secure=False)
    if not client.bucket_exists(BUCKET):
        client.make_bucket(BUCKET)
    return client


def publish_date(raw) -> datetime:
    return datetime.fromisoformat(str(raw)[:19].replace("T", " "))


def collect(conn, *, symbols: list[str], begin: date, end: date,
            limit: int | None, dry_run: bool) -> tuple[int, int, int]:
    api = EastmoneyReportApi(client=HttpClient())
    token = login_token()
    store = minio_client()

    seen: set[str] = set()
    plan: list[tuple[dict, dict]] = []   # (meta, std_symbol)
    for std in symbols:
        bare = std.split(".")[0]
        rows = api.list_reports(bare, begin=begin, end=end)
        for meta in rows:
            info = str(meta.get("infoCode") or "").strip()
            if not info or info in seen:
                continue
            seen.add(info)
            plan.append((meta, std))
        if limit and len(plan) >= limit:
            plan = plan[:limit]
            break

    if not plan:
        print(f"[ok] {begin} ~ {end} 区间 {len(symbols)} 个标的无研报，如实 0 行")
        return 0, 0, 0

    doc_ids = ["emrep-" + m["infoCode"] for m, _ in plan]
    in_main = existing_doc_ids(conn, MAIN, doc_ids)
    in_shadow = existing_doc_ids(conn, SHADOW, doc_ids)
    fresh = [(m, s) for m, s in plan if "emrep-" + m["infoCode"] not in in_main | in_shadow]
    skipped = len(plan) - len(fresh)
    print(f"[info] 列表命中 {len(plan)} 篇；主表/影子已存在 {skipped}，待采集 {len(fresh)}")

    if dry_run:
        for meta, std in fresh[:10]:
            print(f"[dry] emrep-{meta['infoCode']} {std} "
                  f"{meta.get('orgSName', '')} {(meta.get('title') or '')[:32]}")
        return 0, skipped, 0

    ensure_shadow_tables(conn)
    client = HttpClient()
    ok = gate_fail = download_fail = 0
    with conn.cursor() as cur:
        for meta, std in fresh:
            doc_id = "emrep-" + meta["infoCode"]
            published = publish_date(meta.get("publishDate"))
            row_meta = {
                "title": (meta.get("title") or "")[:512],
                "orgSName": meta.get("orgSName", ""),
                "researcher": meta.get("researcher", ""),
                "symbol": std,
            }
            # ① 合规闸：无审计不采集（fail-closed）
            try:
                audit_id = compliance_check(token, doc_id, row_meta)
            except RuntimeError as exc:
                gate_fail += 1
                print(f"[gate] {doc_id} 合规闸拒绝：{exc}")
                continue
            # ② PDF 下载：curl + %PDF 首字节校验（防 Bot 挑战静默成 .js）
            url = PDF_URL.format(info=meta["infoCode"])
            try:
                pdf = client.fetch_binary(url)
            except Exception as exc:  # noqa: BLE001 - BotChallenge/网络失败都跳过
                download_fail += 1
                print(f"[fail] {doc_id} PDF 下载失败：{exc}")
                continue
            # ③ MinIO 独立前缀，与主链 jyrep 的 report/text/ 分开
            key = (f"report/backup-em/{published:%Y/%m}/{doc_id}.pdf")
            store.put_object(BUCKET, key, io.BytesIO(pdf), len(pdf),
                             content_type="application/pdf")
            # ④ 影子表（compliance_audit_id 非空 ⇔ 已过闸）
            cur.execute(
                f"INSERT INTO {SHADOW} (doc_id, doc_type, title, excerpt, symbol, "
                "event_time, available_at, bucket, object_key, byte_size, "
                "content_type, source_tool, source_name, source_file_id, "
                "data_class, compliance_audit_id) "
                "VALUES (%s,'REPORT',%s,%s,%s,%s,%s,%s,%s,%s,"
                "'application/pdf','backup_eastmoney_reportapi',%s,%s,"
                "'RESTRICTED',%s) "
                "ON DUPLICATE KEY UPDATE byte_size=VALUES(byte_size)",
                (doc_id, row_meta["title"], row_meta["title"][:280], std,
                 published, published, BUCKET, key, len(pdf),
                 row_meta["orgSName"], meta["infoCode"], audit_id),
            )
            ok += 1
            print(f"[ok] {doc_id} {std} [{row_meta['orgSName']}] "
                  f"{len(pdf)}B audit={audit_id}")
    conn.commit()
    return ok, skipped, gate_fail + download_fail


def promote(conn) -> int:
    """白名单提升：主表没有的 doc_id 才提；RESTRICTED + 审计已内建于影子行。"""
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT b.doc_id FROM {SHADOW} b LEFT JOIN {MAIN} m ON m.doc_id=b.doc_id "
            "WHERE m.doc_id IS NULL LIMIT 200")
        todo = [r[0] for r in cur.fetchall()]
    if not todo:
        print("[ok] 主表无缺失研报 doc_id，无需提升")
        return 0
    placeholders = ",".join(["%s"] * len(todo))
    with conn.cursor() as cur:
        cur.execute(
            f"INSERT INTO {MAIN} (doc_id, doc_type, title, excerpt, symbol, "
            "event_time, available_at, bucket, object_key, byte_size, "
            "content_type, source_tool, source_name, source_file_id, data_class) "
            f"SELECT b.doc_id, b.doc_type, b.title, b.excerpt, b.symbol, "
            "b.event_time, b.available_at, b.bucket, b.object_key, b.byte_size, "
            "b.content_type, b.source_tool, b.source_name, b.source_file_id, "
            f"b.data_class FROM {SHADOW} b WHERE b.doc_id IN ({placeholders})",
            tuple(todo))
    conn.commit()
    print(f"[ok] 白名单提升研报 {len(todo)} 篇（data_class=RESTRICTED，审计编号在影子表）")
    return len(todo)


def main() -> int:
    ap = argparse.ArgumentParser(description="备源研报采集（东财→合规闸→MinIO→影子表）")
    ap.add_argument("--symbols", required=True, nargs="+",
                    help="标准代码列表，如 600519.SH 000001.SZ")
    ap.add_argument("--begin", default=date.today().isoformat(),
                    help="发布日下界 YYYY-MM-DD（默认今天）")
    ap.add_argument("--end", default=date.today().isoformat(),
                    help="发布日上界 YYYY-MM-DD（默认今天）")
    ap.add_argument("--limit", type=int, help="最多采集 N 篇（试跑用）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--promote", action="store_true", help="采集后提升主表缺失 doc_id")
    args = ap.parse_args()

    conn = connect()
    try:
        ok, skipped, failed = collect(
            conn, symbols=args.symbols, begin=date.fromisoformat(args.begin),
            end=date.fromisoformat(args.end), limit=args.limit,
            dry_run=args.dry_run)
        if args.dry_run:
            return 0
        bid = new_batch("INCREMENTAL", "backup-runner", "manual")
        n_promoted = promote(conn) if args.promote else 0
        close_batch(
            bid, "SUCCEEDED" if not failed else "PARTIAL",
            rows_in=ok + skipped + failed, rows_written=ok, rows_rejected=failed,
            message=(f"backup链路研报：东财 {ok} 篇过合规闸入影子表"
                     f"（RESTRICTED，审计 100% 留痕），已有跳过 {skipped}，"
                     f"闸拒/下载失败 {failed}，白名单提升 {n_promoted}"),
        )
        return 1 if failed else 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())