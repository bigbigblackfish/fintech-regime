"""MCP 链路健康检查纯函数与聚合逻辑（docs/35）。不连库：conn 用轻量 stub。"""
import sys
from datetime import datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.mcp_health import (  # noqa: E402
    _p90,
    aggregate_health,
    classify_failure,
    grade_of,
    load_targets,
    load_throttle_days,
    needs_probe,
    sanitize_brief,
    score_of,
)

import json  # noqa: E402


# ---------- 配置加载 ----------

def _write_targets(tmp_path, body):
    file = tmp_path / "targets.json"
    file.write_text(json.dumps(body, ensure_ascii=False), encoding="utf-8")
    return file


def test_load_targets_skips_disabled(tmp_path):
    file = _write_targets(tmp_path, {
        "throttle_days": 7,
        "targets": [
            {"server_key": "http-service-JY", "probe_kind": "initialize"},
            {"server_key": "http-service-JY", "probe_kind": "tool_call", "enabled": False},
            {"probe_kind": "initialize"},  # 无 server_key 的坏行
        ],
    })
    targets = load_targets(file)
    assert len(targets) == 1
    assert targets[0]["server_key"] == "http-service-JY"


def test_load_throttle_days_default_on_bad_config(tmp_path):
    bad = tmp_path / "bad.json"
    bad.write_text("not-json", encoding="utf-8")
    assert load_throttle_days(bad) == 7
    assert load_throttle_days(_write_targets(tmp_path, {"throttle_days": 3})) == 3


# ---------- 脱敏与错误分类 ----------

def test_sanitize_brief_masks_sensitive():
    assert sanitize_brief(None) is None
    assert sanitize_brief("plain error") == "plain error"
    masked = sanitize_brief("Authorization: Bearer abc123")
    assert "[已脱敏]" in masked
    long = sanitize_brief("x" * 300)
    assert len(long) <= 120 + len("…[已脱敏]") or len(long) == 120


def test_classify_failure_matrix():
    assert classify_failure(None, "ConnectError", "[SSL: UNEXPECTED_EOF_WHILE_READING]") == "SSL_FAIL"
    assert classify_failure(None, "httpx.ReadTimeout", "timed out") == "TIMEOUT"
    assert classify_failure(429, None, None) == "RATE_LIMIT"
    assert classify_failure(403, None, None) == "AUTH_FAIL"
    assert classify_failure(500, "HTTPStatus", "HTTP 500") == "ERROR"
    assert classify_failure(200, "RuntimeError", "别的错误") == "ERROR"


# ---------- 健康分 ----------

def test_score_of_latency_bounds():
    full = score_of(1.0, 2000)          # p90=2s → 延迟满
    assert full == 1.0
    zero_latency = score_of(1.0, 15000)  # p90=15s → 延迟零
    assert abs(zero_latency - 0.6) < 1e-9
    no_latency = score_of(1.0, None)     # 无成功样本延迟
    assert abs(no_latency - 0.6) < 1e-9
    mid = score_of(0.5, 8500)            # 0.5×0.6 + 0.4×0.5
    assert abs(mid - (0.3 + 0.2)) < 1e-9


def test_grade_of_boundaries():
    assert grade_of(0.85) == "A"
    assert grade_of(0.849) == "B"
    assert grade_of(0.70) == "B"
    assert grade_of(0.699) == "C"
    assert grade_of(0.50) == "C"
    assert grade_of(0.499) == "D"


def test_p90_samples():
    assert _p90([]) is None
    assert _p90([100]) == 100
    values = list(range(100, 1001, 100))
    assert _p90(values) == 900


# ---------- 节流与聚合（stub conn） ----------

class _Cursor:
    def __init__(self, rows):
        self._rows = rows
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def execute(self, sql, params=None):
        self.executed.append((sql, params))

    def fetchall(self):
        return self._rows

    def fetchone(self):
        return self._rows[0] if self._rows else None


class _Conn:
    def __init__(self, rows):
        self._rows = rows

    def cursor(self):
        return _Cursor(self._rows)


def test_needs_probe_throttle_window():
    now = datetime(2026, 12, 8, 12, 0, 0)
    fresh = _Conn([(now - timedelta(days=1),)])
    assert needs_probe(fresh, "srv", 7, now=now) is False
    stale = _Conn([(now - timedelta(days=8),)])
    assert needs_probe(stale, "srv", 7, now=now) is True
    never = _Conn([])
    assert needs_probe(never, "srv", 7, now=now) is True


def test_aggregate_health_groups_and_scores():
    now = datetime(2026, 12, 8, 12, 0, 0)
    rows = [
        ("srv-a", "initialize", "OK", 1000, now - timedelta(days=1), None),
        ("srv-a", "initialize", "OK", 3000, now - timedelta(days=8), None),
        ("srv-a", "initialize", "SSL_FAIL", 500, now - timedelta(days=15), "EOF"),
        ("srv-b", "initialize", "OK", 2000, now - timedelta(days=2), None),
    ]
    out = aggregate_health(_Conn(rows))
    assert [r["server_key"] for r in out] == ["srv-a", "srv-b"]
    a = out[0]
    assert a["samples"] == 3
    assert abs(a["success_rate"] - round(2 / 3, 4)) < 1e-9
    assert a["p90_ms"] == 3000
    assert a["grade"] in {"A", "B", "C", "D"}
    assert a["last_status"] == "OK"
    b = out[1]
    assert b["success_rate"] == 1.0
    assert b["grade"] == "A"  # p90=2s 延迟满
    assert b["last_error_brief"] is None


def test_aggregate_health_empty_returns_no_rows():
    assert aggregate_health(_Conn([])) == []
