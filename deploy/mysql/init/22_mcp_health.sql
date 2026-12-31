-- MCP 链路健康检查（docs/35 规划 P0-T1 落地）。
-- 幂等：重复执行不破坏已有数据；ENUM 扩展包含既有全部值 + MCP_HEALTH。

-- 1) 任务队列 pipeline 枚举扩展（纯加法）
ALTER TABLE ingestion_job
  MODIFY pipeline ENUM(
    'INCREMENTAL','FULL','MCP_CROSSASSET','MCP_CROSSASSET_BACKFILL','MCP_UNSTRUCT',
    'MCP_UNIVERSE','MCP_SW_INDEX','ETL_LOAD','QUALITY','WATERMARK_SYNC',
    'BACKUP_DAILY','LITE_BOARD','MCP_FUND_FLOW','MCP_MACRO','DAILY_REPORT',
    'MCP_HEALTH'
  ) NOT NULL;

-- 2) 健康检查明细表（30 天滚动保留，probe 脚本收尾自清理）
CREATE TABLE IF NOT EXISTS mcp_health_probe (
  probe_id     BIGINT UNSIGNED NOT NULL AUTO_INCREMENT,
  server_key   VARCHAR(64)  NOT NULL COMMENT 'MCP server，如 http-service-JY',
  tool_name    VARCHAR(128) NOT NULL DEFAULT '' COMMENT '被探测工具全名（initialize 为空）',
  probe_kind   VARCHAR(16)  NOT NULL COMMENT 'initialize / tool_call',
  status       VARCHAR(16)  NOT NULL COMMENT 'OK/SSL_FAIL/TIMEOUT/RATE_LIMIT/AUTH_FAIL/EMPTY_RESULT/ERROR',
  http_status  SMALLINT     NULL COMMENT '网关返回的 HTTP 状态码（拿得到时）',
  elapsed_ms   INT          NOT NULL DEFAULT 0,
  row_count    INT          NULL COMMENT 'tool_call 返回的有效行数（initialize 为 NULL）',
  error_class  VARCHAR(32)  NULL COMMENT '异常类名，如 httpx.ConnectError',
  error_brief  VARCHAR(255) NULL COMMENT '脱敏后的错误摘要（禁止口令/Token）',
  checked_at   DATETIME(3)  NOT NULL DEFAULT CURRENT_TIMESTAMP(3),
  PRIMARY KEY (probe_id),
  KEY idx_server_time (server_key, checked_at)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COMMENT='MCP 链路健康检查明细（每周探测，30 天滚动保留）';

-- 3) 调度计划：每日 11:00 保险触发；执行器内 7 天节流（最小 token 消耗）
INSERT INTO ingestion_schedule
  (schedule_id, dataset, freq, run_at, depends_on, slo_lag_days, enabled, note)
VALUES
  ('sch_mcp_health', 'mcp_health_probe', 'DAILY', '11:00', NULL, 7, 1,
   'MCP 链路健康检查：每日 11:00 保险触发，执行器 7 天节流（每周真实探测一次；initialize 握手不消耗业务 token）')
ON DUPLICATE KEY UPDATE
  run_at = VALUES(run_at),
  depends_on = VALUES(depends_on),
  enabled = 1,
  note = VALUES(note);
