-- 增量更新机制：水位表 + 更新批次 + 批次明细
-- 设计目标：可重跑（幂等）、可增量（按水位续采）、可回滚（按批次撤销）。
CREATE TABLE IF NOT EXISTS ingestion_watermark (
  dataset        VARCHAR(64)  NOT NULL,
  target         VARCHAR(128) NOT NULL COMMENT '具体标的/指标/表',
  last_period_end DATE        NULL COMMENT '已成功入库的最新业务日期',
  last_batch_id  VARCHAR(40)  NULL,
  last_run_at    DATETIME     NULL,
  row_count      BIGINT       NOT NULL DEFAULT 0,
  status         ENUM('OK','STALE','FAILED','EMPTY_BY_DESIGN') NOT NULL DEFAULT 'OK',
  note           VARCHAR(255) NULL,
  PRIMARY KEY (dataset, target)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='各数据集采集水位';

CREATE TABLE IF NOT EXISTS ingestion_batch (
  batch_id     VARCHAR(40) NOT NULL PRIMARY KEY,
  started_at   DATETIME    NOT NULL,
  finished_at  DATETIME    NULL,
  mode         ENUM('FULL','INCREMENTAL','ROLLBACK','DRY_RUN') NOT NULL,
  status       ENUM('RUNNING','SUCCEEDED','FAILED','ROLLED_BACK','PARTIAL') NOT NULL,
  operator     VARCHAR(64) NOT NULL,
  trigger_src  VARCHAR(64) NOT NULL COMMENT 'cron / manual / api',
  rows_in      BIGINT      NOT NULL DEFAULT 0,
  rows_written BIGINT      NOT NULL DEFAULT 0,
  rows_rejected BIGINT     NOT NULL DEFAULT 0,
  rows_rolled_back BIGINT  NOT NULL DEFAULT 0,
  target_date_from DATE    NULL,
  target_date_to   DATE    NULL,
  message      TEXT        NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='每次入库批次';

CREATE TABLE IF NOT EXISTS ingestion_batch_item (
  batch_id    VARCHAR(40) NOT NULL,
  dataset     VARCHAR(64) NOT NULL,
  target      VARCHAR(128) NOT NULL,
  rows_in     BIGINT NOT NULL DEFAULT 0,
  rows_written BIGINT NOT NULL DEFAULT 0,
  rows_rejected BIGINT NOT NULL DEFAULT 0,
  partitions_touched TEXT NULL COMMENT 'ClickHouse 受影响分区列表，供回滚',
  status      ENUM('OK','FAILED','SKIPPED') NOT NULL DEFAULT 'OK',
  message     VARCHAR(512) NULL,
  PRIMARY KEY (batch_id, dataset, target),
  KEY ix_item_ds (dataset)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='批次内每个数据集的处理明细（含受影响分区）';

-- 每日调度计划：把「更新机制」显式化，可被 cron 或调度器读取
CREATE TABLE IF NOT EXISTS ingestion_schedule (
  schedule_id  VARCHAR(48) NOT NULL PRIMARY KEY,
  dataset      VARCHAR(64) NOT NULL,
  freq         ENUM('HOURLY','DAILY','WEEKLY','MONTHLY') NOT NULL,
  run_at       VARCHAR(16) NOT NULL COMMENT 'cron 表达式或本地时刻',
  depends_on   VARCHAR(128) NULL COMMENT '上游批次完成标记',
  slo_lag_days INT NOT NULL DEFAULT 1 COMMENT '允许滞后天数，超过即触发时效性告警',
  enabled      TINYINT(1) NOT NULL DEFAULT 1,
  note         VARCHAR(255) NULL
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='增量更新调度计划';