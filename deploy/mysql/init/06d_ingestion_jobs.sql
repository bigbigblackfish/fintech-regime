-- 手工/API 触发的任务队列（由 ingestion_runner 消费）
CREATE TABLE IF NOT EXISTS ingestion_job (
  job_id       VARCHAR(40)  NOT NULL PRIMARY KEY,
  schedule_id  VARCHAR(48)  NULL COMMENT '关联 ingestion_schedule，可为空表示临时任务',
  pipeline     ENUM('INCREMENTAL','FULL','MCP_CROSSASSET','MCP_CROSSASSET_BACKFILL','MCP_UNSTRUCT','MCP_UNIVERSE','MCP_SW_INDEX','ETL_LOAD','QUALITY','WATERMARK_SYNC','BACKUP_DAILY','LITE_BOARD','MCP_FUND_FLOW','MCP_MACRO','DAILY_REPORT','MCP_HEALTH') NOT NULL,
  status       ENUM('QUEUED','RUNNING','SUCCEEDED','FAILED','CANCELLED') NOT NULL DEFAULT 'QUEUED',
  created_at   DATETIME     NOT NULL,
  started_at   DATETIME     NULL,
  finished_at  DATETIME     NULL,
  operator     VARCHAR(64)  NOT NULL,
  trigger_src  VARCHAR(32)  NOT NULL COMMENT 'cron / manual / api / schedule',
  batch_id     VARCHAR(40)  NULL,
  message      TEXT         NULL,
  KEY ix_job_status (status, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='任务一数据处理作业队列';
