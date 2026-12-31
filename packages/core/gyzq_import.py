"""主办方 quartDB 备查、清洗、核验与重置。

备查行数对 SQLite。研报原文进 MinIO，不改写。价格不写入 ods.market_bar。
可从命令行执行：python -m gyzq_import all|load|clean|verify|reset|status
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import sqlite3
import uuid
import urllib.error
import urllib.parse
import urllib.request
from datetime import date, datetime
from pathlib import Path

PROVIDER = "GYZQ"
BUCKET = "regime-raw"
RESEARCH_PREFIX = "gyzq/research/全球资金信息摘要/"

# 2026-10-27 对 quartDB.db 与研报目录的只读清点。核验会再点一次源。
SOURCE_BASELINE = [
    {"id": "asset_price", "title": "目标资产价格", "source": "目标资产价格", "rows": 314318, "engine": "clickhouse", "target": "gyzq_ods.asset_price"},
    {"id": "indicator_set1", "title": "指标集1", "source": "指标集1_数据", "rows": 292949, "engine": "clickhouse", "target": "gyzq_ods.indicator_set1"},
    {"id": "macro_calendar", "title": "宏观经济日历", "source": "宏观经济日历", "rows": 185753, "engine": "clickhouse", "target": "gyzq_ods.macro_event_calendar"},
    {"id": "news_corpus", "title": "财经新闻", "source": "财经新闻", "rows": 900704, "engine": "clickhouse", "target": "gyzq_ods.news_corpus"},
    {"id": "social_tweet", "title": "科技推文", "source": "科技_海外社媒推文", "rows": 41413, "engine": "clickhouse", "target": "gyzq_ods.social_tweet"},
    {"id": "fut_turnover", "title": "期货日成交额", "source": "商品期货日成交额", "rows": 1924, "engine": "clickhouse", "target": "gyzq_ods.fut_daily_turnover"},
    {"id": "wechat", "title": "公众号文章", "source": "公众号文章", "rows": 7218, "engine": "mysql", "target": "regime.gyzq_wechat_article"},
    {"id": "asset_code", "title": "资产代码对照", "source": "资产代码对照", "rows": 40, "engine": "mysql", "target": "regime.gyzq_asset_code"},
    {"id": "research_md", "title": "资金流研报", "source": "全球资金信息摘要", "rows": 1000, "engine": "minio", "target": "regime.gyzq_research_doc"},
]

ASSET_TYPE = {
    "中国权益": "INDEX",
    "全球权益": "INDEX",
    "大宗商品": "COMMODITY",
    "外汇": "FX",
    "全球债券": "BOND",
    "另类": "COMMODITY",
}

_TWEET_DT = re.compile(r"^(\d{4})/(\d{1,2})/(\d{1,2}) (\d{1,2}):(\d{2}):(\d{2})$")
_ISO_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_NUM = re.compile(r"^[-+]?\d+(?:\.\d+)?")


def asset_type_of(category: str) -> str:
    return ASSET_TYPE.get(category or "", "COMMODITY")


def parse_tweet_dt(text: str) -> str | None:
    """斜杠日期转为 YYYY-MM-DD HH:MM:SS。解析不了返回 None。"""
    m = _TWEET_DT.match((text or "").strip())
    if not m:
        return None
    y, mo, d, h, mi, s = (int(x) for x in m.groups())
    try:
        return datetime(y, mo, d, h, mi, s).strftime("%Y-%m-%d %H:%M:%S")
    except ValueError:
        return None


def parse_day(text: str) -> str | None:
    raw = (text or "").strip()
    if _ISO_DAY.match(raw):
        return raw
    return None


def leading_number(text: str | None) -> float | None:
    if text is None:
        return None
    m = _NUM.match(text.strip())
    if not m:
        return None
    try:
        return float(m.group(0))
    except ValueError:
        return None


def month_starts(start: str, end: str) -> list[tuple[str, str]]:
    """[start, end] 内每个自然月的 [首日, 下月首日)。日期均为 YYYY-MM-DD。"""
    cur = date.fromisoformat(start[:7] + "-01")
    last = date.fromisoformat(end[:7] + "-01")
    out = []
    while cur <= last:
        nxt_m = cur.month + 1
        nxt_y = cur.year + (1 if nxt_m == 13 else 0)
        nxt_m = 1 if nxt_m == 13 else nxt_m
        nxt = date(nxt_y, nxt_m, 1)
        out.append((cur.isoformat(), nxt.isoformat()))
        cur = nxt
    return out


def _load_missing_env() -> None:
    """补齐当前进程还没有的变量。已有变量不覆盖，也不打印。"""
    for candidate in ("/workspace/.env",):
        if not os.path.isfile(candidate):
            continue
        with open(candidate, encoding="utf-8") as fh:
            for line in fh:
                line = line.strip()
                if not line or line.startswith("#") or "=" not in line:
                    continue
                key, val = line.split("=", 1)
                key = key.strip()
                val = val.strip().strip('"').strip("'")
                os.environ.setdefault(key, val)
        break
    if not os.environ.get("CLICKHOUSE_USER") and os.environ.get("CH_USER"):
        os.environ["CLICKHOUSE_USER"] = os.environ["CH_USER"]
    if not os.environ.get("CLICKHOUSE_PASSWORD") and os.environ.get("CH_PASSWORD"):
        os.environ["CLICKHOUSE_PASSWORD"] = os.environ["CH_PASSWORD"]


def sqlite_path() -> str:
    return os.environ.get("GYZQ_SQLITE", "")


def research_dir() -> str:
    return os.environ.get("GYZQ_RESEARCH_DIR", "")


def open_sqlite():
    path = sqlite_path()
    if not path or not os.path.isfile(path):
        raise FileNotFoundError("未找到主办方 SQLite，请设置 GYZQ_SQLITE")
    uri = Path(path).resolve().as_posix()
    return sqlite3.connect(f"file:{uri}?mode=ro", uri=True)


def mysql_conn():
    import pymysql

    url = os.environ.get("MYSQL_URL", "")
    if url:
        u = urllib.parse.urlparse(url)
        return pymysql.connect(
            host=u.hostname or "mysql",
            port=u.port or 3306,
            user=urllib.parse.unquote(u.username or "regime"),
            password=urllib.parse.unquote(u.password or ""),
            database=(u.path or "/regime").lstrip("/") or "regime",
            charset="utf8mb4",
            autocommit=True,
        )
    return pymysql.connect(
        host=os.environ.get("MYSQL_HOST", "127.0.0.1"),
        port=int(os.environ.get("MYSQL_PORT", "3306")),
        user=os.environ.get("MYSQL_USER", "regime"),
        password=os.environ.get("MYSQL_PASSWORD", ""),
        database=os.environ.get("MYSQL_DATABASE", "regime"),
        charset="utf8mb4",
        autocommit=True,
    )


def _ch_base() -> str:
    explicit = os.environ.get("CH_HTTP", "").rstrip("/")
    if explicit:
        return explicit
    host = os.environ.get("CLICKHOUSE_HOST", "127.0.0.1")
    port = os.environ.get("CLICKHOUSE_PORT", "8123")
    return f"http://{host}:{port}"


def ch_sql(sql: str, body: bytes | None = None, partitions: int = 100) -> str:
    params = {
        "query": sql,
        "input_format_defaults_for_omitted_fields": "1",
        "date_time_input_format": "best_effort",
        "max_partitions_per_insert_block": str(partitions),
    }
    url = _ch_base() + "/?" + urllib.parse.urlencode(params)
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("X-ClickHouse-User", os.environ.get("CLICKHOUSE_USER") or os.environ.get("CH_USER", "regime"))
    req.add_header("X-ClickHouse-Key", os.environ.get("CLICKHOUSE_PASSWORD") or os.environ.get("CH_PASSWORD", ""))
    try:
        with urllib.request.urlopen(req, timeout=600) as resp:
            return resp.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as e:
        detail = e.read().decode("utf-8", "replace")[:800]
        raise RuntimeError(f"ClickHouse {e.code}: {detail}") from None


def ch_insert(table: str, rows: list[dict]) -> None:
    if not rows:
        return
    payload = "\n".join(json.dumps(r, ensure_ascii=False, default=str) for r in rows).encode("utf-8")
    ch_sql(f"INSERT INTO {table} FORMAT JSONEachRow", payload)


def minio_client():
    from minio import Minio

    endpoint = os.environ.get("MINIO_ENDPOINT") or f"127.0.0.1:{os.environ.get('MINIO_API_PORT', '9002')}"
    return Minio(
        endpoint,
        access_key=os.environ["MINIO_USER"],
        secret_key=os.environ["MINIO_PASSWORD"],
        secure=False,
    )


# ---------------------------------------------------------------------------
# DDL
# ---------------------------------------------------------------------------

_CH_DDL = [
    "CREATE DATABASE IF NOT EXISTS gyzq_ods",
    """
    CREATE TABLE IF NOT EXISTS gyzq_ods.asset_price (
        asset_name LowCardinality(String),
        trade_date Date,
        value_kind LowCardinality(String),
        value Float64,
        source_file String,
        source_row UInt32,
        provider_code LowCardinality(String),
        ingested_at DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3)
    ) ENGINE = MergeTree
    PARTITION BY toYYYYMM(trade_date)
    ORDER BY (asset_name, trade_date, value_kind)
    """,
    """
    CREATE TABLE IF NOT EXISTS gyzq_ods.indicator_set1 (
        indicator_code LowCardinality(String),
        stat_date Date,
        series_no LowCardinality(String),
        value Nullable(Float64),
        source_file String,
        source_sheet String,
        source_row UInt32,
        provider_code LowCardinality(String),
        ingested_at DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3)
    ) ENGINE = MergeTree
    PARTITION BY toYYYYMM(stat_date)
    ORDER BY (indicator_code, series_no, stat_date)
    """,
    """
    CREATE TABLE IF NOT EXISTS gyzq_ods.macro_event_calendar (
        indicator_name String,
        occur_at DateTime64(3, 'Asia/Shanghai'),
        occur_time_text String,
        country_code UInt16,
        former_value Nullable(String),
        forecast_value Nullable(String),
        fact_value Nullable(String),
        source_file String,
        source_sheet String,
        source_row UInt32,
        provider_code LowCardinality(String),
        ingested_at DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3)
    ) ENGINE = MergeTree
    PARTITION BY toYYYYMM(occur_at)
    ORDER BY (occur_at, country_code, indicator_name, source_row)
    """,
    """
    CREATE TABLE IF NOT EXISTS gyzq_ods.news_corpus (
        news_id UInt32,
        title String,
        body_html String,
        source_media LowCardinality(String),
        flag UInt8,
        extra_data String,
        related_stocks String,
        published_at UInt32,
        updated_at UInt32,
        pub_date Date,
        category_no UInt16,
        orig_row_no UInt32,
        source_file String,
        provider_code LowCardinality(String),
        ingested_at DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3)
    ) ENGINE = MergeTree
    PARTITION BY toYYYYMM(pub_date)
    ORDER BY (pub_date, source_media, news_id)
    """,
    """
    CREATE TABLE IF NOT EXISTS gyzq_ods.social_tweet (
        record_id UInt32,
        tweet_id String,
        user_id String,
        user_name String,
        author_display_name String,
        url String,
        text String,
        tweet_type LowCardinality(String),
        source LowCardinality(String),
        lang LowCardinality(String),
        is_reply UInt8, is_retweet UInt8, is_quote UInt8,
        conversation_id String,
        in_reply_to_tweet_id String,
        in_reply_to_user_id String,
        retweeted_raw String,
        quoted_raw String,
        created_twitter String,
        created_at_raw String,
        created_at DateTime64(3, 'Asia/Shanghai'),
        like_count UInt32, reply_count UInt32, retweet_count UInt32,
        quote_count UInt32, view_count UInt32, bookmark_count UInt32,
        origin LowCardinality(String),
        source_file String,
        source_row UInt32,
        provider_code LowCardinality(String),
        ingested_at DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3)
    ) ENGINE = MergeTree
    PARTITION BY toYYYYMM(created_at)
    ORDER BY (record_id)
    """,
    """
    CREATE TABLE IF NOT EXISTS gyzq_ods.fut_daily_turnover (
        trade_date Date,
        turnover_trillion Float64,
        source_file String,
        source_sheet String,
        source_row UInt32,
        provider_code LowCardinality(String),
        ingested_at DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3)
    ) ENGINE = MergeTree
    PARTITION BY toYYYYMM(trade_date)
    ORDER BY trade_date
    """,
    """
    CREATE TABLE IF NOT EXISTS gyzq_ods.asset_dim (
        asset_name String,
        wind_code String,
        category String,
        asset_type LowCardinality(String),
        provider_code LowCardinality(String)
    ) ENGINE = MergeTree ORDER BY asset_name
    """,
    """
    CREATE TABLE IF NOT EXISTS dwd.gyzq_asset_daily (
        asset_name LowCardinality(String),
        wind_code String,
        asset_type LowCardinality(String),
        trade_date Date,
        close_value Nullable(Float64),
        yield_value Nullable(Float64),
        available_at DateTime64(3, 'Asia/Shanghai'),
        provider_code LowCardinality(String)
    ) ENGINE = MergeTree
    PARTITION BY toYYYYMM(trade_date)
    ORDER BY (asset_name, trade_date)
    """,
    """
    CREATE TABLE IF NOT EXISTS dwd.gyzq_indicator (
        indicator_code LowCardinality(String),
        stat_date Date,
        series_no LowCardinality(String),
        value Nullable(Float64),
        available_at DateTime64(3, 'Asia/Shanghai'),
        provider_code LowCardinality(String)
    ) ENGINE = MergeTree
    PARTITION BY toYYYYMM(stat_date)
    ORDER BY (indicator_code, series_no, stat_date)
    """,
    """
    CREATE TABLE IF NOT EXISTS dwd.gyzq_macro_event (
        indicator_name String,
        occur_at DateTime64(3, 'Asia/Shanghai'),
        occur_time_text String,
        country_code UInt16,
        former_value Nullable(String),
        forecast_value Nullable(String),
        fact_value Nullable(String),
        fact_number Nullable(Float64),
        available_at DateTime64(3, 'Asia/Shanghai'),
        provider_code LowCardinality(String)
    ) ENGINE = MergeTree
    PARTITION BY toYYYYMM(occur_at)
    ORDER BY (occur_at, country_code, indicator_name)
    """,
    """
    CREATE TABLE IF NOT EXISTS dwd.gyzq_social_tweet (
        record_id UInt32,
        tweet_id String,
        created_at DateTime64(3, 'Asia/Shanghai'),
        text String,
        like_count UInt32,
        provider_code LowCardinality(String)
    ) ENGINE = MergeTree
    PARTITION BY toYYYYMM(created_at)
    ORDER BY record_id
    """,
    """
    CREATE TABLE IF NOT EXISTS dwd.gyzq_fut_turnover (
        trade_date Date,
        turnover_trillion Float64,
        available_at DateTime64(3, 'Asia/Shanghai'),
        provider_code LowCardinality(String)
    ) ENGINE = MergeTree
    PARTITION BY toYYYYMM(trade_date)
    ORDER BY trade_date
    """,
    """
    CREATE TABLE IF NOT EXISTS dwd.gyzq_news_meta (
        news_id UInt32,
        title String,
        source_media LowCardinality(String),
        flag UInt8,
        pub_date Date,
        published_at UInt32,
        category_no UInt16,
        provider_code LowCardinality(String)
    ) ENGINE = MergeTree
    PARTITION BY toYYYYMM(pub_date)
    ORDER BY (pub_date, news_id)
    """,
]

_MYSQL_DDL = [
    """
    CREATE TABLE IF NOT EXISTS gyzq_asset_code (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
        category VARCHAR(32) NOT NULL,
        asset_name VARCHAR(64) NOT NULL,
        wind_code VARCHAR(32) NOT NULL,
        field_name VARCHAR(32) NULL,
        trade_calendar VARCHAR(128) NULL,
        date_start VARCHAR(16) NULL,
        date_end VARCHAR(16) NULL,
        row_count INT NULL,
        status VARCHAR(32) NULL,
        remark VARCHAR(255) NULL,
        source_file VARCHAR(128) NULL,
        source_row INT NULL,
        provider_code VARCHAR(16) NOT NULL DEFAULT 'GYZQ',
        created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
        PRIMARY KEY (id),
        UNIQUE KEY uk_name_code (asset_name, wind_code)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS gyzq_wechat_article (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
        pub_date DATE NULL,
        url VARCHAR(1024) NULL,
        title VARCHAR(512) NULL,
        account VARCHAR(128) NULL,
        source_file VARCHAR(128) NULL,
        source_sheet VARCHAR(128) NULL,
        source_row INT NULL,
        provider_code VARCHAR(16) NOT NULL DEFAULT 'GYZQ',
        created_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
        PRIMARY KEY (id),
        KEY idx_pub_date (pub_date)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS gyzq_research_doc (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
        object_key VARCHAR(512) NOT NULL,
        file_name VARCHAR(255) NOT NULL,
        doc_date DATE NULL,
        org_name VARCHAR(32) NULL,
        title VARCHAR(512) NULL,
        byte_size INT UNSIGNED NOT NULL,
        sha256 CHAR(64) NOT NULL,
        data_class ENUM('PUBLIC','INTERNAL','RESTRICTED') NOT NULL DEFAULT 'RESTRICTED',
        provider_code VARCHAR(16) NOT NULL DEFAULT 'GYZQ',
        ingested_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
        PRIMARY KEY (id),
        UNIQUE KEY uk_key (object_key)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS gyzq_asset_bridge (
        asset_name VARCHAR(64) NOT NULL,
        wind_code VARCHAR(32) NOT NULL,
        category VARCHAR(32) NOT NULL,
        asset_type VARCHAR(16) NOT NULL,
        field_name VARCHAR(32) NULL,
        status VARCHAR(32) NULL,
        provider_code VARCHAR(16) NOT NULL DEFAULT 'GYZQ',
        PRIMARY KEY (asset_name)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS gyzq_import_log (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
        batch_no VARCHAR(16) NOT NULL,
        source_table VARCHAR(64) NOT NULL,
        target_table VARCHAR(128) NOT NULL,
        source_rows BIGINT UNSIGNED NOT NULL,
        loaded_rows BIGINT UNSIGNED NOT NULL,
        status ENUM('running','done','failed') NOT NULL,
        checks VARCHAR(255) NULL,
        remark VARCHAR(512) NULL,
        started_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
        finished_at DATETIME(3) NULL,
        PRIMARY KEY (id),
        KEY idx_target (target_table, status)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS gyzq_defect (
        id BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
        defect_class VARCHAR(16) NOT NULL,
        dataset VARCHAR(64) NOT NULL,
        title VARCHAR(255) NOT NULL,
        row_count BIGINT NOT NULL,
        sample VARCHAR(512) NULL,
        provider_code VARCHAR(16) NOT NULL DEFAULT 'GYZQ',
        noted_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
        PRIMARY KEY (id),
        KEY idx_class (defect_class)
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
    """
    CREATE TABLE IF NOT EXISTS gyzq_job (
        id TINYINT NOT NULL PRIMARY KEY,
        action VARCHAR(16) NOT NULL,
        status VARCHAR(16) NOT NULL,
        step VARCHAR(64) NOT NULL,
        message VARCHAR(512) NOT NULL,
        started_at DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
        finished_at DATETIME(3) NULL
    ) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
    """,
]


def ensure_schema() -> None:
    for stmt in _CH_DDL:
        ch_sql(stmt)
    conn = mysql_conn()
    try:
        with conn.cursor() as cur:
            for stmt in _MYSQL_DDL:
                cur.execute(stmt)
            cur.execute(
                """
                INSERT INTO dataset_contract
                    (dataset, schema_version, storage_engine, data_class, description)
                VALUES
                    ('gyzq_ods.asset_price','1.0','clickhouse','PUBLIC','国元目标资产价格备查'),
                    ('gyzq_ods.news_corpus','1.0','clickhouse','INTERNAL','国元财经新闻备查，正文在表内'),
                    ('research_doc.gyzq_flow_md','1.0','minio','RESTRICTED','国元资金流研报 Markdown 原文')
                ON DUPLICATE KEY UPDATE description = VALUES(description)
                """
            )
    finally:
        conn.close()


_GYZQ_TRACE: str | None = None


def _job(status: str, step: str, message: str, action: str = "all") -> None:
    conn = mysql_conn()
    try:
        with conn.cursor() as cur:
            cur.execute(
                """
                INSERT INTO gyzq_job (id, action, status, step, message, started_at, finished_at)
                VALUES (1, %s, %s, %s, %s, CURRENT_TIMESTAMP(3),
                        IF(%s IN ('done','failed'), CURRENT_TIMESTAMP(3), NULL))
                ON DUPLICATE KEY UPDATE
                    action=VALUES(action), status=VALUES(status), step=VALUES(step),
                    message=VALUES(message),
                    started_at=IF(VALUES(status)='running' AND status<>'running', CURRENT_TIMESTAMP(3), started_at),
                    finished_at=VALUES(finished_at)
                """,
                (action, status, step, message[:500], status),
            )
    finally:
        conn.close()
    try:
        from core.run_log import emit, shanghai_log_date

        global _GYZQ_TRACE
        if status == "running" and (not _GYZQ_TRACE or step in {"清空", "重置", "核验", "研报"}):
            _GYZQ_TRACE = f"gyzq-{action}-{shanghai_log_date().isoformat().replace('-', '')}-{uuid.uuid4().hex[:8]}"
        tid = _GYZQ_TRACE or f"gyzq-{action}-orphan"
        level = "ERROR" if status == "failed" else "INFO"
        phase = "reset" if action == "reset" else (step or action)
        phase = re.sub(r"[^a-zA-Z0-9_]", "_", phase)[:32] or "gyzq"
        emit(
            "gyzq",
            level,
            phase,
            f"{status} {step}: {message}"[:300],
            trace_id=tid,
            actor="gyzq-import",
            status=status.upper() if status in {"done", "failed", "running"} else status,
            write_minio=False,
        )
        if status in {"done", "failed"}:
            _GYZQ_TRACE = None
    except Exception:  # noqa: BLE001
        pass


def _truncate_loaded() -> None:
    for name in (
        "gyzq_ods.asset_price", "gyzq_ods.indicator_set1", "gyzq_ods.macro_event_calendar",
        "gyzq_ods.news_corpus", "gyzq_ods.social_tweet", "gyzq_ods.fut_daily_turnover",
        "gyzq_ods.asset_dim", "dwd.gyzq_asset_daily", "dwd.gyzq_indicator",
        "dwd.gyzq_macro_event", "dwd.gyzq_social_tweet", "dwd.gyzq_fut_turnover",
        "dwd.gyzq_news_meta",
    ):
        ch_sql(f"TRUNCATE TABLE {name}")
    conn = mysql_conn()
    try:
        with conn.cursor() as cur:
            for t in (
                "gyzq_asset_code", "gyzq_wechat_article", "gyzq_research_doc",
                "gyzq_asset_bridge", "gyzq_defect",
            ):
                cur.execute(f"DELETE FROM {t}")
    finally:
        conn.close()
    _purge_research_objects()


def _purge_research_objects() -> None:
    try:
        client = minio_client()
    except Exception:
        return
    if not client.bucket_exists(BUCKET):
        return
    from minio.deleteobjects import DeleteObject
    keys = [DeleteObject(o.object_name) for o in client.list_objects(BUCKET, prefix=RESEARCH_PREFIX, recursive=True)]
    if keys:
        list(client.remove_objects(BUCKET, keys))


def _flush(table: str, buf: list[dict]) -> int:
    """同一批里若跨月，按月拆开插入，避免单次超过 100 个分区。"""
    groups: dict[str, list[dict]] = {}
    for row in buf:
        key = ""
        for field in ("trade_date", "stat_date", "pub_date", "created_at", "occur_at"):
            if row.get(field):
                key = str(row[field])[:7]
                break
        groups.setdefault(key, []).append(row)
    n = 0
    for part in groups.values():
        ch_insert(table, part)
        n += len(part)
    return n


def _insert_month(con, sql: str, params: tuple, table: str, build, batch: int = 2000) -> int:
    cur = con.execute(sql, params)
    buf = []
    n = 0
    for row in cur:
        item = build(row)
        if item is None:
            continue
        buf.append(item)
        if len(buf) >= batch:
            n += _flush(table, buf)
            buf.clear()
    if buf:
        n += _flush(table, buf)
    return n


def load_raw(progress=None) -> dict:
    """从只读 SQLite 与研报目录写入备查层。先清空再写。"""
    ensure_schema()
    _job("running", "清空", "按整表清空备查与清洗层后重灌", "load")
    _truncate_loaded()
    con = open_sqlite()
    counts = {}
    try:
        _job("running", "价格", "按月写入 gyzq_ods.asset_price", "load")
        n = 0
        for a, b in month_starts("1970-01-01", "2026-04-01"):
            n += _insert_month(
                con,
                "SELECT 标的名称, 日期, 数值列名, 数值, 来源文件, 源行号 FROM 目标资产价格 WHERE 日期>=? AND 日期<?",
                (a, b),
                "gyzq_ods.asset_price",
                lambda r: {
                    "asset_name": r[0], "trade_date": r[1], "value_kind": r[2],
                    "value": r[3], "source_file": r[4] or "", "source_row": int(r[5] or 0),
                    "provider_code": PROVIDER,
                },
            )
        counts["asset_price"] = n

        _job("running", "指标", "按月写入 gyzq_ods.indicator_set1", "load")
        n = 0
        for a, b in month_starts("1986-12-01", "2026-05-01"):
            n += _insert_month(
                con,
                "SELECT 指标编号, 日期, 序列序号, 数值, 来源文件, 来源工作表, 源行号 FROM 指标集1_数据 WHERE 日期>=? AND 日期<?",
                (a, b),
                "gyzq_ods.indicator_set1",
                lambda r: {
                    "indicator_code": r[0], "stat_date": r[1], "series_no": "" if r[2] is None else str(r[2]),
                    "value": r[3], "source_file": r[4] or "", "source_sheet": r[5] or "",
                    "source_row": int(r[6] or 0), "provider_code": PROVIDER,
                },
            )
        counts["indicator_set1"] = n

        _job("running", "宏观日历", "按月写入 gyzq_ods.macro_event_calendar", "load")
        n = 0
        for a, b in month_starts("2012-01-01", "2026-05-01"):
            n += _insert_month(
                con,
                """SELECT 指标名称, 发生日期, 发生时间, 国家编码, 前值, 预测值, 实际值,
                          来源文件, 来源工作表, 源行号
                   FROM 宏观经济日历 WHERE 发生日期>=? AND 发生日期<?""",
                (a, b),
                "gyzq_ods.macro_event_calendar",
                lambda r: {
                    "indicator_name": r[0] or "",
                    "occur_at": (r[1] or "")[:19],
                    "occur_time_text": r[2] or "",
                    "country_code": int(r[3] or 0),
                    "former_value": r[4], "forecast_value": r[5], "fact_value": r[6],
                    "source_file": r[7] or "", "source_sheet": r[8] or "",
                    "source_row": int(r[9] or 0), "provider_code": PROVIDER,
                },
            )
        counts["macro_calendar"] = n

        _job("running", "新闻", "按月分片写入 gyzq_ods.news_corpus", "load")
        try:
            ch_sql("SYSTEM DROP MARK CACHE")
            ch_sql("SYSTEM DROP UNCOMPRESSED CACHE")
        except Exception:
            pass
        n = 0
        for a, b in month_starts("2023-08-01", "2026-10-01"):
            n += _insert_month(
                con,
                """SELECT 新闻编号, 标题, 正文内容, 信息来源, 标记位, 扩展数据, 关联个股,
                          发布时间戳, 更新时间戳, 日期, 分类编号, 原始行序号, 来源文件
                   FROM 财经新闻 WHERE 日期>=? AND 日期<?""",
                (a, b),
                "gyzq_ods.news_corpus",
                lambda r: {
                    "news_id": int(r[0] or 0), "title": r[1] or "", "body_html": r[2] or "",
                    "source_media": r[3] or "", "flag": int(r[4] or 0),
                    "extra_data": r[5] or "", "related_stocks": r[6] or "",
                    "published_at": int(r[7] or 0), "updated_at": int(r[8] or 0),
                    "pub_date": r[9], "category_no": int(r[10] or 0),
                    "orig_row_no": int(r[11] or 0), "source_file": r[12] or "",
                    "provider_code": PROVIDER,
                },
                batch=500,
            )
            if progress:
                progress(f"新闻已写 {n} 行")
            _job("running", "新闻", f"已写 {n} 行", "load")
        counts["news_corpus"] = n

        _job("running", "推文", "解析斜杠日期后写入 gyzq_ods.social_tweet", "load")
        bad_dates = {"n": 0}

        def _tweet(r):
            parsed = parse_tweet_dt(r[30] or "")
            if not parsed:
                bad_dates["n"] += 1
                return None
            return {
                "record_id": int(r[0] or 0), "tweet_id": str(r[1]), "user_id": str(r[2]),
                "user_name": r[3] or "", "author_display_name": r[4] or "", "url": r[5] or "",
                "text": r[6] or "", "tweet_type": r[7] or "", "source": r[8] or "", "lang": r[9] or "",
                "is_reply": int(r[10] or 0), "is_retweet": int(r[11] or 0), "is_quote": int(r[12] or 0),
                "conversation_id": str(r[13] or ""), "in_reply_to_tweet_id": str(r[14] or ""),
                "in_reply_to_user_id": str(r[15] or ""), "retweeted_raw": r[16] or "",
                "quoted_raw": r[17] or "", "created_twitter": r[18] or "",
                "created_at_raw": r[30] or "", "created_at": parsed,
                "like_count": int(r[19] or 0), "reply_count": int(r[20] or 0),
                "retweet_count": int(r[21] or 0), "quote_count": int(r[22] or 0),
                "view_count": int(r[23] or 0), "bookmark_count": int(r[24] or 0),
                "origin": r[25] or "", "source_file": r[32] or "", "source_row": int(r[33] or 0),
                "provider_code": PROVIDER,
            }

        counts["social_tweet"] = _insert_month(
            con,
            """SELECT 记录编号, 推文编号, 用户平台编号, 用户名, 作者显示名, 推文链接, 正文,
                      推文类型, 采集来源, 语言, 是否回复, 是否转推, 是否引用, 会话编号,
                      回复目标推文编号, 回复目标用户编号, 转推原文, 引用原文, 平台创建时间,
                      点赞数, 回复数, 转推数, 引用数, 浏览数, 收藏数, 来源标识,
                      历史任务编号, 首次采集时间, 最后快照时间, 最后快照任务编号,
                      记录创建时间, 记录更新时间, 来源文件, 源行号
               FROM 科技_海外社媒推文""",
            (),
            "gyzq_ods.social_tweet",
            _tweet,
        )
        counts["tweet_unparsed"] = bad_dates["n"]

        _job("running", "成交额", "写入 gyzq_ods.fut_daily_turnover", "load")
        counts["fut_turnover"] = _insert_month(
            con,
            "SELECT 日期, 成交额万亿元, 来源文件, 来源工作表, 源行号 FROM 商品期货日成交额",
            (),
            "gyzq_ods.fut_daily_turnover",
            lambda r: {
                "trade_date": r[0], "turnover_trillion": r[1],
                "source_file": r[2] or "", "source_sheet": r[3] or "",
                "source_row": int(r[4] or 0), "provider_code": PROVIDER,
            },
        )
        _load_mysql_small(con)
        _load_research()
        _write_defects(con, bad_dates["n"])
    finally:
        con.close()
    return counts


def _load_mysql_small(con) -> None:
    conn = mysql_conn()
    try:
        with conn.cursor() as cur:
            rows = con.execute(
                "SELECT 大类, 名称, ifnull(Wind代码,''), 字段, 交易日历, 起始, 结束, 条数, 状态, 备注, 来源文件, 源行号 FROM 资产代码对照"
            ).fetchall()
            cur.executemany(
                """INSERT INTO gyzq_asset_code
                   (category, asset_name, wind_code, field_name, trade_calendar, date_start, date_end,
                    row_count, status, remark, source_file, source_row, provider_code)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,%s,'GYZQ')""",
                rows,
            )
            cur.executemany(
                """INSERT INTO gyzq_asset_bridge
                   (asset_name, wind_code, category, asset_type, field_name, status, provider_code)
                   VALUES (%s,%s,%s,%s,%s,%s,'GYZQ')""",
                [(r[1], r[2], r[0], asset_type_of(r[0]), r[3], r[8]) for r in rows],
            )
            dim = [{
                "asset_name": r[1], "wind_code": r[2], "category": r[0],
                "asset_type": asset_type_of(r[0]), "provider_code": PROVIDER,
            } for r in rows]
            ch_insert("gyzq_ods.asset_dim", dim)
            articles = []
            for r in con.execute("SELECT 日期, 链接, 文章标题, 相关方, 来源文件, 来源工作表, 源行号 FROM 公众号文章"):
                articles.append((parse_day(r[0] or ""), r[1], r[2], r[3], r[4], r[5], r[6]))
            cur.executemany(
                """INSERT INTO gyzq_wechat_article
                   (pub_date, url, title, account, source_file, source_sheet, source_row, provider_code)
                   VALUES (%s,%s,%s,%s,%s,%s,%s,'GYZQ')""",
                articles,
            )
    finally:
        conn.close()


_NAME_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})-(机构[^-]+)-(.+)\.md$")


def parse_research_name(name: str) -> tuple[str | None, str | None, str]:
    m = _NAME_RE.match(name)
    if not m:
        return None, None, name[:-3] if name.endswith(".md") else name
    return m.group(1), m.group(2), m.group(3)


def research_names(folder: str) -> list[str]:
    """列出研报文件名。Windows 挂进容器后，这个中文目录 listdir 会报 EIO，改读索引。"""
    try:
        names = [n for n in os.listdir(folder) if n.endswith(".md")]
    except OSError:
        index = os.environ.get("GYZQ_RESEARCH_INDEX", "")
        if not index:
            index = os.path.join(os.path.dirname(sqlite_path() or folder), "research_index.txt")
        if not os.path.isfile(index):
            raise
        with open(index, encoding="utf-8") as fh:
            names = [line.strip() for line in fh if line.strip().endswith(".md")]
        if not names:
            raise FileNotFoundError("研报索引是空的")
    return sorted(names)


def research_items(folder: str) -> list[tuple[str, str]]:
    """(可读路径, 原始文件名)。超长中文文件名在 Linux 容器里打不开，用短名副本加对照表。"""
    map_path = os.environ.get("GYZQ_RESEARCH_MAP", "")
    if map_path and os.path.isfile(map_path):
        items = []
        with open(map_path, encoding="utf-8") as fh:
            for line in fh:
                line = line.rstrip("\n")
                if not line or "\t" not in line:
                    continue
                short, orig = line.split("\t", 1)
                items.append((os.path.join(folder, short), orig))
        if not items:
            raise FileNotFoundError("研报对照表是空的")
        return items
    return [(os.path.join(folder, name), name) for name in research_names(folder)]


def _load_research() -> int:
    folder = research_dir()
    if not folder or not os.path.isdir(folder):
        raise FileNotFoundError("未找到研报目录，请设置 GYZQ_RESEARCH_DIR")
    items = research_items(folder)
    client = minio_client()
    if not client.bucket_exists(BUCKET):
        client.make_bucket(BUCKET)
    conn = mysql_conn()
    n = 0
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM gyzq_research_doc")
            _purge_research_objects()
            for path, name in items:
                data = open(path, "rb").read()
                digest = hashlib.sha256(data).hexdigest()
                # 单个路径分量超过 255 字节时 MinIO 拒绝。只有超长文件名改用摘要，原名仍写入 file_name。
                key_name = name if len(name.encode("utf-8")) <= 255 else digest + ".md"
                key = RESEARCH_PREFIX + key_name
                import io
                client.put_object(BUCKET, key, io.BytesIO(data), len(data), content_type="text/markdown; charset=utf-8")
                doc_date, org, title = parse_research_name(name)
                cur.execute(
                    """INSERT INTO gyzq_research_doc
                       (object_key, file_name, doc_date, org_name, title, byte_size, sha256, data_class, provider_code)
                       VALUES (%s,%s,%s,%s,%s,%s,%s,'RESTRICTED','GYZQ')""",
                    (key, name, doc_date, org, title[:500], len(data), digest),
                )
                n += 1
                if n % 200 == 0:
                    _job("running", "研报", f"已上传 {n} 篇", "load")
    finally:
        conn.close()
    return n


def _write_defects(con, tweet_unparsed: int = 0) -> None:
    fffd = "\ufffd"
    damaged = con.execute(
        "SELECT count(*) FROM 财经新闻 WHERE instr(正文内容, ?) > 0", (fffd,)
    ).fetchone()[0]
    sample = con.execute(
        "SELECT 新闻编号 FROM 财经新闻 WHERE instr(正文内容, ?) > 0 LIMIT 5", (fffd,)
    ).fetchall()
    flag1 = con.execute("SELECT count(*) FROM 财经新闻 WHERE 标记位=1").fetchone()[0]
    midnight = con.execute(
        "SELECT count(*) FROM 宏观经济日历 WHERE 发生日期 LIKE '%00:00:00'"
    ).fetchone()[0]
    macro_n = con.execute("SELECT count(*) FROM 宏观经济日历").fetchone()[0]
    forecast_null = con.execute("SELECT count(*) FROM 宏观经济日历 WHERE 预测值 IS NULL").fetchone()[0]
    former_null = con.execute("SELECT count(*) FROM 宏观经济日历 WHERE 前值 IS NULL").fetchone()[0]
    fact_null = con.execute("SELECT count(*) FROM 宏观经济日历 WHERE 实际值 IS NULL").fetchone()[0]
    country_hi = con.execute("SELECT count(*) FROM 宏观经济日历 WHERE 国家编码>255").fetchone()[0]
    indicator_null = con.execute("SELECT count(*) FROM 指标集1_数据 WHERE 数值 IS NULL").fetchone()[0]
    tweet_n = con.execute("SELECT count(*) FROM 科技_海外社媒推文").fetchone()[0]
    missing = con.execute(
        "SELECT 名称 FROM 资产代码对照 WHERE 状态='缺失' OR ifnull(条数,0)=0"
    ).fetchall()
    commodity_n = con.execute("SELECT count(*) FROM 资产代码对照 WHERE 大类='大宗商品'").fetchone()[0]
    rows = [
        ("缺失", "资产代码对照", "全球高收益债没有价格序列，条数为 0，保持缺失不补数", len(missing), "、".join(r[0] for r in missing)[:500]),
        ("源损坏", "财经新闻", "正文含源文件自带的 U+FFFD，备查原样保留", int(damaged), "新闻编号 " + ",".join(str(r[0]) for r in sample)),
        ("口径", "宏观经济日历", "发生日期全部为 00:00:00，钟点在发生时间文本，备查分列存放", int(midnight), f"全表 {macro_n} 行"),
        ("口径", "宏观经济日历", "国家编码最大 909，备查使用 UInt16", int(country_hi), "大于 255 的行"),
        ("口径", "宏观经济日历", "预测值为空，备查保留 NULL，清洗层不补预测", int(forecast_null), ""),
        ("口径", "宏观经济日历", "前值为空，备查保留 NULL", int(former_null), ""),
        ("口径", "宏观经济日历", "实际值为空，备查保留 NULL，fact_number 也为空", int(fact_null), ""),
        ("口径", "指标集1", "数值为空，备查与清洗层都保留 NULL，不补数", int(indicator_null), ""),
        ("口径", "科技推文", "记录创建时间是斜杠且月日不补零，清洗层另存标准时间，原文留在 created_at_raw", int(tweet_n) - int(tweet_unparsed), "例如 2026/7/17 17:18:24"),
        ("口径", "资产代码对照", "大宗商品同时含期货与现货指数，清洗层 asset_type 记为 COMMODITY", int(commodity_n), "未再拆 FUTURE"),
        ("语义未明", "财经新闻", "标记位为 1 的行，源注释曾写采样全 0，全量不是全 0", int(flag1), "含义未在源说明中定义"),
    ]
    if tweet_unparsed:
        rows.append(("口径", "科技推文", "记录创建时间无法解析，该行未进入备查", int(tweet_unparsed), "解析失败"))
    folder = research_dir()
    if folder and os.path.isdir(folder):
        long_names = [name for _path, name in research_items(folder) if len(name.encode("utf-8")) > 255]
        if long_names:
            rows.append((
                "口径", "资金流研报",
                "文件名 UTF-8 超过 255 字节，MinIO 不能用原名做对象键，改为 SHA256.md，原名在 file_name",
                len(long_names), "；".join(long_names)[:500],
            ))
    conn = mysql_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("DELETE FROM gyzq_defect")
            cur.executemany(
                """INSERT INTO gyzq_defect (defect_class, dataset, title, row_count, sample, provider_code)
                   VALUES (%s,%s,%s,%s,%s,'GYZQ')""",
                rows,
            )
    finally:
        conn.close()


def clean() -> None:
    """从备查表生成清洗层。不删除备查行，不写入 ods.market_bar。"""
    _job("running", "清洗", "由备查表生成 dwd.gyzq_*", "clean")
    for name in (
        "dwd.gyzq_asset_daily", "dwd.gyzq_indicator", "dwd.gyzq_macro_event",
        "dwd.gyzq_social_tweet", "dwd.gyzq_fut_turnover", "dwd.gyzq_news_meta",
    ):
        ch_sql(f"TRUNCATE TABLE {name}")
    ch_sql(
        f"""
        INSERT INTO dwd.gyzq_asset_daily
        SELECT asset_name, wind_code, asset_type, trade_date,
               if(countIf(value_kind='close')=0, CAST(NULL, 'Nullable(Float64)'), anyIf(value, value_kind='close')),
               if(countIf(value_kind='yield')=0, CAST(NULL, 'Nullable(Float64)'), anyIf(value, value_kind='yield')),
               toDateTime64(concat(toString(trade_date), ' 15:00:00'), 3, 'Asia/Shanghai'),
               '{PROVIDER}'
        FROM (
            SELECT p.asset_name AS asset_name, ifNull(d.wind_code, '') AS wind_code,
                   ifNull(d.asset_type, 'COMMODITY') AS asset_type,
                   p.trade_date AS trade_date, p.value_kind AS value_kind, p.value AS value
            FROM gyzq_ods.asset_price AS p
            LEFT JOIN gyzq_ods.asset_dim AS d ON p.asset_name = d.asset_name
        )
        GROUP BY asset_name, wind_code, asset_type, trade_date
        """,
        partitions=1000,
    )
    ch_sql(
        f"""
        INSERT INTO dwd.gyzq_indicator
        SELECT indicator_code, stat_date, series_no, value,
               toDateTime64(concat(toString(stat_date), ' 09:30:00'), 3, 'Asia/Shanghai'),
               '{PROVIDER}'
        FROM gyzq_ods.indicator_set1
        """,
        partitions=1000,
    )
    ch_sql(
        f"""
        INSERT INTO dwd.gyzq_macro_event
        SELECT indicator_name, occur_at, occur_time_text, country_code,
               former_value, forecast_value, fact_value,
               toFloat64OrNull(extract(ifNull(fact_value, ''), '^([-+]?[0-9]+(?:\\\\.[0-9]+)?)')),
               occur_at,
               '{PROVIDER}'
        FROM gyzq_ods.macro_event_calendar
        """,
        partitions=1000,
    )
    ch_sql(
        f"""
        INSERT INTO dwd.gyzq_social_tweet
        SELECT record_id, tweet_id, created_at, text, like_count, '{PROVIDER}'
        FROM gyzq_ods.social_tweet
        """,
        partitions=1000,
    )
    ch_sql(
        f"""
        INSERT INTO dwd.gyzq_fut_turnover
        SELECT trade_date, turnover_trillion,
               toDateTime64(concat(toString(trade_date), ' 15:00:00'), 3, 'Asia/Shanghai'),
               '{PROVIDER}'
        FROM gyzq_ods.fut_daily_turnover
        """,
        partitions=1000,
    )
    ch_sql(
        f"""
        INSERT INTO dwd.gyzq_news_meta
        SELECT news_id, title, source_media, flag, pub_date, published_at, category_no, '{PROVIDER}'
        FROM gyzq_ods.news_corpus
        """,
        partitions=1000,
    )


def _ch_count(table: str) -> int | None:
    try:
        text = ch_sql(f"SELECT count() FROM {table}")
        return int(text.strip() or "0")
    except Exception:
        return None


def _mysql_count(table: str) -> int | None:
    try:
        conn = mysql_conn()
        try:
            with conn.cursor() as cur:
                cur.execute(f"SELECT COUNT(*) FROM {table}")
                return int(cur.fetchone()[0])
        finally:
            conn.close()
    except Exception:
        return None


def live_source_counts() -> dict[str, int]:
    con = open_sqlite()
    try:
        out = {}
        for item in SOURCE_BASELINE:
            if item["engine"] == "minio":
                continue
            out[item["id"]] = int(con.execute(f"SELECT count(*) FROM {item['source']}").fetchone()[0])
        folder = research_dir()
        if folder and os.path.isdir(folder):
            out["research_md"] = len(research_items(folder))
        return out
    finally:
        con.close()


def _count_unparsed_tweets() -> int:
    try:
        con = open_sqlite()
    except FileNotFoundError:
        return 0
    try:
        n = 0
        for (raw,) in con.execute("SELECT 记录创建时间 FROM 科技_海外社媒推文"):
            if parse_tweet_dt(raw or "") is None:
                n += 1
        return n
    finally:
        con.close()


def _research_byte_note() -> str:
    folder = research_dir()
    if not folder or not os.path.isdir(folder):
        return ""
    src_bytes = 0
    for path, _name in research_items(folder):
        src_bytes += os.path.getsize(path)
    conn = mysql_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COALESCE(SUM(byte_size),0) FROM gyzq_research_doc")
            db_bytes = int(cur.fetchone()[0])
    finally:
        conn.close()
    if db_bytes != src_bytes:
        return f"研报字节数不一致 源 {src_bytes} 库 {db_bytes}"
    return ""


def verify() -> list[dict]:
    _job("running", "核验", "对照源行数、备查行数与 provider_code", "verify")
    sources = {}
    try:
        sources = live_source_counts()
    except FileNotFoundError:
        sources = {item["id"]: item["rows"] for item in SOURCE_BASELINE}
    results = []
    conn = mysql_conn()
    try:
        with conn.cursor() as cur:
            for item in SOURCE_BASELINE:
                if item["engine"] == "clickhouse":
                    loaded = _ch_count(item["target"])
                    tagged = _ch_count_where(item["target"])
                elif item["engine"] == "mysql":
                    loaded = _mysql_count(item["target"].split(".", 1)[1])
                    tagged = loaded
                else:
                    loaded = _mysql_count("gyzq_research_doc")
                    tagged = loaded
                src = sources.get(item["id"], item["rows"])
                expected = src
                note = "C1 provider_code"
                if item["id"] == "social_tweet":
                    skipped = _count_unparsed_tweets()
                    expected = src - skipped
                    if skipped:
                        note = f"C1 跳过无法解析的记录创建时间 {skipped} 行"
                ok = loaded == expected and tagged == loaded
                if item["id"] == "research_md" and ok:
                    byte_note = _research_byte_note()
                    if byte_note:
                        ok = False
                        note = byte_note
                results.append({
                    "id": item["id"], "title": item["title"], "target": item["target"],
                    "source_rows": src, "loaded_rows": loaded, "tagged_rows": tagged,
                    "ok": bool(ok),
                })
                cur.execute(
                    """INSERT INTO gyzq_import_log
                       (batch_no, source_table, target_table, source_rows, loaded_rows, status, checks, finished_at)
                       VALUES ('V', %s, %s, %s, %s, %s, %s, CURRENT_TIMESTAMP(3))""",
                    (item["source"], item["target"], src, loaded or 0, "done" if ok else "failed",
                     note),
                )
    finally:
        conn.close()
    failed = [r["title"] for r in results if not r["ok"]]
    _job("done" if not failed else "failed", "核验", "全部对齐" if not failed else "未对齐：" + "、".join(failed), "verify")
    return results


def _ch_count_where(table: str) -> int | None:
    try:
        text = ch_sql(f"SELECT count() FROM {table} WHERE provider_code = '{PROVIDER}'")
        return int(text.strip() or "0")
    except Exception:
        return None


def status() -> dict:
    job = {"status": "idle", "step": "", "message": "尚未导入", "action": ""}
    defects = []
    try:
        conn = mysql_conn()
        try:
            with conn.cursor() as cur:
                cur.execute("SELECT action, status, step, message FROM gyzq_job WHERE id=1")
                row = cur.fetchone()
                if row:
                    job = {"action": row[0], "status": row[1], "step": row[2], "message": row[3]}
                cur.execute(
                    "SELECT defect_class, dataset, title, row_count, ifnull(sample,'') FROM gyzq_defect ORDER BY id"
                )
                defects = [
                    {"class": r[0], "dataset": r[1], "title": r[2], "row_count": int(r[3]), "sample": r[4]}
                    for r in cur.fetchall()
                ]
        finally:
            conn.close()
    except Exception as e:
        job = {"status": "unknown", "step": "", "message": str(e)[:300], "action": ""}
    datasets = []
    for item in SOURCE_BASELINE:
        if item["engine"] == "clickhouse":
            loaded = _ch_count(item["target"])
        elif item["engine"] == "mysql":
            loaded = _mysql_count(item["target"].split(".", 1)[1])
        else:
            loaded = _mysql_count("gyzq_research_doc")
        datasets.append({
            "id": item["id"], "title": item["title"], "target": item["target"],
            "baseline_rows": item["rows"], "loaded_rows": loaded,
            "engine": item["engine"],
        })
    clean_rows = {
        "asset_price": _ch_count("dwd.gyzq_asset_daily"),
        "indicator_set1": _ch_count("dwd.gyzq_indicator"),
        "macro_calendar": _ch_count("dwd.gyzq_macro_event"),
        "news_corpus": _ch_count("dwd.gyzq_news_meta"),
        "social_tweet": _ch_count("dwd.gyzq_social_tweet"),
        "fut_turnover": _ch_count("dwd.gyzq_fut_turnover"),
    }
    return {
        "provider_code": PROVIDER,
        "job": job,
        "chain": [
            {"id": "source", "title": "国元原件", "detail": "quartDB.db 八张表，以及全球资金信息摘要 Markdown"},
            {"id": "raw", "title": "备查", "detail": "gyzq_ods 与 regime.gyzq_*，研报在 MinIO regime-raw"},
            {"id": "clean", "title": "清洗", "detail": "dwd.gyzq_*，价格与收益率分列，不写入行情主表"},
            {"id": "check", "title": "核验", "detail": "备查行数等于源行数，且 provider_code 均为 GYZQ"},
        ],
        "datasets": datasets,
        "clean_rows": clean_rows,
        "defects": defects,
        "note": "国元价格停在 dwd.gyzq_asset_daily，不覆盖 ods.market_bar。",
    }


_BROWSE = {
    "asset_price": ("clickhouse", "gyzq_ods.asset_price", "asset_name, trade_date, value_kind, value, provider_code", "trade_date, asset_name"),
    "indicator_set1": ("clickhouse", "gyzq_ods.indicator_set1", "indicator_code, stat_date, series_no, value, provider_code", "stat_date, indicator_code"),
    "macro_calendar": ("clickhouse", "gyzq_ods.macro_event_calendar", "indicator_name, occur_at, occur_time_text, country_code, former_value, forecast_value, fact_value", "occur_at"),
    "news_corpus": ("clickhouse", "gyzq_ods.news_corpus", "news_id, pub_date, source_media, flag, title", "pub_date, news_id"),
    "social_tweet": ("clickhouse", "gyzq_ods.social_tweet", "record_id, tweet_id, created_at_raw, created_at, like_count, substring(text, 1, 180) AS text_preview", "record_id"),
    "fut_turnover": ("clickhouse", "gyzq_ods.fut_daily_turnover", "trade_date, turnover_trillion, provider_code", "trade_date"),
    "asset_daily": ("clickhouse", "dwd.gyzq_asset_daily", "asset_name, wind_code, asset_type, trade_date, close_value, yield_value, available_at", "trade_date, asset_name"),
    "wechat": ("mysql", "gyzq_wechat_article", "pub_date, account, title, url", "id"),
    "asset_code": ("mysql", "gyzq_asset_code", "category, asset_name, wind_code, field_name, status, row_count, trade_calendar", "id"),
    "research_md": ("mysql", "gyzq_research_doc", "doc_date, org_name, title, byte_size, sha256, object_key, data_class", "id"),
}


def browse(dataset: str, limit: int = 30, offset: int = 0) -> dict:
    if dataset not in _BROWSE:
        raise KeyError(dataset)
    limit = max(1, min(int(limit), 100))
    offset = max(0, int(offset))
    engine, table, cols, order = _BROWSE[dataset]
    if engine == "clickhouse":
        if dataset == "news_corpus":
            # 先取主键，再取正文前 180 字。直接按正文列排序会把整列读进内存。
            sql = f"""
            SELECT n.news_id, n.pub_date, n.source_media, n.flag, n.title,
                   substring(n.body_html, 1, 180) AS body_preview
            FROM gyzq_ods.news_corpus AS n
            INNER JOIN (
                SELECT news_id FROM gyzq_ods.news_corpus
                ORDER BY pub_date, news_id
                LIMIT {limit} OFFSET {offset}
            ) AS picked ON n.news_id = picked.news_id
            ORDER BY n.pub_date, n.news_id
            FORMAT JSON
            """
        else:
            sql = f"SELECT {cols} FROM {table} ORDER BY {order} LIMIT {limit} OFFSET {offset} FORMAT JSON"
        raw = ch_sql(sql)
        body = json.loads(raw or '{"data":[]}')
        return {"dataset": dataset, "columns": [c["name"] for c in body.get("meta", [])], "rows": body.get("data", [])}
    conn = mysql_conn()
    try:
        import pymysql.cursors
        with conn.cursor(pymysql.cursors.DictCursor) as cur:
            cur.execute(f"SELECT {cols} FROM {table} ORDER BY {order} LIMIT %s OFFSET %s", (limit, offset))
            rows = cur.fetchall()
        for row in rows:
            for k, v in list(row.items()):
                if hasattr(v, "isoformat"):
                    row[k] = v.isoformat()
        return {"dataset": dataset, "columns": cols.split(", "), "rows": rows}
    finally:
        conn.close()


def run_all() -> dict:
    lock = mysql_conn()
    try:
        with lock.cursor() as cur:
            cur.execute("SELECT GET_LOCK('gyzq_import', 0)")
            got = cur.fetchone()[0]
        if not got:
            raise RuntimeError("已有主办方导入在进行")
        try:
            ensure_schema()
            counts = load_raw()
            clean()
            checks = verify()
            return {"counts": counts, "checks": checks}
        except Exception as e:
            _job("failed", "中断", str(e)[:500], "all")
            raise
    finally:
        try:
            with lock.cursor() as cur:
                cur.execute("SELECT RELEASE_LOCK('gyzq_import')")
        finally:
            lock.close()


def run_finish() -> dict:
    """备查已在库里时，只补研报、缺陷、清洗和核验。不清空 ClickHouse。"""
    lock = mysql_conn()
    try:
        with lock.cursor() as cur:
            cur.execute("SELECT GET_LOCK('gyzq_import', 0)")
            got = cur.fetchone()[0]
        if not got:
            raise RuntimeError("已有主办方导入在进行")
        try:
            ensure_schema()
            _job("running", "研报", "补上传研报并生成清洗层", "finish")
            n = _load_research()
            con = open_sqlite()
            try:
                _write_defects(con, _count_unparsed_tweets())
            finally:
                con.close()
            clean()
            checks = verify()
            return {"research": n, "checks": checks}
        except Exception as e:
            _job("failed", "中断", str(e)[:500], "finish")
            raise
    finally:
        try:
            with lock.cursor() as cur:
                cur.execute("SELECT RELEASE_LOCK('gyzq_import')")
        finally:
            lock.close()


def run_reset() -> None:
    ensure_schema()
    _job("running", "重置", "清空备查、清洗与研报对象", "reset")
    _truncate_loaded()
    _job("done", "重置", "备查与清洗已清空，源文件未改", "reset")


def main(argv: list[str] | None = None) -> None:
    import sys
    _load_missing_env()
    cmd = (argv or sys.argv[1:] or ["status"])[0]
    if cmd == "all":
        print(json.dumps(run_all(), ensure_ascii=False, default=str)[:2000])
    elif cmd == "load":
        print(load_raw())
    elif cmd == "clean":
        clean()
        print("clean done")
    elif cmd == "verify":
        print(json.dumps(verify(), ensure_ascii=False))
    elif cmd == "finish":
        print(json.dumps(run_finish(), ensure_ascii=False, default=str)[:4000])
    elif cmd == "reset":
        run_reset()
        print("reset done")
    elif cmd == "status":
        print(json.dumps(status(), ensure_ascii=False, default=str)[:4000])
    else:
        raise SystemExit("用法: all|load|clean|verify|reset|status")


if __name__ == "__main__":
    main()
