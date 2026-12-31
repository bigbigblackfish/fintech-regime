-- 资产编码与已入库标的对齐。
-- 行情表里的 asset_type 已是标准码，这里只扩展维表枚举，并补上跨资产标的。
-- 不按资产类型拆行情表。

ALTER TABLE dim_instrument
  MODIFY asset_type ENUM('EQUITY','INDEX','FUND','BOND','COMMODITY','FX','FUTURE')
  NOT NULL DEFAULT 'EQUITY' COMMENT '标准资产编码';

INSERT INTO dim_instrument
  (symbol, sec_code, exchange, name, asset_type, in_hs300, data_class)
VALUES
  ('JY:110253785', '110253785', 'JY', '汇率中间价:美元兑人民币:期末值:日', 'FX', 0, 'PUBLIC'),
  ('JY:1330025173', '1330025173', 'JY', '环球:现货价:伦敦黄金:IDC:当期值:日', 'COMMODITY', 0, 'PUBLIC'),
  ('JY:1085340045', '1085340045', 'JY', '欧洲:现货价:布伦特原油:当期值:日', 'COMMODITY', 0, 'PUBLIC'),
  ('JY:1030120001', '1030120001', 'JY', '英格兰:伦敦:收盘价:铜:现货(LME)', 'COMMODITY', 0, 'PUBLIC'),
  ('JY:600020005', '600020005', 'JY', '中国:中债国债到期收益率:1年期限:日', 'BOND', 0, 'PUBLIC'),
  ('JY:600020009', '600020009', 'JY', '中国:中债国债到期收益率:5年期限:日', 'BOND', 0, 'PUBLIC')
ON DUPLICATE KEY UPDATE
  name = VALUES(name),
  asset_type = VALUES(asset_type);
