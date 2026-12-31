"""新闻与研报正文。采集不得按 200/300 字自行截断。"""
from __future__ import annotations

import hashlib
import re
from typing import Any, Iterator

_TITLE_KEYS = ("标题", "title", "新闻标题", "话题标题", "话题")
_BODY_KEYS = ("原文", "驱动事件", "正文", "content", "body")
_TOPIC_KEYS = ("话题 ID", "话题ID", "topic_id", "topicId")
_WS = re.compile(r"\s+")


def keep_full_text(value: Any) -> str:
    """保留正文全文。只去掉首尾空白，不按字数截断。"""
    if value is None:
        return ""
    return str(value).replace("\r\n", "\n").strip()


def news_doc_id(channel: str, title: str, topic_id: str | None = None) -> str:
    if channel == "hot_topic" and topic_id:
        return "hot_topic-" + str(topic_id).strip()
    digest = hashlib.sha1(keep_full_text(title).encode("utf-8")).hexdigest()[:16]
    prefix = "research" if channel == "research" else "news"
    return f"{prefix}-{digest}"


def _flat(text: str) -> str:
    return _WS.sub("", text or "")


def _prefix_key(stored: str) -> str:
    text = _flat(stored)
    while text.endswith("…"):
        text = text[:-1]
    while text.endswith("."):
        text = text[:-1]
    return text


def best_doc_match(stored_rows: list[tuple[str, str]], fresh: str) -> str | None:
    """旧摘要是新正文前缀时，取最长的那条。并列则不写，避免张冠李戴。"""
    hits = [
        (doc_id, text)
        for doc_id, text in stored_rows
        if replaces_stored(text, fresh)
    ]
    if not hits:
        return None
    hits.sort(key=lambda item: len(_flat(item[1])), reverse=True)
    if len(hits) > 1 and len(_flat(hits[0][1])) == len(_flat(hits[1][1])):
        return None
    return hits[0][0]


def replaces_stored(stored: str, fresh: str) -> bool:
    """新正文更长，且旧摘要是它的前缀（含采集时截断、来源省略号）。"""
    new = keep_full_text(fresh)
    old = keep_full_text(stored)
    if not new or len(_flat(new)) <= len(_flat(old)):
        return False
    if not old:
        return True
    return _flat(new).startswith(_prefix_key(old))


def _first(record: dict, keys: tuple[str, ...]) -> str:
    for key in keys:
        if key in record and record[key] not in (None, ""):
            return keep_full_text(record[key])
    return ""


_TEXT_SPLIT = re.compile(r"\n(?=(?:报告标题|新闻标题|标题)\s*[:：])")
_TEXT_TITLE = re.compile(r"(?:报告标题|新闻标题|标题)\s*[:：]\s*(.+)")
_TEXT_BODY = re.compile(r"(?:原文|驱动事件)\s*[:：]\s*(.*)\Z", re.S)
_TEXT_TOPIC = re.compile(r"话题\s*ID\s*[:：]\s*(\d+)")


_HOT_TOPIC = re.compile(
    r"####\s+\d+\.\s+(?P<title>[^\n]+)\n"
    r"-\s+\*\*话题 ID\*\*：(?P<tid>\d+)\s+"
    r"\*\*驱动事件\*\*\s+(?P<event>.*?)"
    r"(?:\*\*投资逻辑\*\*\s+(?P<logic>.*?))?"
    r"(?=\n---|\n#### |\Z)",
    re.S,
)


def _from_hot_topic(text: str) -> Iterator[dict[str, str]]:
    for match in _HOT_TOPIC.finditer(text):
        event = keep_full_text(match.group("event"))
        logic = keep_full_text(match.group("logic") or "")
        body = event if not logic else f"{event}\n\n{logic}"
        title = keep_full_text(match.group("title"))
        if not title or not body:
            continue
        yield {"title": title, "body": body, "topic_id": match.group("tid")}


def _from_text(text: str) -> Iterator[dict[str, str]]:
    if "原文" not in text and "驱动事件" not in text:
        return
    parts = _TEXT_SPLIT.split(text)
    for part in parts:
        title_m = _TEXT_TITLE.search(part)
        body_m = _TEXT_BODY.search(part)
        if not title_m or not body_m:
            continue
        body = keep_full_text(body_m.group(1))
        title = keep_full_text(title_m.group(1))
        if not title or not body:
            continue
        topic_m = _TEXT_TOPIC.search(part)
        yield {
            "title": title,
            "body": body,
            "topic_id": topic_m.group(1) if topic_m else "",
        }


def iter_news_records(payload: Any) -> Iterator[dict[str, str]]:
    """从工具返回里取出标题和正文，不截断。"""
    if isinstance(payload, str):
        if "话题 ID" in payload and "驱动事件" in payload:
            yield from _from_hot_topic(payload)
            return
        yield from _from_text(payload)
        return
    if isinstance(payload, dict):
        title = _first(payload, _TITLE_KEYS)
        bodies = [_first(payload, (key,)) for key in _BODY_KEYS]
        bodies = [item for item in bodies if item]
        if title and bodies:
            body = max(bodies, key=len)
            topic = _first(payload, _TOPIC_KEYS)
            yield {"title": title, "body": body, "topic_id": topic}
            return
        for value in payload.values():
            yield from iter_news_records(value)
        return
    if isinstance(payload, list):
        for item in payload:
            yield from iter_news_records(item)
