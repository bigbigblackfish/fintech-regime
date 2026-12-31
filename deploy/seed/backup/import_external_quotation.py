#!/usr/bin/env python3
"""把 db 目录下两份外部行情文本导入本地 SQLite，作为历史行情备用库。

源文件（逗号分隔，首行为表头）：
  db/Quotation.txt      沪深等日行情，写入表 quotation
  db/QuotationBSE.txt   北交所日行情，写入表 quotation_bse

库文件默认 db/quotation.sqlite。字段名与源文件一致，数值按原值入库，不做单位换算。
BargainDate 只保留交易日（源文件时刻均为 00:00:00）。

两表 Markup 刻度不同，导入后用收盘价与前收盘复核并写入 dataset_note：
  quotation 的 Markup 为百分数（例如 -3.8263 表示 -3.8263%）
  quotation_bse 的 Markup 为比值（例如 -0.0083 表示 -0.83%）

按代码、日期取数请直接查基表，以便用上 (StockCode, BargainDate) 索引。

用法（在项目根目录）：
  python deploy/seed/backup/import_external_quotation.py
  python deploy/seed/backup/import_external_quotation.py --rebuild
"""
from __future__ import annotations

import argparse
import csv
import hashlib
import sqlite3
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
DEFAULT_DB = ROOT / "db" / "quotation.sqlite"
DEFAULT_QUOTATION = ROOT / "db" / "Quotation.txt"
DEFAULT_BSE = ROOT / "db" / "QuotationBSE.txt"

BATCH = 50_000

# (列名, SQLite 类型, 解析种类)
QUOTATION_SPECS: list[tuple[str, str, str]] = [
    ("ID", "INTEGER", "int"),
    ("StockCode", "TEXT", "text"),
    ("BargainDate", "TEXT", "date"),
    ("LastdayClosePrice", "REAL", "real"),
    ("OpenPrice", "REAL", "real"),
    ("MinPrice", "REAL", "real"),
    ("MaxPrice", "REAL", "real"),
    ("ClosePrice", "REAL", "real"),
    ("Hike", "REAL", "real"),
    ("Markup", "REAL", "real"),
    ("BargainAmount", "REAL", "real"),
    ("BargainSum", "REAL", "real"),
    ("BaseMinPrice", "REAL", "real"),
    ("BaseMaxPrice", "REAL", "real"),
    ("BaseClosePrice", "REAL", "real"),
    ("BaseOpenPrice", "REAL", "real"),
    ("BaseMeanPrice", "REAL", "real"),
    ("AdjPara", "REAL", "real"),
    ("Meanprice", "REAL", "real"),
    ("Meanprice5", "REAL", "real"),
    ("Meanprice10", "REAL", "real"),
    ("UpdateTime", "TEXT", "text"),
]

BSE_SPECS: list[tuple[str, str, str]] = [
    ("Id", "TEXT", "text"),
    ("StockCode", "TEXT", "text"),
    ("BargainDate", "TEXT", "date"),
    ("LastdayClosePrice", "REAL", "real"),
    ("OpenPrice", "REAL", "real"),
    ("MinPrice", "REAL", "real"),
    ("MaxPrice", "REAL", "real"),
    ("ClosePrice", "REAL", "real"),
    ("Hike", "REAL", "real"),
    ("Markup", "REAL", "real"),
    ("BargainAmount", "REAL", "real"),
    ("BargainSum", "REAL", "real"),
    ("UpdateTime", "TEXT", "text"),
]

NOT_NULL = {"ID", "Id", "StockCode", "BargainDate"}


class _HashingLines:
    """按原始字节更新摘要，并向 csv.reader 提供文本行。"""

    def __init__(self, path: Path, hasher: "hashlib._Hash") -> None:
        self._fh = path.open("rb")
        self._hasher = hasher
        self.bytes_read = 0

    def __iter__(self) -> "_HashingLines":
        return self

    def __next__(self) -> str:
        while True:
            line = self._fh.readline()
            if not line:
                self.close()
                raise StopIteration
            self._hasher.update(line)
            self.bytes_read += len(line)
            if line.strip():
                return line.decode("utf-8")

    def close(self) -> None:
        self._fh.close()


def parse_field(kind: str, raw: str) -> object:
    value = raw.strip()
    if kind == "int":
        return int(value)
    if kind == "text":
        return value if value else None
    if kind == "date":
        # 源文件形如 2021-01-04 00:00:00，只留交易日。不用 strptime，避免百万行解析过慢。
        if (
            len(value) < 10
            or value[4] != "-"
            or value[7] != "-"
            or not (value[:4].isdigit() and value[5:7].isdigit() and value[8:10].isdigit())
        ):
            raise ValueError(f"无法解析交易日: {raw!r}")
        month = int(value[5:7])
        day = int(value[8:10])
        if not (1 <= month <= 12 and 1 <= day <= 31):
            raise ValueError(f"无法解析交易日: {raw!r}")
        return value[:10]
    if kind == "real":
        if value == "":
            return None
        return float(value)
    raise ValueError(kind)


def create_table(conn: sqlite3.Connection, name: str, specs: list[tuple[str, str, str]], pk: str) -> None:
    cols: list[str] = []
    for col, typ, _kind in specs:
        parts = [f'"{col}"', typ]
        if col == pk:
            parts.append("PRIMARY KEY")
        if col in NOT_NULL:
            parts.append("NOT NULL")
        cols.append(" ".join(parts))
    conn.execute(f"CREATE TABLE {name} ({', '.join(cols)}) STRICT")


def insert_sql(name: str, specs: list[tuple[str, str, str]]) -> str:
    cols = ", ".join(f'"{col}"' for col, _typ, _kind in specs)
    marks = ", ".join("?" for _ in specs)
    return f"INSERT INTO {name} ({cols}) VALUES ({marks})"


def load_file(
    conn: sqlite3.Connection,
    path: Path,
    table: str,
    specs: list[tuple[str, str, str]],
    limit: int | None,
) -> dict[str, object]:
    expected = [col for col, _typ, _kind in specs]
    hasher = hashlib.sha256()
    src = _HashingLines(path, hasher)
    reader = csv.reader(src)
    try:
        header = [cell.strip() for cell in next(reader)]
    except StopIteration as exc:
        raise SystemExit(f"{path} 是空文件") from exc
    # 北交所表头写作 Updatetime，列含义与沪深 UpdateTime 相同，入库统一为 UpdateTime。
    if header and header[-1] == "Updatetime" and expected[-1] == "UpdateTime":
        header[-1] = "UpdateTime"
    if header != expected:
        raise SystemExit(f"{path.name} 表头与预期不符:\n  实际 {header}\n  预期 {expected}")

    sql = insert_sql(table, specs)
    batch: list[tuple[object, ...]] = []
    rows = 0
    started = time.perf_counter()
    conn.execute("BEGIN")
    try:
        for line_no, row in enumerate(reader, start=2):
            if limit is not None and rows >= limit:
                break
            if len(row) != len(specs):
                raise SystemExit(f"{path.name} 第 {line_no} 行列数 {len(row)}，预期 {len(specs)}")
            try:
                parsed = tuple(parse_field(kind, cell) for cell, (_c, _t, kind) in zip(row, specs))
            except ValueError as exc:
                raise SystemExit(f"{path.name} 第 {line_no} 行解析失败: {exc}") from exc
            batch.append(parsed)
            rows += 1
            if len(batch) >= BATCH:
                conn.executemany(sql, batch)
                batch.clear()
                if rows % 500_000 == 0:
                    elapsed = time.perf_counter() - started
                    rate = rows / elapsed if elapsed else 0
                    print(f"  {table}: {rows:,} 行, {rate:,.0f} 行/秒", flush=True)
        if batch:
            conn.executemany(sql, batch)
        conn.execute("COMMIT")
    except Exception:
        src.close()
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error:
            pass
        raise
    else:
        src.close()

    elapsed = time.perf_counter() - started
    print(f"  {table}: 完成 {rows:,} 行, 用时 {elapsed:.1f} 秒", flush=True)
    return {
        "source_file": str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path),
        "sha256": hasher.hexdigest(),
        "byte_size": src.bytes_read,
        "target_table": table,
        "row_count": rows,
        "partial": limit is not None,
    }


def index_code_date(conn: sqlite3.Connection, table: str) -> str:
    unique_name = f"ux_{table}_code_date"
    plain_name = f"ix_{table}_code_date"
    try:
        conn.execute(
            f'CREATE UNIQUE INDEX {unique_name} ON {table} ("StockCode", "BargainDate")'
        )
        return unique_name
    except sqlite3.IntegrityError:
        conn.execute(f'CREATE INDEX {plain_name} ON {table} ("StockCode", "BargainDate")')
        print(f"  {table}: (StockCode, BargainDate) 存在重复，已建普通索引", flush=True)
        return plain_name


def add_indexes(conn: sqlite3.Connection, table: str) -> None:
    print(f"  索引 {table} ...", flush=True)
    index_code_date(conn, table)
    conn.execute(f'CREATE INDEX ix_{table}_date ON {table} ("BargainDate")')


def table_stats(conn: sqlite3.Connection, table: str) -> tuple[int, str | None, str | None]:
    stock_count, min_date, max_date = conn.execute(
        f'SELECT COUNT(DISTINCT "StockCode"), MIN("BargainDate"), MAX("BargainDate") FROM {table}'
    ).fetchone()
    return int(stock_count), min_date, max_date


def markup_check(conn: sqlite3.Connection, table: str, as_percent: bool) -> tuple[int, int]:
    scale = "100.0" if as_percent else "1.0"
    matched, total = conn.execute(
        f"""
        SELECT
          SUM(CASE
                WHEN "LastdayClosePrice" IS NOT NULL AND "LastdayClosePrice" != 0
                 AND "ClosePrice" IS NOT NULL AND "Markup" IS NOT NULL
                 AND ABS(("ClosePrice" - "LastdayClosePrice") / "LastdayClosePrice" * {scale} - "Markup") < 0.05
                THEN 1 ELSE 0 END),
          SUM(CASE
                WHEN "LastdayClosePrice" IS NOT NULL AND "LastdayClosePrice" != 0
                 AND "ClosePrice" IS NOT NULL AND "Markup" IS NOT NULL
                THEN 1 ELSE 0 END)
        FROM {table}
        """
    ).fetchone()
    return int(matched or 0), int(total or 0)


def write_notes(conn: sqlite3.Connection, partial: bool) -> None:
    notes = [
        (
            "quotation",
            "来源 db/Quotation.txt。价格为源文件原值；BargainAmount、BargainSum 未做单位换算。"
            "BargainDate 为交易日。Hike 为收盘减前收（元）。",
        ),
        (
            "quotation_bse",
            "来源 db/QuotationBSE.txt。源表头 Updatetime 入库为 UpdateTime。"
            "价格、BargainAmount、BargainSum 均为源文件原值，未做单位换算，不要与 quotation 直接相加。"
            "BargainDate 为交易日。Hike 为收盘减前收（元）。",
        ),
    ]
    for table, as_percent, unit in (
        ("quotation", True, "百分数，-3.8263 表示 -3.8263%"),
        ("quotation_bse", False, "比值，-0.0083 表示 -0.83%"),
    ):
        matched, total = markup_check(conn, table, as_percent)
        ratio = (matched / total) if total else 0.0
        verdict = (
            f"Markup 与 (收盘-前收)/前收 对照为{unit}，可复核样本 {matched:,}/{total:,}（{ratio:.2%}）。"
            if ratio >= 0.99
            else f"Markup 未能稳定对照为{unit}，匹配 {matched:,}/{total:,}。使用时保留源值，不要自行换算。"
        )
        notes = [(name, text + verdict if name == table else text) for name, text in notes]
        print(f"  {table} Markup 复核 {matched:,}/{total:,}", flush=True)

    if partial:
        notes.append(("import", "本次使用了行数上限，库内不是全量文件。"))
    conn.executemany("INSERT INTO dataset_note (table_name, note) VALUES (?, ?)", notes)


def build(db_path: Path, quotation: Path, bse: Path, rebuild: bool, limit: int | None) -> None:
    if db_path.exists() and not rebuild:
        raise SystemExit(f"已存在 {db_path}。全量重建请加 --rebuild。")
    for path in (quotation, bse):
        if not path.is_file():
            raise SystemExit(f"找不到源文件 {path}")

    tmp = db_path.with_suffix(db_path.suffix + ".tmp")
    if tmp.exists():
        tmp.unlink()
    db_path.parent.mkdir(parents=True, exist_ok=True)

    conn = sqlite3.connect(tmp)
    try:
        conn.execute("PRAGMA page_size=8192")
        conn.execute("PRAGMA journal_mode=OFF")
        conn.execute("PRAGMA synchronous=OFF")
        conn.execute("PRAGMA temp_store=MEMORY")
        conn.execute("PRAGMA cache_size=-524288")
        conn.execute("PRAGMA locking_mode=EXCLUSIVE")

        create_table(conn, "quotation", QUOTATION_SPECS, "ID")
        create_table(conn, "quotation_bse", BSE_SPECS, "Id")
        conn.execute(
            """
            CREATE TABLE import_log (
              id INTEGER PRIMARY KEY,
              source_file TEXT NOT NULL,
              sha256 TEXT NOT NULL,
              byte_size INTEGER NOT NULL,
              target_table TEXT NOT NULL,
              row_count INTEGER NOT NULL,
              stock_count INTEGER NOT NULL,
              min_trade_date TEXT,
              max_trade_date TEXT,
              imported_at TEXT NOT NULL
            ) STRICT
            """
        )
        conn.execute(
            """
            CREATE TABLE dataset_note (
              table_name TEXT PRIMARY KEY,
              note TEXT NOT NULL
            ) STRICT
            """
        )
        conn.execute(
            """
            CREATE VIEW v_daily_bar AS
            SELECT 'quotation' AS source_table, "StockCode", "BargainDate",
                   "LastdayClosePrice", "OpenPrice", "MaxPrice", "MinPrice", "ClosePrice",
                   "Hike", "Markup", "BargainAmount", "BargainSum", "UpdateTime"
            FROM quotation
            UNION ALL
            SELECT 'quotation_bse', "StockCode", "BargainDate",
                   "LastdayClosePrice", "OpenPrice", "MaxPrice", "MinPrice", "ClosePrice",
                   "Hike", "Markup", "BargainAmount", "BargainSum", "UpdateTime"
            FROM quotation_bse
            """
        )

        print(f"导入 {quotation.name}", flush=True)
        q_meta = load_file(conn, quotation, "quotation", QUOTATION_SPECS, limit)
        print(f"导入 {bse.name}", flush=True)
        b_meta = load_file(conn, bse, "quotation_bse", BSE_SPECS, limit)

        add_indexes(conn, "quotation")
        add_indexes(conn, "quotation_bse")

        imported_at = datetime.now().astimezone().isoformat(timespec="seconds")
        for meta in (q_meta, b_meta):
            stocks, min_date, max_date = table_stats(conn, str(meta["target_table"]))
            conn.execute(
                """
                INSERT INTO import_log (
                  source_file, sha256, byte_size, target_table, row_count,
                  stock_count, min_trade_date, max_trade_date, imported_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    meta["source_file"], meta["sha256"], meta["byte_size"], meta["target_table"],
                    meta["row_count"], stocks, min_date, max_date, imported_at,
                ),
            )
            print(
                f"  {meta['target_table']}: {stocks:,} 只证券, {min_date} ~ {max_date}",
                flush=True,
            )

        write_notes(conn, partial=limit is not None)
        conn.execute("ANALYZE")
        conn.commit()
    except Exception:
        conn.close()
        tmp.unlink(missing_ok=True)
        raise
    conn.close()

    if db_path.exists():
        db_path.unlink()
    tmp.replace(db_path)
    size_mb = db_path.stat().st_size / (1024 * 1024)
    print(f"已写入 {db_path} ({size_mb:,.0f} MB)", flush=True)


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="把外部行情 txt 导入本地 SQLite 备用库")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite 路径")
    parser.add_argument("--quotation", type=Path, default=DEFAULT_QUOTATION)
    parser.add_argument("--bse", type=Path, default=DEFAULT_BSE)
    parser.add_argument("--rebuild", action="store_true", help="已存在时删除重建")
    parser.add_argument("--limit", type=int, default=None, help="每个文件最多导入的行数，仅用于试跑")
    args = parser.parse_args(argv)
    build(args.db, args.quotation, args.bse, args.rebuild, args.limit)


if __name__ == "__main__":
    try:
        main()
    except BrokenPipeError:
        sys.exit(0)
