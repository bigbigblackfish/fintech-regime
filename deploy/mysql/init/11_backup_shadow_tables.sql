-- P2/P3 备用链路 MySQL 影子表（docs/17 §5.2 扩展，零侵入主表）。
-- 影子表是暂存区：不承担查询、不进前端、提升只经白名单步骤。
-- 脚本侧 deploy/seed/backup/*.py 会自行执行本文件保证幂等
-- （init 目录只在容器首次初始化执行，存量库靠脚本补建）。

-- 1) 宏观影子表（P2-D2）：列对齐 ods_macro_indicator，增加备源标注。
CREATE TABLE IF NOT EXISTS ods_macro_backup
(
    indicator_code      VARCHAR(32) NOT NULL,
    indicator_name      VARCHAR(255) NOT NULL,
    frequency           ENUM('D','W','M','Q') NOT NULL,
    unit                VARCHAR(32) NOT NULL,
    period_end          DATE NOT NULL,
    release_date        DATE NOT NULL COMMENT 'statutory_rule 口径（次月10日），docs/17 R7',
    release_date_source ENUM('mcp','statutory_rule','unknown') NOT NULL,
    value               DECIMAL(24,10) NOT NULL,
    yoy                 DECIMAL(24,10) NULL,
    mom                 DECIMAL(24,10) NULL,
    available_at        DATETIME(3) NOT NULL,
    stat_source         VARCHAR(128) NOT NULL COMMENT '备源行如实标注东方财富',
    data_class          ENUM('PUBLIC','INTERNAL','RESTRICTED') NOT NULL DEFAULT 'PUBLIC',
    collected_at        DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (indicator_code, period_end),
    KEY idx_collected (collected_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
  COMMENT '影子表：备源宏观（东财 RPT_ECONOMY_*），提升经 collect_backup_macro.py 白名单';

-- 2) 新闻影子表（P2-D4）：ods_news 列 + 词典法情感打分（与主链 score_one 对齐），
--    提升 --promote 时一条事务同时写 ods_news 与 ods_news_sentiment。
CREATE TABLE IF NOT EXISTS ods_news_backup
(
    doc_id          VARCHAR(64) NOT NULL,
    title           VARCHAR(512) NOT NULL,
    summary         MEDIUMTEXT NULL,
    publish_time    DATETIME(3) NOT NULL,
    available_at    DATETIME(3) NOT NULL,
    source_name     VARCHAR(64) NULL,
    channel         ENUM('news','hot_topic','research','announcement','social')
                    NOT NULL DEFAULT 'news',
    category        VARCHAR(32) NULL,
    entities        TEXT NULL,
    url             VARCHAR(1024) NULL,
    content_ref     VARCHAR(255) NULL,
    data_class      ENUM('PUBLIC','INTERNAL','RESTRICTED') NOT NULL DEFAULT 'PUBLIC',
    sentiment_score FLOAT NOT NULL DEFAULT 0,
    sentiment_label ENUM('POSITIVE','NEUTRAL','NEGATIVE','MIXED') NOT NULL DEFAULT 'NEUTRAL',
    positive_hits   SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    negative_hits   SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    negator_count   SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    matched_terms   TEXT NULL,
    sentiment_method VARCHAR(32) NOT NULL DEFAULT 'dict-cn-fin-v1',
    collected_at    DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (doc_id),
    KEY idx_pubtime (publish_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
  COMMENT '影子表：备源新闻（新浪滚动），提升后同步写情感表';

-- 3) 研报影子表（P3-D5）：ods_document 列 + 合规审计编号。
--    data_class 恒为 RESTRICTED，compliance_audit_id 必填——
--    没过 compliance-svc 留痕的行不允许入影子表（fail-closed）。
CREATE TABLE IF NOT EXISTS ods_document_backup
(
    doc_id          VARCHAR(64) NOT NULL,
    doc_type        ENUM('REPORT','ANNOUNCEMENT','FILING') NOT NULL,
    title           VARCHAR(512) NOT NULL,
    excerpt         VARCHAR(1000) NULL,
    symbol          VARCHAR(32) NULL,
    event_time      DATETIME(3) NOT NULL,
    available_at    DATETIME(3) NOT NULL,
    bucket          VARCHAR(64) NOT NULL,
    object_key      VARCHAR(255) NOT NULL,
    byte_size       INT UNSIGNED NOT NULL,
    content_type    VARCHAR(64) NOT NULL,
    source_tool     VARCHAR(64) NOT NULL,
    source_name     VARCHAR(128) NULL,
    source_file_id  VARCHAR(64) NOT NULL,
    data_class      ENUM('PUBLIC','INTERNAL','RESTRICTED') NOT NULL,
    compliance_audit_id VARCHAR(64) NOT NULL
                    COMMENT 'compliance-svc 审计编号，缺审计的行不进本表',
    collected_at    DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (doc_id),
    KEY idx_type_time (doc_type, event_time)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
  COMMENT '影子表：备源研报（东财 reportapi），RESTRICTED，提升前 100% 留合规审计';

-- 4) 舆情代理变量（P3-D3）：主链无对应表（代理变量非情绪分），
--    仅影子存档供后续特征研究，设计上就没有提升步骤。
CREATE TABLE IF NOT EXISTS ods_sentiment_proxy_backup
(
    id            BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    proxy_type    ENUM('HOLDER_NUM','ORG_SURVEY','BILLBOARD') NOT NULL,
    security_code VARCHAR(12) NOT NULL COMMENT '6位裸代码',
    event_date    DATE NOT NULL,
    metric        VARCHAR(64) NOT NULL,
    value         DECIMAL(24,6) NULL,
    raw_json      JSON NULL COMMENT '东财原始行，保真留档',
    collected_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    KEY idx_type_code (proxy_type, security_code, event_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4
  COMMENT '影子存档：备源舆情代理变量（股东户数/机构调研/龙虎榜），无主表不提升';