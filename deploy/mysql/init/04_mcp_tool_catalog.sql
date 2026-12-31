-- ============================================================
-- MCP 工具目录 —— 三个金融数据源的「能力地图」
--
-- 为什么要有这张表：
--   本项目接入了三个 MCP（tinysoft / 聚源 JY / gangtise），
--   工具总数近 200 个，命名规则互相不兼容：
--     tinysoft 用 TS_Get_StockQuotes_Daily / stockclose3 两种风格，
--     JY 用自然语言提问（FinQuery / MacroIndustryData），
--     gangtise 用业务语义命名（quote / fund_flow / report）。
--   每次取数都要在工具列表里翻一遍，容易选错——比如
--   要「日线行情」时误用分钟线、或忘了指数要用 _Index 前缀那套。
--   这里把「能取什么数」结构化落库，按资产/粒度/用途检索即可。
--
-- ★ pit_available 列是本项目的核心关注点：
--   本项目把「时点正确性」作为创新点，因此**必须**区分
--   「返回里有没有 available_at / 统计期 vs 发布时刻」
--   与「哪些字段是事后才知道的」。
--   凡是 pit_available='UNKNOWN' 的，取数后需要自行构造发布时刻，
--   否则会把未来信息泄漏进特征。
--
-- 幂等：CREATE TABLE IF NOT EXISTS + ON DUPLICATE KEY UPDATE。
-- ============================================================

USE regime;

-- ------------------------------------------------------------
-- 1. MCP 工具目录
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mcp_tool_catalog
(
    tool_id          VARCHAR(80)  NOT NULL COMMENT '完整可调用名，如 mcp__http-service-tinysoft__TS_Get_StockQuotes_Daily',
    mcp_server       VARCHAR(32)  NOT NULL COMMENT 'tinysoft / jy / gangtise',
    short_name       VARCHAR(64)  NOT NULL COMMENT '去掉 MCP 前缀的短名',
    tool_group       VARCHAR(32)  NOT NULL COMMENT '一级分类：行情/指数/财务/资金/宏观/行业分类/选股/研报/公告/资讯/基金/债券/期货期权/派生/日历/元数据',
    asset_class      VARCHAR(32)  NOT NULL COMMENT '适用资产：股票/指数/基金/债券/期货/期权/宏观/市场',
    granularity      VARCHAR(16)  NOT NULL COMMENT '实时/分钟/日频/区间/截面/明细',
    purpose          VARCHAR(255) NOT NULL COMMENT '取数用途，一句话说清能拿到什么',
    key_params       VARCHAR(255) COMMENT '关键参数（决定结果形态的）',
    returns          VARCHAR(255) COMMENT '返回内容的要点',
    pit_available    ENUM('YES','NO','PARTIAL','UNKNOWN') NOT NULL DEFAULT 'UNKNOWN'
                     COMMENT '返回是否自带可得时刻/统计期，可用于 PIT 对齐',
    csv_export       TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '是否支持导出 CSV（大批量取数必需）',
    batch_capable    TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '是否支持一次传多个标的',
    auth_needed      VARCHAR(32)  NOT NULL DEFAULT 'NONE' COMMENT 'NONE / PAMIRS（专家纪要权限）',
    used_in_project  TINYINT(1)   NOT NULL DEFAULT 0 COMMENT '本项目是否已实际调用过',
    project_use      VARCHAR(255) COMMENT '本项目用它取了什么',
    caveat           VARCHAR(255) COMMENT '已知限制/坑，取数前必读',
    PRIMARY KEY (tool_id),
    KEY idx_group   (tool_group),
    KEY idx_asset   (asset_class),
    KEY idx_gran    (granularity),
    KEY idx_used    (used_in_project, mcp_server),
    CONSTRAINT ck_mcp_server CHECK (mcp_server IN ('tinysoft','jy','gangtise'))
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '三个金融 MCP 的工具能力目录，支持按资产/粒度/用途检索';

-- ------------------------------------------------------------
-- 2. 取数场景手册 —— 「我要 X 数据，该调哪些工具」
--    目录回答「有哪些工具」，这张表回答「这个需求怎么取」，
--    直接给出主工具 + 备选 + 必做的后处理。
-- ------------------------------------------------------------
CREATE TABLE IF NOT EXISTS mcp_tool_playbook
(
    scenario_code    VARCHAR(48)  NOT NULL COMMENT '场景标识，如 quote_daily_bars',
    scenario         VARCHAR(128) NOT NULL COMMENT '取数需求的中文描述',
    primary_tool     VARCHAR(80)  NOT NULL COMMENT '首选工具 tool_id',
    fallback_tool    VARCHAR(80)  COMMENT '首选不可用时的备选',
    output_target    VARCHAR(64)  NOT NULL COMMENT '落库目标表，如 ods.market_bar',
    workflow         TEXT         NOT NULL COMMENT '完整取数步骤（含分批、后处理）',
    gotchas          TEXT         COMMENT '实测踩过的坑',
    row_scale        VARCHAR(64)  COMMENT '本机实测量级（2026-10-06）',
    PRIMARY KEY (scenario_code),
    KEY idx_target (output_target)
) ENGINE = InnoDB
  DEFAULT CHARSET = utf8mb4
  COLLATE = utf8mb4_0900_ai_ci
  COMMENT = '取数场景 → 工具链手册，含实测踩坑记录';