"""P2/P3 备源脚本共用的 MySQL 影子表工具。

与 P1 的区别：P1 影子表在 ClickHouse，P2/P3 的宏观 / 新闻 / 研报 /
舆情代理主表都在 MySQL，影子表也放 MySQL（同库同引擎，便于白名单
提升时用主键精确比对）。连接方式对齐 collect_mcp_unstruct._mysql()
（pymysql + .env），批次记账仍走 update_orchestrator（docker exec）。
"""
from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "deploy" / "seed" / "realdata"))

from core.mcp_config import ensure_repo_env  # noqa: E402

ensure_repo_env()

import os  # noqa: E402

import pymysql  # noqa: E402

DDL_FILE = ROOT / "deploy" / "mysql" / "init" / "11_backup_shadow_tables.sql"


def connect():
    """默认 autocommit=False：写主表的提升步骤必须单事务，可回滚。"""
    return pymysql.connect(
        host=os.environ.get("MYSQL_HOST", "127.0.0.1"),
        port=int(os.environ.get("MYSQL_PORT", "3306")),
        user=os.environ["MYSQL_USER"],
        password=os.environ["MYSQL_PASSWORD"],
        database=os.environ.get("MYSQL_DATABASE", "regime"),
        charset="utf8mb4",
        autocommit=False,
    )


def ensure_shadow_tables(conn) -> list[str]:
    """执行 11_backup_shadow_tables.sql（幂等，IF NOT EXISTS）。

    语句按行首大写关键字切分；本文件内字符串不含分号，切分安全。
    返回建表语句列表，供调用方打印核对。
    """
    created: list[str] = []
    sql = DDL_FILE.read_text(encoding="utf-8")
    stmt: list[str] = []
    for line in sql.splitlines():
        stmt.append(line)
        if line.rstrip().endswith(";"):
            text = "\n".join(stmt).rstrip().rstrip(";")
            stmt = []
            if not text.strip():
                continue
            with conn.cursor() as cur:
                cur.execute(text)
            if text.lstrip().upper().startswith("CREATE TABLE"):
                created.append(text.split("IF NOT EXISTS", 1)[1].split("(", 1)[0].strip())
    conn.commit()
    return created


def existing_doc_ids(conn, table: str, doc_ids: list[str]) -> set[str]:
    """主键已存在的 doc_id 集合（白名单提升 / 采前去重共用）。"""
    if not doc_ids:
        return set()
    placeholders = ",".join(["%s"] * len(doc_ids))
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT doc_id FROM {table} WHERE doc_id IN ({placeholders})",
            tuple(doc_ids),
        )
        return {row[0] for row in cur.fetchall()}


def existing_macro_keys(conn, table: str,
                        keys: list[tuple[str, str]]) -> set[tuple[str, str]]:
    """已存在的 (indicator_code, period_end) 键集合。"""
    if not keys:
        return set()
    clauses = " OR ".join(["(indicator_code=%s AND period_end=%s)"] * len(keys))
    params: list[str] = []
    for code, period in keys:
        params.extend([code, period])
    with conn.cursor() as cur:
        cur.execute(
            f"SELECT indicator_code, DATE_FORMAT(period_end,'%%Y-%%m-%%d') "
            f"FROM {table} WHERE {clauses}", tuple(params))
        return {(r[0], r[1]) for r in cur.fetchall()}