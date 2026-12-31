"""模型目录、形态守卫、单资产切换和联合模型。不连接数据库。"""
import sys
from datetime import date, timedelta
from pathlib import Path

import numpy as np

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "packages"))
sys.path.insert(0, str(ROOT / "services" / "feature-svc"))

from core.allocation import allocation_accepts  # noqa: E402
from core.iam_catalog import INITIAL_GRANTS, lab_grant_pairs  # noqa: E402
from core.models.align import pair_agreement  # noqa: E402
from core.models.gates import patch_error, shape_refusal  # noqa: E402
from core.models.joint import fit_cross  # noqa: E402
from core.models.drive import DRIVES, build_drive  # noqa: E402
from core.models.registry import BY_ID, MODELS  # noqa: E402
from core.models.single import bond_switch, judge_hit_rate, judge_hmm, macro_switch  # noqa: E402
from service.model_runtime import evaluate  # noqa: E402


def test_shape_mismatch_is_empty(monkeypatch):
    monkeypatch.delenv("MYSQL_URL", raising=False)
    refused = shape_refusal("yield_spread", "price_return")
    assert refused["status"] == "NO_DATA"
    assert refused["sentence"] == ""
    body = evaluate("model.bond_ms", lambda *_args, **_kwargs: [], given_shape="price_return")
    assert body["status"] == "NO_DATA"
    assert body["sentence"] == ""


def test_enable_guard_blocks_unready_models():
    blocked = {"model_id": "model.cross_hmm", "enabled": 0, "code_ref": "packages/core/models/joint.py", "effectiveness_status": "blocked"}
    assert "不能启用" in patch_error(blocked, True, ["research"])
    missing = {**blocked, "effectiveness_status": "limited", "code_ref": ""}
    assert "没有实现位置" in patch_error(missing, True, None)
    ready = {**blocked, "effectiveness_status": "limited", "enabled": 0}
    assert patch_error(ready, True, ["state"]) == "发布版面只能是研究页。"
    assert patch_error(ready, True, ["research"]) is None


def test_bond_switch_keeps_negative_spreads():
    early = np.concatenate([np.full(40, 0.03), np.full(40, -0.04)])
    spreads = np.concatenate([[0.2], np.cumsum(early)])
    fitted = bond_switch(spreads)
    assert fitted is not None
    assert fitted["n"] == 80
    assert "牛" not in fitted["state"] and "熊" not in fitted["state"]


def test_macro_switch_needs_two_years():
    assert macro_switch(np.linspace(-1, 1, 18), min_n=24) is None
    fitted = macro_switch(np.concatenate([np.full(20, -1.0), np.full(16, 1.2)]), min_n=24)
    assert fitted is not None


def test_hit_rate_near_half_stays_limited():
    status, note = judge_hit_rate(0.51, 40)
    assert status == "limited"
    assert "接近一半" in note
    assert judge_hit_rate(0.72, 40)[0] == "effective"
    assert judge_hit_rate(None, 10)[0] == "unevaluated"


def test_joint_model_does_not_enter_allocation_and_avoids_bull_bear():
    assert allocation_accepts("hmm-gauss-diag-v2")
    assert allocation_accepts("hmm-cross-diag-v1") is False
    assert judge_hmm(1.60, 3.0, 400)[0] == "limited"
    assert judge_hmm(1.05, 8.0, 400)[0] == "effective"
    assert judge_hmm(None, None, 40)[0] == "blocked"
    rng = np.random.default_rng(3)
    blocks = [
        rng.normal([0.01, -0.008, 0.02, 0.01], 0.004, size=(70, 4)),
        rng.normal([-0.012, 0.01, -0.02, -0.015], 0.004, size=(70, 4)),
        rng.normal([0.006, 0.001, 0.004, 0.02], 0.004, size=(70, 4)),
    ]
    raw = np.vstack(blocks)
    start = date(2023, 1, 2)
    rows = []
    for i, values in enumerate(raw):
        rows.append((str(start + timedelta(days=i)), *map(float, values)))
    result = fit_cross(rows, min_overlap=120, min_train=80, step=50, n_iter=6)
    assert result["status"] == "OK"
    assert result["n_overlap"] == 210
    labels = {item["regime_label"] for item in result["daily"]}
    assert labels
    assert all("牛" not in label and "熊" not in label for label in labels)
    assert result["effectiveness_status"] in {"limited", "effective", "unevaluated"}


def test_alignment_rate_ignores_neutral_days():
    stats = pair_agreement([1, 0, -1, 1], [1, 1, 1, -1])
    assert stats["n"] == 3
    assert abs(stats["rate"] - (1 / 3)) < 1e-9


def test_catalog_seed_matches_sql_and_menu_grants():
    sql = (ROOT / "deploy/mysql/init/17_model_catalog.sql").read_text(encoding="utf-8")
    assert len(MODELS) == 16
    for row in MODELS:
        assert row["model_id"] in sql
        assert row["data_shape"] in {"price_return", "yield_spread", "monthly_index", "ratio", "cross_daily"}
    assert BY_ID["model.cross_hmm"]["enabled"] == 1
    assert BY_ID["model.cross_hmm"]["effectiveness_status"] == "effective"
    pairs = lab_grant_pairs(False, {"admin", "analyst"})
    assert ("intern", "research-models") not in pairs
    assert ("analyst", "research-cross") in pairs
    assert lab_grant_pairs(True, {"admin"}) == []
    intern = set(INITIAL_GRANTS["intern"])
    assert "research-models" not in intern
    assert "research-cross" not in intern


def _facts():
    day = {"as_of": "2026-11-04", "updated_at": "2026-11-05 17:40:00", "computed_at": "2026-11-05 17:40:00"}
    return {
        "bars": {
            "000300.SH": day,
            "000852.SH": day,
            "000016.SH": day,
            "JY:110253785": {"as_of": "2026-11-05", "updated_at": ""},
            "JY:600020005": day,
            "JY:600020009": day,
            "JY:1330025173": {"as_of": "2026-11-03", "updated_at": ""},
            "JY:1030120001": {"as_of": "2026-11-03", "updated_at": ""},
        },
        "macro": {"110166523": {"as_of": "2026-09-30", "updated_at": "2026-10-18 09:00:00"}},
        "breadth": day,
        "features": {"as_of": "2026-11-04", "updated_at": "2026-11-05 18:10:00"},
        "hmm": {
            "hmm-gauss-diag-v2": {"as_of": "2026-11-04", "computed_at": "2026-11-05 16:02:00"},
            "hmm-cross-diag-v1": {"as_of": "2026-10-29", "computed_at": "2026-10-30 11:00:00"},
        },
        "verdict": {
            "seed-baseline-v0": {"as_of": "2026-10-09", "computed_at": "2026-10-11 10:00:00"},
            "regime-rule-v1": {"as_of": "2026-11-04", "computed_at": "2026-11-05 16:02:00"},
        },
        "pelt": {"as_of": "2026-10-09", "computed_at": "2026-10-11 10:00:00"},
        "factor": {"as_of": "2026-10-08", "computed_at": "2026-10-11 10:00:00"},
        "watermarks": {
            "ods.market_bar": {"status": "OK", "last_period_end": "2026-11-04", "last_run_at": "2026-11-05 17:31:00"},
        },
    }


def test_every_model_has_a_drive_and_dates_compare():
    assert set(DRIVES) == {row["model_id"] for row in MODELS}
    schedules = [{"schedule_id": "sch_market_bar", "freq": "DAILY", "run_at": "17:30", "enabled": 1, "note": "收盘后"}]
    facts = _facts()
    hmm = build_drive("model.eq_hmm", facts, schedules)
    assert hmm["data_status"] == "已对齐"
    assert hmm["result_as_of"] == "2026-11-04"
    assert "卡在" not in hmm["data_text"]
    assert "卡在" not in hmm["data_text"]
    assert "17:30" in hmm["schedule"]
    assert "流水线结束时计算" in hmm["schedule"]
    pelt = build_drive("model.eq_pelt", facts, schedules)
    assert pelt["data_status"] == "数据新于计算"
    assert "晚 26 天" in pelt["lag_note"]
    assert "流水线结束时计算这个模型" in pelt["schedule"]
    assert "不会因此自动计算" not in pelt["schedule"]
    macro = build_drive("model.macro_pmi_rule", facts, [])
    assert macro["data_status"] == "现算"
    assert macro["result_as_of"] == "2026-09-30"
    assert "不存在批处理时间差" in macro["lag_note"]
    assert "不在当前调度表" in macro["schedule"]
    baseline = build_drive("model.eq_baseline", facts, [])
    assert baseline["data_status"] == "已对齐"
    assert baseline["result_as_of"] == "2026-11-04"
    assert "流水线末尾补算" in baseline["schedule"]
    assert "不会因此自动计算" not in baseline["schedule"]
    commodity = build_drive("model.cmd_ratio", facts, [])
    assert commodity["data_as_of"] == "2026-11-03"
    assert "伦敦金" in commodity["data_text"] or "LME 铜" in commodity["data_text"]


def test_short_overlap_does_not_fit():
    rows = [(f"2024-01-{i:02d}", 0.01, 0.01, 0.01, 0.01) for i in range(1, 28)]
    result = fit_cross(rows, min_overlap=250)
    assert result["status"] == "blocked"
    assert result["daily"] == []
