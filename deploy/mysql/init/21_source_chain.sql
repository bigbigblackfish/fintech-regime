-- 股票日线多源取数链。登记只存服务键和工具名，不存地址和口令。
-- 重复执行不改已有的启用状态和顺序。

CREATE TABLE IF NOT EXISTS source_adapter (
    adapter_id   VARCHAR(64)  NOT NULL,
    data_item    VARCHAR(64)  NOT NULL,
    source_code  VARCHAR(32)  NOT NULL,
    server_key   VARCHAR(64)  NOT NULL,
    tool_name    VARCHAR(64)  NOT NULL,
    impl_name    VARCHAR(64)  NOT NULL,
    status       VARCHAR(16)  NOT NULL DEFAULT 'registered',
    note         VARCHAR(255) NOT NULL DEFAULT '',
    PRIMARY KEY (adapter_id),
    KEY idx_item (data_item, source_code)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS source_chain_item (
    data_item   VARCHAR(64) NOT NULL,
    adapter_id  VARCHAR(64) NOT NULL,
    sort_no     INT         NOT NULL,
    enabled     TINYINT(1)  NOT NULL DEFAULT 1,
    role        ENUM('daily','archive') NOT NULL DEFAULT 'daily',
    updated_by  VARCHAR(64) NOT NULL DEFAULT '',
    updated_at  DATETIME(3) NOT NULL DEFAULT CURRENT_TIMESTAMP(3) ON UPDATE CURRENT_TIMESTAMP(3),
    PRIMARY KEY (data_item, adapter_id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

CREATE TABLE IF NOT EXISTS source_probe (
    probe_id     BIGINT       NOT NULL AUTO_INCREMENT,
    data_item    VARCHAR(64)  NOT NULL,
    adapter_id   VARCHAR(64)  NOT NULL,
    symbol       VARCHAR(32)  NOT NULL,
    start_date   DATE         NOT NULL,
    end_date     DATE         NOT NULL,
    elapsed_ms   INT          NOT NULL,
    row_count    INT          NOT NULL,
    status       VARCHAR(16)  NOT NULL,
    ohlc_note    VARCHAR(64)  NOT NULL DEFAULT '',
    close_note   VARCHAR(64)  NOT NULL DEFAULT '',
    volume_note  VARCHAR(64)  NOT NULL DEFAULT '',
    amount_note  VARCHAR(64)  NOT NULL DEFAULT '',
    created_at   DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
    PRIMARY KEY (probe_id),
    KEY idx_probe (data_item, adapter_id, created_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_0900_ai_ci;

INSERT INTO source_adapter
    (adapter_id, data_item, source_code, server_key, tool_name, impl_name, status, note)
VALUES
    ('eq_gangtise', 'equity_daily', 'GANGTISE', 'http-service-gangtise', 'quote', 'gangtise_quote', 'registered', '个股日线主链'),
    ('eq_wind', 'equity_daily', 'WIND', 'wind-stock', 'get_stock_kline', 'wind_stock_kline', 'registered', '主链空结果或报错后使用'),
    ('eq_tinysoft', 'equity_daily', 'TINYSOFT', 'http-service-tinysoft', 'TS_Get_StockQuotes_Daily', 'tinysoft_stock_daily', 'registered', '主链空结果或报错后使用')
ON DUPLICATE KEY UPDATE
    server_key = VALUES(server_key),
    tool_name = VALUES(tool_name),
    impl_name = VALUES(impl_name),
    note = VALUES(note);

INSERT INTO source_chain_item (data_item, adapter_id, sort_no, enabled, role, updated_by)
VALUES
    ('equity_daily', 'eq_gangtise', 1, 1, 'daily', 'seed'),
    ('equity_daily', 'eq_wind', 2, 1, 'daily', 'seed'),
    ('equity_daily', 'eq_tinysoft', 3, 1, 'daily', 'seed')
ON DUPLICATE KEY UPDATE adapter_id = adapter_id;
