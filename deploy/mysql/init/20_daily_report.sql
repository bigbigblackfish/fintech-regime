-- 已有库补丁：每晚 21:00 生成任务一、任务二日报。
-- 枚举必须保留此前全部取值，新值加在末尾。

ALTER TABLE ingestion_job
  MODIFY pipeline ENUM(
    'INCREMENTAL','FULL','MCP_CROSSASSET','MCP_CROSSASSET_BACKFILL','MCP_UNSTRUCT',
    'MCP_UNIVERSE','MCP_SW_INDEX','ETL_LOAD','QUALITY','WATERMARK_SYNC',
    'BACKUP_DAILY','LITE_BOARD','MCP_FUND_FLOW','MCP_MACRO','DAILY_REPORT','MCP_HEALTH'
  ) NOT NULL;

INSERT INTO ingestion_schedule
  (schedule_id, dataset, freq, run_at, depends_on, slo_lag_days, enabled, note)
VALUES
  ('sch_daily_report', 'reports.daily', 'DAILY', '21:00', NULL, 1, 1,
   '每晚生成任务一数据底座分类更新报告，以及任务二模型与依赖数据的核对报告')
ON DUPLICATE KEY UPDATE
  dataset = VALUES(dataset),
  freq = VALUES(freq),
  run_at = VALUES(run_at),
  depends_on = VALUES(depends_on),
  slo_lag_days = VALUES(slo_lag_days),
  enabled = 1,
  note = VALUES(note);
