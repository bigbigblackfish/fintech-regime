-- 任务一：公众号社媒通道，以及研报 / 公告 / 财报对象元数据。
-- 新闻表里 channel=research 的文本行不迁入 ods_document。

ALTER TABLE ods_news
  MODIFY channel ENUM('news','hot_topic','research','announcement','social')
  NOT NULL DEFAULT 'news' COMMENT '采集通道';

-- ingestion_job.pipeline 的枚举以 06d_ingestion_jobs.sql 为准，已包含 MCP_UNSTRUCT
-- 以及备链、全市场等取值。这里不再改写，避免把已有枚举收窄。

CREATE TABLE IF NOT EXISTS ods_document
(
    doc_id         VARCHAR(64)  NOT NULL COMMENT '来源 file-id，加类型前缀',
    doc_type       ENUM('REPORT','ANNOUNCEMENT','FILING') NOT NULL,
    title          VARCHAR(512) NOT NULL,
    excerpt        VARCHAR(1000) NULL COMMENT '供前端展示的文本摘录',
    symbol         VARCHAR(32)  NULL COMMENT '关联证券代码，可空',
    event_time     DATETIME(3)  NOT NULL COMMENT '文件时间',
    available_at   DATETIME(3)  NOT NULL COMMENT '可得时刻，取文件时间',
    bucket         VARCHAR(64)  NOT NULL,
    object_key     VARCHAR(255) NOT NULL,
    byte_size      INT UNSIGNED NOT NULL,
    content_type   VARCHAR(64)  NOT NULL,
    source_tool    VARCHAR(64)  NOT NULL,
    source_name    VARCHAR(128) NULL,
    source_file_id VARCHAR(64)  NOT NULL,
    data_class     ENUM('PUBLIC','INTERNAL','RESTRICTED') NOT NULL,
    ingested_at    DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (doc_id),
    KEY idx_type_time (doc_type, event_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
  COMMENT 'ODS：研报、公告、财报元数据，正文在 MinIO';

INSERT INTO ingestion_schedule
  (schedule_id, dataset, freq, run_at, depends_on, slo_lag_days, enabled, note)
VALUES
  ('sch_unstruct', 'ods_document', 'DAILY', '20:50', 'sch_news', 1, 1,
   '公众号社媒 + 研报/公告/财报 PDF；每日 20:50')
ON DUPLICATE KEY UPDATE
  note = VALUES(note),
  enabled = 1,
  run_at = VALUES(run_at);
