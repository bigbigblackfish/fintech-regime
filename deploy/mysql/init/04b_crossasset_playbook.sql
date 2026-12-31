-- 跨资产日频（债/商品/汇）取数场景 —— 与 collect_mcp_crossasset + source_availability_probe 对齐
INSERT INTO mcp_tool_playbook (
  scenario_code, scenario, primary_tool, fallback_tool, output_target, workflow, gotchas, row_scale
) VALUES (
  'crossasset_macro_daily',
  '跨资产日频（汇率/黄金/原油/铜/国债收益率）经 JY 宏观指标代码',
  'mcp__http-service-JY__MacroIndustryData',
  NULL,
  'ods.market_bar',
  '固定目标见 configs/crossasset_targets.json（6 指标）→ collect_mcp_crossasset 解析 table_markdown 落盘 raw/crossasset/ → verify → etl_transform 合并 ch_market_bar → load_real_data；计划 sch_crossasset 18:00 投递 MCP_CROSSASSET 流水线',
  '★ MacroIndustryData 仅接受 query 自然语言；110096210 已排除（口径异常）；布伦特源端整段重复须去重；无数据禁止插值',
  '6 指标序列（待 MCP 落盘实计量）'
) ON DUPLICATE KEY UPDATE
  scenario=VALUES(scenario), primary_tool=VALUES(primary_tool), workflow=VALUES(workflow),
  gotchas=VALUES(gotchas), row_scale=VALUES(row_scale);
