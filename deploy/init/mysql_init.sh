#!/bin/bash
# ============================================================
# MySQL 首启扩展种子（docker-entrypoint-initdb.d 机制）
#
# 执行时机：数据卷为空的首次启动，01_schema.sql 之后（本文件挂载名 02- 开头）。
# 已有数据的卷不会重跑（官方镜像 initdb 语义），幂等由种子本身保证。
#
# 与 bootstrap.sh apply_ingestion_tables 的清单刻意保持一致（顺序也一致），
# 仅做两处自动化补充：
#   1. 以 .sh 方式执行，可显式指定目标库 regime——大量种子文件没有 USE 语句，
#      直接挂成 .sql 会因 entrypoint 的默认库行为不确定而失败；
#   2. 末尾创建审计低权账号（bootstrap ensure_audit_writer 的首启版本）。
#
# 刻意不执行（与 bootstrap 同口径，加了会破坏线上数据）：
#   06b_ingestion_seed.sql —— 先 DELETE FROM ingestion_schedule 再插旧快照，
#     会删掉线上排程（sch_market_bar 等由 ingestion_runner 启动时自愈）；
#   06c_watermark_seed.sql —— 同样先 DELETE，会把线上真实水位换成旧快照，
#     水位回退导致重拉全量历史。
# 22_mcp_health.sql 自 2026-12-25 起纳入首启清单（空卷演练发现：缺它则全新机器
#   没有 mcp_health_probe 表与 sch_mcp_health 排程，docs/35 周检在评委环境缺失）。
#   文件本身幂等（ENUM 纯加法 + IF NOT EXISTS + ON DUPLICATE），且必须排在
#   13/19 等 ENUM 扩展之后执行，MCP_HEALTH 枚举值才不会被后续 ALTER 覆盖掉。
# 23_mx_fallback_source.sql 登记妙想 MX 降级源（eq_mx），必须排在
#   21_source_chain.sql 之后——后者建 source_chain_item 表，本文件才能写登记行。
# ============================================================
set -euo pipefail

if [ -z "${MYSQL_ROOT_PASSWORD:-}" ]; then
  echo "[mysql-init] 缺 MYSQL_ROOT_PASSWORD 环境变量" >&2
  exit 1
fi

mysql_cli() {
  mysql --default-character-set=utf8mb4 -uroot -p"$MYSQL_ROOT_PASSWORD" regime "$@"
}

# ---- 1. 扩展 schema 与种子（bootstrap 同清单同顺序） ----
for f in \
  02_realdata_schema.sql \
  06_ingestion_control.sql \
  06d_ingestion_jobs.sql \
  06e_unstruct.sql \
  03_metadata_seed.sql \
  04_mcp_tool_catalog.sql \
  04b_crossasset_playbook.sql \
  05_availability_and_defects.sql \
  05b_availability_probe_data.sql \
  05c_defect_data.sql \
  07_task2_features.sql \
  07_asset_code.sql \
  11_backup_shadow_tables.sql \
  12_lite_index_valuation.sql \
  13_lite_board_pipeline_enum.sql \
  14_gyzq_model.sql \
  15_app_run_log.sql \
  16_iam.sql \
  16_news_body.sql \
  17_model_catalog.sql \
  18_fund_flow_schedule.sql \
  19_macro_pipeline_enum.sql \
  20_daily_report.sql \
  21_source_chain.sql \
  22_mcp_health.sql \
  23_mx_fallback_source.sql \
  ; do
  echo "[mysql-init] 应用 $f"
  mysql_cli < "/init-sql/$f"
done

# ---- 2. 审计低权账号：只授 INSERT/SELECT（ADR-0007，不可篡改审计） ----
# CREATE USER IF NOT EXISTS 不改已有口令；GRANT 幂等。
if [ -n "${MYSQL_AUDIT_USER:-}" ] && [ -n "${MYSQL_AUDIT_PASSWORD:-}" ]; then
  echo "[mysql-init] 创建审计账号 ${MYSQL_AUDIT_USER}（仅 INSERT/SELECT）"
  mysql --default-character-set=utf8mb4 -uroot -p"$MYSQL_ROOT_PASSWORD" -e \
    "CREATE USER IF NOT EXISTS '${MYSQL_AUDIT_USER}'@'%' IDENTIFIED BY '${MYSQL_AUDIT_PASSWORD}';
     GRANT INSERT, SELECT ON regime.audit_log TO '${MYSQL_AUDIT_USER}'@'%';
     FLUSH PRIVILEGES;"
else
  echo "[mysql-init] 未提供 MYSQL_AUDIT_USER/PASSWORD，跳过审计账号（compliance-svc 审计将不可写）" >&2
fi

echo "[mysql-init] 扩展种子完成（26 个文件 + 审计账号）"
