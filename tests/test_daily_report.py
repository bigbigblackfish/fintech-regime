"""日报归类和重点提示。不连接数据库。"""
import sys
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "packages"))

from core.daily_report import render_markdown, task1_report, task2_report  # noqa: E402


def test_task1_flags_stale_equity_and_feature_gap():
    report = task1_report(
        [{
            "dataset": "dws.daily_features",
            "target": "real-feat-v1",
            "status": "OK",
            "last_period_end": "2026-11-04",
            "last_run_at": "2026-11-05 18:00:00",
            "note": "",
        }],
        [{"asset_type": "EQUITY", "latest": "2026-11-04", "symbols": 100}],
        asof=date(2026, 11, 5),
        feature_day="2026-11-03",
        generated_at="2026-11-05 21:00:00",
    )
    text = "\n".join(report["alerts"])
    assert "EQUITY" in text
    assert "日频特征截止" in text
    body = render_markdown(report)
    assert "重点提示" in body
    assert "## 股票" in body
    assert "## 特征" in body
    assert "| 数据项 | 简要内容 | 业务日 | 更新时间 | 标的数量 | 来源 | 更新状态 | 更新说明 |" in body


def test_task1_source_column_keeps_codes_and_flags_stale_book():
    report = task1_report(
        [{
            "dataset": "ods.market_bar",
            "target": "EQUITY",
            "status": "OK",
            "last_period_end": "2026-11-04",
            "last_run_at": "2026-11-05 18:00:00",
            "note": "已追上。已覆盖应有日期 2026-11-02",
        }],
        [
            {"asset_type": "EQUITY", "source": "GANGTISE", "latest": "2026-11-04", "symbols": 10},
            {"asset_type": "EQUITY", "source": "WIND", "latest": "2026-11-03", "symbols": 8},
            {"asset_type": "EQUITY", "source": "SQLITE_QUOTATION", "latest": "2026-10-08", "symbols": 20},
            {"asset_type": "EQUITY", "source": "PUBLIC_TENCENT", "latest": "2026-11-05", "symbols": 1},
            {"asset_type": "BOND", "source": "JY_MACROINDUSTRYDATA", "latest": "2026-11-04", "symbols": 2},
        ],
        asof=date(2026, 11, 5),
        feature_day="2026-11-04",
    )
    rows = [row for section in report["sections"] for row in section["rows"]]
    watermark = next(row for row in rows if row["item"] == "ods.market_bar / EQUITY")
    assert watermark["source"] == "ods.market_bar"
    archive = next(row for row in rows if row["source"] == "SQLITE_QUOTATION")
    assert archive["status"] == "历史"
    assert "不纳入日常更新" in archive["note"]
    fallback = next(row for row in rows if row["source"] == "WIND")
    assert fallback["status"] == "降级"
    stock_sources = {row["source"] for row in report["sections"][0]["rows"]}
    assert "PUBLIC_TENCENT" not in stock_sources
    assert "GANGTISE" in stock_sources
    names = [section["name"] for section in report["sections"]]
    assert names == ["股票", "债券", "市场概况公开序列"]
    assert not any("SQLITE_QUOTATION" in item for item in report["alerts"])
    assert not any("WIND" in item and "落后" in item for item in report["alerts"])
    assert not any("GANGTISE" in item and "落后" in item for item in report["alerts"])


def test_task1_listed_equity_is_one_symbol_row():
    report = task1_report(
        [{
            "dataset": "ods.market_bar",
            "target": "HS300;STAR50",
            "status": "OK",
            "last_period_end": "2026-11-04",
            "last_run_at": "2026-11-05 06:49:47",
            "note": "沪深300与科创50成分并集的股票水位",
        }],
        [
            {"asset_type": "EQUITY", "source": "GANGTISE", "latest": "2026-11-04", "symbols": 3217},
            {"asset_type": "EQUITY", "source": "WIND", "latest": "2026-11-03", "symbols": 4911},
            {"asset_type": "EQUITY", "source": "SQLITE_QUOTATION", "latest": "2026-10-08", "symbols": 5522},
        ],
        asof=date(2026, 11, 5),
        feature_day="2026-11-04",
        coverage=[{
            "asset_type": "EQUITY",
            "total": 5900,
            "current": 5800,
            "inactive": 400,
            "latest": "2026-11-04",
            "ends": [("2026-11-04", 5800), ("2026-11-03", 100)],
        }],
    )
    stock = next(section for section in report["sections"] if section["name"] == "股票")
    assert [row["item"] for row in stock["rows"]] == ["股票日线"]
    assert stock["rows"][0]["symbols"] == "5900"
    assert stock["rows"][0]["source"] == "标的"
    assert stock["rows"][0]["status"] == "未完整"
    assert "未完成 100 只" in stock["rows"][0]["note"]
    text = "\n".join(report["alerts"])
    assert "上市交易 5900 只" in text
    assert "SQLITE" not in text
    assert "GANGTISE" not in text
    assert "HS300;STAR50" not in render_markdown(report)


def test_task1_known_empty_is_a_gap_not_a_failure():
    report = task1_report(
        [{
            "dataset": "ods_research_report",
            "target": "ALL",
            "status": "EMPTY_BY_DESIGN",
            "last_period_end": None,
            "last_run_at": None,
            "note": "尚未落盘",
        }],
        [{"asset_type": "EQUITY", "latest": "2026-11-05", "symbols": 10}],
        asof=date(2026, 11, 5),
        feature_day="2026-11-05",
    )
    assert any(item.startswith("缺口：") for item in report["alerts"])
    assert not any("水位失败" in item for item in report["alerts"])


def test_task2_highlights_only_inconsistent_models():
    report = task2_report(
        [
            {
                "model_id": "model.eq_hmm",
                "title": "高斯隐马尔可夫",
                "data_status": "已对齐",
                "result_as_of": "2026-11-04",
                "data_as_of": "2026-11-04",
                "computed_text": "已写入",
                "lag_note": "同一天",
                "schedule": "流水线结束时计算",
            },
            {
                "model_id": "model.eq_pelt",
                "title": "PELT 变点",
                "data_status": "数据新于计算",
                "result_as_of": "2026-10-09",
                "data_as_of": "2026-11-04",
                "computed_text": "停在旧日",
                "lag_note": "晚 26 天",
                "schedule": "不会自动计算",
            },
            {
                "model_id": "model.fx_ms",
                "title": "中间价两状态切换",
                "data_status": "现算",
                "result_as_of": "2026-11-05",
                "data_as_of": "2026-11-05",
                "computed_text": "打开时现算",
                "lag_note": "没有批处理时间差",
                "schedule": "无计算作业",
            },
        ],
        asof=date(2026, 11, 5),
        feature_day="2026-11-04",
        equity_day="2026-11-04",
    )
    joined = "\n".join(report["alerts"])
    assert "PELT 变点" in joined
    assert "高斯隐马尔可夫" not in joined
    assert "中间价" not in joined
    body = render_markdown(report)
    assert "重点提示" in body
    assert "| 资产 | 模型 | 模型编号 | 核对 | 计算写入 | 计算截止 | 依赖截止 | 依赖就绪 | 时间差 | 调度 |" in body
    assert "晚 26 天" in body
    assert "| 未就绪 |" in body
    assert body.count("| 就绪 |") >= 2
