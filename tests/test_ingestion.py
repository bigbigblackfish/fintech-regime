"""ingestion 元数据模块单元测试（不依赖 Docker）。"""
import re
from pathlib import Path

import pytest

from ingestion import _PIPELINE, enqueue_job  # noqa: E402 — PYTHONPATH=packages/core in CI

_ENUM_SQL = (
    "deploy/mysql/init/06d_ingestion_jobs.sql",
    "deploy/mysql/init/13_lite_board_pipeline_enum.sql",
    "deploy/mysql/init/18_fund_flow_schedule.sql",
    "deploy/mysql/init/19_macro_pipeline_enum.sql",
    "deploy/mysql/init/20_daily_report.sql",
)


class _FakeCursor:
    def __init__(self):
        self.last_sql = ""
        self.rowcount = 1

    def execute(self, sql, args=None):
        self.last_sql = sql
        self.args = args

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class _FakeConn:
    def __init__(self):
        self.commits = 0
        self.cur = _FakeCursor()

    def cursor(self):
        return self.cur

    def commit(self):
        self.commits += 1

    def begin(self):
        pass

    def rollback(self):
        pass


def test_job_pipeline_enum_matches_code():
    """建表和补丁里的枚举必须与代码白名单一致，否则手工触发会 1265、页面显示未能入队。"""
    root = Path(__file__).resolve().parents[1]
    for rel in _ENUM_SQL:
        text = (root / rel).read_text(encoding="utf-8")
        match = re.search(r"ENUM\((.*?)\)", text, re.S)
        assert match, rel
        vals = set(re.findall(r"'([^']+)'", match.group(1)))
        assert vals == set(_PIPELINE), rel


def test_enqueue_rejects_bad_pipeline():
    conn = _FakeConn()
    with pytest.raises(ValueError, match="pipeline"):
        enqueue_job(conn, pipeline="NOPE", operator="t", trigger_src="test")


def test_enqueue_accepts_lite_board():
    conn = _FakeConn()
    jid = enqueue_job(conn, pipeline="LITE_BOARD", operator="pytest", trigger_src="test",
                      schedule_id="sch_lite_board_pm")
    assert jid
    assert conn.cur.args[2] == "LITE_BOARD"


def test_enqueue_accepts_incremental():
    conn = _FakeConn()
    jid = enqueue_job(conn, pipeline="INCREMENTAL", operator="pytest", trigger_src="test")
    assert "-" in jid
    assert conn.commits == 1
    assert "INSERT INTO ingestion_job" in conn.cur.last_sql
