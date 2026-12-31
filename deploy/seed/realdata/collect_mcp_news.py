#!/usr/bin/env python3
"""把已入库新闻、热议、研报片段的正文补成工具返回的全文。

2026-10-06 那次采集把原文截成 300 字（研报片段 200 字）再写入 news_items.csv。
这里按当时的检索词再要一次全文，只在新正文更长、且旧摘要是其前缀时覆盖 summary，
并按全文重算情绪。不新增截断。

用法（仓库根目录）：
  python deploy/seed/realdata/collect_mcp_news.py --dry-run
  python deploy/seed/realdata/collect_mcp_news.py
"""
from __future__ import annotations

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[2]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(HERE))

from core.mcp_config import ensure_repo_env  # noqa: E402
from core.news_body import best_doc_match, iter_news_records, keep_full_text, replaces_stored  # noqa: E402

ensure_repo_env()

from mcp_runtime import call_tool  # noqa: E402
from sentiment import score_one  # noqa: E402

JY_NEWS = "mcp__http-service-JY__NewsDataQuery"
JY_REPORT = "mcp__http-service-JY__FinancialResearchReport"
HOT = "mcp__http-service-gangtise__hot_topic"

# 与 deploy/seed/realdata/raw/news_notes.md 里记录的检索词一致。
NEWS_QUERIES = [
    "2026年7月至10月A股市场重要消息与市场动态综述",
    "2026年第三季度A股大盘走势与重要市场动态",
    "2026年8月A股市场行情回顾与重要事件",
    "2026年10月A股最新市场动态与开盘要闻",
    "2026年下半年宏观经济与政策解读 货币政策 财政政策",
    "2026年三季度宏观数据 经济运行情况 物价与就业",
    "2026年央行货币政策操作 降准降息 LPR 流动性",
    "2026年财政政策 专项债 地方债发行与财政收支",
    "2026年房地产政策调整 楼市销售与房企融资",
    "2026年A股板块与行业热点轮动情况 领涨行业",
    "2026年三季度A股板块轮动与行业表现总结",
    "2026年9月科技板块行情 AI算力 半导体",
    "2026年新能源 光伏 储能 电池行业最新动态",
    "2026年消费 白酒 家电 医药 农林牧渔行业动态",
    "2026年金融板块 券商 银行 保险行业动态",
    "2026年上市公司重大事项 重组并购 股权转让公告",
    "2026年A股上市公司业绩预告 半年报 三季报相关资讯",
    "2026年上市公司回购 增持 减持相关资讯",
    "2026年A股新股发行 IPO 与再融资动态",
    "2026年ST股 退市新规 常态化退市机制相关资讯",
    "2026年北向资金 陆股通 外资流入A股情况",
    "2026年两融余额 融资融券余额变化",
    "2026年A股成交额 换手率 市场资金面变化",
    "2026年新成立基金 权益基金发行与ETF资金流向",
    "2026年证监会 交易所监管动态与市场制度变化",
    "2026年A股交易制度 涨跌停 新规 制度完善",
    "2026年产业政策 发改委 工信部 重要政策发布",
    "2026年海外市场对A股的影响 美股走势与风险偏好",
    "2026年人民币汇率 美元指数 美债利率走势",
    "2026年美联储货币政策 美联储议息会议对市场影响",
    "2026年关税中美贸易摩擦最新进展与影响",
    "2026年9月节前节后A股市场季节性因素与机构观点",
    "2026年券商对四季度A股市场策略展望",
    "2026年A股大盘技术分析 支撑位压力位成交量",
    "2026年7月A股市场行情回顾 月度重要事件",
    "2026年7月A股每日大盘走势与板块表现",
    "2026年7月证监会政策与市场制度动态",
    "2026年7月宏观经济数据与政策发布",
    "2026年7月上市公司中报业绩预告与重大公告",
    "2026年7月A股行业板块热点与概念轮动",
    "2026年7月北向资金与两融余额资金面数据",
    "2026年7月美联储议息会议与美股市场表现",
    "2026年8月A股市场行情回顾 月度重要事件",
    "2026年8月A股每日大盘走势与板块表现",
    "2026年8月证监会政策与市场制度动态",
    "2026年8月宏观经济数据与政策发布",
    "2026年8月上市公司中报披露与重大公告",
    "2026年8月A股行业板块热点与概念轮动",
    "2026年8月北向资金与两融余额资金面数据",
    "2026年8月海外市场美股美债美元与人民币汇率",
    "2026年7月8月券商对下半年A股市场观点",
]
REPORT_QUERIES = [
    "2026年四季度A股市场策略展望 券商观点",
    "2026年三季度A股市场回顾与四季度配置建议 券商研报",
    "2026年下半年宏观经济预测与政策判断 券商研报观点",
    "2026年9月A股市场调整原因 机构解读与观点",
    "2026年A股行业策略 行业配置主线 券商研报",
    "2026年大类资产配置观点 股票债券商品 券商研报",
    "2026年科技成长板块投资策略 AI算力 券商研报",
    "2026年券商金股组合与重点推荐个股",
]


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


def _capped(conn, channel: str, exact: int) -> list[tuple[str, str, str]]:
    """仍停在采集截断长度上的行：doc_id、标题、摘要。"""
    with conn.cursor() as cur:
        cur.execute(
            "SELECT doc_id, title, summary FROM ods_news "
            "WHERE channel=%s AND CHAR_LENGTH(summary)=%s",
            (channel, exact),
        )
        return [(row[0], row[1] or "", row[2] or "") for row in cur.fetchall()]


def _refetch_capped(conn, channel: str, tool: str, exact: int, *, limit: int, dry_run: bool) -> tuple[int, int, int]:
    """按标题再要一次全文；标题对不上时，用摘要开头再试。"""
    rows = _capped(conn, channel, exact)
    if limit > 0:
        rows = rows[:limit]
    candidates = [(doc_id, summary) for doc_id, _title, summary in rows]
    index = {doc_id: i for i, (doc_id, _summary) in enumerate(candidates)}
    total_hit = 0
    total_written = 0
    failures = 0
    for n, (doc_id, title, summary) in enumerate(rows, 1):
        if len(candidates[index[doc_id]][1]) > len(summary):
            continue
        queries = []
        title_q = keep_full_text(title)[:100]
        if title_q:
            queries.append(title_q)
        prefix = keep_full_text(summary)[:40]
        if prefix and prefix not in title_q:
            queries.append(prefix)
        for query in queries:
            try:
                payload = _call(tool, {"query": query})
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"[{channel}] 失败 {doc_id} {type(exc).__name__}", flush=True)
                continue
            hit, written = apply_bodies(
                conn, list(iter_news_records(payload)), candidates, dry_run=dry_run,
            )
            total_hit += hit
            total_written += written
            if len(candidates[index[doc_id]][1]) > len(summary):
                break
        if n % 20 == 0 or n == len(rows):
            print(f"[{channel}] {n}/{len(rows)} 累计写回 {total_written}", flush=True)
    return total_hit, total_written, failures


def _candidates(conn, channel: str) -> list[tuple[str, str]]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT doc_id, summary FROM ods_news WHERE channel=%s AND summary IS NOT NULL",
            (channel,),
        )
        return [(row[0], row[1] or "") for row in cur.fetchall()]


def apply_bodies(conn, records: list[dict], candidates: list[tuple[str, str]], *, dry_run: bool) -> tuple[int, int]:
    """返回 (对上已有摘要, 写回更长正文)。标题变了也认，只要旧摘要是新正文的前缀。"""
    index = {doc_id: i for i, (doc_id, _text) in enumerate(candidates)}
    hit = 0
    written = 0
    with conn.cursor() as cur:
        for rec in records:
            fresh = keep_full_text(rec["body"])
            topic = (rec.get("topic_id") or "").strip()
            topic_key = f"hot_topic-{topic}" if topic else ""
            if topic_key in index and replaces_stored(candidates[index[topic_key]][1], fresh):
                doc_id = topic_key
            else:
                doc_id = best_doc_match(candidates, fresh)
            if not doc_id:
                continue
            hit += 1
            written += 1
            candidates[index[doc_id]] = (doc_id, fresh)
            if dry_run:
                continue
            title = keep_full_text(rec["title"])[:512]
            cur.execute(
                "UPDATE ods_news SET summary=%s WHERE doc_id=%s",
                (fresh, doc_id),
            )
            scored = score_one(title, fresh)
            cur.execute(
                "UPDATE ods_news_sentiment SET sentiment_score=%s, sentiment_label=%s, "
                "positive_hits=%s, negative_hits=%s, negator_count=%s, matched_terms=%s "
                "WHERE doc_id=%s",
                (
                    scored["sentiment_score"], scored["sentiment_label"],
                    scored["positive_hits"], scored["negative_hits"],
                    scored["negator_count"], scored["matched_terms"], doc_id,
                ),
            )
    if not dry_run:
        conn.commit()
    return hit, written


def _call(name: str, arguments: dict):
    return call_tool(name, arguments)


def main() -> int:
    import argparse

    parser = argparse.ArgumentParser(description="用全文覆盖采集时截断的新闻正文")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument(
        "--channels",
        default="news,research,hot_topic",
        help="逗号分隔：news,research,hot_topic",
    )
    parser.add_argument(
        "--by-title",
        action="store_true",
        help="对仍停在 300/200 字的行，用标题再向工具要全文",
    )
    parser.add_argument("--limit", type=int, default=0, help="只处理前 N 条截断行，0 表示全部")
    args = parser.parse_args()
    conn = _mysql()
    total_hit = 0
    total_written = 0
    failures = 0
    channels = {item.strip() for item in args.channels.split(",") if item.strip()}
    try:
        news_rows = _candidates(conn, "news") if "news" in channels else []
        research_rows = _candidates(conn, "research") if "research" in channels else []
        hot_rows = _candidates(conn, "hot_topic") if "hot_topic" in channels else []
        if "news" not in channels:
            NEWS_QUERIES.clear()
        if "research" not in channels:
            REPORT_QUERIES.clear()
        page_froms = (0, 20, 40, 60) if "hot_topic" in channels else ()
        if args.by_title:
            if "news" in channels:
                hit, written, failed = _refetch_capped(
                    conn, "news", JY_NEWS, 300, limit=args.limit, dry_run=args.dry_run,
                )
                total_hit += hit
                total_written += written
                failures += failed
            if "research" in channels:
                hit, written, failed = _refetch_capped(
                    conn, "research", JY_REPORT, 200, limit=args.limit, dry_run=args.dry_run,
                )
                total_hit += hit
                total_written += written
                failures += failed
            print(f"[done] 命中 {total_hit} 写回 {total_written} 失败 {failures}")
            return 0
        for query in NEWS_QUERIES:
            try:
                payload = _call(JY_NEWS, {"query": query})
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"[news] 失败 {query[:24]} {type(exc).__name__}")
                continue
            hit, written = apply_bodies(
                conn, list(iter_news_records(payload)), news_rows, dry_run=args.dry_run,
            )
            total_hit += hit
            total_written += written
            print(f"[news] 命中 {hit} 写回 {written}")
        for query in REPORT_QUERIES:
            try:
                payload = _call(JY_REPORT, {"query": query})
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"[research] 失败 {query[:24]} {type(exc).__name__}")
                continue
            hit, written = apply_bodies(
                conn, list(iter_news_records(payload)), research_rows, dry_run=args.dry_run,
            )
            total_hit += hit
            total_written += written
            print(f"[research] 命中 {hit} 写回 {written}")
        for page_from in page_froms:
            try:
                payload = _call(HOT, {
                    "start_date": "2026-09-07",
                    "end_date": "2026-10-06",
                    "category_list": "morning,noon,afternoon,evening",
                    "with_related_securities": False,
                    "with_close_reading": False,
                    "page_size": 500,
                    "page_from": page_from,
                })
            except Exception as exc:  # noqa: BLE001
                failures += 1
                print(f"[hot_topic] 第 {page_from} 页失败 {type(exc).__name__}")
                continue
            hit, written = apply_bodies(
                conn, list(iter_news_records(payload)), hot_rows, dry_run=args.dry_run,
            )
            total_hit += hit
            total_written += written
            print(f"[hot_topic] 页 {page_from} 命中 {hit} 写回 {written}")
    finally:
        conn.close()
    print(f"[done] 命中 {total_hit} 写回 {total_written} 失败 {failures}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
