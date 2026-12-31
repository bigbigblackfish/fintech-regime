CREATE TABLE IF NOT EXISTS gyzq_model_input (
    asset_name VARCHAR(64) NOT NULL,
    value_kind VARCHAR(16) NOT NULL,
    role VARCHAR(32) NOT NULL,
    model_versions VARCHAR(128) NOT NULL,
    note VARCHAR(255) NULL,
    date_min DATE NULL,
    date_max DATE NULL,
    row_count INT NULL,
    null_rows INT NULL,
    PRIMARY KEY (asset_name, role)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;

CREATE TABLE IF NOT EXISTS gyzq_model_exclusion (
    object_name VARCHAR(64) NOT NULL,
    reason VARCHAR(512) NOT NULL,
    detail VARCHAR(2048) NULL,
    PRIMARY KEY (object_name)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4;
