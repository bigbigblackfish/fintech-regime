"""非结构化条目的类型、摘录列表与单篇正文。

列表不读取全文。主办方新闻先按 news_id 取页，再截正文前 180 字。
详情按主键点查。受限正文由调用方先写审计，失败则不应再读对象。
"""
from __future__ import annotations

import html
import re
from datetime import date
from html.parser import HTMLParser

_CH_SETTINGS = "SETTINGS max_memory_usage=250000000, max_threads=1"
_BODY_CAP = 200_000
_LIST_CAP = 50
_DOC_ID = re.compile(r"^[A-Za-z0-9_.:@+-]{1,64}$")
_UINT = re.compile(r"^[0-9]{1,12}$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}$")

KIND_LABEL = {
    "news": "财经新闻",
    "hot_topic": "市场热议",
    "social": "公众号",
    "research_note": "研报片段",
    "announcement": "公告",
    "filing": "财报",
    "report": "研报",
    "gyzq_news": "国元新闻",
    "gyzq_tweet": "科技推文",
    "gyzq_wechat": "国元公众号",
    "gyzq_research": "资金流研报",
}

_NEWS_CHANNEL = {
    "news": "news",
    "hot_topic": "hot_topic",
    "social": "social",
    "research_note": "research",
}
_DOC_TYPE = {
    "announcement": "ANNOUNCEMENT",
    "filing": "FILING",
    "report": "REPORT",
}
_CHANNEL_KIND = {v: k for k, v in _NEWS_CHANNEL.items()}

CLASS_LABEL = {"PUBLIC": "公开", "INTERNAL": "内部", "RESTRICTED": "受限"}
SENTIMENT_TEXT = {
    "POSITIVE": "正面",
    "NEUTRAL": "中性",
    "NEGATIVE": "负面",
    "MIXED": "混杂",
}

_ALLOW_TAGS = {
    "p", "br", "div", "span", "a", "b", "strong", "i", "em", "u",
    "ul", "ol", "li", "h1", "h2", "h3", "h4", "blockquote", "pre", "code",
    "table", "thead", "tbody", "tr", "th", "td", "img", "hr", "sup", "sub",
}
_VOID_TAGS = {"br", "hr", "img"}
_SKIP_TAGS = {"script", "style", "iframe", "object", "embed", "noscript", "template"}
_ALLOW_ATTR = {"href", "src", "alt", "title", "class"}
_REPORT_CLASS = {"rpt-p", "rpt-h"}


class UnstructBadRequest(ValueError):
    pass


class UnstructNotFound(LookupError):
    pass


class UnstructDenied(PermissionError):
    pass


# 「新闻研报」页下的三个栏目。source 为栏内筛选，值为要合并的 kind。
SECTIONS = {
    "finance": {
        "label": "财经新闻",
        "sources": {
            "all": ["news", "hot_topic", "social", "gyzq_news", "gyzq_wechat", "gyzq_tweet"],
            "news": ["news", "gyzq_news"],
            "hot_topic": ["hot_topic"],
            "social": ["social", "gyzq_wechat"],
            "tweet": ["gyzq_tweet"],
        },
    },
    "company": {
        "label": "公司公告",
        "sources": {
            "all": ["announcement", "filing"],
            "announcement": ["announcement"],
            "filing": ["filing"],
        },
    },
    "research": {
        "label": "研究报告",
        "sources": {
            "all": ["report", "research_note", "gyzq_research"],
            "report": ["report", "gyzq_research"],
            "research_note": ["research_note"],
        },
    },
}


def render_for(kind: str, content_type: str | None) -> str:
    """除 PDF 外统一成 html 或 markdown。公众号无正文时仍是外链。"""
    if kind == "gyzq_wechat":
        return "link"
    if kind == "gyzq_research":
        return "markdown"
    if kind in ("news", "hot_topic", "social", "research_note", "gyzq_news", "gyzq_tweet"):
        return "html"
    ct = (content_type or "").lower()
    if "pdf" in ct:
        return "pdf"
    if "markdown" in ct or ct.startswith("text/"):
        return "markdown"
    if kind in ("announcement", "filing"):
        return "pdf"
    return "html"


def effective_class(kind: str, data_class: str | None) -> str:
    if data_class in CLASS_LABEL:
        return data_class
    if kind in ("report", "gyzq_research"):
        return "RESTRICTED"
    if kind.startswith("gyzq_"):
        return "INTERNAL"
    return "PUBLIC"


def sanitize_html(raw: str) -> str:
    parser = _HtmlCleaner()
    parser.feed(raw or "")
    parser.close()
    return "".join(parser.parts)


def clip_text(text: str) -> tuple[str, bool]:
    text = text or ""
    if len(text) > _BODY_CAP:
        return text[:_BODY_CAP], True
    return text, False


def gyzq_news_list_sql(limit: int, offset: int) -> str:
    """先取主键页，再截短正文。不对 body_html 排序，也不选出整列。"""
    return f"""
SELECT n.news_id, toString(n.pub_date) AS event_time, n.source_media, n.title,
       substring(n.body_html, 1, 180) AS excerpt
FROM gyzq_ods.news_corpus AS n
INNER JOIN (
    SELECT news_id FROM gyzq_ods.news_corpus
    ORDER BY pub_date DESC, news_id DESC
    LIMIT {int(limit)} OFFSET {int(offset)}
) AS picked ON n.news_id = picked.news_id
ORDER BY n.pub_date DESC, n.news_id DESC
{_CH_SETTINGS}
""".strip()


def gyzq_news_meta_sql(news_id: int) -> str:
    return (
        "SELECT news_id, title, source_media, toString(pub_date) AS event_time "
        "FROM gyzq_ods.news_corpus "
        f"WHERE news_id = {int(news_id)} "
        f"LIMIT 1 {_CH_SETTINGS}"
    )


def gyzq_news_body_sql(news_id: int) -> str:
    return (
        "SELECT substring(body_html, 1, 200000), lengthUTF8(body_html) "
        "FROM gyzq_ods.news_corpus "
        f"WHERE news_id = {int(news_id)} "
        f"LIMIT 1 {_CH_SETTINGS}"
    )


def list_items(kind: str, limit: int, offset: int, *, role: str, mysql, ch) -> dict:
    del role  # 阅读不按角色截断摘录
    kind = _require_kind(kind)
    limit, offset = _page(limit, offset)
    items = _load_list(kind, limit, offset, mysql, ch)
    return {"kind": kind, "kind_label": KIND_LABEL[kind], "limit": limit, "offset": offset, "items": items}


def list_section(section: str, source: str, limit: int, offset: int, *, mysql, ch) -> dict:
    """栏目内按时间合并各来源。全局前 K 条必在各来源各自的前 K 条里。"""
    spec = SECTIONS.get(section)
    if spec is None:
        raise UnstructBadRequest("未知栏目")
    sources = spec["sources"]
    if source not in sources:
        raise UnstructBadRequest("未知筛选")
    limit, offset = _page(limit, offset)
    if offset > 160:
        raise UnstructBadRequest("翻页过深")
    window = offset + limit
    rows = []
    for kind in sources[source]:
        rows.extend(_load_list(kind, window, 0, mysql, ch))
    rows.sort(key=lambda item: item.get("event_time") or "", reverse=True)
    return {
        "section": section,
        "section_label": spec["label"],
        "source": source,
        "limit": limit,
        "offset": offset,
        "items": rows[offset:offset + limit],
    }


def read_item(kind: str, item_id: str, *, role: str, mysql, ch, read_object, write_audit) -> dict:
    del role, write_audit  # 正文对所有已登录角色开放，阅读不写审计
    meta = item_meta(kind, item_id, mysql=mysql, ch=ch)
    view = _public_copy(meta)
    view["audit_id"] = None
    view["truncated"] = False
    view["body"] = ""
    if view["render"] == "pdf":
        view["file_path"] = f"/api/v1/unstruct/items/{kind}/{meta['id']}/file"
        return view
    if view["render"] == "link":
        return view
    raw, truncated = _load_text(meta, mysql, ch, read_object)
    view["source_clipped"] = _source_clipped(meta["kind"], raw)
    if _plain_report(meta["kind"], view["render"], raw):
        raw = sanitize_html(format_plain_report(raw))
        view["render"] = "html"
    elif view["render"] == "html":
        raw = _as_html(raw)
    body, clipped = clip_text(raw)
    view["body"] = body
    view["truncated"] = truncated or clipped
    return view


def read_file(kind: str, item_id: str, *, role: str, mysql, ch, read_object, write_audit) -> tuple[bytes, str, str]:
    del role, write_audit
    meta = item_meta(kind, item_id, mysql=mysql, ch=ch)
    if meta["render"] not in ("pdf", "markdown"):
        raise UnstructBadRequest("这一条没有文件")
    data = read_object(meta["_bucket"], meta["_key"])
    if not isinstance(data, (bytes, bytearray)):
        raise UnstructBadRequest("文件无法读取")
    if len(data) > 32 * 1024 * 1024:
        raise UnstructBadRequest("文件过大")
    media = meta.get("content_type") or ("application/pdf" if meta["render"] == "pdf" else "text/markdown; charset=utf-8")
    return bytes(data), media, meta.get("_filename") or "document"


def evidence(as_of: str | None, *, mysql) -> dict:
    day = _resolve_day(as_of, mysql)
    if not day:
        return {"as_of": "", "items": []}
    news_rows = mysql(
        "SELECT n.doc_id, n.title, n.source_name, LEFT(n.summary, 180) AS excerpt, "
        "DATE_FORMAT(n.publish_time,'%%Y-%%m-%%d %%H:%%i') AS event_time, "
        "n.data_class, n.channel, s.sentiment_label "
        "FROM ods_news n LEFT JOIN ods_news_sentiment s ON s.doc_id = n.doc_id "
        "WHERE n.channel IN ('news','hot_topic','social') "
        "AND n.data_class IN ('PUBLIC','INTERNAL') "
        "AND n.publish_time >= %s AND n.publish_time < DATE_ADD(%s, INTERVAL 1 DAY) "
        "ORDER BY n.publish_time DESC LIMIT 8",
        (day, day),
    )
    report_rows = mysql(
        "SELECT doc_id, title, DATE_FORMAT(event_time,'%%Y-%%m-%%d %%H:%%i') AS event_time, "
        "data_class FROM ods_document "
        "WHERE doc_type='REPORT' "
        "AND event_time >= %s AND event_time < DATE_ADD(%s, INTERVAL 1 DAY) "
        "ORDER BY event_time DESC LIMIT 4",
        (day, day),
    )
    items = []
    for row in news_rows:
        kind = _CHANNEL_KIND.get(row.get("channel") or "", "news")
        items.append(_public(
            kind=kind,
            item_id=row.get("doc_id"),
            title=row.get("title"),
            source_name=row.get("source_name"),
            excerpt=row.get("excerpt"),
            event_time=row.get("event_time"),
            data_class=row.get("data_class"),
            sentiment_label=row.get("sentiment_label") or "",
        ))
    for row in report_rows:
        items.append(_public(
            kind="report",
            item_id=row.get("doc_id"),
            title=row.get("title"),
            source_name="",
            excerpt="",
            event_time=row.get("event_time"),
            data_class=row.get("data_class"),
            content_type="text/markdown",
        ))
    return {"as_of": day, "items": items}


def item_meta(kind: str, item_id: str, *, mysql, ch) -> dict:
    kind = _require_kind(kind)
    if kind in _NEWS_CHANNEL:
        doc_id = _doc_id(item_id)
        rows = mysql(
            "SELECT n.doc_id, n.title, n.source_name, n.url, n.data_class, "
            "DATE_FORMAT(n.publish_time,'%%Y-%%m-%%d %%H:%%i') AS event_time, "
            "s.sentiment_label "
            "FROM ods_news n LEFT JOIN ods_news_sentiment s ON s.doc_id = n.doc_id "
            "WHERE n.doc_id=%s AND n.channel=%s",
            (doc_id, _NEWS_CHANNEL[kind]),
        )
        if not rows:
            raise UnstructNotFound("没有这条记录")
        row = rows[0]
        view = _public(
            kind=kind,
            item_id=row["doc_id"],
            title=row.get("title"),
            source_name=row.get("source_name"),
            excerpt="",
            event_time=row.get("event_time"),
            data_class=row.get("data_class"),
            sentiment_label=row.get("sentiment_label") or "",
            url=row.get("url") or "",
        )
        view["_text_kind"] = "news"
        return view
    if kind in _DOC_TYPE:
        doc_id = _doc_id(item_id)
        rows = mysql(
            "SELECT doc_id, title, source_name, data_class, content_type, bucket, object_key, "
            "DATE_FORMAT(event_time,'%%Y-%%m-%%d %%H:%%i') AS event_time, symbol "
            "FROM ods_document WHERE doc_id=%s AND doc_type=%s",
            (doc_id, _DOC_TYPE[kind]),
        )
        if not rows:
            raise UnstructNotFound("没有这条记录")
        row = rows[0]
        view = _public(
            kind=kind,
            item_id=row["doc_id"],
            title=row.get("title"),
            source_name=row.get("source_name"),
            excerpt="",
            event_time=row.get("event_time"),
            data_class=row.get("data_class"),
            content_type=row.get("content_type") or "",
            symbol=row.get("symbol") or "",
        )
        view["_bucket"] = _bucket(row.get("bucket"))
        view["_key"] = _object_key(row.get("object_key"))
        view["_filename"] = _filename(row.get("title"), view["render"])
        return view
    if kind == "gyzq_news":
        news_id = _uint(item_id)
        rows = ch(gyzq_news_meta_sql(news_id))
        if not rows:
            raise UnstructNotFound("没有这条记录")
        news_id, title, source, event_time = rows[0][:4]
        view = _public(
            kind=kind,
            item_id=news_id,
            title=title,
            source_name=source,
            excerpt="",
            event_time=event_time,
            data_class="INTERNAL",
        )
        view["_news_id"] = int(news_id)
        return view
    if kind == "gyzq_tweet":
        record_id = _uint(item_id)
        rows = ch(
            "SELECT record_id, author_display_name, user_name, url, toString(created_at) "
            "FROM gyzq_ods.social_tweet "
            f"WHERE record_id = {record_id} LIMIT 1 {_CH_SETTINGS}"
        )
        if not rows:
            raise UnstructNotFound("没有这条记录")
        record_id, author, user_name, url, event_time = rows[0][:5]
        view = _public(
            kind=kind,
            item_id=record_id,
            title=(author or user_name or "推文"),
            source_name=author or user_name or "",
            excerpt="",
            event_time=event_time,
            data_class="INTERNAL",
            url=url or "",
        )
        view["_record_id"] = int(record_id)
        return view
    if kind == "gyzq_wechat":
        row_id = _uint(item_id)
        rows = mysql(
            "SELECT id, title, account, url, DATE_FORMAT(pub_date,'%%Y-%%m-%%d') AS event_time "
            "FROM gyzq_wechat_article WHERE id=%s",
            (row_id,),
        )
        if not rows:
            raise UnstructNotFound("没有这条记录")
        row = rows[0]
        return _public(
            kind=kind,
            item_id=row["id"],
            title=row.get("title"),
            source_name=row.get("account"),
            excerpt="",
            event_time=row.get("event_time"),
            data_class="INTERNAL",
            url=row.get("url") or "",
        )
    row_id = _uint(item_id)
    rows = mysql(
        "SELECT id, title, org_name, data_class, object_key, "
        "DATE_FORMAT(doc_date,'%%Y-%%m-%%d') AS event_time "
        "FROM gyzq_research_doc WHERE id=%s",
        (row_id,),
    )
    if not rows:
        raise UnstructNotFound("没有这条记录")
    row = rows[0]
    view = _public(
        kind="gyzq_research",
        item_id=row["id"],
        title=row.get("title"),
        source_name=row.get("org_name"),
        excerpt="",
        event_time=row.get("event_time"),
        data_class=row.get("data_class"),
        content_type="text/markdown; charset=utf-8",
    )
    view["_bucket"] = "regime-raw"
    view["_key"] = _object_key(row.get("object_key"))
    view["_filename"] = _filename(row.get("title"), "markdown")
    return view


def _load_list(kind: str, limit: int, offset: int, mysql, ch) -> list[dict]:
    if kind in _NEWS_CHANNEL:
        rows = mysql(
            "SELECT n.doc_id, n.title, n.source_name, LEFT(n.summary, 180) AS excerpt, "
            "DATE_FORMAT(n.publish_time,'%%Y-%%m-%%d %%H:%%i') AS event_time, "
            "n.data_class, s.sentiment_label "
            "FROM ods_news n LEFT JOIN ods_news_sentiment s ON s.doc_id = n.doc_id "
            "WHERE n.channel=%s ORDER BY n.publish_time DESC LIMIT %s OFFSET %s",
            (_NEWS_CHANNEL[kind], limit, offset),
        )
        return [
            _public(
                kind=kind,
                item_id=row.get("doc_id"),
                title=row.get("title"),
                source_name=row.get("source_name"),
                excerpt=row.get("excerpt"),
                event_time=row.get("event_time"),
                data_class=row.get("data_class"),
                sentiment_label=row.get("sentiment_label") or "",
            )
            for row in rows
        ]
    if kind in _DOC_TYPE:
        rows = mysql(
            "SELECT doc_id, title, source_name, LEFT(excerpt, 180) AS excerpt, "
            "DATE_FORMAT(event_time,'%%Y-%%m-%%d %%H:%%i') AS event_time, "
            "data_class, content_type, symbol "
            "FROM ods_document WHERE doc_type=%s "
            "ORDER BY event_time DESC LIMIT %s OFFSET %s",
            (_DOC_TYPE[kind], limit, offset),
        )
        return [
            _public(
                kind=kind,
                item_id=row.get("doc_id"),
                title=row.get("title"),
                source_name=row.get("source_name"),
                excerpt=row.get("excerpt"),
                event_time=row.get("event_time"),
                data_class=row.get("data_class"),
                content_type=row.get("content_type") or "",
                symbol=row.get("symbol") or "",
            )
            for row in rows
        ]
    if kind == "gyzq_news":
        rows = ch(gyzq_news_list_sql(limit, offset))
        return [
            _public(
                kind=kind,
                item_id=row[0],
                title=row[3],
                source_name=row[2],
                excerpt=row[4],
                event_time=row[1],
                data_class="INTERNAL",
            )
            for row in rows
        ]
    if kind == "gyzq_tweet":
        rows = ch(
            "SELECT record_id, author_display_name, user_name, "
            "substring(text, 1, 180), toString(created_at) "
            "FROM gyzq_ods.social_tweet "
            f"ORDER BY created_at DESC, record_id DESC LIMIT {limit} OFFSET {offset} "
            f"{_CH_SETTINGS}"
        )
        return [
            _public(
                kind=kind,
                item_id=row[0],
                title=(row[1] or row[2] or "推文"),
                source_name=row[1] or row[2] or "",
                excerpt=row[3],
                event_time=row[4],
                data_class="INTERNAL",
            )
            for row in rows
        ]
    if kind == "gyzq_wechat":
        rows = mysql(
            "SELECT id, title, account, DATE_FORMAT(pub_date,'%%Y-%%m-%%d') AS event_time "
            "FROM gyzq_wechat_article ORDER BY pub_date DESC, id DESC LIMIT %s OFFSET %s",
            (limit, offset),
        )
        return [
            _public(
                kind=kind,
                item_id=row.get("id"),
                title=row.get("title"),
                source_name=row.get("account"),
                excerpt="",
                event_time=row.get("event_time"),
                data_class="INTERNAL",
            )
            for row in rows
        ]
    rows = mysql(
        "SELECT id, title, org_name, data_class, DATE_FORMAT(doc_date,'%%Y-%%m-%%d') AS event_time "
        "FROM gyzq_research_doc ORDER BY doc_date DESC, id DESC LIMIT %s OFFSET %s",
        (limit, offset),
    )
    return [
        _public(
            kind=kind,
            item_id=row.get("id"),
            title=row.get("title"),
            source_name=row.get("org_name"),
            excerpt="",
            event_time=row.get("event_time"),
            data_class=row.get("data_class"),
            content_type="text/markdown; charset=utf-8",
        )
        for row in rows
    ]


def _load_text(meta: dict, mysql, ch, read_object) -> tuple[str, bool]:
    kind = meta["kind"]
    if meta.get("_text_kind") == "news":
        rows = mysql(
            "SELECT summary FROM ods_news WHERE doc_id=%s AND channel=%s",
            (meta["id"], _NEWS_CHANNEL[kind]),
        )
        text = "" if not rows else (rows[0].get("summary") or "")
        return str(text), False
    if kind == "gyzq_news":
        rows = ch(gyzq_news_body_sql(meta["_news_id"]))
        if not rows:
            raise UnstructNotFound("没有这条记录")
        body, length = rows[0][0], rows[0][1]
        return str(body or ""), int(length or 0) > _BODY_CAP
    if kind == "gyzq_tweet":
        rows = ch(
            "SELECT text FROM gyzq_ods.social_tweet "
            f"WHERE record_id = {int(meta['_record_id'])} LIMIT 1 {_CH_SETTINGS}"
        )
        if not rows:
            raise UnstructNotFound("没有这条记录")
        return str(rows[0][0] or ""), False
    data = read_object(meta["_bucket"], meta["_key"])
    return bytes(data).decode("utf-8", "replace"), False


def _resolve_day(as_of: str | None, mysql) -> str:
    if as_of:
        day = _day(as_of)
        rows = mysql(
            "SELECT DATE_FORMAT(MAX(publish_time),'%%Y-%%m-%%d') AS day FROM ods_news "
            "WHERE channel IN ('news','hot_topic','social') "
            "AND data_class IN ('PUBLIC','INTERNAL') "
            "AND publish_time < DATE_ADD(%s, INTERVAL 1 DAY)",
            (day,),
        )
    else:
        rows = mysql(
            "SELECT DATE_FORMAT(MAX(publish_time),'%%Y-%%m-%%d') AS day FROM ods_news "
            "WHERE channel IN ('news','hot_topic','social') "
            "AND data_class IN ('PUBLIC','INTERNAL')",
            (),
        )
    if not rows or not rows[0].get("day"):
        return ""
    return str(rows[0]["day"])[:10]


def _public(**fields) -> dict:
    kind = fields["kind"]
    data_class = effective_class(kind, fields.get("data_class"))
    content_type = fields.get("content_type") or ""
    sentiment = fields.get("sentiment_label") or ""
    return {
        "kind": kind,
        "kind_label": KIND_LABEL[kind],
        "id": str(fields.get("item_id") or ""),
        "title": _text(fields.get("title")),
        "source_name": _text(fields.get("source_name")),
        "excerpt": _text(fields.get("excerpt")),
        "event_time": _text(fields.get("event_time")),
        "data_class": data_class,
        "class_label": CLASS_LABEL.get(data_class, data_class),
        "sentiment_label": sentiment,
        "sentiment_text": SENTIMENT_TEXT.get(sentiment, ""),
        "render": render_for(kind, content_type),
        "content_type": content_type,
        "url": _safe_url(fields.get("url") or ""),
        "symbol": _text(fields.get("symbol")),
        "restricted": data_class == "RESTRICTED",
    }


def _public_copy(meta: dict) -> dict:
    return {k: v for k, v in meta.items() if not k.startswith("_")}


def _require_kind(kind: str) -> str:
    if kind not in KIND_LABEL:
        raise UnstructBadRequest("未知类型")
    return kind


def _page(limit: int, offset: int) -> tuple[int, int]:
    try:
        limit = int(limit)
        offset = int(offset)
    except (TypeError, ValueError) as e:
        raise UnstructBadRequest("分页参数不合法") from e
    return max(1, min(limit, _LIST_CAP)), max(0, offset)


def _doc_id(value: str) -> str:
    if not _DOC_ID.match(str(value or "")):
        raise UnstructBadRequest("编号不合法")
    return str(value)


def _uint(value: str) -> int:
    if not _UINT.match(str(value or "")):
        raise UnstructBadRequest("编号不合法")
    return int(value)


def _day(value: str) -> str:
    if not _DAY.match(value or ""):
        raise UnstructBadRequest("日期须为 YYYY-MM-DD")
    try:
        date.fromisoformat(value)
    except ValueError as e:
        raise UnstructBadRequest("日期须为 YYYY-MM-DD") from e
    return value


def _bucket(value: str | None) -> str:
    if value != "regime-raw":
        raise UnstructBadRequest("未知存储位置")
    return value


def _object_key(value: str | None) -> str:
    key = str(value or "")
    if not key or len(key) > 512 or ".." in key or key.startswith("/") or "\\" in key:
        raise UnstructBadRequest("对象键不合法")
    return key


def _filename(title: str | None, render: str) -> str:
    stem = re.sub(r"[\r\n\"\\/]+", " ", _text(title))[:80].strip() or "document"
    ext = ".pdf" if render == "pdf" else ".md"
    if stem.lower().endswith(ext):
        return stem
    return stem + ext


def _text(value) -> str:
    if value is None:
        return ""
    return str(value)


_HTML_TAG = re.compile(r"<\s*/?\s*[a-zA-Z][^>]*>")
_LINK = re.compile(r"(https?://[^\s<]+)")


_MD_MARK = re.compile(r"(?m)^#{1,6}\s|\*\*|```|^\s*[-*]\s+\S")
_RPT_HEAD = re.compile(
    r"^(?:"
    r"第[一二三四五六七八九十百零\d]+[章节部分篇]"
    r"|[一二三四五六七八九十]+、"
    r"|（[一二三四五六七八九十\d]+）"
    r"|\d{1,2}[\.、．]"
    r"|【[^】]{1,24}】"
    r")"
)


def _looks_like_markdown(text: str) -> bool:
    return bool(_MD_MARK.search(text or ""))


def _plain_report(kind: str, render: str, raw: str) -> bool:
    if kind == "research_note":
        return True
    return render == "markdown" and not _looks_like_markdown(raw)


def _source_clipped(kind: str, raw: str) -> bool:
    """来源用省略号收尾，或正文仍停在当年采集的 300/200 字切口。"""
    if kind not in ("news", "hot_topic", "social", "research_note"):
        return False
    text = (raw or "").rstrip()
    if not text:
        return False
    if text.endswith(("...", "…", "……")):
        return True
    if text.endswith(("。", "！", "？", "”", "’")):
        return False
    if kind == "research_note" and len(text) == 200:
        return True
    if kind in ("news", "hot_topic") and len(text) == 300:
        return True
    return False


def _report_heading(line: str) -> bool:
    line = line.strip()
    if not line or len(line) > 36 or any(mark in line for mark in "。！？"):
        return False
    if line.lower().startswith(("http://", "https://")):
        return False
    if _RPT_HEAD.match(line):
        return True
    return len(line) <= 22


def _report_blocks(text: str) -> list[str]:
    text = (text or "").replace("\r\n", "\n").strip()
    if not text:
        return []
    blocks = []
    for chunk in re.split(r"\n\s*\n", text):
        parts = [ln.strip() for ln in chunk.split("\n") if ln.strip()]
        buf = ""
        for part in parts:
            if _report_heading(part):
                if buf:
                    blocks.append(buf)
                    buf = ""
                blocks.append(part)
                continue
            if buf and not buf.endswith(("。", "！", "？", "；")):
                buf += part
            else:
                if buf:
                    blocks.append(buf)
                buf = part
        if buf:
            blocks.append(buf)
    return blocks


def format_plain_report(text: str) -> str:
    """纯文本研报：小标题加粗，段首缩进，每段第一句加粗。"""
    parts = []
    for block in _report_blocks(text):
        if _report_heading(block):
            parts.append(f'<p class="rpt-h"><strong>{html.escape(block)}</strong></p>')
            continue
        escaped = html.escape(block)
        linked = _LINK.sub(r'<a href="\1">\1</a>', escaped)
        matched = re.match(r"^(.*?。)(.*)$", linked, re.S)
        if matched and matched.group(1).strip():
            inner = f"<strong>{matched.group(1)}</strong>{matched.group(2)}"
        else:
            inner = linked
        parts.append(f'<p class="rpt-p">{inner}</p>')
    return "".join(parts)


def plain_to_html(text: str) -> str:
    """纯文本分成段落并保留换行，链接可点。"""
    blocks = re.split(r"\n\s*\n", (text or "").strip())
    parts = []
    for block in blocks:
        if not block.strip():
            continue
        escaped = html.escape(block).replace("\n", "<br>")
        linked = _LINK.sub(r'<a href="\1">\1</a>', escaped)
        parts.append(f"<p>{linked}</p>")
    return "".join(parts)


def _as_html(raw: str) -> str:
    if _HTML_TAG.search(raw or ""):
        return sanitize_html(raw)
    return sanitize_html(plain_to_html(raw))


def _safe_url(url: str) -> str:
    text = (url or "").strip()
    if text.lower().startswith(("http://", "https://")):
        return text[:1024]
    return ""


class _HtmlCleaner(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.skip = 0

    def handle_starttag(self, tag, attrs):
        self._open(tag.lower(), attrs, void=False)

    def handle_startendtag(self, tag, attrs):
        self._open(tag.lower(), attrs, void=True)

    def handle_endtag(self, tag):
        tag = tag.lower()
        if tag in _SKIP_TAGS and self.skip:
            self.skip -= 1
            return
        if self.skip or tag not in _ALLOW_TAGS or tag in _VOID_TAGS:
            return
        self.parts.append(f"</{tag}>")

    def handle_data(self, data):
        if self.skip or not data:
            return
        self.parts.append(html.escape(data))

    def handle_comment(self, data):
        return

    def _open(self, tag: str, attrs, void: bool):
        if self.skip:
            if tag in _SKIP_TAGS:
                self.skip += 1
            return
        if tag in _SKIP_TAGS:
            self.skip = 1
            return
        if tag not in _ALLOW_TAGS:
            return
        self.parts.append(f"<{tag}{self._attrs(attrs)}>")
        if void or tag in _VOID_TAGS:
            return

    def _attrs(self, attrs) -> str:
        chunks = []
        for key, value in attrs:
            name = key.lower()
            if name not in _ALLOW_ATTR or name.startswith("on"):
                continue
            val = value or ""
            if name == "class" and val not in _REPORT_CLASS:
                continue
            if name in {"href", "src"} and not _attr_url_ok(val):
                continue
            chunks.append(f' {key}="{html.escape(val, quote=True)}"')
        return "".join(chunks)


def _attr_url_ok(value: str) -> bool:
    text = value.strip()
    lowered = text.lower()
    if lowered.startswith(("javascript:", "data:")):
        return False
    if lowered.startswith(("http://", "https://", "#", "/")):
        return True
    return ":" not in text.split("?", 1)[0]
