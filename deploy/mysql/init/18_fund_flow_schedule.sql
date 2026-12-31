-- 已有库补丁：任务枚举增加 MCP_FUND_FLOW，并登记个股资金流每日 20:45。
-- 枚举必须保留此前补丁已有的全部取值，漏掉会让旧作业无法再写入。

ALTER TABLE ingestion_job
  MODIFY pipeline ENUM(
    'INCREMENTAL','FULL','MCP_CROSSASSET','MCP_CROSSASSET_BACKFILL','MCP_UNSTRUCT',
    'MCP_UNIVERSE','MCP_SW_INDEX','ETL_LOAD','QUALITY','WATERMARK_SYNC',
    'BACKUP_DAILY','LITE_BOARD','MCP_FUND_FLOW','MCP_MACRO','DAILY_REPORT','MCP_HEALTH'
  ) NOT NULL;

INSERT INTO ingestion_schedule
  (schedule_id, dataset, freq, run_at, depends_on, slo_lag_days, enabled, note)
VALUES
  ('sch_fund_flow', 'ods_fund_flow_daily', 'DAILY', '20:45', 'sch_market_bar', 1, 1,
   'Gangtise fund_flow 增量：只补已跟踪代码，不扩到全市场')
ON DUPLICATE KEY UPDATE
  dataset = VALUES(dataset),
  freq = VALUES(freq),
  run_at = VALUES(run_at),
  depends_on = VALUES(depends_on),
  slo_lag_days = VALUES(slo_lag_days),
  enabled = 1,
  note = VALUES(note);
