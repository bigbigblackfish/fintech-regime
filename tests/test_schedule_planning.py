"""调度时长预估与冲突检测（纯函数，不依赖 Docker）。"""
from schedule_planning import (
    detect_conflicts,
    estimate_for_schedules,
    format_duration,
    parse_clock_minutes,
    validate_run_at,
)


def test_parse_and_format():
    assert parse_clock_minutes("17:30") == 17 * 60 + 30
    assert parse_clock_minutes("每 30 分钟") is None
    assert format_duration(90) == "1 分 30 秒"
    assert validate_run_at("9:05") == "09:05"


def test_hard_conflict_overlap():
    items = estimate_for_schedules([
        {
            "schedule_id": "sch_a",
            "run_at": "17:30",
            "enabled": 1,
            "depends_on": None,
        },
        {
            "schedule_id": "sch_b",
            "run_at": "17:40",
            "enabled": 1,
            "depends_on": None,
        },
    ], {
        "sch_a": {"estimated_sec": 20 * 60, "source": "default", "samples": 0},
        "sch_b": {"estimated_sec": 10 * 60, "source": "default", "samples": 0},
    })
    conflicts = detect_conflicts(items)
    hard = [c for c in conflicts if c["severity"] == "hard"]
    assert len(hard) == 1
    assert {hard[0]["a"], hard[0]["b"]} == {"sch_a", "sch_b"}
    assert hard[0]["overlap_minutes"] > 0


def test_disabled_ignored_and_no_overlap():
    items = estimate_for_schedules([
        {"schedule_id": "sch_a", "run_at": "17:30", "enabled": 0, "depends_on": None},
        {"schedule_id": "sch_b", "run_at": "17:40", "enabled": 1, "depends_on": None},
        {"schedule_id": "sch_c", "run_at": "19:00", "enabled": 1, "depends_on": None},
    ], {
        "sch_a": {"estimated_sec": 3600, "source": "default", "samples": 0},
        "sch_b": {"estimated_sec": 300, "source": "default", "samples": 0},
        "sch_c": {"estimated_sec": 300, "source": "default", "samples": 0},
    })
    hard = [c for c in detect_conflicts(items) if c["severity"] == "hard"]
    assert hard == []


def test_depends_on_soft():
    items = estimate_for_schedules([
        {"schedule_id": "sch_up", "run_at": "18:00", "enabled": 1, "depends_on": None},
        {
            "schedule_id": "sch_down",
            "run_at": "18:05",
            "enabled": 1,
            "depends_on": "sch_up",
        },
    ], {
        "sch_up": {"estimated_sec": 20 * 60, "source": "default", "samples": 0},
        "sch_down": {"estimated_sec": 5 * 60, "source": "default", "samples": 0},
    })
    soft = [c for c in detect_conflicts(items) if c["severity"] == "soft"]
    assert any(c["a"] == "sch_up" and c["b"] == "sch_down" for c in soft)
