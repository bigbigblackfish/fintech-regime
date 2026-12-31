"""新浪财经滚动新闻源（docs/16 §5.2，P2-D4 备源）。

接口：https://feed.mix.sina.com.cn/api/roll/get?pageid=155&lid=1686&num=50&page=1
- 无需 Referer（2026-10-08 实测，total=101604）；
- lid=1686 = 财经导读频道；**其他频道号未验证，不接入**；
- 字段：title / intro / media_name / ctime(Unix 秒) / rtime / url / commentid。

doc_id 规则：'sina-' + sha1(commentid)[:16]。commentid（形如
cj:comos-niuptaz7481269:0）是新浪侧稳定标识，跨请求幂等，用作主键防重。
与主链 'news-' 前缀不同源不冲突；同一篇新闻从两个渠道来时**保留两条**，
靠 source_name 区分（不假装跨源去重是精确的）。

available_at：按 docs/17 R4，新闻用**源侧发布时间**（ctime），不用采集时刻。
"""
from __future__ import annotations

import hashlib
from datetime import datetime
from typing import Optional

from ..news_body import keep_full_text
from .http import HttpClient

ROLL_URL = "https://feed.mix.sina.com.cn/api/roll/get"
PAGE_ID = "155"
LID_FINANCE = "1686"   # 财经导读（唯一实测过的频道）


def news_doc_id(commentid: str) -> str:
    return "sina-" + hashlib.sha1(commentid.encode("utf-8")).hexdigest()[:16]


class SinaRollNewsSource:
    key = "sina_roll"

    def __init__(self, *, client: Optional[HttpClient] = None):
        self.client = client or HttpClient()

    def fetch(self, *, num: int = 50, page: int = 1) -> list[dict]:
        """拉一页滚动新闻，归一化为库内新闻行（publish_time 为 datetime）。"""
        url = (f"{ROLL_URL}?pageid={PAGE_ID}&lid={LID_FINANCE}"
               f"&num={num}&page={page}")
        data = self.client.get_json(url)
        items = ((data or {}).get("result") or {}).get("data") or []
        rows: list[dict] = []
        for it in items:
            commentid = str(it.get("commentid") or "").strip()
            title = str(it.get("title") or "").strip()
            ctime = it.get("ctime")
            if not commentid or not title or not ctime:
                continue   # 无稳定标识 / 无标题 / 无时间的行不要
            try:
                publish = datetime.fromtimestamp(int(ctime))
            except (TypeError, ValueError, OSError):
                continue
            rows.append({
                "doc_id": news_doc_id(commentid),
                "title": title[:512],
                "summary": keep_full_text(it.get("intro")),
                "publish_time": publish,
                "source_name": (str(it.get("media_name") or "新浪财经").strip())[:64],
                "channel": "news",
                "category": "财经导读",
                "url": (str(it.get("url") or "").strip())[:1024],
                "commentid": commentid,
            })
        return rows

    def health(self) -> bool:
        try:
            return bool(self.fetch(num=1, page=1))
        except Exception:  # noqa: BLE001 - 探活只看通断
            return False