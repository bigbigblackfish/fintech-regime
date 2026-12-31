-- 业务运行域（B）按日事件索引。短字段进 MySQL；明细正文可选进 MinIO logs/。
-- 合规 audit_log 不混入本表。fail-open：写失败不阻断主链。
-- domain 取值：ingestion / gyzq / feature / alert / web / system

CREATE TABLE IF NOT EXISTS ingestion_update_log_event (
  id          BIGINT       NOT NULL AUTO_INCREMENT,
  log_date    DATE         NOT NULL COMMENT 'Asia/Shanghai 自然日',
  domain      VARCHAR(32)  NOT NULL DEFAULT 'ingestion',
  trace_id    VARCHAR(64)  NOT NULL COMMENT '作业或用户动作关联 ID',
  seq         INT          NOT NULL,
  ts          DATETIME(3)  NOT NULL COMMENT '事件时刻（与现网 NOW 一致）',
  level       ENUM('DEBUG','INFO','WARN','ERROR') NOT NULL,
  phase       VARCHAR(32)  NOT NULL,
  source      VARCHAR(64)  NULL,
  actor       VARCHAR(64)  NULL,
  message     VARCHAR(300) NOT NULL,
  detail_ref  VARCHAR(512) NULL COMMENT 'MinIO 对象键或空',
  batch_id    VARCHAR(40)  NULL,
  PRIMARY KEY (id),
  UNIQUE KEY uk_trace_seq (trace_id, seq),
  KEY ix_date_domain (log_date, domain),
  KEY ix_trace (trace_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='业务运行域事件（含接入/主办方/特征等）';

CREATE TABLE IF NOT EXISTS ingestion_update_log_day (
  log_date     DATE         NOT NULL,
  domain       VARCHAR(32)  NOT NULL DEFAULT 'ingestion',
  trace_id     VARCHAR(64)  NOT NULL,
  pipeline     VARCHAR(48)  NULL,
  schedule_id  VARCHAR(48)  NULL,
  actor        VARCHAR(64)  NULL,
  status       VARCHAR(16)  NULL COMMENT 'RUNNING/SUCCEEDED/FAILED/CANCELLED 等',
  event_count  INT          NOT NULL DEFAULT 0,
  error_count  INT          NOT NULL DEFAULT 0,
  first_ts     DATETIME(3)  NULL,
  last_ts      DATETIME(3)  NULL,
  summary      VARCHAR(500) NULL,
  PRIMARY KEY (log_date, domain, trace_id),
  KEY ix_day_domain (log_date, domain)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='业务运行域按日+trace 汇总';
