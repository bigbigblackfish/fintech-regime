/** 数据接入页：面向评委/业务用户的文案层（内部代码见 tech 字段或 title 提示） */

const SCHEDULE_META = {
  sch_market_bar: {
    title: 'A 股与指数日 K',
    timing: '每个交易日 17:30',
    dataset: '股票与指数收盘价',
    pipeline: '扩池拉数 + 增量入库',
    pipelineCode: 'MCP_UNIVERSE',
  },
  sch_macro: {
    title: '宏观指标',
    timing: '每个交易日 09:30',
    dataset: '利率、PMI 等宏观序列',
    pipeline: 'MCP 宏观采集（JY→Wind→MX）入库',
    pipelineCode: 'MCP_MACRO',
  },
  sch_news: {
    title: '新闻舆情',
    timing: '每 30 分钟',
    dataset: '新闻标题与来源',
    pipeline: 'CSV 增量 ETL',
    pipelineCode: 'INCREMENTAL',
  },
  sch_sentiment: {
    title: '新闻情感',
    timing: '每日 05:00',
    dataset: '新闻情感得分',
    pipeline: '依赖新闻完成后计算',
    pipelineCode: 'INCREMENTAL',
  },
  sch_fund_flow: {
    title: '主力资金流',
    timing: '每个交易日 18:30',
    dataset: '个股资金流',
    pipeline: 'Gangtise 资金流增量，只补已跟踪代码',
    pipelineCode: 'MCP_FUND_FLOW',
  },
  sch_daily_features: {
    title: '日频特征宽表',
    timing: '每个交易日 19:00',
    dataset: '建模用特征汇总',
    pipeline: 'ETL 生成 DWS',
    pipelineCode: 'ETL_LOAD',
  },
  sch_quality_probe: {
    title: '数据质量探针',
    timing: '每个交易日 20:00',
    dataset: '质量指标时序',
    pipeline: '质量扫描',
    pipelineCode: 'QUALITY',
  },
  sch_crossasset: {
    title: '跨资产日频（债/商/汇）',
    timing: '每个交易日 18:00',
    dataset: '债券、商品、汇率代表指标',
    pipeline: 'MCP 拉数 + 入库',
    pipelineCode: 'MCP_CROSSASSET',
  },
  sch_unstruct: {
    title: '非结构化文本',
    timing: '每个交易日 18:40',
    dataset: '公众号、公告、研报摘录',
    pipeline: 'MCP 采集 + 入库',
    pipelineCode: 'MCP_UNSTRUCT',
  },
  sch_regime: {
    title: '市场状态判定',
    timing: '每个交易日 20:30',
    dataset: '状态与证据链',
    pipeline: '模型/规则（默认未启用）',
    pipelineCode: 'INCREMENTAL',
  },
  sch_backup_daily: {
    title: '备链路每日补缺',
    timing: '每个交易日 18:10',
    dataset: '行情/宏观/新闻/研报的缺口补位',
    pipeline: '公开源采集 + 白名单提升',
    pipelineCode: 'BACKUP_DAILY',
  },
  sch_lite_board_am: {
    title: '市场概况上午增量',
    timing: '每个交易日 08:10',
    dataset: '外盘、FRED 与汇率快照',
    pipeline: '公开序列增量，不覆盖已有交易日',
    pipelineCode: 'LITE_BOARD',
  },
  sch_lite_board_pm: {
    title: '市场概况下午增量',
    timing: '每个交易日 18:20',
    dataset: '沪深300、境内债、估值与快照',
    pipeline: '公开序列增量，不依赖主链行情任务',
    pipelineCode: 'LITE_BOARD',
  },
}

const PIPELINE_META = {
  INCREMENTAL: {
    title: '日常 CSV 增量',
    desc: '按水位合并 raw 目录 CSV，写入 ClickHouse ODS（宏观、新闻、资金流等）。',
  },
  MCP_UNIVERSE: {
    title: '股票池与指数 MCP',
    desc: '沪深300 + 科创50 成分并集及指数主数据；缺历史补全，已有标的只拉增量。',
  },
  MCP_SW_INDEX: {
    title: '申万行业指数 MCP',
    desc: '拉取申万一级/二级行业指数日频并入库。',
  },
  MCP_CROSSASSET: {
    title: '跨资产 MCP 增量',
    desc: '按 configs 代表清单，从聚源 EDB 拉债券/商品/汇率日频并 merge 入库。',
  },
  MCP_CROSSASSET_BACKFILL: {
    title: '跨资产全历史回补',
    desc: '对清单内全部指标从 default_history_start 起回补并 merge。',
  },
  MCP_UNSTRUCT: {
    title: '非结构化 MCP',
    desc: '公众号检索、公告 PDF、研报原文采集与入库。',
  },
  MCP_MACRO: {
    title: '宏观指标 MCP',
    desc: '按清单 JY→Wind→MX 降级采集利率/PMI/CPI 等，写入 MySQL 与 ClickHouse。',
  },
  MCP_FUND_FLOW: {
    title: '个股资金流',
    desc: '按已跟踪代码从 Gangtise 拉资金流增量。不扩到全市场，也不改已有代码范围。',
  },

  ETL_LOAD: {
    title: '批量 ETL 入库',
    desc: '将 raw 下已落盘 CSV 灌入 ODS/DWS（含特征宽表等）。',
  },
  QUALITY: {
    title: '质量探针',
    desc: '扫描 ODS/DWS，写入 ods.data_quality_metric，供质量报告读取。',
  },
  WATERMARK_SYNC: {
    title: '水位同步',
    desc: '根据库内最新数据刷新 ingestion_watermark，与探针对齐。',
  },
  BACKUP_DAILY: {
    title: '备链路每日补缺',
    desc: 'backup_runner 七步编排：日历/股票/跨资产/宏观/新闻/舆情代理/研报，影子表 + 白名单提升。',
  },
  LITE_BOARD: {
    title: '市场概况公开序列增量',
    desc: '拉取腾讯沪深300、新浪债与商品、FRED 广义美元和美债，以及蛋卷估值。只追加新日期。',
  },
}

const DATASET_META = {
  'ods.market_bar': { title: '多资产日频行情', hint: '含 A 股、指数、债券/商品/汇率等' },
  'ods.macro_indicator': { title: '宏观指标', hint: 'Shibor、PMI 等' },
  'ods_news': { title: '新闻', hint: '标题、来源、可得时刻' },
  'ods_news_sentiment': { title: '新闻情感', hint: '依赖新闻表' },
  'ods_fund_flow_daily': { title: '日频资金流', hint: '主力净流入等' },
  'dws.daily_features': { title: '日频特征宽表', hint: '供模型与看板' },
  'ods.data_quality_metric': { title: '质量探针结果', hint: '完整性、时效等' },
  'ods_document': { title: '非结构化文档', hint: '公告、研报、社媒' },
  'ads.regime_verdict': { title: '市场状态判定', hint: '牛熊震荡与证据链' },
  'ods_index_valuation_daily': { title: '指数估值', hint: '沪深300 市盈率，供市场概况页股债性价比' },
}

const JOB_STATUS = {
  SUCCEEDED: '完成',
  FAILED: '失败',
  RUNNING: '执行中',
  QUEUED: '排队',
  PENDING: '排队',
  CLAIMED: '已领取',
  CANCELLED: '已取消',
}

const WATERMARK_STATUS = {
  OK: '正常',
  READY: '正常',
  STALE: '滞后',
  FAILED: '失败',
  EMPTY_BY_DESIGN: '刻意为空',
}

/** 修复 run_at 中文乱码（库内 UTF-8 被误读时） */
function looksGarbledRunAt(s) {
  if (!s) return false
  return /[Ã¦Ã¥Ã©]/.test(s) || s.includes('å') || s.includes('æ')
}

export const ASSET_CLASS_LABEL = { FX: '汇率', BOND: '债券', COMMODITY: '商品' }

export function formatScheduleTiming(schedule) {
  const meta = SCHEDULE_META[schedule.schedule_id]
  if (meta?.timing) return meta.timing
  const { run_at: runAt, freq, schedule_id: id } = schedule
  if (id === 'sch_news' || runAt === '30min' || looksGarbledRunAt(runAt)) return '每 30 分钟'
  if (runAt && !looksGarbledRunAt(runAt)) return runAt
  if (freq === 'HOURLY') return '按小时'
  if (freq === 'DAILY') return '每日'
  return freq || '—'
}

export function schedulePipeline(schedule) {
  return SCHEDULE_META[schedule.schedule_id]?.pipelineCode || 'INCREMENTAL'
}

export function describeSchedule(schedule) {
  const meta = SCHEDULE_META[schedule.schedule_id] || {}
  const note = schedule.note && !looksGarbledRunAt(schedule.note) ? schedule.note : ''
  return {
    title: meta.title || schedule.schedule_id,
    timing: formatScheduleTiming(schedule),
    dataset: meta.dataset || describeDataset(schedule.dataset).title,
    desc: note || meta.pipeline || '—',
    enabled: schedule.enabled !== 0,
    tech: schedule.schedule_id,
  }
}

export function describePipeline(code) {
  const m = PIPELINE_META[code]
  return m ? { title: m.title, desc: m.desc, code } : { title: code, desc: '手工触发的采集或入库阶段', code }
}

export function describeDataset(code) {
  if (!code) return { title: '—', hint: '' }
  const m = DATASET_META[code]
  return m ? { title: m.title, hint: m.hint } : { title: code, hint: '' }
}

export function describeJobStatus(status) {
  return JOB_STATUS[status] || status
}

export function describeWatermarkStatus(status) {
  return WATERMARK_STATUS[status] || status
}

export function describeJob(job) {
  const pl = describePipeline(job.pipeline)
  return {
    pipelineTitle: pl.title,
    statusLabel: describeJobStatus(job.status),
    tech: job.pipeline,
  }
}
