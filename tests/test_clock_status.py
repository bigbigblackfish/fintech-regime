from datetime import datetime, timezone

from clock_status import classify_drift, snapshot  # noqa: E402 — PYTHONPATH=packages/core


def test_classify_ok_warn_critical():
    assert classify_drift(0) == "ok"
    assert classify_drift(29.9) == "ok"
    assert classify_drift(30) == "warn"
    assert classify_drift(299) == "warn"
    assert classify_drift(300) == "critical"
    assert classify_drift(None) == "unknown"


def test_snapshot_ok_and_actions():
    now = datetime(2026, 10, 30, 0, 0, 0, tzinfo=timezone.utc)
    body = snapshot(client_epoch=now.timestamp() + 1.0, mysql_epoch=now.timestamp(), now=now)
    assert body["status"] == "ok"
    assert body["server_shanghai"].startswith("2026-10-30T08:00:00")
    assert any("无需校时" in a for a in body["actions"])


def test_snapshot_critical_suggests_ps1():
    now = datetime(2026, 10, 30, 0, 0, 0, tzinfo=timezone.utc)
    # 浏览器快 1 小时 → 容器落后
    body = snapshot(client_epoch=now.timestamp() + 3600, now=now)
    assert body["status"] == "critical"
    assert body["drift"]["browser_minus_svc_sec"] == 3600.0
    assert any("sync-docker-clock.ps1" in a for a in body["actions"])
    assert any("w32tm" in a for a in body["actions"])
