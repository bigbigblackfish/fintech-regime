#!/usr/bin/env python3
"""清理过期业务运行日志（MySQL 索引；可选 MinIO logs/ 前缀）。

默认 dry-run。正式删除：
  python purge_run_logs.py --mysql-days 90 --apply
  python purge_run_logs.py --minio-days 180 --apply-minio
"""
from __future__ import annotations

import argparse
import os
import sys
from datetime import timedelta
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "packages"))

from core.run_log import _BUCKET, purge_older_than, shanghai_log_date  # noqa: E402


def purge_minio(days: int, *, dry_run: bool) -> dict:
    days = max(1, int(days))
    cutoff = shanghai_log_date() - timedelta(days=days)
    endpoint = os.getenv("MINIO_ENDPOINT", "minio:9000")
    user = os.getenv("MINIO_USER", "")
    password = os.getenv("MINIO_PASSWORD", "")
    if not user or not password:
        return {"ok": False, "reason": "MINIO 未配置", "deleted": 0}
    from minio import Minio
    from minio.deleteobjects import DeleteObject

    client = Minio(endpoint, access_key=user, secret_key=password, secure=False)
    to_delete: list[str] = []
    for obj in client.list_objects(_BUCKET, prefix="logs/", recursive=True):
        # keys: logs/YYYY-MM-DD/domain/trace.jsonl 或 logs/.../trace/000001.json
        parts = (obj.object_name or "").split("/")
        if len(parts) < 2:
            continue
        try:
            day = __import__("datetime").date.fromisoformat(parts[1])
        except ValueError:
            continue
        if day < cutoff:
            to_delete.append(obj.object_name)
    if dry_run:
        return {"ok": True, "dry_run": True, "cutoff": cutoff.isoformat(), "would_delete": len(to_delete)}
    errors = list(client.remove_objects(_BUCKET, [DeleteObject(k) for k in to_delete]))
    return {
        "ok": not errors,
        "dry_run": False,
        "cutoff": cutoff.isoformat(),
        "deleted": len(to_delete) - len(errors),
        "errors": len(errors),
    }


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--mysql-days", type=int, default=90)
    ap.add_argument("--minio-days", type=int, default=180)
    ap.add_argument("--apply", action="store_true", help="真正删除 MySQL 过期行")
    ap.add_argument("--apply-minio", action="store_true", help="真正删除 MinIO logs/ 过期对象")
    args = ap.parse_args()
    mysql = purge_older_than(mysql_days=args.mysql_days, dry_run=not args.apply)
    print("mysql", mysql, flush=True)
    mini = purge_minio(args.minio_days, dry_run=not args.apply_minio)
    print("minio", mini, flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
