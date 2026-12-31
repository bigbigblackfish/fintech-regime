#!/usr/bin/env python3
"""P2-D4 备源新闻采集：新浪滚动财经 → 影子表 ods_news_backup → 白名单提升。

零侵入与对齐：
- 主链新闻入库时同步写 ods_news_sentiment（词典法 dict-cn-fin-v1），
  备源行为完全对齐：影子表内嵌打分列，--promote 时同一事务写
  ods_news + ods_news_sentiment 两张主表；
- 白名单条件：主表 ods_news 完全没有该 doc_id 才提升；
- available_at = 源侧发布时间（docs/17 R4：新闻不采信采集时刻）；
- doc_id = sina-<sha1(commentid)[:16]>，与主链 news- 前缀不冲突；
  同一事件两渠道各存一条、靠 source_name 区分，不假装跨源去重。

诚实边界：lid=1686 财经导读是唯一实测过的频道；滚动接口只给近期页，
不承诺回填历史。

用法（在项目根目录）：
  python deploy/seed/backup/collect_backup_news.py --dry-run
  python deploy/seed/backup/collect_backup_news.py            # 采集入影子表
  python deploy/seed/backup/collect_backup_news.py --promote  # 采集后提升主表缺失 doc_id
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "deploy" / "seed" / "realdata"))
sys.path.insert(0, str(HERE))

from core.backup_feed.http import HttpClient  # noqa: E402
from core.backup_feed.sinanews import SinaRollNewsSource  # noqa: E402
from shadow_mysql import connect, ensure_shadow_tables, existing_doc_ids  # noqa: E402
from update_orchestrator import close_batch, new_batch  # noqa: E402

SHADOW = "ods_news_backup"
MAIN = "ods_news"
MAIN_SENT = "ods_news_sentiment"


def fetch_pages(source: SinaRollNewsSource, pages: int, num: int) -> list[dict]:
    rows: list[dict] = []
    seen: set[str] = set()
    for page in range(1, pages + 1):
        batch = source.fetch(num=num, page=page)
        if not batch:
            break
        for row in batch:
            if row["doc_id"] not in seen:
                seen.add(row["doc_id"])
                rows.append(row)
    return rows


def collect(conn, *, pages: int, num: int, dry_run: bool) -> tuple[list[dict], int]:
    source = SinaRollNewsSource(client=HttpClient())
    rows = fetch_pages(source, pages, num)
    if not rows:
        raise RuntimeError("新浪滚动返回 0 行，源可能改版，拒绝继续")

    in_main = existing_doc_ids(conn, MAIN, [r["doc_id"] for r in rows])
    in_shadow = existing_doc_ids(conn, SHADOW, [r["doc_id"] for r in rows])
    fresh = [r for r in rows if r["doc_id"] not in in_main | in_shadow]

    print(f"[info] 拉取 {len(rows)} 条；主表已有 {len(in_main)}，"
          f"影子表已有 {len(in_shadow & {r['doc_id'] for r in rows})}，"
          f"新增 {len(fresh)}")
    if dry_run:
        for r in fresh[:10]:
            print(f"[dry] {r['doc_id']} {r['publish_time']:%Y-%m-%d %H:%M} "
                  f"[{r['source_name']}] {r['title'][:36]}")
        if len(fresh) > 10:
            print(f"[dry] ... 其余 {len(fresh) - 10} 条略")
        return [], 0

    ensure_shadow_tables(conn)
    # 词典法打分与主链同实现同版本（deploy/seed/realdata/sentiment.py）
    from sentiment import score_one
    with conn.cursor() as cur:
        for r in fresh:
            scored = score_one(r["title"], r["summary"])
            cur.execute(
                f"INSERT INTO {SHADOW} (doc_id, title, summary, publish_time, "
                "available_at, source_name, channel, category, entities, url, "
                "content_ref, data_class, sentiment_score, sentiment_label, "
                "positive_hits, negative_hits, negator_count, matched_terms, "
                "sentiment_method) "
                "VALUES (%s,%s,%s,%s,%s,%s,'news',%s,'',%s,'','PUBLIC',"
                "%s,%s,%s,%s,%s,%s,'dict-cn-fin-v1') "
                "ON DUPLICATE KEY UPDATE title=VALUES(title), summary=VALUES(summary)",
                (r["doc_id"], r["title"], r["summary"], r["publish_time"],
                 r["publish_time"], r["source_name"], r["category"], r["url"],
                 scored["sentiment_score"], scored["sentiment_label"],
                 scored["positive_hits"], scored["negative_hits"],
                 scored["negator_count"], scored["matched_terms"]),
            )
    conn.commit()
    return fresh, len(rows)


def promote(conn) -> int:
    """白名单提升：只提升主表没有的 doc_id，同一事务写新闻主表 + 情感表。"""
    with conn.cursor() as cur:
        cur.execute(f"SELECT COUNT(*) FROM {SHADOW}")
        total = cur.fetchone()[0]
        cur.execute(
            f"SELECT b.doc_id FROM {SHADOW} b "
            f"LEFT JOIN {MAIN} m ON m.doc_id = b.doc_id "
            "WHERE m.doc_id IS NULL LIMIT 500"
        )
        todo = [r[0] for r in cur.fetchall()]
    if not todo:
        print(f"[ok] 影子表 {total} 行，主表无缺失 doc_id，无需提升")
        return 0
    placeholders = ",".join(["%s"] * len(todo))
    with conn.cursor() as cur:
        # 新闻主表（列序与 ods_news 一致）
        cur.execute(
            f"INSERT INTO {MAIN} (doc_id, title, summary, publish_time, "
            "available_at, source_name, channel, category, entities, url, "
            "content_ref, data_class) "
            f"SELECT b.doc_id, b.title, b.summary, b.publish_time, b.available_at, "
            "b.source_name, b.channel, b.category, b.entities, b.url, b.content_ref, "
            f"b.data_class FROM {SHADOW} b WHERE b.doc_id IN ({placeholders})",
            tuple(todo))
        # 情感表 —— 与主链「新闻入库即打分」行为对齐
        cur.execute(
            f"INSERT INTO {MAIN_SENT} (doc_id, sentiment_score, sentiment_label, "
            "positive_hits, negative_hits, negator_count, matched_terms, "
            "sentiment_method) "
            f"SELECT b.doc_id, b.sentiment_score, b.sentiment_label, "
            "b.positive_hits, b.negative_hits, b.negator_count, b.matched_terms, "
            f"b.sentiment_method FROM {SHADOW} b WHERE b.doc_id IN ({placeholders})",
            tuple(todo))
    conn.commit()
    print(f"[ok] 白名单提升 {len(todo)} 条（ods_news + ods_news_sentiment 同事务）")
    return len(todo)


def main() -> int:
    ap = argparse.ArgumentParser(description="备源新闻采集（新浪滚动→影子表→白名单提升）")
    ap.add_argument("--pages", type=int, default=2, help="拉取页数（默认 2）")
    ap.add_argument("--num", type=int, default=50, help="每页条数（默认 50）")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--promote", action="store_true", help="采集后提升主表缺失 doc_id")
    args = ap.parse_args()

    conn = connect()
    try:
        fresh, fetched = collect(conn, pages=args.pages, num=args.num,
                                 dry_run=args.dry_run)
        if args.dry_run:
            return 0
        bid = new_batch("INCREMENTAL", "backup-runner", "manual")
        n_promoted = promote(conn) if args.promote else 0
        close_batch(
            bid, "SUCCEEDED",
            rows_in=fetched, rows_written=len(fresh), rows_rejected=0,
            message=(f"backup链路新闻：新浪滚动拉取 {fetched} 条，影子表新增 "
                     f"{len(fresh)} 条（含词典法情感打分），白名单提升 {n_promoted} 条"),
        )
        return 0
    finally:
        conn.close()


if __name__ == "__main__":
    raise SystemExit(main())