"""三支 .CSI 指数腾讯取数与影子行组装。夹具不访问外网。"""
import sys
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))

from core.backup_feed.csi_index import CSI_INDEX, fetch_csi_kline  # noqa: E402

# 腾讯 day 行序：[日期, 开, 收, 高, 低, 量(手)]
_KLINE_PAYLOAD = {
    "code": 0,
    "data": {
        "sh000922": {
            "qfqday": [
                ["2026-12-17", "5566.530", "5533.970", "5599.900", "5532.310", "47240608"],
                ["2026-12-18", "5526.950", "5565.110", "5579.440", "5513.840", "45725233"],
                ["2026-12-21", "5555.12", "5525.42", "5572.21", "5518.76", "33788727"],
            ],
            "qt": {"sh000922": ["5525.42/33788727/332188000000"]},
        },
    },
}


class _FakeClient:
    def __init__(self, payload):
        self.payload = payload
        self.urls = []

    def get_json(self, url):
        self.urls.append(url)
        return self.payload


def test_csi_index_whitelist_is_exactly_three():
    assert [(c, s) for c, s, _ in CSI_INDEX] == [
        ("sh000922", "000922.CSI"),
        ("sh000919", "000919.CSI"),
        ("sh000998", "000998.CSI"),
    ]


def test_fetch_csi_kline_volume_x100_and_amount_only_last_day():
    client = _FakeClient(_KLINE_PAYLOAD)
    rows = fetch_csi_kline(client, "sh000922", date(2026, 12, 17), date(2026, 12, 21))
    assert [r["trade_date"] for r in rows] == [
        date(2026, 12, 17), date(2026, 12, 18), date(2026, 12, 21),
    ]
    # 手 → 股：47,240,608 手 × 100
    assert rows[0]["volume"] == 4724060800
    assert rows[0]["open"] == 5566.53 and rows[0]["close"] == 5533.97
    assert rows[0]["high"] == 5599.90 and rows[0]["low"] == 5532.31
    # 成交额仅区间末日可反推，历史日为 0
    assert rows[0]["amount"] == 0.0
    assert rows[2]["amount"] == 332188000000.0


def test_fetch_csi_kline_filters_window():
    client = _FakeClient(_KLINE_PAYLOAD)
    rows = fetch_csi_kline(client, "sh000922", date(2026, 12, 18), date(2026, 12, 18))
    assert [r["trade_date"] for r in rows] == [date(2026, 12, 18)]


def test_fetch_csi_kline_refuses_missing_code():
    class _Empty:
        def get_json(self, url):
            return {"data": {}}

    try:
        fetch_csi_kline(_Empty(), "sh000922", date(2026, 12, 18), date(2026, 12, 18))
    except ValueError as exc:
        assert "sh000922" in str(exc)
    else:
        raise AssertionError("缺代码应报错，不静默")


def test_fetch_csi_kline_request_is_day_form():
    client = _FakeClient(_KLINE_PAYLOAD)
    fetch_csi_kline(client, "sh000922", date(2026, 12, 17), date(2026, 12, 21))
    url = client.urls[0]
    assert "param=sh000922,day,,," in url
    assert url.endswith(",")
