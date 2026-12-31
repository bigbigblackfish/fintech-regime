-- 已有库补丁：任务枚举增加 LITE_BOARD，并登记一屏上午/下午增量日程。
-- 新库若 06d 已含该枚举，本语句只是把枚举重写为同一集合。

ALTER TABLE ingestion_job
  MODIFY pipeline ENUM(
    'INCREMENTAL','FULL','MCP_CROSSASSET','MCP_CROSSASSET_BACKFILL','MCP_UNSTRUCT',
    'MCP_UNIVERSE','MCP_SW_INDEX','ETL_LOAD','QUALITY','WATERMARK_SYNC',
    'BACKUP_DAILY','LITE_BOARD','MCP_FUND_FLOW','MCP_MACRO','DAILY_REPORT','MCP_HEALTH'
  ) NOT NULL;

INSERT INTO ingestion_schedule
  (schedule_id, dataset, freq, run_at, depends_on, slo_lag_days, enabled, note)
VALUES
  ('sch_lite_board_am', 'ods.market_bar', 'DAILY', '08:10', NULL, 2, 1,
   '一屏公开序列上午增量：昨夜外盘与 FRED；不依赖主链'),
  ('sch_lite_board_pm', 'ods.market_bar', 'DAILY', '20:40', NULL, 1, 1,
   '一屏公开序列下午增量：境内收盘、快照、蛋卷与沪深300；不依赖 sch_market_bar')
ON DUPLICATE KEY UPDATE
  run_at = VALUES(run_at),
  depends_on = VALUES(depends_on),
  enabled = 1,
  note = VALUES(note);
