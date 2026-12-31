-- ============================================================
-- MySQL 8.x 初始化脚本 —— 元数据与业务数据层
--
-- 对应技术方案 §2.5 存储选型规则：
--   ClickHouse → 时序数据（行情 / 特征值 / 质量时序）
--   MySQL      → 元数据与业务数据（本文件）
--
-- 执行时机：MySQL 容器首次启动（数据卷为空）时，
--           由官方镜像自动执行 /docker-entrypoint-initdb.d/*.sql
--
-- ⚠️ 仅在数据卷为空时执行一次。已有数据卷时需手动：
--    docker exec -i mysql-regime mysql -uroot -p"$PASS" < 01_schema.sql
-- ============================================================

USE regime;

-- ------------------------------------------------------------
-- 1. 字段级数据血缘（任务一加分项）
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS field_lineage
(
    id                 BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
    upstream_dataset   VARCHAR(64)  NOT NULL COMMENT '上游数据集，如 ods.market_bar',
    upstream_field     VARCHAR(64)  NOT NULL COMMENT '上游字段名',
    downstream_dataset VARCHAR(64)  NOT NULL COMMENT '下游数据集，如 dws.daily_features',
    downstream_field   VARCHAR(64)  NOT NULL COMMENT '下游字段名',
    transform          TEXT         NOT NULL COMMENT '变换描述或等价表达式',
    layer              ENUM('ODS','DWD','DWS','ADS','DIM') NOT NULL COMMENT '所属数据分层',
    code_ref           VARCHAR(255) COMMENT '★ 指向代码位置，如 features/job.py:142',
    updated_at         DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
                       ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (id),
    -- 同一 (上游, 下游) 只保留一条，保证血缘重采集幂等
    UNIQUE KEY uk_edge (downstream_dataset, downstream_field,
                        upstream_dataset, upstream_field),
    KEY idx_downstream (downstream_dataset, downstream_field),
    KEY idx_upstream   (upstream_dataset, upstream_field),
    KEY idx_layer      (layer)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '字段级数据血缘';

-- ------------------------------------------------------------
-- 2. 特征注册表（任务二加分项：特征平台化）
--    赛题任务二原文：「MySQL 存储特征元数据 + 特征版本管理」
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS feature_registry
(
    feature_name        VARCHAR(64)  NOT NULL COMMENT '特征标识，如 vol_20d',
    feature_version     VARCHAR(32)  NOT NULL COMMENT '语义化版本，如 1.2.0',
    display_name        VARCHAR(128) NOT NULL COMMENT '中文展示名',
    description         TEXT COMMENT '业务含义说明',
    category            ENUM('分布','动量','相关性','风险','宏观') NOT NULL,
    dtype               ENUM('float','int','bool','category') NOT NULL DEFAULT 'float',
    owner               VARCHAR(64) COMMENT '责任人',
    code_ref            VARCHAR(255) COMMENT '实现位置',
    upstream_refs       JSON COMMENT '★ 上游字段列表，联动 field_lineage',
    staleness_sensitive TINYINT(1)   NOT NULL DEFAULT 0
                         COMMENT '★ 是否对数据陈旧度敏感（宏观类为 1）',
    status              ENUM('active','deprecated','experimental')
                         NOT NULL DEFAULT 'active',
    created_at          DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (feature_name, feature_version),
    KEY idx_discover (category, status),
    KEY idx_status   (status)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '特征注册表与版本管理';

-- ------------------------------------------------------------
-- 3. 审计日志（合规层）
--    ★ 权限由 bootstrap.sh 用低权账号施加，见 02_grants 说明
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS audit_log
(
    audit_id     CHAR(36)     NOT NULL COMMENT 'UUIDv4',
    occurred_at  DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    actor        VARCHAR(64)  NOT NULL COMMENT '操作主体',
    role         VARCHAR(64)  NOT NULL COMMENT '角色',
    action       ENUM('read','export','policy_change','login') NOT NULL,
    resource     VARCHAR(255) NOT NULL COMMENT '被操作资源',
    data_classes JSON         NOT NULL COMMENT '★ 本次操作触及的数据分级集合',
    result       ENUM('allowed','blocked','review') NOT NULL,
    n_fields     SMALLINT UNSIGNED NOT NULL DEFAULT 0,
    trace_id     CHAR(36)     NOT NULL COMMENT '链路追踪 ID',
    PRIMARY KEY (audit_id),
    KEY idx_time  (occurred_at),
    KEY idx_actor (actor, occurred_at),
    KEY idx_trace (trace_id),
    KEY idx_result (result, occurred_at)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '合规审计日志（追加写，不可篡改）';

-- ------------------------------------------------------------
-- 4. 统一数据模型（UDM）元数据
--    记录各数据集的 schema 版本与契约，对应赛题交付物「数据模型设计」
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS dataset_contract
(
    dataset        VARCHAR(64)  NOT NULL,
    schema_version VARCHAR(16)  NOT NULL DEFAULT '1.0',
    storage_engine ENUM('clickhouse','mysql','redis','minio') NOT NULL,
    data_class     ENUM('PUBLIC','INTERNAL','RESTRICTED') NOT NULL DEFAULT 'INTERNAL',
    description    TEXT,
    primary_key_cols JSON COMMENT '主键列，用于血缘与质量探针',
    owner          VARCHAR(64),
    updated_at     DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3)
                   ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (dataset, schema_version)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '数据集契约与分级声明';

-- ------------------------------------------------------------
-- 5. 初始数据分级声明（与 ClickHouse 表上的 data_class 对齐）
-- ------------------------------------------------------------
INSERT INTO dataset_contract
    (dataset, schema_version, storage_engine, data_class, description)
VALUES
    ('ods.market_bar',        '1.0', 'clickhouse', 'PUBLIC',
     '多资产时序行情：股票/债券/商品/汇率（日频）'),
    ('dws.daily_features',    '1.0', 'clickhouse', 'INTERNAL',
     '日频特征宽表，含平台自算指标与时点正确的宏观对齐'),
    ('ods.data_quality_metric','1.0','clickhouse', 'INTERNAL',
     '数据质量探针检查时序'),
    ('field_lineage',         '1.0', 'mysql',      'INTERNAL',
     '字段级数据血缘'),
    ('feature_registry',      '1.0', 'mysql',      'INTERNAL',
     '特征注册表与版本管理'),
    ('research_doc.parsed',   '1.0', 'minio',      'RESTRICTED',
     '券商研报解析结果——合同限制二次分发'),
    ('internal_alert',        '1.0', 'mysql',      'RESTRICTED',
     '内部风控结论——仅限授权角色')
ON DUPLICATE KEY UPDATE
    description = VALUES(description);
