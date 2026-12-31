-- 备用链路影子表（docs/17-备用数据链路设计方案.md §4.1 / §5.2）
-- 与主表 ods.market_bar 同构，source 写 BACKUP_*，是暂存区：不承担查询、不进前端。
-- 提升到主表只走显式的 promote_backup.py（主表缺失该 (symbol, trade_date) 才提升）。
-- TTL 按 ingested_at 30 天清理（不能按 trade_date：备源会补历史缺口行）。
-- 新环境执行：docker exec -i ch-regime clickhouse-client --multiquery
--   --user "$CH_USER" --password "$CH_PASSWORD" < deploy/clickhouse/10_backup_tables.sql
-- 采集脚本 collect_backup_market.py 每次运行也会按本文件幂等建表。

CREATE TABLE IF NOT EXISTS ods.market_bar_backup
(
    `symbol` LowCardinality(String) COMMENT '标的代码',
    `trade_date` Date COMMENT '交易日',
    `open` Float64,
    `high` Float64,
    `low` Float64,
    `close` Float64,
    `volume` Float64,
    `available_at` DateTime64(3, 'Asia/Shanghai'),
    `ingested_at` DateTime64(3, 'Asia/Shanghai') DEFAULT now64(3),
    `source` LowCardinality(String) COMMENT '备源标识，BACKUP_TENCENT / BACKUP_SINA',
    `data_class` LowCardinality(String) DEFAULT 'PUBLIC',
    `quality_flags` UInt8 DEFAULT 0 COMMENT '0 才允许提升主表',
    `lineage_key` String COMMENT '溯源键，形如 backup:tencent:000001.SZ',
    `amount` Float64 DEFAULT 0 COMMENT '成交额（元）。K线行无额，仅最新交易日可从快照反推，历史日为 0',
    `turnover_rate` Float64 DEFAULT 0 COMMENT '换手率 %。公开源未提供，记 0',
    `adj_factor` Float64 DEFAULT 1 COMMENT '公开源不提供复权因子，恒为 1（等价不复权）',
    `is_real` UInt8 DEFAULT 0 COMMENT '1=真实市场数据。备源写入时必须显式写 1',
    `asset_type` LowCardinality(String) DEFAULT 'EQUITY' COMMENT '标准码，与 dim_instrument.asset_type 对齐',
    INDEX idx_date trade_date TYPE minmax GRANULARITY 4
)
ENGINE = ReplacingMergeTree(ingested_at)
PARTITION BY toYYYYMM(trade_date)
ORDER BY (symbol, trade_date)
TTL toDateTime(ingested_at) + toIntervalDay(30)
SETTINGS index_granularity = 8192
COMMENT 'ODS：备源行情影子表（暂存区，仅经 promote 提升，不直接查询）';