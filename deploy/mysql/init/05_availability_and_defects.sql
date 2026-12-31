-- 数据源可用性实测登记表
-- 记录每一次「对候选数据源的真实探测」的结果，包括失败与排除。
-- 目的：让"为什么缺这块数据"是可追溯的机器可读事实，而不是口头说明。
CREATE TABLE IF NOT EXISTS source_availability_probe (
  probe_id        INT AUTO_INCREMENT PRIMARY KEY,
  requirement     VARCHAR(64)   NOT NULL COMMENT '赛题条目，如 多资产行情/舆情数据/研报数据',
  asset_class     VARCHAR(32)   NOT NULL COMMENT 'BOND/COMMODITY/FX/SOCIAL/RESEARCH/ANNOUNCEMENT/FINANCIAL',
  provider        VARCHAR(64)   NOT NULL COMMENT 'MCP 服务名',
  tool_name       VARCHAR(128)  NOT NULL,
  probe_kind      VARCHAR(32)   NOT NULL COMMENT 'CAPABILITY / INDICATOR_CODE / DATA_FETCH',
  verdict         ENUM('AVAILABLE','PARTIAL','UNAVAILABLE','EXCLUDED_DEFECT','PERMISSION_PENDING')
                  NOT NULL,
  observed_evidence VARCHAR(512) NOT NULL COMMENT '实测观察到的具体证据；禁止填写推测',
  known_defect    VARCHAR(512) NULL,
  probed_at       DATETIME      NOT NULL,
  operator_note   VARCHAR(512) NULL,
  KEY idx_probe (requirement, asset_class, provider, tool_name, probe_kind)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='数据源可用性实测登记（含失败与排除）';

-- 已登记的缺陷登记表（跨数据源）
CREATE TABLE IF NOT EXISTS data_defect_register (
  defect_id     INT AUTO_INCREMENT PRIMARY KEY,
  dataset       VARCHAR(64)  NOT NULL,
  asset_class   VARCHAR(32)  NULL,
  severity      ENUM('BLOCKER','HIGH','MEDIUM','LOW') NOT NULL,
  defect_kind   VARCHAR(48)  NOT NULL COMMENT 'ANOMALY_SCALE / SOURCE_DUP / EMPTY_TABLE / METHOD_LABELING / WINDOW_MISMATCH',
  description   VARCHAR(512) NOT NULL,
  evidence      VARCHAR(512) NOT NULL,
  resolution    ENUM('OPEN','MITIGATED','EXCLUDED','FIXED','ACCEPTED') NOT NULL,
  resolution_note VARCHAR(512) NULL,
  found_at      DATETIME NOT NULL,
  UNIQUE KEY uk_defect (dataset, asset_class, defect_kind, description(200))
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='数据缺陷登记表（含已修复与已排除）';