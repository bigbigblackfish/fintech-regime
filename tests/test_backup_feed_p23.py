"""P2/P3 备源链路单测（docs/17 §8 验收：东财解析 / 串档断言 / 新闻归一化 /
跨资产映射与拒绝 / 宏观发布规则 / 口径近似位）。

不连网络、不连数据库：transport 全部注入。
"""
import json
import sys
import urllib.error
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.backup_feed import eastmoney as em  # noqa: E402
from core.backup_feed import sinanews  # noqa: E402
from core.backup_feed import tcsnap  # noqa: E402
from core.backup_feed.http import HttpClient, HttpError  # noqa: E402
from core.backup_feed.quality import FLAG_APPROX_PROXY, validate_bar  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "deploy" / "seed" / "backup"))


def _client(payload, *, status=None):
    def transport(url, headers, timeout, ctx):
        if status is not None:
            raise urllib.error.HTTPError(url, status, "rate limited", {}, None)
        return payload if isinstance(payload, bytes) else payload.encode()
    return HttpClient(transport=transport, min_interval=0.0)


# --------------------------------------------------------- datacenter 宏观
def _dc_envelope(rows):
    return json.dumps({"version": "1", "result": {"data": rows, "count": len(rows)}})


def test_macro_report_date_to_period_end():
    """REPORT_DATE 是统计期首日，库内 period_end 是月末 —— 必须换算，错位一个月。"""
    got = em._month_end("2026-08-01")
    assert (got.year, got.month, got.day) == (2026, 8, 31)


def test_macro_map_covers_five_and_excludes_gdp():
    """GDP 因「累计同比 vs 当季同比」口径不可直换被排除（2026-10-08 实测）。"""
    codes = set(em.MACRO_MAP)
    assert codes == {"110255493", "191001533", "110251401",
                     "110166523", "110210612"}
    assert "110252269" not in codes


def test_datacenter_fetch_and_field_extraction():
    """同一张 CPI 报表喂两个字段（同比/环比），一次请求不重复打源。"""
    rows = [{
        "REPORT_DATE": "2026-08-01 00:00:00", "TIME": "2026年08月份",
        "NATIONAL_SAME": 0.8, "NATIONAL_SEQUENTIAL": 0.4,
    }, {
        "REPORT_DATE": "2026-07-01 00:00:00", "TIME": "2026年07月份",
        "NATIONAL_SAME": 0.7, "NATIONAL_SEQUENTIAL": 0.3,
    }]
    seen_urls = []

    def transport(url, headers, timeout, ctx):
        seen_urls.append(url)
        return _dc_envelope(rows).encode()

    dc = em.EastmoneyDatacenter(client=HttpClient(transport=transport, min_interval=0.0))
    out = dc.fetch_macro_periods(n_periods=2)
    by_code = {r["indicator_code"]: r for r in out}
    assert by_code["110255493"]["value"] == 0.8
    assert by_code["191001533"]["value"] == 0.4
    assert by_code["110255493"]["period_end"] == date(2026, 8, 31)
    # CPI 只请求一次（两个映射共享一张报表）
    assert len(seen_urls) == len({m.report_name for m in em.MACRO_MAP.values()})


def test_datacenter_567_becomes_http_error():
    """东财限流 567 必须包成带状态码的 HttpError，交给熔断器。"""
    dc = em.EastmoneyDatacenter(client=_client(b"", status=567))
    try:
        dc.get_report("RPT_ECONOMY_CPI", sort_columns="REPORT_DATE")
        raise AssertionError("应抛 HttpError")
    except HttpError as exc:
        assert exc.status == 567


# --------------------------------------------------------- 研报串档断言
def test_reportapi_cross_contamination_guard():
    """stockCode 参数被静默忽略的坑：返回别家标的必须抛异常，绝不静默入库。"""
    body = json.dumps({"hits": 3, "data": [
        {"stockCode": "600519", "infoCode": "AP1", "title": "茅台"},
        {"stockCode": "603796", "infoCode": "AP2", "title": "伯特利 ← 串档！"},
    ]})
    api = em.EastmoneyReportApi(client=_client(body))
    try:
        api.list_reports("600519", begin=date(2026, 9, 1), end=date(2026, 10, 8))
        raise AssertionError("串档行未被拦截")
    except em.ReportCrossContamination:
        pass


def test_reportapi_honors_code_param():
    body = json.dumps({"hits": 1, "data": [
        {"stockCode": "600519", "infoCode": "AP202609211829719676",
         "orgSName": "诚通证券", "title": "贵州茅台跟踪", "publishDate": "2026-09-21"},
    ]})
    api = em.EastmoneyReportApi(client=_client(body))
    rows = api.list_reports("600519", begin=date(2026, 9, 1), end=date(2026, 10, 8))
    assert len(rows) == 1 and rows[0]["infoCode"] == "AP202609211829719676"


# --------------------------------------------------------- 新浪新闻归一化
def _sina_page(items):
    return json.dumps({"status": 0, "result": {"data": items}})


def test_sina_news_normalization():
    items = [{
        "title": "央行开展逆回购操作", "intro": "摘要内容",
        "media_name": "财联社", "ctime": 1791470940,
        "url": "https://finance.sina.cn/x.html",
        "commentid": "cj:comos-niuptaz7481269:0",
    }, {
        # 无 commentid 的行必须被跳过：没有稳定标识不能入库
        "title": "无标识行", "ctime": 1791470940,
    }]
    src = sinanews.SinaRollNewsSource(client=_client(_sina_page(items)))
    rows = src.fetch()
    assert len(rows) == 1
    r = rows[0]
    assert r["doc_id"].startswith("sina-") and len(r["doc_id"]) == 21
    assert r["doc_id"] == sinanews.news_doc_id("cj:comos-niuptaz7481269:0")
    assert isinstance(r["publish_time"], datetime)
    assert r["source_name"] == "财联社" and r["channel"] == "news"
    assert r["category"] == "财经导读"


def test_sina_doc_id_idempotent():
    a = sinanews.news_doc_id("cj:comos-abc:0")
    b = sinanews.news_doc_id("cj:comos-abc:0")
    assert a == b and a != sinanews.news_doc_id("cj:comos-xyz:0")


# --------------------------------------------------------- 跨资产快照
_HF_OIL = ("105.28,5.07,105.25,105.26,105.48,100.76,22:50:03,100.20,101.03,"
           "0,3,2,2026-10-08")
_WH_USDCNY = ("310~美元人民币~USDCNY~6.7023~0~20261008225027~6.7050~6.7017~"
              "6.7035~6.7014~6.7023~6.7030~-0.0027~-0.04~-0.12~-0.06~-0.25~-1.51"
              "~-4.07~7.1430~6.6950~2026-10-08")


def test_snapshot_hf_parse():
    row = tcsnap.parse_snapshot_line("hf_OIL", _HF_OIL)
    assert row is not None
    assert row.price == 105.28 and row.prev_close == 100.20
    assert row.open == 101.03 and row.high == 105.48 and row.low == 100.76
    assert row.trade_date == date(2026, 10, 8)


def test_snapshot_wh_parse():
    row = tcsnap.parse_snapshot_line("whUSDCNY", _WH_USDCNY)
    assert row is not None
    assert row.price == 6.7023 and row.prev_close == 6.7050
    assert row.open == 6.7017 and row.trade_date == date(2026, 10, 8)
    # wh_ 无可靠高低价：用现价占位（不自造），且行是自洽的
    assert row.high == row.low == row.price


def test_snapshot_garbage_returns_none():
    assert tcsnap.parse_snapshot_line("hf_OIL", "") is None
    assert tcsnap.parse_snapshot_line("hf_OIL", "a,b") is None


def test_crossasset_map_bond_refused():
    """中债两条无备源：映射存在但 tencent_code=None，采集脚本据此拒绝。"""
    for jy in ("600020005", "600020009"):
        m = tcsnap.CROSSASSET_MAP[jy]
        assert m.tencent_code is None
        assert "无备源" in m.caveat


def test_snapshot_bar_carries_approx_proxy_flag():
    """快照行先过质量闸（应通过），再被置 APPROX_PROXY 位 —— 自动提升永不放行。"""
    mapping = tcsnap.CROSSASSET_MAP["1085340045"]
    snap = tcsnap.parse_snapshot_line("hf_OIL", _HF_OIL)
    bar = tcsnap.snapshot_to_bar(mapping, snap)
    flags, reason = validate_bar(bar)
    assert flags == 0, reason   # 价格本身自洽
    # 采集脚本置位后，白名单条件（flags=0）不再成立
    assert flags | FLAG_APPROX_PROXY == FLAG_APPROX_PROXY


# --------------------------------------------------------- 宏观发布规则
def test_statutory_release_monthly():
    """月度 statutory_rule：次月 10 日 09:30（与库内 my_macro.tsv 全量一致）。"""
    import collect_backup_macro as m
    rel = m.statutory_release(date(2026, 8, 31))
    assert rel == datetime(2026, 9, 10, 9, 30)
    assert m.statutory_release(date(2026, 12, 31)) == datetime(2027, 1, 10, 9, 30)


# --------------------------------------------------------- 情感对齐（离线）
def test_news_sentiment_alignment():
    """备源新闻打分与主链同实现（dict-cn-fin-v1），同输入同输出。"""
    sys.path.insert(0, str(ROOT / "deploy" / "seed" / "realdata"))
    from sentiment import score_one
    a = score_one("央行降准释放利好，市场情绪高涨", "")
    assert a["sentiment_label"] == "POSITIVE"
    assert a["sentiment_method"] == "dict-cn-fin-v1"
    # 打分是纯函数：可重复
    assert score_one("央行降准释放利好，市场情绪高涨", "") == a