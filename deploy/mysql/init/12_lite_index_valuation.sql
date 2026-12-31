-- 一屏看板：沪深300 指数估值日频。同日 INSERT IGNORE，不改写。
CREATE TABLE IF NOT EXISTS ods_index_valuation_daily (
  index_code     VARCHAR(32)  NOT NULL,
  trade_date     DATE         NOT NULL,
  pe             DOUBLE       NULL,
  pb             DOUBLE       NULL,
  pe_percentile  DOUBLE       NULL,
  pb_percentile  DOUBLE       NULL,
  roe            DOUBLE       NULL,
  div_yield      DOUBLE       NULL,
  bond_yield     DOUBLE       NULL,
  source         VARCHAR(32)  NOT NULL,
  available_at   DATETIME(3)  NOT NULL,
  ingested_at    DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (index_code, trade_date)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='公开源指数估值（蛋卷），供一屏 ERP';
