r"""生成 MySQL 灌库 SQL —— 把 stage/*.tsv 转成带转义的 INSERT 批

为什么不走 LOAD DATA LOCAL INFILE：
  服务端 local_infile 默认关闭（ERROR 3948）。打开它需要改 my.cnf 的
  安全配置，本项目的合规红线不允许为了灌数据放宽数据库安全设置。
  MySQL 侧总行数仅 ~1.8 万（远小于 ClickHouse 侧的 12 万），
  INSERT 批完全够快，且不触碰任何服务配置。

转义规则（与 MySQL 默认 sql_mode 一致）：
  NULL    <- 字面量 \N
  ' 和 " -> 反斜杠转义
  \n \r \t \0 -> 对应转义序列
  其余字节原样
"""
from __future__ import annotations

import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
STAGE = os.path.join(HERE, "stage")
OUT = os.path.join(STAGE, "my_load.sql")

# (表名, tsv 文件, 列清单)
TARGETS = [
    ("dim_calendar", "my_calendar.tsv",
     ["cal_date", "is_trading_day", "prev_trading_day", "next_trading_day",
      "trading_day_index", "ym", "day_of_week", "holiday_name", "is_source_derived"]),
    ("dim_instrument", "my_instrument.tsv",
     ["symbol", "sec_code", "exchange", "name", "asset_type", "board",
      "sw_l1_code", "sw_l1_name", "sw_l2_name", "sw_l3_name", "in_hs300", "data_class"]),
    ("ods_macro_indicator", "my_macro.tsv",
     ["indicator_code", "indicator_name", "frequency", "unit", "period_end",
      "release_date", "release_date_source", "value", "yoy", "mom",
      "available_at", "stat_source", "data_class"]),
    ("ods_news", "my_news.tsv",
     ["doc_id", "title", "summary", "publish_time", "available_at", "source_name",
      "channel", "category", "entities", "url", "content_ref", "data_class"]),
    ("ods_news_sentiment", "my_news_sentiment.tsv",
     ["doc_id", "sentiment_score", "sentiment_label", "positive_hits",
      "negative_hits", "negator_count", "matched_terms", "sentiment_method"]),
    ("ods_fund_flow_daily", "my_fund_flow.tsv",
     ["trade_date", "security_code", "security_name", "main_net_inflow",
      "main_net_ratio", "super_large_net", "large_net", "medium_net",
      "small_net", "available_at", "source", "data_class"]),
]

BATCH = 500
ESCAPES = str.maketrans({
    "\\": "\\\\", "'": "\\'", '"': '\\"',
    "\n": "\\n", "\r": "\\r", "\t": "\\t", "\0": "\\0",
})


def lit(v: str) -> str:
    """TSV 单元格 -> SQL 字面量"""
    if v == "\\N" or v is None:
        return "NULL"
    return "'" + str(v).translate(ESCAPES) + "'"


def main() -> None:
    # ★ --only <table> 可以只生成某一张表的 INSERT。
    #   stage/*.tsv 是快照，可能比库里现有数据旧：
    #   2026-10-25 实测 my_news.tsv 有 2,646 行，而库里 ods_news 已有 4,055 行；
    #   无脑全量重灌会把已经补进去的新数据删掉（每张表前面都有 DELETE FROM）。
    #   只补某张表时用 --only，不要跑全量。
    ap = argparse.ArgumentParser(description="把 stage/*.tsv 转成 MySQL 灌库 SQL")
    ap.add_argument("--only", action="append", default=[],
                    metavar="TABLE", help="只生成这张表，可重复指定")
    args = ap.parse_args()

    targets = TARGETS
    if args.only:
        wanted = set(args.only)
        unknown = wanted - {t for t, _, _ in TARGETS}
        if unknown:
            raise SystemExit(f"未知表名: {sorted(unknown)}\n可选: {[t for t,_,_ in TARGETS]}")
        targets = [t for t in TARGETS if t[0] in wanted]

    parts: list[str] = [
        "SET NAMES utf8mb4;",
        "SET sql_mode = 'STRICT_ALL_TABLES';",
    ]
    total = 0
    for table, fname, cols in targets:
        path = os.path.join(STAGE, fname)
        if not os.path.exists(path):
            print(f"[sql] skip {table} (missing {fname})", flush=True)
            continue
        with open(path, encoding="utf-8") as f:
            header = f.readline().rstrip("\n").split("\t")
            rows = [ln.rstrip("\n") for ln in f]
        # ★ 按表头名映射列序，不要按位置：
        #   ETL 调整过列顺序后按位置插入会静默写错列（如把 trading_day_index
        #   写进 prev_trading_day），且类型转换可能侥幸成功、事后难发现。
        missing = [c for c in cols if c not in header]
        if missing:
            raise SystemExit(f"{fname}: 表头缺少列 {missing}\n  实际表头: {header}")
        order = [header.index(c) for c in cols]
        rows = [r for r in rows if r != ""]
        if not rows:
            print(f"[sql] skip {table} (empty)", flush=True)
            continue
        parts.append(f"DELETE FROM {table};")
        collist = ",".join(f"`{c}`" for c in cols)
        for i in range(0, len(rows), BATCH):
            chunk = rows[i:i + BATCH]
            vals = []
            for r in chunk:
                cells = r.split("\t")
                if len(cells) != len(header):
                    raise SystemExit(
                        f"{fname}: 列数不符 期望 {len(header)} 实得 {len(cells)}\n  行: {r[:200]}")
                picked = [cells[j] for j in order]
                vals.append("(" + ",".join(lit(c) for c in picked) + ")")
            parts.append(f"INSERT INTO {table} ({collist}) VALUES " + ",".join(vals) + ";")
        total += len(rows)
        print(f"[sql] {table}: {len(rows)} rows", flush=True)

    with open(OUT, "w", encoding="utf-8") as f:
        f.write("\n".join(parts) + "\n")
    print(f"[sql] wrote {OUT} ({os.path.getsize(OUT)} bytes, {total} rows total)", flush=True)


if __name__ == "__main__":
    main()