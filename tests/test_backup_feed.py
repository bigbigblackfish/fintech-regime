"""备源链路底座单测（docs/17 P0 验收：GBK / SSL / 567 / Bot 挑战 / 指数别名）。

不连网络、不连数据库：transport / clock / 子进程全部可注入。
"""
import sys
import urllib.error
from datetime import date, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.backup_feed import http as bf_http  # noqa: E402
from core.backup_feed.base import AssetSpec, plan_symbol_gaps  # noqa: E402
from core.backup_feed.http import BotChallenge, HttpClient, HttpError  # noqa: E402
from core.backup_feed.normalize import (  # noqa: E402
    SymbolError,
    to_std_symbol,
    to_tencent_code,
)
from core.backup_feed.quality import validate_bar  # noqa: E402
from core.backup_feed.ratelimit import (  # noqa: E402
    CLOSED,
    HALF_OPEN,
    OPEN,
    CircuitBreaker,
    is_rate_limit_signal,
)
from core.backup_feed.registry import AllSourcesFailed, SourceRouter  # noqa: E402
from core.backup_feed.tencent import TencentKlineSource  # noqa: E402


# ---------------------------------------------------------------- normalize
def test_std_symbol_roundtrip_and_alias():
    # 腾讯/新浪前缀式
    assert to_std_symbol("sz000001") == "000001.SZ"
    assert to_std_symbol("sh600519") == "600519.SH"
    assert to_std_symbol("s_sh000001") == "000001.SH"
    # 库内标准式
    assert to_std_symbol("600036.SH") == "600036.SH"
    # 东财 secid 式：1=沪 0=深
    assert to_std_symbol("1.600519") == "600519.SH"
    assert to_std_symbol("0.000001") == "000001.SZ"
    # ★ 指数别名表：沪深300/中证500 的深所镜像必须收敛到沪所主代码，
    #   否则同一标的双份行会污染横截面因子（docs/17 §3.5）
    assert to_std_symbol("sz399300") == "000300.SH"
    assert to_std_symbol("399905.SZ") == "000905.SH"
    # 深证成指是真实存在的深所指数，不得误伤
    assert to_std_symbol("sz399001") == "399001.SZ"
    assert to_tencent_code("000001.SZ") == "sz000001"
    try:
        to_std_symbol("hk00700")
        raise AssertionError("应拒绝未支持的代码格式")
    except SymbolError:
        pass


# --------------------------------------------------------------------- http
def _client_with(transport, **kw):
    return HttpClient(transport=transport, **kw)


def test_http_gbk_decode():
    """场景一：qt.gtimg.cn / hq.sinajs.cn 是 GBK，混用 UTF-8 会乱码。"""
    payload = "平安银行".encode("gbk")

    def transport(url, headers, timeout, ctx):
        return payload

    client = _client_with(transport)
    assert client.get_text("https://qt.gtimg.cn/q=sz000001", encoding="gbk") == "平安银行"


def test_http_ssl_context_uses_certifi(monkeypatch):
    """场景二：Python 默认 CA 校验失败（docs/15 §1.2），必须用 certifi 建 context。"""
    import ssl

    import certifi

    captured = {}

    real_create = ssl.create_default_context

    def spy_create_default_context(**kw):
        captured.update(kw)
        return real_create(**kw)

    monkeypatch.setattr(bf_http.ssl, "create_default_context",
                        spy_create_default_context)
    bf_http._ssl_context()
    assert captured.get("cafile") == certifi.where()


def test_http_error_status_mapping():
    """HTTPError 带状态码；URLError 类断连归为 status=0（东财限流表现）。"""

    def transport(url, headers, timeout, ctx):
        raise urllib.error.HTTPError(url, 567, "rate limited", {}, None)  # type: ignore[arg-type]

    client = _client_with(transport)
    try:
        client.get_json("https://reportapi.eastmoney.com/x")
        raise AssertionError("应抛 HttpError")
    except HttpError as exc:
        assert exc.status == 567

    def dead(url, headers, timeout, ctx):
        raise ConnectionResetError("remote disconnected")

    client2 = _client_with(dead)
    try:
        client2.get_text("https://push2his.eastmoney.com/x")
        raise AssertionError("应抛 HttpError")
    except HttpError as exc:
        assert exc.status == 0


def test_http_fetch_binary_bot_challenge(monkeypatch):
    """场景四：pdf.dfcfw.com 机器人挑战——HTTP 200 但内容是 JS，必须抛异常不静默。"""

    class FakeRun:
        def __init__(self, stdout):
            self.stdout = stdout

    def fake_run(cmd, capture_output):
        return FakeRun(b"<script>challenge</script>")

    monkeypatch.setattr(bf_http.subprocess, "run", fake_run)
    client = _client_with(lambda *a: b"")
    try:
        client.fetch_binary("https://pdf.dfcfw.com/pdf/H3_x_1.pdf")
        raise AssertionError("应抛 BotChallenge")
    except BotChallenge:
        pass

    def fake_run_ok(cmd, capture_output):
        return FakeRun(b"%PDF-1.6 rest of file")

    monkeypatch.setattr(bf_http.subprocess, "run", fake_run_ok)
    assert client.fetch_binary("https://pdf.dfcfw.com/pdf/H3_x_1.pdf").startswith(b"%PDF")


# ---------------------------------------------------------------- ratelimit
def test_circuit_breaker_567_opens_and_skips_same_source():
    """场景三：567 是限流信号 → OPEN；OPEN 下不重试同源；冷却期满 HALF_OPEN 放行试探。"""
    assert is_rate_limit_signal(567)
    assert is_rate_limit_signal(0)
    assert not is_rate_limit_signal(403)  # 403 是请求头问题，修头不切源

    now = {"t": 0.0}
    breaker = CircuitBreaker(cooldown=60.0, clock=lambda: now["t"])

    breaker.note_http_error(HttpError("https://reportapi.eastmoney.com/x", 567, "rl"))
    assert breaker.state == OPEN
    assert breaker.allow() is False  # OPEN 期间拒绝同源

    now["t"] = 60.0
    assert breaker.allow() is True  # 冷却期满转 HALF_OPEN 放试探
    assert breaker.state == HALF_OPEN
    breaker.record_success()  # 试探成功 → CLOSED
    assert breaker.state == CLOSED

    breaker.note_http_error(HttpError("https://push2his.eastmoney.com/x", 0, "reset"))
    assert breaker.state == OPEN
    now["t"] = 30.0
    assert breaker.allow() is False


# ------------------------------------------------------------------ quality
def test_quality_gate_rejects_bad_rows():
    good = {"trade_date": "2026-10-08", "open": "11.57", "high": "11.87",
            "low": "11.54", "close": "11.78", "volume": 1481686,
            "available_at": "2026-10-08 15:00:00"}
    flags, _reason = validate_bar(good)
    assert flags == 0

    # 缺价 / 非正数 → bit0
    flags, reason = validate_bar({**good, "close": "0"})
    assert flags & 1 and "close" in reason
    flags, reason = validate_bar({**good, "open": None})
    assert flags & 1

    # 高低开收不自洽 → bit2（HTTP 200 但数据错误，必须挡住）
    flags, _reason = validate_bar({**good, "high": "11.60", "low": "11.54", "close": "11.78"})
    assert flags & 4

    # available_at 早于交易日 → bit3（PIT 不成立，拒收）
    flags, _reason = validate_bar({**good, "available_at": "2026-10-07 15:00:00"})
    assert flags & 8

    # trade_date 缺失 → 直接缺价
    flags, _reason = validate_bar({k: v for k, v in good.items() if k != "trade_date"})
    assert flags & 1


# ------------------------------------------------------------------ tencent
def test_tencent_kline_row_order_and_volume_unit():
    """腾讯行序是 [日期, 开, 收, 高, 低, 量(手)]——收在第二位，量要 ×100 换股。"""

    def transport(url, headers, timeout, ctx):
        assert "param=sz000001,day,,," in url
        assert url.endswith(",")  # 尾参留空 = 不复权，与主链路 raw 口径一致
        return (
            b'{"code":0,"data":{"sz000001":{"day":['
            b'["2026-09-30","11.360","11.570","11.650","11.330","1045357.000"],'
            b'["2026-10-08","11.570","11.780","11.870","11.540","1481686.000"]],'
            b'"qt":{"sz000001":["51","\\u5e73\\u5b89\\u94f6\\u884c","000001",'
            b'"11.78/1481686/1743402510"]}}}}'
        )

    src = TencentKlineSource(client=_client_with(transport))
    spec = AssetSpec(symbol="000001.SZ", asset_type="EQUITY",
                     start=date(2026, 10, 1), end=date(2026, 10, 8))
    rows = src.fetch(spec)

    assert [r["trade_date"] for r in rows] == [date(2026, 10, 8)]
    row = rows[0]
    # 收在第二位（11.780），不是 high
    assert row["open"] == 11.57 and row["close"] == 11.78
    assert row["high"] == 11.87 and row["low"] == 11.54
    # 手 → 股（主表口径 2026-09-30 为 104535745 股）
    assert row["volume"] == 148168600
    # qt 快照斜杠字段反推当日成交额（收盘一致才采信）
    assert row["amount"] == 1743402510.0


def test_tencent_qfqday_fallback_and_bad_amount(monkeypatch):
    """个股复权序列叫 qfqday，指数/债券叫 day：必须按序回退；
    快照收盘与 K 线末日收盘不一致时成交额宁缺毋错记 0。"""

    def transport(url, headers, timeout, ctx):
        return (
            b'{"data":{"sz000001":{"qfqday":['
            b'["2026-10-08","11.57","11.78","11.87","11.54","1481686"]],'
            b'"qt":{"sz000001":["x","y","000001","99.99/1/1"]}}}}'
        )

    src = TencentKlineSource(client=_client_with(transport))
    rows = src.fetch(AssetSpec(symbol="000001.SZ", asset_type="EQUITY",
                               start=date(2026, 10, 8), end=date(2026, 10, 8)))
    assert rows[0]["amount"] == 0.0  # 99.99 ≠ 11.78，不采信


def test_tencent_rejects_non_equity(monkeypatch):
    """P1 只覆盖 EQUITY；指数/跨资产口径未验证，路由表不开门。"""
    src = TencentKlineSource(client=_client_with(lambda *a: b"{}"))
    try:
        src.fetch(AssetSpec(symbol="000300.SH", asset_type="INDEX",
                            end=date(2026, 10, 8)))
        raise AssertionError("应拒绝 INDEX")
    except Exception as exc:
        assert "EQUITY" in str(exc)


# ------------------------------------------------------------------ router
class _StubSource:
    def __init__(self, key, behavior):
        self.key = key
        self.behavior = behavior

    def fetch(self, spec):
        return self.behavior(spec)


def test_router_skips_open_breaker_and_falls_through():
    """熔断 OPEN 的源直接跳过（不重试同源），落到下一备源。"""
    calls = []

    def tencent(spec):
        calls.append("tencent")
        raise HttpError("https://web.ifzq.gtimg.cn/x", 567, "rl")

    def sina(spec):
        calls.append("sina")
        return [{"trade_date": spec.end, "open": 1.0, "high": 2.0,
                 "low": 0.5, "close": 1.5, "volume": 100.0, "amount": 0.0}]

    router = SourceRouter.__new__(SourceRouter)
    router.client = None
    router.order = ("tencent", "sina")
    from core.backup_feed.ratelimit import CircuitBreaker
    router._sources = {"tencent": _StubSource("tencent", tencent),
                       "sina": _StubSource("sina", sina)}
    router._breakers = {"tencent": CircuitBreaker(), "sina": CircuitBreaker()}

    key, rows = router.fetch_bars(
        AssetSpec(symbol="000001.SZ", asset_type="EQUITY", end=date(2026, 10, 8)))
    assert key == "sina" and rows
    assert router.states()["tencent"] == OPEN  # 567 打开熔断，下次跳过

    # 再取一次：tencent 已 OPEN，直接打 sina
    calls.clear()
    router.fetch_bars(AssetSpec(symbol="000002.SZ", asset_type="EQUITY",
                                end=date(2026, 10, 8)))
    assert calls == ["sina"]


def test_router_all_sources_failed():
    def boom(spec):
        raise HttpError("https://x", 0, "down")

    router = SourceRouter.__new__(SourceRouter)
    router.client = None
    router.order = ("tencent", "sina")
    from core.backup_feed.ratelimit import CircuitBreaker
    router._sources = {"tencent": _StubSource("t", boom), "sina": _StubSource("s", boom)}
    router._breakers = {"tencent": CircuitBreaker(), "sina": CircuitBreaker()}
    try:
        router.fetch_bars(AssetSpec(symbol="000001.SZ", asset_type="EQUITY",
                                    end=date(2026, 10, 8)))
        raise AssertionError("应抛 AllSourcesFailed")
    except AllSourcesFailed as exc:
        assert "tencent" in str(exc) and "sina" in str(exc)


# --------------------------------------------------------------------- gaps
def test_plan_symbol_gaps_uses_symbol_watermark_not_all():
    """缺口下界按「标的自己的最新交易日」收窄；ALL 水位会把缺口算成零。"""
    trading = [date(2026, 9, 29), date(2026, 9, 30), date(2026, 10, 8)]
    symbols = ["000001.SZ", "600519.SH"]
    per_symbol_latest = {"000001.SZ": date(2026, 9, 30), "600519.SH": None}
    gaps = plan_symbol_gaps(symbols, per_symbol_latest, trading,
                            start=date(2026, 9, 29), end=date(2026, 10, 8))
    # 平安银行停在 09-30 → 只缺 10-08
    assert gaps["000001.SZ"] == [date(2026, 10, 8)]
    # 茅台主表无行 → 全区间都算缺口
    assert gaps["600519.SH"] == trading
    # start 之前的不进窗口
    gaps2 = plan_symbol_gaps(["600519.SH"], {"600519.SH": None}, trading,
                             start=date(2026, 10, 1), end=date(2026, 10, 8))
    assert gaps2["600519.SH"] == [date(2026, 10, 8)]