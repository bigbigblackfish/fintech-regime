"""新闻正文不在采集侧按字数截断。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.backup_feed import sinanews  # noqa: E402
from core.backup_feed.http import HttpClient  # noqa: E402
from core import news_body as nb  # noqa: E402


def test_keep_full_text_does_not_slice():
    body = "甲" * 500 + "\n" + "乙" * 500
    assert nb.keep_full_text(body) == body
    assert len(nb.keep_full_text(body)) == 1001


def test_truncated_prefix_can_be_replaced_by_full_body():
    stored = "指数先抑后扬。成交维持高位，资金"  # 采集截到半句
    fresh = "指数先抑后扬。\n成交维持高位，资金继续流入成长板块。第二段。"
    assert nb.replaces_stored(stored, fresh)
    assert not nb.replaces_stored(fresh, stored)
    assert not nb.replaces_stored(fresh, fresh)


def test_best_match_picks_the_longer_unique_prefix():
    fresh = "指数先抑后扬。成交维持高位，资金继续流入。"
    rows = [
        ("a", "指数先抑后扬。成交"),
        ("b", "指数先抑后扬。成交维持高位，资金"),
        ("c", "另一条完全不同的摘要。"),
    ]
    assert nb.best_doc_match(rows, fresh) == "b"
    tied = [("a", "指数先抑后扬。"), ("b", "指数先抑后扬。")]
    assert nb.best_doc_match(tied, fresh) is None


def test_source_ellipsis_is_still_a_prefix():
    stored = "公司上半年净利润下降..."
    fresh = "公司上半年净利润下降，主因费用上升。后续看需求。"
    assert nb.replaces_stored(stored, fresh)


def test_records_keep_the_longer_body_field():
    payload = {
        "results": [{
            "标题": "样例",
            "摘要": "短",
            "原文": "短" + "完整后文" * 80,
        }]
    }
    rows = list(nb.iter_news_records(payload))
    assert rows[0]["title"] == "样例"
    assert rows[0]["body"].startswith("短完整后文")
    assert len(rows[0]["body"]) > 300


def test_hot_topic_markdown_keeps_event_and_logic():
    text = (
        "#### 1. 特斯拉首次下达数千台人形机器人一次性大订单\n"
        "- **话题 ID**：22675\n\n"
        "**驱动事件**\n\n"
        + ("订单细节。" * 80)
        + "\n\n**投资逻辑**\n\n"
        "关注核心供应商。\n\n---\n"
    )
    rows = list(nb.iter_news_records(text))
    assert rows[0]["topic_id"] == "22675"
    assert len(rows[0]["body"]) > 300
    assert "关注核心供应商。" in rows[0]["body"]


def test_doc_id_matches_historical_title_hash():
    title = "样例标题"
    assert nb.news_doc_id("news", title) == "news-" + __import__("hashlib").sha1(
        title.encode()
    ).hexdigest()[:16]
    assert nb.news_doc_id("hot_topic", title, "22675") == "hot_topic-22675"


def test_sina_keeps_long_intro():
    intro = "导语" * 12000
    payload = (
        '{"status":0,"result":{"data":[{"title":"长文","intro":%s,'
        '"media_name":"财联社","ctime":1791470940,'
        '"url":"https://finance.sina.cn/x.html","commentid":"cj:1"}]}}'
    ) % __import__("json").dumps(intro)
    src = sinanews.SinaRollNewsSource(client=HttpClient(
        transport=lambda url, headers, timeout, ctx: payload.encode(),
        min_interval=0.0,
    ))
    rows = src.fetch()
    assert rows[0]["summary"] == intro
    assert len(rows[0]["summary"]) > 20000
