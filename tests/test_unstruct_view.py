"""非结构化分类：栏目合并、正文开放、新闻点查 SQL。"""
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core import unstruct_view as uv


def test_kind_render_and_labels():
    assert uv.render_for("gyzq_news", "") == "html"
    assert uv.render_for("news", "") == "html"
    assert uv.render_for("research_note", "") == "html"
    assert uv.render_for("gyzq_wechat", "") == "link"
    assert uv.render_for("gyzq_tweet", "") == "html"
    assert uv.render_for("report", "application/pdf") == "pdf"
    assert uv.render_for("report", "text/markdown") == "markdown"
    assert uv.render_for("announcement", "application/pdf") == "pdf"
    assert uv.render_for("filing", "") == "pdf"
    assert uv.KIND_LABEL["social"] == "公众号"
    assert uv.KIND_LABEL["filing"] == "财报"
    assert uv.SENTIMENT_TEXT["NEGATIVE"] == "负面"
    assert uv.CLASS_LABEL["RESTRICTED"] == "受限"
    assert "unknown" not in uv.KIND_LABEL


def test_sanitize_html_drops_script_iframe_and_events():
    raw = (
        '<p onclick="steal()">可见</p>'
        '<script>alert(1)</script>'
        '<iframe src="https://evil.example"></iframe>'
        '<a href="javascript:alert(1)">点</a>'
        '<a href="https://example.com/a">链接</a>'
    )
    out = uv.sanitize_html(raw)
    assert "可见" in out
    assert "script" not in out.lower()
    assert "iframe" not in out.lower()
    assert "onclick" not in out
    assert "javascript:" not in out.lower()
    assert "https://example.com/a" in out
    assert "alert" not in out


def test_gyzq_news_sql_pages_by_id_and_detail_filters():
    listed = uv.gyzq_news_list_sql(10, 20)
    assert "substring(n.body_html, 1, 180)" in listed
    assert "SELECT news_id FROM gyzq_ods.news_corpus" in listed
    assert "max_memory_usage=250000000" in listed
    assert "max_threads=1" in listed
    for part in listed.split("ORDER BY")[1:]:
        clause = part.split("LIMIT")[0].split("SETTINGS")[0]
        assert "body_html" not in clause
    assert "SELECT body_html" not in listed

    meta = uv.gyzq_news_meta_sql(42)
    body = uv.gyzq_news_body_sql(42)
    for sql in (meta, body):
        assert "WHERE news_id = 42" in sql
        assert "LIMIT 1" in sql
        assert "max_memory_usage=250000000" in sql
    assert "substring(body_html, 1, 200000)" in body


def test_bad_news_id_does_not_query():
    def ch(_sql):
        raise AssertionError("不应查询")

    with pytest.raises(uv.UnstructBadRequest):
        uv.item_meta("gyzq_news", "1 OR 1=1", mysql=None, ch=ch)


def test_plain_report_bolds_heading_and_first_sentence():
    body = uv.format_plain_report(
        "核心观点\n\n"
        "一、市场回顾\n"
        "指数先抑后扬。成交维持高位。\n"
        "https://example.com/r"
    )
    assert '<p class="rpt-h"><strong>核心观点</strong></p>' in body
    assert '<p class="rpt-h"><strong>一、市场回顾</strong></p>' in body
    assert '<p class="rpt-p"><strong>指数先抑后扬。</strong>成交维持高位。' in body
    assert 'href="https://example.com/r"' in body
    assert "onclick" not in uv.sanitize_html(body + '<p class="evil">x</p>')
    assert 'class="rpt-p"' in uv.sanitize_html(body)


def test_plain_text_becomes_html_paragraphs():
    html_body = uv.plain_to_html("第一段\n换行\n\n第二段 https://example.com/a")
    assert html_body.startswith("<p>第一段<br>换行</p>")
    assert 'href="https://example.com/a"' in html_body
    assert "<script>" not in uv._as_html("<p onclick=\"x\">可见</p><script>bad</script>")


def test_section_merges_by_time():
    def mysql(sql, params):
        if "ods_news" in sql and params and params[0] == "news":
            return [{
                "doc_id": "n1", "title": "较早", "source_name": "甲", "excerpt": "摘",
                "event_time": "2026-10-01 08:00", "data_class": "PUBLIC", "sentiment_label": "",
            }]
        if "ods_news" in sql and params and params[0] == "hot_topic":
            return [{
                "doc_id": "h1", "title": "较新", "source_name": "乙", "excerpt": "热",
                "event_time": "2026-10-02 09:00", "data_class": "PUBLIC", "sentiment_label": "POSITIVE",
            }]
        return []

    body = uv.list_section("finance", "all", 10, 0, mysql=mysql, ch=lambda _s: [])
    assert body["section_label"] == "财经新闻"
    assert [item["title"] for item in body["items"]] == ["较新", "较早"]
    assert body["items"][0]["sentiment_text"] == "正面"


def test_intern_list_keeps_report_excerpt():
    def mysql(_sql, _params):
        return [{
            "doc_id": "r1",
            "title": "标题",
            "source_name": "甲",
            "excerpt": "秘密摘录",
            "event_time": "2026-10-01 10:00",
            "data_class": "RESTRICTED",
            "content_type": "text/markdown",
            "symbol": "",
        }]

    hidden = uv.list_items("report", 10, 0, role="intern", mysql=mysql, ch=lambda _s: [])
    assert hidden["items"][0]["title"] == "标题"
    assert hidden["items"][0]["excerpt"] == "秘密摘录"
    shown = uv.list_items("report", 99, 0, role="analyst", mysql=mysql, ch=lambda _s: [])
    assert shown["limit"] == 50
    assert shown["items"][0]["excerpt"] == "秘密摘录"
    assert shown["items"][0]["kind_label"] == "研报"


def test_any_role_can_read_report_text_without_audit():
    fetched = []
    audits = []

    def mysql(_sql, _params):
        return [{
            "doc_id": "r1",
            "title": "研报",
            "source_name": "甲",
            "data_class": "RESTRICTED",
            "content_type": "text/markdown",
            "bucket": "regime-raw",
            "object_key": "report/a.md",
            "event_time": "2026-10-01 10:00",
            "symbol": "",
        }]

    def read_object(_bucket, key):
        fetched.append(key)
        return "# 标题\n\n正文".encode()

    body = uv.read_item(
        "report", "r1", role="intern", mysql=mysql, ch=lambda _s: [],
        read_object=read_object, write_audit=lambda **k: audits.append(k),
    )
    assert fetched == ["report/a.md"]
    assert audits == []
    assert body["render"] == "markdown"
    assert "正文" in body["body"]
    assert body["audit_id"] is None
    assert "object_key" not in body


def test_public_news_skips_audit():
    audits = []

    def mysql(sql, _params):
        if "summary" in sql.lower():
            return [{"summary": "新闻正文"}]
        return [{
            "doc_id": "n1",
            "title": "标题",
            "source_name": "财联社",
            "url": "https://example.com/n",
            "data_class": "PUBLIC",
            "event_time": "2026-10-07 08:00",
            "sentiment_label": "POSITIVE",
        }]

    body = uv.read_item(
        "news", "n1", role="intern", mysql=mysql, ch=lambda _s: [],
        read_object=lambda *_a: b"",
        write_audit=lambda **k: audits.append(k),
    )
    assert "新闻正文" in body["body"]
    assert body["body"].startswith("<p>")
    assert body["render"] == "html"
    assert body["sentiment_text"] == "正面"
    assert body["url"] == "https://example.com/n"
    assert audits == []


def test_evidence_nearest_day_hides_report_body():
    def mysql(sql, _params):
        if "MAX(publish_time)" in sql:
            return [{"day": "2026-10-07"}]
        if "ods_document" in sql:
            return [{
                "doc_id": "r1",
                "title": "研报甲",
                "event_time": "2026-10-07 09:00",
                "data_class": "RESTRICTED",
            }]
        return [{
            "doc_id": "n1",
            "title": "新闻",
            "source_name": "财联社",
            "excerpt": "摘要",
            "event_time": "2026-10-07 08:00",
            "data_class": "PUBLIC",
            "channel": "news",
            "sentiment_label": "NEGATIVE",
        }]

    body = uv.evidence("2026-10-30", mysql=mysql)
    assert body["as_of"] == "2026-10-07"
    news = body["items"][0]
    assert news["sentiment_text"] == "负面"
    assert news["excerpt"] == "摘要"
    report = body["items"][1]
    assert report["kind"] == "report"
    assert report["excerpt"] == ""
    assert report["title"] == "研报甲"
    assert "body" not in report

    with pytest.raises(uv.UnstructBadRequest):
        uv.evidence("10/30/2026", mysql=mysql)


def test_wechat_detail_is_link_without_invented_body():
    def mysql(_sql, _params):
        return [{
            "id": 7,
            "title": "文章",
            "account": "某号",
            "url": "https://mp.weixin.qq.com/s/abc",
            "event_time": "2026-10-01",
        }]

    body = uv.read_item(
        "gyzq_wechat", "7", role="intern", mysql=mysql, ch=lambda _s: [],
        read_object=lambda *_a: "不应读取".encode(),
        write_audit=lambda **_k: "no",
    )
    assert body["render"] == "link"
    assert body["body"] == ""
    assert body["url"].startswith("https://")
    assert body["class_label"] == "内部"


def test_source_clipped_only_marks_ellipsis_or_old_cap():
    assert uv._source_clipped("news", "全文。" * 200) is False
    assert uv._source_clipped("news", "x" * 300) is True
    assert uv._source_clipped("news", "导语...") is True
    assert uv._source_clipped("research_note", "y" * 200) is True
    assert uv._source_clipped("research_note", "完整段落。" * 80) is False
