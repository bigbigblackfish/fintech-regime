"""把暂存快照与库中现状合并后回灌 MySQL 维度/舆情表。

为什么需要合并，而不是直接跑 load_real_data.sh：
  stage/*.tsv 是某一天的快照，可能比库里的现状旧，也比现状少。
  2026-10-25 实测三张表都是「零交集、互补」的关系：
    dim_calendar        暂存 1,088 行 (2023-10-09~2026-09-30) + 现状 61 行 (2026-10-01~2026-11-30)
    dim_instrument      暂存 499 行 (股票/指数/基金) + 现状 6 行 (JY 跨资产宏观序列)
    ods_news_sentiment  暂存 2,646 行 + 现状 1,409 行 = 4,055，正好等于 ods_news 的 4,055
  只灌暂存快照会把现状里更晚、更多的数据删掉（load_real_data.sh 每张表前面都跟着 DELETE FROM）；
  只保留现状又会让暂存快照里的内容凭空消失。
  所以按主键取并集：同一主键以现状为准（现状是更新的），其余全部补进去。

导出现状一律走 HEX()：
  mysql -B 的文本输出把 NULL 打成字符串 "NULL"，与真的字符串 "NULL" 无法区分，
  而且制表符/换行会被转义成 \\t \\n，取回来再拼就错位了。
  HEX() 对 NULL 返回 NULL、对字符串返回十六进制，无歧义。

用法：
    python deploy/seed/merge_dimension_tables.py --dry-run
    python deploy/seed/merge_dimension_tables.py

不碰 ClickHouse：ods.market_bar 等事实表是实时灌的，
deploy/seed/realdata/load_real_data.sh 会先 DROP PARTITION 再灌暂存快照，
拿 119,490 行的旧快照去覆盖 730 万行真实行情 —— 那个脚本不能整跑。
"""
from __future__ import annotations

import argparse
import csv
import os
import subprocess
from pathlib import Path

HERE = Path(__file__).resolve().parent
DEFAULT_STAGE = HERE.parent / "seed" / "realdata" / "stage"

# (表名, 暂存文件名, 主键列, 列清单)
TARGETS = [
    ("dim_calendar", "my_calendar.tsv", "cal_date",
     ["cal_date", "is_trading_day", "prev_trading_day", "next_trading_day",
      "trading_day_index", "ym", "day_of_week", "holiday_name", "is_source_derived"]),
    ("dim_instrument", "my_instrument.tsv", "symbol",
     ["symbol", "sec_code", "exchange", "name", "asset_type", "board",
      "sw_l1_code", "sw_l1_name", "sw_l2_name", "sw_l3_name", "in_hs300", "data_class"]),
    ("ods_news_sentiment", "my_news_sentiment.tsv", "doc_id",
     ["doc_id", "sentiment_score", "sentiment_label", "positive_hits",
      "negative_hits", "negator_count", "matched_terms", "sentiment_method"]),
]

BATCH = 500
ESCAPES = str.maketrans({
    "\\": "\\\\", "'": "\\'", '"': '\\"',
    "\n": "\\n", "\r": "\\r", "\t": "\\t", "\0": "\\0",
})


def lit(v: str | None) -> str:
    """Python 侧的值 -> SQL 字面量。None 是真正的 NULL。"""
    if v is None:
        return "NULL"
    return "'" + str(v).translate(ESCAPES) + "'"


def mysql(sql: str, *, fetch: bool = False) -> str:
    """走容器里的 mysql 客户端。口令用 MYSQL_PWD 传，不进命令行。"""
    cmd = ["docker", "exec", "-i"]
    if os.environ.get("MYSQL_PWD"):
        cmd += ["-e", f"MYSQL_PWD={os.environ['MYSQL_PWD']}"]
    cmd += ["mysql-regime", "mysql", "--default-character-set=utf8mb4",
            "-u" + os.environ.get("MYSQL_USER", "regime")]
    if fetch:
        cmd += ["-N", "-B"]
    cmd += ["regime"]
    r = subprocess.run(cmd, input=sql.encode("utf-8"), capture_output=True)
    if r.returncode != 0:
        raise SystemExit("MySQL 执行失败:\n" + r.stderr.decode("utf-8", "replace")[:800])
    return r.stdout.decode("utf-8", "replace")


def dump_current(table: str, cols: list[str]) -> list[tuple]:
    """用 HEX(CAST(col AS CHAR)) 导出当前行，NULL 与字符串严格可分。

    注意不能直接用 HEX(col)：MySQL 对数值参数返回的是该数的十六进制表示，
    HEX(0)='0'、HEX(10)='A'，解码出来是字节而不是数字；负数更是 FFFF...。
    先 CAST 成 CHAR 再 HEX，才是「这个值打印出来长什么样」的十六进制。
    """
    sel = ",".join(f"HEX(CAST(`{c}` AS CHAR))" for c in cols)
    text = mysql(f"SELECT {sel} FROM `{table}`;", fetch=True)
    rows = []
    for line in text.splitlines():
        if not line:
            continue
        cells = line.split("\t")
        row = []
        for cell in cells:
            if cell == "NULL":          # HEX(NULL) 是 SQL NULL
                row.append(None)
            else:
                row.append(bytes.fromhex(cell).decode("utf-8", "replace"))
        rows.append(tuple(row))
    return rows


def read_tsv(path: Path, cols: list[str]) -> list[tuple]:
    """按列名映射列序读暂存 TSV（不按位置，ETL 调过列序时按位置会静默写错列）。"""
    if not path.is_file():
        return []
    with open(path, encoding="utf-8", newline="") as f:
        reader = csv.DictReader(f, delimiter="\t")
        missing = [c for c in cols if c not in (reader.fieldnames or [])]
        if missing:
            raise SystemExit(f"{path.name}: 表头缺少列 {missing}\n  实际表头: {reader.fieldnames}")
        out = []
        for row in reader:
            vals = []
            for c in cols:
                v = row.get(c)
                if v is None or v == "\\N":
                    vals.append(None)
                else:
                    vals.append(v)
            out.append(tuple(vals))
        return out


def main() -> None:
    ap = argparse.ArgumentParser(description="合并暂存快照与现状后回灌 MySQL")
    ap.add_argument("--stage", default=str(DEFAULT_STAGE), help="stage 目录")
    ap.add_argument("--dry-run", action="store_true", help="只统计，不写库")
    args = ap.parse_args()
    stage = Path(args.stage)

    parts = ["SET NAMES utf8mb4;", "SET sql_mode = 'STRICT_ALL_TABLES';"]
    for table, fname, key, cols in TARGETS:
        staged = read_tsv(stage / fname, cols)
        current = dump_current(table, cols)

        ki = cols.index(key)
        cur_by_key = {r[ki]: r for r in current}
        st_by_key = {r[ki]: r for r in staged}
        overlap = set(cur_by_key) & set(st_by_key)
        # 同一主键以现状为准：现状是更晚写进去的
        merged = dict(st_by_key)
        merged.update(cur_by_key)
        rows = list(merged.values())

        print(f"[merge] {table}: 暂存 {len(staged)} + 现状 {len(current)} "
              f"（同主键 {len(overlap)}，现状优先）→ 并集 {len(rows)}")
        if not rows:
            continue

        parts.append(f"DELETE FROM `{table}`;")
        collist = ",".join(f"`{c}`" for c in cols)
        for i in range(0, len(rows), BATCH):
            chunk = rows[i:i + BATCH]
            vals = []
            for r in chunk:
                if len(r) != len(cols):
                    raise SystemExit(f"{table}: 列数不符 期望 {len(cols)} 实得 {len(r)}\n  行: {r}")
                vals.append("(" + ",".join(lit(v) for v in r) + ")")
            parts.append(f"INSERT INTO `{table}` ({collist}) VALUES " + ",".join(vals) + ";")

    sql = "\n".join(parts) + "\n"
    out = stage / "my_merge.sql"
    out.write_text(sql, encoding="utf-8")
    print(f"[merge] 生成 {out}（{len(sql)} 字节）")

    if args.dry_run:
        print("[merge] dry-run，未写库")
        return

    r = subprocess.run(
        ["docker", "exec", "-i"]
        + (["-e", f"MYSQL_PWD={os.environ['MYSQL_PWD']}"] if os.environ.get("MYSQL_PWD") else [])
        + ["mysql-regime", "mysql", "--default-character-set=utf8mb4",
           "-u" + os.environ.get("MYSQL_USER", "regime"), "regime"],
        input=sql.encode("utf-8"), capture_output=True)
    if r.returncode != 0:
        raise SystemExit("写库失败:\n" + r.stderr.decode("utf-8", "replace")[:800])

    for table, _, _, _ in TARGETS:
        n = mysql(f"SELECT COUNT(*) FROM `{table}`;", fetch=True).strip()
        print(f"[merge] {table} 现在 {n} 行")
    print("[merge] 完成")


if __name__ == "__main__":
    main()
