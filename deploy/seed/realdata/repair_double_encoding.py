#!/usr/bin/env python3
"""一次性修复：ingestion_* 表中被双重编码的中文（latin1 会话写入所致）。

机理：中文 UTF-8 字节经 latin1 会话写入 utf8mb4 列时被当作 latin1 字符
再编码一次，读回（utf8mb4 会话）得到 'æ¯\x8f' 类乱码。修复即逆向：
乱码串 .encode('latin1').decode('utf8') 还原原始中文。

安全性：
- 正确的中文串 encode('latin1') 直接抛错 → 跳过；
- 纯 ASCII 还原后与原文相同 → 不更新；
- 仅当能完整还原且内容变化时才 UPDATE。幂等，可重复运行。

用法：python3 deploy/seed/realdata/repair_double_encoding.py [--dry-run]
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "packages" / "core"))

from ingestion import connect_mysql  # noqa: E402

# (表, 主键列, 待修列)
TARGETS = [
    ("ingestion_schedule", "schedule_id", ["run_at", "note"]),
    ("ingestion_watermark", None, ["note"]),          # 主键 (dataset, target) 两列
    ("ingestion_batch", "batch_id", ["message"]),
    ("ingestion_job", "job_id", ["message"]),
]


def unmangle(s: str) -> tuple[str, bool]:
    """双重编码还原。返回 (修复后, 是否变化)。无法安全还原时原样返回。

    注意必须用 cp1252 而非 latin1：MySQL 的 latin1 在 0x80–0x9F 区间按
    cp1252 映射（0x88→U+02C6 等），真 latin1 编不回这些字符（2026-10-09 实测）。
    而 cp1252 未定义的 5 个字节（0x81/8D/8F/90/9D）MySQL latin1 按恒等映射
    存成 C1 控制符，Python cp1252 编不了，需按字节恒等回退——中文 UTF-8 的
    后继字节覆盖 0x80–0xBF，这两类都必须处理，否则大量行被漏修。
    """
    buf = bytearray()
    for ch in s:
        try:
            buf.extend(ch.encode("cp1252"))
        except UnicodeEncodeError:
            o = ord(ch)
            if o > 0xFF:
                return s, False      # 非拉丁区间字符：不是乱码，原样保留
            buf.append(o)            # C1 控制符恒等回退（0x81/8D/8F/90/9D）
    try:
        fixed = bytes(buf).decode("utf8")
    except UnicodeDecodeError:
        return s, False
    return (fixed, fixed != s and bool(fixed.strip()))


def main() -> int:
    dry = "--dry-run" in sys.argv
    conn = connect_mysql(os.environ["MYSQL_URL"])
    total = 0
    try:
        for table, pk, cols in TARGETS:
            key_cols = [pk] if pk else ["dataset", "target"]
            with conn.cursor() as cur:
                cur.execute(f"SELECT {','.join(key_cols + cols)} FROM {table}")
                rows = cur.fetchall()
            fixed_rows = 0
            for row in rows:
                keys, vals = row[: len(key_cols)], row[len(key_cols):]
                new_vals, changed = [], False
                for v in vals:
                    if v is None:
                        new_vals.append(v)
                        continue
                    nv, ch = unmangle(str(v))
                    new_vals.append(nv)
                    changed = changed or ch
                if not changed:
                    continue
                fixed_rows += 1
                if dry:
                    print(f"[dry] {table} {keys}: " +
                          "; ".join(f"{c}: {v!r} -> {nv!r}" for c, v, nv in zip(cols, vals, new_vals) if v != nv))
                    continue
                sets = ", ".join(f"{c}=%s" for c in cols)
                where = " AND ".join(f"{k}=%s" for k in key_cols)
                with conn.cursor() as cur:
                    cur.execute(f"UPDATE {table} SET {sets} WHERE {where}",
                                tuple(new_vals) + tuple(keys))
            conn.commit()
            total += fixed_rows
            print(f"[ok] {table}: 修复 {fixed_rows} 行")
        print(f"[done] 共修复 {total} 行{'（dry-run 未写库）' if dry else ''}")
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())
