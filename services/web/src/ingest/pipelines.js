/** 手工调度分组：一屏内按业务意图归类，避免长条按钮墙 */
export const PIPELINE_GROUPS = [
  {
    id: 'daily',
    title: '日常增量',
    hint: '补已落盘 CSV，或按计划拉跨资产、宏观、个股资金流与非结构化文本。',
    pipelines: ['INCREMENTAL', 'MCP_CROSSASSET', 'MCP_MACRO', 'MCP_FUND_FLOW', 'MCP_UNSTRUCT'],
  },
  {
    id: 'universe',
    title: '股票池与指数',
    hint: '扩大 A 股池（沪深300∪科创50）与申万行业指数；新标的补历史，老标的只拉增量。',
    pipelines: ['MCP_UNIVERSE', 'MCP_SW_INDEX'],
  },
  {
    id: 'load',
    title: '入库与校验',
    hint: '把 raw 数据灌入库、跑质量探针、同步水位表。',
    pipelines: ['ETL_LOAD', 'QUALITY', 'WATERMARK_SYNC'],
  },
  {
    id: 'lite',
    title: '市场概况',
    hint: '公开源补沪深300、广义美元、中债2年、美债10年、铜金油与估值。每日 08:10 与 18:20 自动增量；已有交易日不覆盖，未收盘不写当日沪深300。',
    pipelines: ['LITE_BOARD'],
  },
  {
    id: 'backup',
    title: '备链路',
    hint: '公开源补缺（腾讯/新浪/东财/深交所），影子表 + 白名单提升，主链已有行不动；每日 18:10 自动跑，主链采集失败也会自动触发。',
    pipelines: ['BACKUP_DAILY'],
  },
]

export const INGEST_SECTIONS = [
  { id: 'overview', label: '运行概览', short: '概览', desc: '服务状态、自动计划、最近作业' },
  { id: 'catalog', label: '基础数据', short: '数据', desc: '口径、存量、更新状态与来源' },
  { id: 'update-logs', label: '更新日志', short: '日志', desc: '按日接入作业过程事件' },
  { id: 'pipeline', label: '流水线调度', short: '流水线', desc: '手工触发采集/入库、看水位' },
  { id: 'crossasset-config', label: '多资产 · 清单', short: '清单', desc: '维护债/商/汇代表指标' },
  { id: 'crossasset-data', label: '多资产 · 入库', short: '入库', desc: '查看已入库跨资产数据' },
  { id: 'unstruct', label: '非结构化', short: '文本', desc: '公告、研报、公众号预览' },
  { id: 'gyzq', label: '国元数据', short: '国元', desc: '备查、清洗、核验与源数据缺陷' },
  { id: 'quality', label: '质量报告', short: '质量', desc: '完整性时效等监控报告' },
  { id: 'compliance', label: '合规审计', short: '合规', desc: '数据分级与导出试跑' },
]
