"""
任务一 · MCP 场景与调度计划映射（应用代码，非 Agent 编排）。

ingestion_schedule.schedule_id → playbook scenario_code → pipeline 阶段。
Runner 只读 MySQL 计划表；本模块供文档化与 API 返回静态映射。
"""
from __future__ import annotations

# schedule_id → mcp_tool_playbook.scenario_code（无 MCP 的阶段为 None）
SCHEDULE_SCENARIO: dict[str, str | None] = {
    "sch_market_bar": "quote_daily_bars",
    "sch_macro": "macro_time_series",
    "sch_news": "news_sentiment",
    "sch_sentiment": "news_sentiment",
    "sch_fund_flow": "fund_flow_daily",
    "sch_daily_features": None,
    "sch_quality_probe": None,
    "sch_crossasset": "crossasset_macro_daily",
    "sch_unstruct": "unstruct_social_docs",
    "sch_regime": None,
    # 备链路无 MCP 场景（公开源采集），scenario 为 None
    "sch_backup_daily": None,
    # 一屏公开序列，无 MCP 场景
    "sch_lite_board_am": None,
    "sch_lite_board_pm": None,
    "sch_daily_report": None,
}

# ingestion_runner 投递的 pipeline 类型（与 ingestion_job.pipeline 一致）
SCHEDULE_PIPELINE: dict[str, str] = {
    "sch_market_bar": "MCP_UNIVERSE",
    "sch_macro": "MCP_MACRO",
    "sch_news": "INCREMENTAL",
    "sch_sentiment": "INCREMENTAL",
    "sch_fund_flow": "MCP_FUND_FLOW",
    "sch_daily_features": "ETL_LOAD",
    "sch_quality_probe": "QUALITY",
    "sch_crossasset": "MCP_CROSSASSET",
    "sch_unstruct": "MCP_UNSTRUCT",
    "sch_regime": "INCREMENTAL",
    "sch_backup_daily": "BACKUP_DAILY",
    "sch_lite_board_am": "LITE_BOARD",
    "sch_lite_board_pm": "LITE_BOARD",
    "sch_daily_report": "DAILY_REPORT",
    # MCP 链路健康检查（docs/35）：每日 11:00 保险触发，执行器 7 天节流。
    "sch_mcp_health": "MCP_HEALTH",
}


def schedule_bindings() -> list[dict[str, str | None]]:
    rows: list[dict[str, str | None]] = []
    for sid in sorted(SCHEDULE_SCENARIO.keys()):
        rows.append({
            "schedule_id": sid,
            "scenario_code": SCHEDULE_SCENARIO[sid],
            "pipeline": SCHEDULE_PIPELINE.get(sid, "INCREMENTAL"),
        })
    return rows
