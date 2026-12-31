"""run_log 字段校验与截断；fail-open 不抛给调用方。"""
import sys
from pathlib import Path
from unittest.mock import MagicMock, patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core import run_log


def test_clip_message():
    short = "ok"
    assert run_log._clip(short) == "ok"
    long = "x" * 400
    clipped = run_log._clip(long)
    assert len(clipped) <= run_log._MSG_MAX
    assert clipped.endswith("…")


def test_validate_rejects_bad_level():
    try:
        run_log._validate("ingestion", "FATAL", "fetch", "job-12345678")
        assert False, "should raise"
    except ValueError as exc:
        assert "level" in str(exc)


def test_validate_rejects_bad_domain():
    try:
        run_log._validate("audit", "INFO", "fetch", "job-12345678")
        assert False, "should raise"
    except ValueError as exc:
        assert "domain" in str(exc)


def test_emit_fail_open_on_connect_error():
    with patch.object(run_log, "_connect", side_effect=RuntimeError("down")):
        seq = run_log.emit(
            "ingestion", "INFO", "claim", "认领作业",
            trace_id="20261029-test0001",
            write_minio=False,
        )
    assert seq is None


def test_emit_writes_event_when_mysql_ok():
    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur
    cur.fetchone.return_value = (0,)

    with patch.object(run_log, "_connect", return_value=conn):
        with patch.object(run_log, "_minio_put_event", return_value=None):
            seq = run_log.emit(
                "ingestion",
                "INFO",
                "fetch",
                "warehouse 1/2",
                trace_id="20261029-test0002",
                actor="runner",
                pipeline="MCP_UNIVERSE",
                write_minio=False,
            )
    assert seq == 1
    assert cur.execute.call_count >= 2
    conn.commit.assert_called()


def test_detail_object_key_is_per_event():
    from datetime import date

    key = run_log._detail_object_key(date(2026, 10, 30), "ingestion", "job-abc", 3)
    assert key == "logs/2026-10-30/ingestion/job-abc/000003.json"


def test_minio_put_does_not_get_existing():
    client = MagicMock()
    client.bucket_exists.return_value = True
    with patch.dict("os.environ", {"MINIO_USER": "u", "MINIO_PASSWORD": "p", "MINIO_ENDPOINT": "minio:9000"}):
        with patch("minio.Minio", return_value=client):
            out = run_log._minio_put_event("logs/2026-10-30/ingestion/t/000001.json", '{"ok":1}')
    assert out.endswith("000001.json")
    client.get_object.assert_not_called()
    client.put_object.assert_called_once()


def test_reap_orphan_running_jobs():
    from core import ingestion as ing

    conn = MagicMock()
    cur = MagicMock()
    conn.cursor.return_value.__enter__.return_value = cur
    cur.fetchall.return_value = [
        ("20261030-orphan01", "MCP_UNIVERSE", "sch_market_bar", "runner"),
    ]
    with patch("core.run_log.emit") as emit:
        ids = ing.reap_orphan_running_jobs(conn, operator="runner")
    assert ids == ["20261030-orphan01"]
    assert emit.call_args.args[2] == "orphan"
    conn.commit.assert_called()
