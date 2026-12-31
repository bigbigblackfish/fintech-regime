"use strict";

const iconPaths = {
  grid: '<rect x="3" y="3" width="7" height="7" rx="1"/><rect x="14" y="3" width="7" height="7" rx="1"/><rect x="3" y="14" width="7" height="7" rx="1"/><rect x="14" y="14" width="7" height="7" rx="1"/>',
  signal: '<path d="M3 12h3l3-8 4 16 3-8h5"/><path d="M3 4v16" opacity=".35"/>',
  research: '<path d="M9 3h6v5l4 8a4 4 0 0 1-3.6 6H8.6A4 4 0 0 1 5 16l4-8V3Z"/><path d="M8 3h8M7 15h10"/>',
  chart: '<path d="M4 19V5M4 19h16"/><path d="m7 15 4-5 3 3 5-7"/>',
  news: '<path d="M5 4h14v16H5a2 2 0 0 1-2-2V6a2 2 0 0 1 2-2Z"/><path d="M8 8h8M8 12h8M8 16h5"/>',
  database: '<ellipse cx="12" cy="5" rx="8" ry="3"/><path d="M4 5v6c0 1.7 3.6 3 8 3s8-1.3 8-3V5M4 11v6c0 1.7 3.6 3 8 3s8-1.3 8-3v-6"/>',
  search: '<circle cx="11" cy="11" r="7"/><path d="m20 20-4-4"/>',
  calendar: '<rect x="3" y="5" width="18" height="16" rx="2"/><path d="M16 3v4M8 3v4M3 10h18"/>',
  sun: '<circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.42 1.42M17.66 17.66l1.41 1.41M2 12h2M20 12h2M4.93 19.07l1.42-1.42M17.66 6.34l1.41-1.41"/>',
  moon: '<path d="M20.5 14.2A8.5 8.5 0 0 1 9.8 3.5 8.5 8.5 0 1 0 20.5 14.2Z"/>',
  bell: '<path d="M18 8a6 6 0 0 0-12 0c0 7-3 7-3 9h18c0-2-3-2-3-9M10 21h4"/>',
  "chevron-down": '<path d="m6 9 6 6 6-6"/>',
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>',
  "panel-left": '<rect x="3" y="4" width="18" height="16" rx="2"/><path d="M9 4v16M15 9l-3 3 3 3"/>',
  x: '<path d="m6 6 12 12M18 6 6 18"/>',
  plus: '<path d="M12 5v14M5 12h14"/>',
  download: '<path d="M12 3v12m0 0 4-4m-4 4-4-4M5 20h14"/>',
  "arrow-up-right": '<path d="M7 17 17 7M7 7h10v10"/>',
  filter: '<path d="M4 5h16l-6 7v6l-4 2v-8L4 5Z"/>',
  refresh: '<path d="M20 6v5h-5M4 18v-5h5"/><path d="M18.5 9A7 7 0 0 0 6 6.5L4 9m2 6a7 7 0 0 0 12 2.5l2-2.5"/>',
  bookmark: '<path d="M6 4a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v18l-6-4-6 4V4Z"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  check: '<path d="m5 12 4 4L19 6"/>',
  alert: '<path d="M10.3 3.6 2.5 18a2 2 0 0 0 1.8 3h15.4a2 2 0 0 0 1.8-3L13.7 3.6a2 2 0 0 0-3.4 0Z"/><path d="M12 9v4M12 17h.01"/>',
  layers: '<path d="m12 2 9 5-9 5-9-5 9-5Z"/><path d="m3 12 9 5 9-5M3 17l9 5 9-5"/>',
  send: '<path d="m22 2-7 20-4-9-9-4 20-7Z"/><path d="M22 2 11 13"/>',
  settings: '<circle cx="12" cy="12" r="3"/><path d="M19.4 15a1.7 1.7 0 0 0 .3 1.9l.1.1-2.8 2.8-.1-.1a1.7 1.7 0 0 0-1.9-.3 1.7 1.7 0 0 0-1 1.6v.2h-4V21a1.7 1.7 0 0 0-1-1.6 1.7 1.7 0 0 0-1.9.3l-.1.1L4.2 17l.1-.1a1.7 1.7 0 0 0 .3-1.9A1.7 1.7 0 0 0 3 14H2.8v-4H3a1.7 1.7 0 0 0 1.6-1 1.7 1.7 0 0 0-.3-1.9L4.2 7 7 4.2l.1.1a1.7 1.7 0 0 0 1.9.3A1.7 1.7 0 0 0 10 3v-.2h4V3a1.7 1.7 0 0 0 1 1.6 1.7 1.7 0 0 0 1.9-.3l.1-.1L19.8 7l-.1.1a1.7 1.7 0 0 0-.3 1.9 1.7 1.7 0 0 0 1.6 1h.2v4H21a1.7 1.7 0 0 0-1.6 1Z"/>',
  file: '<path d="M6 2h8l4 4v16H6V2Z"/><path d="M14 2v5h5M9 12h6M9 16h6"/>',
  user: '<circle cx="12" cy="8" r="4"/><path d="M4 22a8 8 0 0 1 16 0"/>'
};

function icon(name) {
  return `<svg class="icon" viewBox="0 0 24 24" aria-hidden="true">${iconPaths[name] || iconPaths.grid}</svg>`;
}

function hydrateIcons(root = document) {
  root.querySelectorAll("[data-icon]").forEach((element) => {
    if (element.querySelector(":scope > .icon")) return;
    element.insertAdjacentHTML("afterbegin", icon(element.dataset.icon));
  });
}

const signals = [
  {
    id: "s1", category: "股票", priority: "high", title: "股票横截面动量因子出现正向变点", time: "10:18", score: 87,
    asset: "沪深300", source: "PELT 变点检测", confidence: "0.81", window: "20 个交易日",
    summary: "动量因子收益结构由弱转强，配合成交额回升，短期风险预算可向权益适度倾斜。",
    evidence: ["动量因子 20 日收益由 -0.12 升至 0.34", "沪深300 成交额较 20 日均值高 11.6%", "HMM 股票层后验：震荡 0.58，牛市 0.27"]
  },
  {
    id: "s2", category: "商品", priority: "high", title: "铜金比上行，商品层状态切换至牛市", time: "09:46", score: 82,
    asset: "铜金比", source: "两状态马尔可夫切换", confidence: "0.76", window: "60 个交易日",
    summary: "铜金比与黄金动量形成同向确认，商品层由震荡切换为牛市，但需关注美元走强的反向约束。",
    evidence: ["铜金比突破过去 60 日 80% 分位", "黄金 20 日动量维持正值", "商品层牛市后验概率 0.76"]
  },
  {
    id: "s3", category: "债券", priority: "medium", title: "期限利差收窄至近一年 18% 分位", time: "09:12", score: 74,
    asset: "中债 10Y-1Y", source: "期限利差分位", confidence: "0.69", window: "250 个交易日",
    summary: "曲线平坦化速度加快，防御资产仍有配置价值，但继续拉长久期的边际收益下降。",
    evidence: ["期限利差当前 42 bp，单日收窄 3 bp", "当前处于近一年 18% 分位", "债券层维持震荡判断"]
  },
  {
    id: "s4", category: "宏观", priority: "medium", title: "公布意外指数连续两期高于预期", time: "08:55", score: 71,
    asset: "宏观意外", source: "静态因子模型", confidence: "0.66", window: "2 个发布期",
    summary: "增长端公布意外改善，与股票动量信号相互印证；通胀端尚未形成一致方向。",
    evidence: ["增长意外指数连续两期为正", "生产端指标好于市场中位预期", "通胀意外指数仍处中性区间"]
  },
  {
    id: "s5", category: "汇率", priority: "low", title: "美元兑人民币波动率回落至中性区间", time: "08:30", score: 63,
    asset: "USD/CNY", source: "水平趋势斜率", confidence: "0.61", window: "20 个交易日",
    summary: "汇率波动对跨资产模型的边际影响下降，当前不触发独立仓位调整。",
    evidence: ["20 日实现波动率回落至 48% 分位", "中间价趋势斜率接近零", "汇率层维持震荡状态"]
  }
];

const researchAssets = {
  macro: { tab: "宏观", title: "宏观研究", model: "因子上的马尔可夫切换", thesis: "增长意外改善而通胀约束未除，宏观环境支持结构性风险暴露，不支持全面提杠杆。", direction: "中性偏多", confidence: "0.68", metric: "增长意外 +0.22", date: "2026-09-30", trend: [42, 44, 43, 48, 51, 50, 56, 61, 64], compare: [40, 41, 42, 43, 43, 44, 45, 46, 47], models: ["静态因子模型", "因子上的马尔可夫切换", "发布与陈旧度核验"] },
  fx: { tab: "汇率", title: "汇率研究", model: "两状态马尔可夫切换", thesis: "美元兑人民币趋势斜率收敛，波动率回归中性；汇率暂不构成跨资产组合的主要矛盾。", direction: "中性", confidence: "0.61", metric: "20 日波动 2.1%", date: "2026-10-30", trend: [58, 55, 53, 50, 52, 48, 47, 45, 44], compare: [50, 50, 50, 50, 50, 50, 50, 50, 50], models: ["两状态马尔可夫切换", "水平趋势斜率", "中间价与波动"] },
  bond: { tab: "债券", title: "债券研究", model: "期限利差分位", thesis: "期限利差快速平坦化，防御价值仍在，但久期策略的赔率较前期下降，建议转向中性久期。", direction: "防御", confidence: "0.69", metric: "期限利差 42 bp", date: "2026-10-30", trend: [68, 65, 63, 59, 56, 51, 47, 44, 42], compare: [60, 60, 59, 58, 58, 57, 56, 55, 55], models: ["期限利差分位", "利差上的马尔可夫切换", "曲线数字与特征"] },
  commodity: { tab: "商品", title: "商品研究", model: "铜金比与黄金动量", thesis: "铜金比上行与黄金正动量共同确认商品景气改善，短期维持积极，但需设置美元走强反向条件。", direction: "积极", confidence: "0.76", metric: "铜金比 1.04", date: "2026-10-30", trend: [43, 45, 47, 46, 52, 56, 58, 63, 68], compare: [45, 45, 46, 47, 47, 48, 49, 49, 50], models: ["铜金比与黄金动量", "单序列两状态切换", "锚点数字核验"] },
  equity: { tab: "股票", title: "股票研究", model: "高斯隐马尔可夫 + PELT", thesis: "动量因子出现正向变点，市场宽度与成交额同步改善；建议从防御均衡转向中性偏多，而非追逐单一高弹性行业。", direction: "中性偏多", confidence: "0.81", metric: "动量因子 0.34", date: "2026-10-30", trend: [38, 41, 39, 44, 47, 52, 50, 58, 64], compare: [42, 43, 43, 44, 45, 46, 47, 47, 48], models: ["高斯隐马尔可夫", "PELT 变点检测", "横截面因子与主成分"] }
};

const newsItems = [
  { id: "n1", category: "研究报告", source: "桂观研究 · 演示摘要", time: "10:30", sentiment: "正面", title: "跨资产状态复核：权益动量改善，商品景气确认", summary: "五层资产模型出现两组同向信号，权益与商品的风险预算值得关注。", callout: "研究结论：当前更适合进行结构性风险预算调整，而不是全面切换至进攻组合。", paragraphs: ["截至 2026-10-30，股票层动量因子出现正向变点，商品层则由铜金比与黄金动量共同确认状态改善。两类信号方向一致，但宏观与债券层仍保持震荡判断。", "从证据强度看，权益信号的置信度为 0.81，高于商品信号的 0.76。汇率层影响回落，意味着跨资产模型的主要矛盾重新集中到增长与风险偏好的变化。"], section: "需要跟踪的反向条件", ending: "若成交额重新跌至 20 日均值以下，或美元指数快速上行，应降低当前信号权重，并复核权益与商品的配置建议。" },
  { id: "n2", category: "财经新闻", source: "演示资讯流", time: "09:52", sentiment: "中性", title: "市场成交额较二十日均值回升，宽基指数表现分化", summary: "成交额回升为动量信号提供流动性证据，但指数间分化仍然明显。", callout: "数据提示：成交额改善是必要证据，不应单独视为趋势确认。", paragraphs: ["演示行情切片显示，沪深300成交额较二十日均值高 11.6%，但不同宽基指数之间的收益表现仍有差异。", "结合横截面因子观察，当前改善更多体现为结构性动量增强，而非所有板块同步上行。"], section: "与模型信号的关系", ending: "该资讯与 PELT 变点结果形成相互印证，可作为股票层信号的辅助证据，最终判断仍以组合回测与风险约束为准。" },
  { id: "n3", category: "公司公告", source: "公告样例 · 非真实公告", time: "09:20", sentiment: "中性", title: "样例公司披露季度经营数据，现金流质量保持稳健", summary: "公告结构化切片用于演示公告与公司研究之间的证据关联。", callout: "合规提示：本内容为界面演示样例，不构成任何真实公司的公告或投资建议。", paragraphs: ["公告切片展示经营收入、现金流与资产负债项目的统一阅读方式。用户可以从公告直接回到公司研究视图，核对指标口径与历史变化。", "结构化数据保留公告原文位置与发布时间，避免研究结论与原始证据脱节。"], section: "研究关联", ending: "在正式应用中，该页面将支持公告原文、指标切片与研究笔记之间的双向跳转。" },
  { id: "n4", category: "研究报告", source: "模型监测 · 演示摘要", time: "08:45", sentiment: "混杂", title: "期限利差进入低分位，久期策略边际赔率下降", summary: "债券层维持震荡，曲线平坦化提示需要重新评估久期暴露。", callout: "模型提示：低分位并不直接等价于反转，需要与趋势和流动性条件联合判断。", paragraphs: ["期限利差当前处于近一年 18% 分位，单日收窄 3 个基点。防御资产仍有配置意义，但继续增加久期的收益风险比下降。", "债券模型尚未触发趋势反转信号，因此当前建议以中性久期和组合再平衡为主。"], section: "后续核验", ending: "若利差停止收窄并重新回到历史中位区间，可再次评估久期策略；若平坦化延续，则需控制利率风险暴露。" }
];

const explorerSeries = {
  "沪深300": { code: "000300.SH", group: "行情 · 指数", values: [38, 42, 40, 45, 47, 52, 50, 57, 62], latest: "4,621.08", change: "+0.72%", amount: "3,842 亿元" },
  "中证500": { code: "000905.SH", group: "行情 · 指数", values: [45, 43, 46, 44, 48, 50, 53, 52, 55], latest: "6,784.32", change: "+0.28%", amount: "2,516 亿元" },
  "中债 10Y": { code: "CGB10Y", group: "行情 · 债券", values: [62, 60, 58, 56, 55, 52, 50, 49, 47], latest: "1.82%", change: "-1.4 bp", amount: "—" },
  "伦敦金": { code: "XAU.LN", group: "行情 · 商品", values: [42, 44, 46, 49, 51, 54, 53, 58, 61], latest: "2,756.40", change: "+0.46%", amount: "—" },
  "美元兑人民币": { code: "USDCNY.FX", group: "行情 · 汇率", values: [55, 54, 56, 53, 52, 50, 51, 49, 48], latest: "7.1182", change: "-0.08%", amount: "—" }
};

const viewTitles = {
  workbench: "决策工作台", status: "状态看板", lite: "一屏看板", invest: "投资看板", heatmap: "状态热力图",
  signals: "信号中心", research: "智能研究", models: "模型库", cross: "交叉研究",
  explorer: "数据浏览器", news: "资讯证据", sponsor: "主办方面板",
  "data-governance": "数据治理", "system-admin": "系统管理"
};

const marketLayers = [
  { name: "宏观", code: "宏", date: "2026-09", state: "收缩", tag: "tag-warning", note: "价格压力偏高", model: "规则 + 静态因子", algo: "PMI 相对 50；PMI、CPI、M2、SHIBOR 标准化后的第一主成分对照历史中位数", number: "因子相对中位数 -1.30", evidence: "第一主成分 -1.30，历史中位数 -0.63；制造业 PMI 50.10 在荣枯线上方，与因子方向不一致。" },
  { name: "汇率", code: "汇", date: "2026-11-02", state: "波动回落", tag: "", note: "贬值压力缓和", model: "马尔可夫切换", algo: "中间价对数变动的两状态高斯马尔可夫切换，后验低于 0.60 记为盘整", number: "20 日波动 2.1%", evidence: "中间价趋势斜率接近零，波动率回落至中性区间，暂不改变跨资产配置。" },
  { name: "债券", code: "债", date: "2026-10-30", state: "利差走窄", tag: "", note: "曲线继续平坦化", model: "利差两状态切换", algo: "5 年减 1 年利差的一阶差分两状态切换，高均值状态表示利差走阔", number: "期限利差 42 bp", evidence: "利差处于近一年 18% 分位，防御价值仍在，但拉长久期的边际赔率下降。" },
  { name: "商品", code: "商", date: "2026-10-30", state: "景气改善", tag: "tag-up", note: "铜金比上行", model: "铜金比与黄金动量", algo: "铜金比历史分位与黄金 20 日动量共同确认，单序列切换不代表整体商品状态", number: "铜金比 3.70", evidence: "铜金比处于 73.1% 历史分位，黄金动量维持正值，商品层后验 0.76。" },
  { name: "股票", code: "股", date: "2026-10-30", state: "震荡偏强", tag: "tag-warning", note: "动量正向变点", model: "高斯隐马尔可夫 + PELT", algo: "指数日收益高斯隐马尔可夫状态识别，叠加横截面动量 PELT 变点检测", number: "动量因子 0.34", evidence: "沪深300 成交额较 20 日均值高 11.6%，市场宽度同步改善，但尚未转为全面进攻信号。" }
];

const investMetrics = [
  { name: "美林时钟", value: "过热", tag: "tag-up", detail: "PMI 由 49.80 升至 50.10，CPI 同比由 0.80 升至 0.90；周期位置偏向商品，不等同于牛熊标签。" },
  { name: "铜金比", value: "增长预期偏强", tag: "tag-up", detail: "比值 3.6977，历史分位 73.1，日期 2026-10-30；升级版以 60 为琥珀阈值。" },
  { name: "金油比", value: "中性", tag: "", detail: "比值 35.7966，历史分位 41.9，日期 2026-10-20；不高于 40 才转另一侧。" },
  { name: "股债相关性", value: "近零", tag: "tag-warning", detail: "沪深300 日收益与 10 年国债收益率变动的 60 日相关 0.01，截止 2026-10-30。" }
];

const investMacroRows = [
  ["制造业 PMI", "50.10", "2026-09-30", "处于荣枯线上方"],
  ["工业增加值同比", "5.50%", "2026-09-30", "单位为百分比"],
  ["社融存量同比", "7.10%", "2026-09-30", "信用扩张速度"],
  ["CPI 同比", "0.90%", "2026-09-30", "价格压力偏高"],
  ["PPI 同比", "5.00%", "2026-09-30", "与 CPI 方向需分开解读"],
  ["M2 同比", "8.30%", "2026-09-30", "宏观因子载荷最大项"]
];

const heatmapVolRows = [
  ["沪深300", "16.2%", "价格回报波动"],
  ["贵州茅台", "24.7%", "个股波动高于宽基"],
  ["中债 1 年", "2.1%", "收益率序列波动，不要当成价格回报"],
  ["伦敦金", "14.3%", "商品锚点波动"],
  ["美元兑人民币", "4.1%", "汇率波动回落"]
];

const modelLibrary = {
  全部: [],
  宏观: [
    { name: "宏观静态因子", version: "1.0.0", algo: "第一主成分", constraint: "四个指标都已发布的月份少于 12 个时留空；月频不能当日频。", validity: "有限：阈值或映射定义，无样本外预测检验。" },
    { name: "因子两状态切换", version: "1.0.0", algo: "两状态高斯切换", constraint: "共同月份少于 24 个则不拟合；观测是因子得分，不取对数。", validity: "有限：只描述得分分段。" },
    { name: "PMI 阈值", version: "1.0.0", algo: "阈值映射", constraint: "只使用制造业 PMI 与 50 的关系，不并入日频状态。", validity: "有限：无样本外检验。" }
  ],
  汇率: [
    { name: "中间价两状态切换", version: "1.0.0", algo: "两状态高斯切换", constraint: "只使用中间价序列；观测至少 61 个。", validity: "有限：切换只描述中间价分段。" },
    { name: "中间价水平斜率", version: "1.0.0", algo: "水平趋势斜率", constraint: "不替代两状态切换；广义美元不是该模型输入。", validity: "有限：描述性工具。" }
  ],
  债券: [
    { name: "利差两状态切换", version: "1.0.0", algo: "两状态高斯切换", constraint: "利差可以为负，禁止先取对数；差分少于 60 个不拟合。", validity: "有限：描述利差变化分段。" },
    { name: "期限利差分位", version: "1.0.0", algo: "历史分位", constraint: "不把三条收益率曲线混成一个价格模型。", validity: "有限：分位不等于反转信号。" }
  ],
  商品: [
    { name: "伦敦金两状态切换", version: "1.0.0", algo: "两状态高斯切换", constraint: "只锁定伦敦金序列；铜和布伦特不能进入该模型。", validity: "有限：单序列切换不代表商品整体状态。" },
    { name: "铜金比与黄金动量", version: "1.0.0", algo: "比值分位 + 动量", constraint: "单位不同的锚点不放进同一状态模型。", validity: "有限：用于交叉确认，不是独立择时。" }
  ],
  股票: [
    { name: "配置权重规则", version: "regime-rule-v1", algo: "状态映射", constraint: "输入是股票状态代码，不是 ERP；未知代码按震荡处理。", validity: "有限：规则映射，不得内插权重。" },
    { name: "规则基线", version: "1.0.0", algo: "20 日涨跌阈值", constraint: "涨跌超过 3% 才记牛或熊，其余记震荡。", validity: "有限：作为 HMM 的方向粗对照。" },
    { name: "横截面因子", version: "1.0.0", algo: "动量与估值打分", constraint: "不做未来函数，不使用未披露财务数据。", validity: "有限：只用于结构比较。" },
    { name: "高斯隐马尔可夫", version: "1.0.0", algo: "六类状态识别", constraint: "状态带波动维度，不能与四分类基线混称。", validity: "有限：无样本外择时检验。" },
    { name: "PELT 变点", version: "pelt-l2-v1", algo: "均值分段变点", constraint: "只识别已入库收益序列上的变点，不做外推。", validity: "有限：变点不等于趋势确认。" }
  ],
  交叉: [
    { name: "五层对齐", version: "1.0.0", algo: "描述性对照", constraint: "不是联合预测，不能写成分类准确率；不改配置权重。", validity: "有限：只统计两边都非中性的同向占比。" },
    { name: "四维联合状态", version: "1.0.0", algo: "联合状态训练", constraint: "单独训练，不覆盖五层已算好的标签。", validity: "有限：用于联合观察，不直接改权益/防御权重。" }
  ]
};
modelLibrary.全部 = Object.entries(modelLibrary).filter(([key]) => key !== "全部").flatMap(([, items]) => items);

const sponsorResults = [
  { group: "汇率", metric: "美元指数 DXY", value: "-0.4744", date: "2026-04-30", note: "主办方计算结果，仅备查" },
  { group: "债券", metric: "10 年减 1 年", value: "0.5853", date: "2026-04-30", note: "状态记为倒挂" },
  { group: "债券", metric: "5 年", value: "1.4788", date: "2026-04-30", note: "曲线中段" },
  { group: "债券", metric: "30 年", value: "2.2180", date: "2026-04-30", note: "长端收益率" },
  { group: "商品", metric: "伦敦金现货指数", value: "0.4445", date: "2026-04-30", note: "商品锚点" },
  { group: "商品", metric: "COMEX 铜期货", value: "0.5212", date: "2026-04-30", note: "与铜金比互为验证" },
  { group: "股票", metric: "沪深300", value: "0.2696", date: "2026-04-30", note: "主办方口径指数" },
  { group: "股票", metric: "标普500", value: "0.3929", date: "2026-04-30", note: "海外对照" },
  { group: "股票", metric: "同向比例", value: "0.2539", date: "2026-04-30", note: "重叠日数 571" }
];

const crossAlignRows = [
  ["股票与汇率", "0.0%", "可比 30 天"],
  ["股票与债券", "—", "可比 0 天"],
  ["股票与商品", "25.0%", "可比 12 天"],
  ["股票与宏观", "0.0%", "可比 38 天"]
];

const backfillSteps = [
  ["核对已有行情", "统计当前库里的日线范围和行数；已入库部分不重导、不删除。"],
  ["补指数", "补充沪深300 等指数；标准日频已有行则整段跳过。"],
  ["补汇率、债券和商品", "按读取到的代码前缀写入行情表；已有代码不覆盖。"],
  ["补宏观", "写入 PMI、CPI、M2、SHIBOR、PPI 等；三张宏观表已有行时不重灌。"],
  ["补资讯", "写入本地新闻；已有文档按文档编号保留，不覆盖。"],
  ["汇总市场宽度", "宽度表为空时，用已入库个股计算涨跌家数与站上均线比例。"]
];

const modelCalcSteps = [
  ["计算日频特征", "对指数、个股与跨资产计算波动和动量；已有特征跳过。"],
  ["收益变点", "对指数日收益做 PELT 均值分段；已有分段不重算。"],
  ["规则基线", "用同一条收盘的 20 日涨跌写规则状态。"],
  ["状态与证据链", "生成市场状态判定，并写入可追溯证据。"]
];

let currentView = "workbench";
let currentSignal = "s1";
let signalFilter = "全部";
let chartMode = "regime";
let currentAsset = "equity";
let currentModels = { macro: 1, fx: 0, bond: 0, commodity: 0, equity: 1 };
let currentNews = "n1";
let newsFilter = "全部";
let newsSource = "全部来源";
let newsPage = 1;
let systemTab = "pipeline";
let selectedSeries = "沪深300";
let investMode = "classic";
let modelAsset = "股票";
let explorerChartType = "折线";
let explorerRange = "近1年";
let explorerMetric = "收盘";
let explorerIndexed = false;
let toastTimer;

const view = document.getElementById("view");
const dialog = document.getElementById("app-dialog");
const dialogTitle = document.getElementById("dialog-title");
const dialogEyebrow = document.getElementById("dialog-eyebrow");
const dialogContent = document.getElementById("dialog-content");

function sparkline(values) {
  const min = Math.min(...values);
  const max = Math.max(...values);
  const range = max - min || 1;
  const points = values.map((value, index) => `${(index / (values.length - 1)) * 104 + 2},${30 - ((value - min) / range) * 25}`).join(" ");
  return `<svg class="sparkline" viewBox="0 0 108 34" aria-hidden="true"><path d="M${points.replaceAll(" ", " L")}"/></svg>`;
}

function lineChart(mode = "regime") {
  let values;
  let compare;
  let label;
  let compareLabel;
  let unit = "";
  if (mode === "allocation") {
    values = [42, 43, 44, 43, 45, 47, 46, 49, 52];
    compare = [50, 50, 50, 50, 50, 50, 50, 50, 50];
    label = "权益风险预算";
    compareLabel = "中性基准";
    unit = "%";
  } else if (mode === "volatility") {
    values = [18, 21, 19, 24, 27, 23, 22, 20, 19];
    compare = [20, 20, 20, 20, 20, 20, 20, 20, 20];
    label = "20 日波动率";
    compareLabel = "波动中枢";
    unit = "%";
  } else if (mode === "research") {
    const asset = researchAssets[currentAsset];
    values = asset.trend;
    compare = asset.compare;
    label = asset.metric.split(" ")[0];
    compareLabel = "历史基准";
  } else if (mode === "explorer") {
    values = explorerSeries[selectedSeries].values;
    compare = values.map((_, index) => 45 + index * 0.6);
    label = selectedSeries;
    compareLabel = "20 日趋势";
  } else {
    values = [45, 48, 46, 52, 55, 58, 56, 61, 64];
    compare = [50, 50, 50, 50, 50, 50, 50, 50, 50];
    label = "状态强度";
    compareLabel = "中性阈值";
  }
  const width = 760;
  const height = 278;
  const maxValue = Math.max(20, Math.ceil(Math.max(...values, ...compare) / 20) * 20);
  const xAt = (index) => 62 + index * (646 / (values.length - 1));
  const yAt = (value) => 218 - (value / maxValue) * 172;
  const points = values.map((value, index) => `${xAt(index).toFixed(1)},${yAt(value).toFixed(1)}`);
  const comparePoints = compare.map((value, index) => `${xAt(index).toFixed(1)},${yAt(value).toFixed(1)}`);
  const dates = ["09/30", "10/09", "10/12", "10/15", "10/20", "10/23", "10/27", "10/29", "10/30"];
  const grid = [0, 0.25, 0.5, 0.75, 1].map((ratio) => {
    const y = 218 - ratio * 172;
    return `<line class="chart-grid-line" x1="62" y1="${y}" x2="708" y2="${y}"/><text class="chart-axis-text" x="49" y="${y + 5}" text-anchor="end">${Math.round(maxValue * ratio)}${unit}</text>`;
  }).join("");
  const xLabels = dates.map((date, index) => index % 2 === 0 || index === dates.length - 1 ? `<text class="chart-axis-text" x="${xAt(index)}" y="250" text-anchor="middle">${date}</text>` : "").join("");
  const circles = points.map((point, index) => index === points.length - 1 ? `<circle class="chart-point" cx="${point.split(",")[0]}" cy="${point.split(",")[1]}" r="5"/>` : "").join("");
  return `<div class="chart-wrap"><svg class="chart-svg" viewBox="0 0 ${width} ${height}" role="img" aria-label="${label}与${compareLabel}的演示趋势图">
    ${grid}${xLabels}
    <path class="chart-area" d="M${xAt(0)},218 L${points.join(" L")} L${xAt(values.length - 1)},218 Z"/>
    <polyline class="chart-secondary-line" points="${comparePoints.join(" ")}"/>
    <polyline class="chart-main-line" points="${points.join(" ")}"/>${circles}
  </svg></div><div class="chart-legend"><span class="legend-item"><i class="legend-line"></i>${label}</span><span class="legend-item"><i class="legend-line accent"></i>${compareLabel}</span></div>`;
}

function pageHeading(eyebrow, title, description, actions = "") {
  return `<div class="page-heading"><div><p class="eyebrow">${eyebrow}</p><h1>${title}</h1><p>${description}</p></div><div class="heading-actions">${actions}</div></div>`;
}

function signalItem(signal) {
  return `<button class="signal-item ${currentSignal === signal.id ? "is-selected" : ""}" type="button" data-signal="${signal.id}" data-open-detail="true"><span class="signal-priority ${signal.priority}"></span><span class="signal-content"><strong>${signal.title}</strong><span class="signal-meta"><span class="tag">${signal.category}</span><span>${signal.time}</span><span>·</span><span>${signal.source}</span></span></span><span class="signal-score">${signal.score}<small>信号强度</small></span></button>`;
}

function workbenchView() {
  return `${pageHeading("INVESTMENT COMMAND CENTER", "决策工作台", "把市场状态、优先信号与研究证据放在同一决策上下文中。", `<span class="demo-note">演示数据 · 非实盘</span><button class="btn btn-secondary" type="button" data-action="customize">${icon("settings")}自定义视图</button><button class="btn" type="button" data-action="generate-report">${icon("file")}生成投研简报</button>`)}
  <section class="market-ribbon" aria-label="主要市场行情">
    <div class="market-quote"><div class="quote-label"><span>沪深300</span><span>000300.SH</span></div><div class="quote-value"><strong>4,621.08</strong><span class="quote-change up">+0.72%</span></div></div>
    <div class="market-quote"><div class="quote-label"><span>中证500</span><span>000905.SH</span></div><div class="quote-value"><strong>6,784.32</strong><span class="quote-change up">+0.28%</span></div></div>
    <div class="market-quote"><div class="quote-label"><span>中债 10Y</span><span>收益率</span></div><div class="quote-value"><strong>1.82%</strong><span class="quote-change down">-1.4 bp</span></div></div>
    <div class="market-quote"><div class="quote-label"><span>伦敦金</span><span>XAU.LN</span></div><div class="quote-value"><strong>2,756.40</strong><span class="quote-change up">+0.46%</span></div></div>
    <div class="market-quote"><div class="quote-label"><span>美元兑人民币</span><span>USDCNY</span></div><div class="quote-value"><strong>7.1182</strong><span class="quote-change down">-0.08%</span></div></div>
  </section>
  <div class="dashboard-grid">
    <section class="panel span-7">
      <div class="panel-head"><div class="panel-title-group"><h2>市场状态</h2><span class="tag tag-primary">HMM 综合模型</span></div><span class="muted">截至 2026-10-30</span></div>
      <div class="panel-body">
        <div class="regime-layout"><div><h3 class="regime-state">震荡偏强</h3><p class="regime-summary">方向：中性偏多 · 权益与商品信号同向改善</p><div class="confidence-row"><span>综合后验置信度</span><strong>0.68</strong></div><div class="meter" aria-label="综合后验置信度 68%"><span style="width:68%"></span></div><div class="rule-comparison">${icon("check")}规则基线：震荡 <span class="tag tag-accent">与模型同向</span></div></div>
        <div class="regime-probabilities"><div class="probability"><span>震荡</span><div class="meter"><span style="width:68%"></span></div><strong>68%</strong></div><div class="probability"><span>牛市</span><div class="meter"><span style="width:21%"></span></div><strong>21%</strong></div><div class="probability"><span>熊市</span><div class="meter"><span style="width:11%"></span></div><strong>11%</strong></div></div></div>
        <div class="allocation-block"><div><div class="allocation-label"><span>权益风险预算</span><strong>46%</strong></div><div class="allocation-track"><span style="width:46%"></span><span style="width:54%"></span></div></div><div><div class="allocation-label"><span>防御风险预算</span><strong>54%</strong></div><div class="allocation-track"><span style="width:54%;background:var(--accent)"></span><span style="width:46%"></span></div></div></div>
      </div>
      <div class="panel-foot">模型结论用于研究辅助，不构成自动交易指令。下一复核时点：2026-11-02 收盘后。</div>
    </section>
    <section class="panel span-5">
      <div class="panel-head"><div><h2>优先信号</h2><p>按强度与证据完整度排序</p></div><button class="text-button" type="button" data-view="signals">全部信号${icon("arrow-up-right")}</button></div>
      <div class="signal-list">${signals.slice(0, 4).map(signalItem).join("")}</div>
    </section>
    <section class="panel span-8">
      <div class="panel-head"><div><h2>市场状态演变</h2><p>近 20 个交易日 · 每日收盘后更新</p></div><div class="segmented" aria-label="图表指标"><button class="${chartMode === "regime" ? "is-active" : ""}" type="button" data-chart-mode="regime">状态强度</button><button class="${chartMode === "allocation" ? "is-active" : ""}" type="button" data-chart-mode="allocation">权益预算</button><button class="${chartMode === "volatility" ? "is-active" : ""}" type="button" data-chart-mode="volatility">波动率</button></div></div>
      <div class="panel-body">${lineChart(chartMode)}</div>
    </section>
    <section class="panel span-4">
      <div class="panel-head"><h2>研究助手</h2><span class="tag tag-accent">证据已关联</span></div>
      <div class="panel-body"><div class="assistant-intro"><span class="assistant-symbol">${icon("research")}</span><div><strong>今日研究摘要</strong><span>基于 5 个模型与 12 条证据</span></div></div><p class="assistant-summary">市场仍处于震荡框架，但权益动量与商品景气同步改善。建议将组合从防御均衡调整为中性偏多，并保留 54% 防御预算应对宏观数据真空期。</p><ul class="evidence-list"><li><button type="button" data-view="research">权益动量正向变点，置信度 0.81</button></li><li><button type="button" data-view="signals">商品层切换至牛市，后验 0.76</button></li><li><button type="button" data-view="news">成交额较二十日均值高 11.6%</button></li></ul><form class="assistant-compose" id="assistant-form"><input id="assistant-question" aria-label="向研究助手提问" placeholder="追问证据或反向条件"><button class="btn btn-secondary" type="submit" aria-label="提交问题">${icon("send")}</button></form></div>
    </section>
    <section class="panel span-12">
      <div class="panel-head"><div><h2>跨资产状态矩阵</h2><p>统一查看方向、决定指标与证据日期</p></div><button class="text-button" type="button" data-view="research">进入智能研究${icon("arrow-up-right")}</button></div>
      <div class="table-wrap"><table class="data-table"><thead><tr><th>资产层</th><th>近期状态强度</th><th>当前状态</th><th>方向研判</th><th class="numeric">决定指标</th><th>证据截至</th><th></th></tr></thead><tbody>
        <tr><td><div class="asset-name"><span class="asset-code">宏</span><strong>宏观</strong></div></td><td>${sparkline(researchAssets.macro.trend)}</td><td><span class="tag tag-warning">中性</span></td><td>结构性改善</td><td class="numeric">+0.22</td><td>2026-09-30</td><td><button class="text-button" type="button" data-research-asset="macro">研究</button></td></tr>
        <tr><td><div class="asset-name"><span class="asset-code">汇</span><strong>汇率</strong></div></td><td>${sparkline(researchAssets.fx.trend)}</td><td><span class="tag">震荡</span></td><td>影响回落</td><td class="numeric">2.1%</td><td>2026-10-30</td><td><button class="text-button" type="button" data-research-asset="fx">研究</button></td></tr>
        <tr><td><div class="asset-name"><span class="asset-code">债</span><strong>债券</strong></div></td><td>${sparkline(researchAssets.bond.trend)}</td><td><span class="tag">震荡</span></td><td>中性久期</td><td class="numeric">42 bp</td><td>2026-10-30</td><td><button class="text-button" type="button" data-research-asset="bond">研究</button></td></tr>
        <tr><td><div class="asset-name"><span class="asset-code">商</span><strong>商品</strong></div></td><td>${sparkline(researchAssets.commodity.trend)}</td><td><span class="tag tag-up">牛市</span></td><td class="up">积极</td><td class="numeric">1.04</td><td>2026-10-30</td><td><button class="text-button" type="button" data-research-asset="commodity">研究</button></td></tr>
        <tr><td><div class="asset-name"><span class="asset-code">股</span><strong>股票</strong></div></td><td>${sparkline(researchAssets.equity.trend)}</td><td><span class="tag tag-warning">震荡</span></td><td class="up">中性偏多</td><td class="numeric">0.34</td><td>2026-10-30</td><td><button class="text-button" type="button" data-research-asset="equity">研究</button></td></tr>
      </tbody></table></div>
    </section>
  </div>`;
}

function signalDetail(signal) {
  return `<div class="panel-body"><div class="detail-hero"><span class="tag tag-${signal.priority === "high" ? "up" : "warning"}">${signal.priority === "high" ? "高优先级" : signal.priority === "medium" ? "中优先级" : "观察"}</span><h2>${signal.title}</h2><p>${signal.summary}</p></div><div class="detail-grid"><div class="detail-stat"><span>信号强度</span><strong>${signal.score} / 100</strong></div><div class="detail-stat"><span>模型置信度</span><strong>${signal.confidence}</strong></div><div class="detail-stat"><span>关联标的</span><strong>${signal.asset}</strong></div><div class="detail-stat"><span>观察窗口</span><strong>${signal.window}</strong></div></div><div class="detail-section"><h3>可追溯证据</h3><ul class="evidence-list">${signal.evidence.map((item) => `<li>${item}</li>`).join("")}</ul></div><div class="detail-section"><h3>建议动作</h3><p>将信号加入研究清单，结合组合风险约束复核；不将单一模型信号直接转化为交易指令。</p></div><div class="detail-actions"><button class="btn" type="button" data-action="save-signal">${icon("bookmark")}加入研究清单</button><button class="btn btn-secondary" type="button" data-research-asset="${signal.category === "股票" ? "equity" : signal.category === "商品" ? "commodity" : signal.category === "债券" ? "bond" : signal.category === "宏观" ? "macro" : "fx"}">核验研究证据</button></div></div>`;
}

function signalsView() {
  const filtered = signalFilter === "全部" ? signals : signals.filter((signal) => signal.category === signalFilter);
  if (!filtered.some((signal) => signal.id === currentSignal) && filtered.length) currentSignal = filtered[0].id;
  const selected = signals.find((signal) => signal.id === currentSignal) || filtered[0];
  return `${pageHeading("SIGNAL INTELLIGENCE", "信号中心", "从模型触发到证据核验，统一管理信号优先级、状态与研究动作。", `<button class="btn btn-secondary" type="button" data-action="refresh-signals">${icon("refresh")}刷新信号</button><button class="btn" type="button" data-action="create-rule">${icon("plus")}新建监控规则</button>`)}
  <section class="metric-strip" aria-label="信号概况"><div class="metric-item"><span>活跃信号</span><strong>12</strong></div><div class="metric-item"><span>高优先级</span><strong class="up">3</strong></div><div class="metric-item"><span>证据已核验</span><strong>8</strong></div><div class="metric-item"><span>今日新增</span><strong>5</strong></div></section>
  <div class="filter-bar"><div class="filter-tabs" aria-label="按资产筛选信号">${["全部", "宏观", "汇率", "债券", "商品", "股票"].map((filter) => `<button class="filter-tab ${signalFilter === filter ? "is-active" : ""}" type="button" data-signal-filter="${filter}">${filter}</button>`).join("")}</div><span class="demo-note">模型每日收盘后复核</span></div>
  <div class="dashboard-grid"><section class="panel span-7"><div class="panel-head"><div><h2>信号队列</h2><p>${filtered.length} 条当前筛选结果</p></div><span class="tag">按强度降序</span></div><div class="table-wrap"><table class="data-table"><thead><tr><th>信号</th><th>资产</th><th>触发时间</th><th class="numeric">强度</th></tr></thead><tbody>${filtered.map((signal) => `<tr class="signal-table-row ${currentSignal === signal.id ? "is-selected" : ""}" data-signal="${signal.id}" tabindex="0"><td><strong>${signal.title}</strong><br><span class="muted">${signal.source}</span></td><td><span class="tag">${signal.category}</span></td><td>${signal.time}</td><td class="numeric"><strong>${signal.score}</strong></td></tr>`).join("")}</tbody></table></div></section><aside class="panel span-5" aria-label="选中信号详情">${selected ? signalDetail(selected) : '<div class="empty-state">当前筛选下暂无信号，请切换资产类别。</div>'}</aside></div>`;
}

function researchView() {
  const asset = researchAssets[currentAsset];
  const activeModel = currentModels[currentAsset];
  return `${pageHeading("RESEARCH WORKSPACE", "智能研究", "五类资产共享研究空间，模型、结论与证据保持同一上下文。", `<button class="btn btn-secondary" type="button" data-action="export-research">${icon("download")}导出研究摘要</button><button class="btn" type="button" data-action="generate-report">${icon("file")}形成投研观点</button>`)}
  <div class="asset-tabs" role="tablist" aria-label="资产研究类别">${Object.entries(researchAssets).map(([key, item]) => `<button class="asset-tab ${currentAsset === key ? "is-active" : ""}" type="button" role="tab" aria-selected="${currentAsset === key}" data-research-asset="${key}">${item.tab}研究</button>`).join("")}</div>
  <div class="dashboard-grid"><section class="panel span-8"><div class="panel-head"><div><h2>${asset.title} · 当前结论</h2><p>${asset.model} · 截至 ${asset.date}</p></div><span class="tag tag-primary">方向：${asset.direction}</span></div><div class="panel-body"><div class="research-meta"><span class="tag tag-accent">置信度 ${asset.confidence}</span><span class="tag">决定指标 ${asset.metric}</span><span class="tag">证据完整</span></div><p class="research-thesis">${asset.thesis}</p>${lineChart("research")}</div><div class="panel-foot">研究结论同时保留模型版本、指标口径和反向条件，不以单一涨跌预测替代研究过程。</div></section>
  <aside class="panel span-4"><div class="panel-head"><div><h2>模型与工具</h2><p>切换模型以复核结论</p></div></div><div class="panel-body"><div class="model-list">${asset.models.map((model, index) => `<button class="model-option ${activeModel === index ? "is-active" : ""}" type="button" data-model-index="${index}"><span class="model-radio"></span><span><strong>${model}</strong><span>${index === activeModel ? "当前研究模型 · 已接入" : "可用于交叉核验 · 已接入"}</span></span></button>`).join("")}</div><div class="detail-section"><h3>反向条件</h3><p>若决定指标回落至中性阈值下方，或价格与成交额出现背离，则降低当前结论权重并重新评估。</p></div><button class="btn btn-secondary" style="width:100%;margin-top:22px" type="button" data-action="run-model">${icon("refresh")}重新运行当前模型</button></div></aside>
  <section class="panel span-12"><div class="panel-head"><div><h2>证据链与研究过程</h2><p>从原始数据到投研观点的可追溯路径</p></div><button class="text-button" type="button" data-view="news">查看全部资讯证据${icon("arrow-up-right")}</button></div><div class="panel-body"><div class="timeline"><article class="timeline-item"><time>08:30 · 数据层</time><h3>指标口径与陈旧度通过核验</h3><p>决定指标更新至 ${asset.date}，空值未参与插值。</p></article><article class="timeline-item"><time>09:00 · 模型层</time><h3>${asset.model}完成复核</h3><p>输出方向为${asset.direction}，模型置信度 ${asset.confidence}。</p></article><article class="timeline-item"><time>10:30 · 研究层</time><h3>形成当前研究结论</h3><p>已关联 3 条模型证据与 2 条资讯证据，等待人工确认。</p></article></div></div></section></div>`;
}

function explorerView() {
  const series = explorerSeries[selectedSeries];
  return `${pageHeading("DATA BROWSER", "数据浏览器", "按已入库内容分类浏览；时序以图为主，空值留白，不把公开源与主办方序列并进同一张图。", `<button class="btn btn-secondary" type="button" data-action="save-query">${icon("bookmark")}保存查询</button>`)}
  <form class="query-bar" id="query-form"><div class="field"><label for="query-keyword">代码或简称</label><input id="query-keyword" value="${selectedSeries}" placeholder="输入代码、名称或指标"></div><div class="field"><label for="query-window">观察窗口</label><select id="query-window"><option>近1年</option><option>近3年</option><option>全部</option></select></div><div class="field"><label for="query-metric">展示指标</label><select id="query-metric"><option>收盘</option><option>成交额</option><option>20 日波动率</option></select></div><button class="btn" type="submit">${icon("search")}查询</button></form>
  <div class="filter-bar"><div class="filter-tabs" aria-label="图表类型">${["折线", "面积", "柱状", "K线"].map((type) => `<button class="filter-tab ${explorerChartType === type ? "is-active" : ""}" type="button" data-explorer-chart="${type}">${type}</button>`).join("")}</div><div class="filter-tabs" aria-label="观察窗口">${["近1年", "近3年", "全部"].map((range) => `<button class="filter-tab ${explorerRange === range ? "is-active" : ""}" type="button" data-explorer-range="${range}">${range}</button>`).join("")}</div><div class="filter-tabs" aria-label="展示指标">${["收盘", "成交额"].map((metric) => `<button class="filter-tab ${explorerMetric === metric ? "is-active" : ""}" type="button" data-explorer-metric="${metric}">${metric}</button>`).join("")}</div><button class="filter-tab ${explorerIndexed ? "is-active" : ""}" type="button" data-toggle-index="1">指数化（起点=100）</button><span class="demo-note">一次最多四条序列</span></div>
  <div class="dashboard-grid"><aside class="panel span-4"><div class="panel-head"><div><h2>数据分类</h2><p>股票与指数、市场宽度、宏观、债券商品外汇、估值、资金流、主办方序列</p></div></div><div class="series-list">${Object.entries(explorerSeries).map(([name, item]) => `<button class="series-button ${selectedSeries === name ? "is-active" : ""}" type="button" data-series="${name}"><span><strong>${name}</strong><span>${item.code} · ${item.group}</span></span>${selectedSeries === name ? icon("check") : icon("arrow-up-right")}</button>`).join("")}</div></aside>
  <section class="panel span-8"><div class="panel-head"><div><h2>${selectedSeries} <span class="muted">${series.code}</span></h2><p>交易日 2026-10-30 · ${explorerChartType} · ${explorerRange} · ${explorerMetric}${explorerIndexed ? " · 指数化" : ""}</p></div><div><strong class="${series.change.startsWith("+") ? "up" : "down"}">${series.latest}　${series.change}</strong></div></div><div class="panel-body">${lineChart("explorer")}</div><div class="panel-foot">横轴写明交易日或发布日；空值留白，不做无说明填补。数据服务状态：正常。</div></section>
  <section class="panel span-12"><div class="panel-head"><div><h2>近期数据切片</h2><p>${selectedSeries} · 最近 5 个交易日</p></div><span class="demo-note">仅用于界面演示</span></div><div class="table-wrap"><table class="data-table"><thead><tr><th>交易日</th><th class="numeric">收盘 / 最新</th><th class="numeric">日变动</th><th class="numeric">成交额</th><th>数据质量</th><th>来源</th></tr></thead><tbody>${["2026-10-30", "2026-10-29", "2026-10-28", "2026-10-27", "2026-10-26"].map((date, index) => `<tr><td>${date}</td><td class="numeric"><strong>${index === 0 ? series.latest : selectedSeries === "沪深300" ? (4621.08 - index * 13.27).toFixed(2) : series.latest}</strong></td><td class="numeric ${index % 3 === 1 ? "down" : "up"}">${index % 3 === 1 ? "-" : "+"}${(0.18 + index * 0.11).toFixed(2)}%</td><td class="numeric">${series.amount}</td><td><span class="status-cell down">完整</span></td><td>统一行情服务</td></tr>`).join("")}</tbody></table></div></section></div>`;
}

function newsView() {
  const filtered = newsFilter === "全部" ? newsItems : newsItems.filter((item) => item.category === newsFilter);
  if (!filtered.some((item) => item.id === currentNews) && filtered.length) currentNews = filtered[0].id;
  const article = newsItems.find((item) => item.id === currentNews) || filtered[0];
  return `${pageHeading("EVIDENCE LIBRARY", "资讯证据", "财经新闻、公告与研报不再孤立展示，而是与信号和研究结论双向关联。", `<button class="btn btn-secondary" type="button" data-action="refresh-news">${icon("refresh")}刷新资讯</button>`)}
  <div class="news-layout"><section class="panel"><div class="news-filters" aria-label="资讯类别">${["全部", "财经新闻", "公司公告", "研究报告"].map((filter) => `<button class="filter-tab ${newsFilter === filter ? "is-active" : ""}" type="button" data-news-filter="${filter}">${filter}</button>`).join("")}</div><div class="news-filters" aria-label="资讯来源">${["全部来源", "财经新闻", "热议", "公众号", "科技推文"].map((source) => `<button class="filter-tab ${newsSource === source ? "is-active" : ""}" type="button" data-news-source="${source}">${source}</button>`).join("")}</div><div class="filter-bar"><div class="filter-tabs"><button class="filter-tab" type="button" data-news-page="prev">上一页</button><button class="filter-tab" type="button" data-news-page="next">下一页</button></div><span class="demo-note">第 ${newsPage} 页 · 当前 ${newsFilter} / ${newsSource}</span></div><div>${filtered.map((item) => `<button class="news-item ${currentNews === item.id ? "is-active" : ""}" type="button" data-news="${item.id}"><span class="tag ${item.sentiment === "正面" ? "tag-up" : item.sentiment === "混杂" ? "tag-warning" : ""}">${item.category} · ${item.sentiment}</span><h3>${item.title}</h3><p>${item.summary}</p><span class="news-meta"><span>${item.source}</span><time>${item.time}</time></span></button>`).join("")}</div></section>
  <article class="panel article"><header class="article-header"><span class="tag tag-accent">关联 2 个信号 · 1 项研究</span><h2>${article.title}</h2><div class="article-meta"><span>${article.source}</span><span>2026-10-30 ${article.time}</span><span>阅读约 3 分钟</span></div></header><div class="article-body">${article.paragraphs.map((paragraph) => `<p>${paragraph}</p>`).join("")}<blockquote class="article-callout">${article.callout}</blockquote><h3>${article.section}</h3><p>${article.ending}</p></div><footer class="dialog-actions"><button class="btn btn-secondary" type="button" data-action="save-news">${icon("bookmark")}收藏证据</button><button class="btn" type="button" data-view="research">回到关联研究${icon("arrow-up-right")}</button></footer></article></div>`;
}

function ingestPanel() {
  return `<div class="dashboard-grid"><section class="panel span-8"><div class="panel-head"><div><h2>数据流水线</h2><p>从接入、校验到模型计算的统一运行视图</p></div><button class="btn btn-secondary" type="button" data-action="refresh-system">${icon("refresh")}刷新状态</button></div><div class="table-wrap"><table class="data-table"><thead><tr><th>流水线</th><th>最近运行</th><th>耗时</th><th>质量</th><th>状态</th><th></th></tr></thead><tbody><tr><td><strong>日常增量行情</strong></td><td>10:05</td><td>2m 18s</td><td>99.8%</td><td><span class="status-cell down">成功</span></td><td><button class="text-button" type="button" data-action="run-pipeline">立即执行</button></td></tr><tr><td><strong>非结构化资讯接入</strong></td><td>09:55</td><td>4m 06s</td><td>98.6%</td><td><span class="status-cell down">成功</span></td><td><button class="text-button" type="button" data-action="run-pipeline">立即执行</button></td></tr><tr><td><strong>跨资产特征计算</strong></td><td>09:12</td><td>6m 42s</td><td>100%</td><td><span class="status-cell down">成功</span></td><td><button class="text-button" type="button" data-action="run-pipeline">立即执行</button></td></tr><tr><td><strong>主办方数据清洗</strong></td><td>08:40</td><td>8m 11s</td><td>96.2%</td><td><span class="status-cell warning-text">需复核</span></td><td><button class="text-button" type="button" data-action="run-pipeline">立即执行</button></td></tr></tbody></table></div></section><aside class="panel span-4"><div class="panel-head"><h2>数据健康度</h2><span class="tag tag-down">整体正常</span></div><div class="panel-body"><div class="health-summary"><div class="health-stat"><span>已接入序列</span><strong>1,284</strong></div><div class="health-stat"><span>今日完整率</span><strong>99.2%</strong></div><div class="health-stat"><span>待处理缺陷</span><strong class="warning-text">3</strong></div></div><div class="detail-section"><h3>下一计划</h3><p>跨资产模型日终复核将在 16:30 自动运行。缺陷数据不会静默进入模型。</p></div></div></aside></div>`;
}

function logsPanel() {
  return `<section class="panel"><div class="panel-head"><div><h2>运行事件</h2><p>2026-10-30 · 全部域</p></div><button class="btn btn-secondary" type="button" data-action="refresh-system">${icon("refresh")}刷新日志</button></div><div class="table-wrap"><table class="data-table"><thead><tr><th>时间</th><th>域</th><th>关联 ID</th><th>事件</th><th>状态</th><th>摘要</th></tr></thead><tbody><tr><td>10:18:42</td><td>特征服务</td><td><button class="text-button" type="button" data-action="log-detail">FT-103018</button></td><td>股票变点检测</td><td><span class="status-cell down">成功</span></td><td>识别 1 个有效变点</td></tr><tr><td>10:05:18</td><td>数据服务</td><td><button class="text-button" type="button" data-action="log-detail">ETL-100518</button></td><td>日常增量行情</td><td><span class="status-cell down">成功</span></td><td>更新 42 个序列</td></tr><tr><td>09:46:03</td><td>预警服务</td><td><button class="text-button" type="button" data-action="log-detail">AL-094603</button></td><td>商品状态切换</td><td><span class="status-cell down">成功</span></td><td>已关联 3 条证据</td></tr><tr><td>08:40:27</td><td>合规服务</td><td><button class="text-button" type="button" data-action="log-detail">QA-084027</button></td><td>主办方数据核验</td><td><span class="status-cell warning-text">警告</span></td><td>3 项缺陷待人工复核</td></tr></tbody></table></div></section>`;
}

function rolesPanel() {
  return `<div class="dashboard-grid"><section class="panel span-6"><div class="panel-head"><div><h2>角色管理</h2><p>角色只定义职能，授权在权限管理中完成</p></div><button class="btn" type="button" data-action="new-role">${icon("plus")}新建角色</button></div><div class="table-wrap"><table class="data-table"><thead><tr><th>角色</th><th>代码</th><th>账号数</th><th>状态</th></tr></thead><tbody><tr><td><strong>系统管理员</strong></td><td>admin</td><td>1</td><td><span class="tag">保护</span></td></tr><tr><td><strong>研究分析师</strong></td><td>analyst</td><td>6</td><td><span class="tag tag-down">启用</span></td></tr><tr><td><strong>研究实习生</strong></td><td>intern</td><td>3</td><td><span class="tag tag-down">启用</span></td></tr></tbody></table></div></section><section class="panel span-6"><div class="panel-head"><div><h2>账号管理</h2><p>账号与角色分配保持独立</p></div><button class="btn" type="button" data-action="new-user">${icon("plus")}新建账号</button></div><div class="table-wrap"><table class="data-table"><thead><tr><th>显示名</th><th>账号</th><th>角色</th><th>状态</th></tr></thead><tbody><tr><td><strong>研究分析师</strong></td><td>analyst</td><td>研究分析师</td><td><span class="tag tag-down">启用</span></td></tr><tr><td><strong>量化研究员</strong></td><td>quant</td><td>研究分析师</td><td><span class="tag tag-down">启用</span></td></tr><tr><td><strong>实习研究员</strong></td><td>intern</td><td>研究实习生</td><td><span class="tag tag-down">启用</span></td></tr></tbody></table></div></section></div>`;
}

function permissionsPanel() {
  const rows = ["决策工作台", "状态看板", "一屏看板", "投资看板", "状态热力图", "信号中心", "智能研究", "模型库", "交叉研究", "数据浏览器", "资讯证据", "主办方面板", "数据治理", "系统管理"];
  const internAllowed = ["决策工作台", "信号中心", "智能研究", "资讯证据"];
  const analystDenied = ["数据治理", "系统管理"];
  const cell = (allowed) => allowed ? '<div class="check">✓ 已授权</div>' : '<div class="uncheck">— 未授权</div>';
  return `<section class="panel"><div class="panel-head"><div><h2>子菜单授权</h2><p>先给账号指定角色，再给角色勾选工作区</p></div><button class="btn" type="button" data-action="save-permissions">${icon("check")}保存授权</button></div><div class="panel-body"><div class="permission-grid"><div class="permission-head">工作区</div><div class="permission-head">系统管理员</div><div class="permission-head">研究分析师</div><div class="permission-head">研究实习生</div>${rows.map((row) => `<div><strong>${row}</strong></div>${cell(true)}${cell(!analystDenied.includes(row))}${cell(internAllowed.includes(row))}`).join("")}</div></div></section>`;
}

function dataAssetsPanel() {
  return `<section class="panel"><div class="panel-head"><div><h2>数据资产目录</h2><p>按资产与研究用途组织，不再按底层表名堆叠</p></div><button class="btn btn-secondary" type="button" data-action="refresh-system">${icon("refresh")}刷新资产</button></div><div class="table-wrap"><table class="data-table"><thead><tr><th>资产域</th><th>代表数据</th><th>最新日期</th><th>完整率</th><th>口径状态</th><th>责任域</th></tr></thead><tbody><tr><td><strong>行情与指数</strong></td><td>A 股、宽基指数、行业指数</td><td>2026-10-30</td><td class="numeric">99.8%</td><td><span class="status-cell down">已确认</span></td><td>行情数据组</td></tr><tr><td><strong>跨资产锚点</strong></td><td>债券、商品、汇率代表序列</td><td>2026-10-30</td><td class="numeric">98.9%</td><td><span class="status-cell down">已确认</span></td><td>宏观数据组</td></tr><tr><td><strong>非结构化文本</strong></td><td>公告、研报、公众号</td><td>2026-11-02</td><td class="numeric">96.7%</td><td><span class="status-cell warning-text">需复核</span></td><td>资讯数据组</td></tr><tr><td><strong>主办方备查</strong></td><td>结构化表、研报原文、缺陷清单</td><td>2026-10-30</td><td class="numeric">100%</td><td><span class="status-cell down">已封存</span></td><td>数据治理组</td></tr></tbody></table></div></section>`;
}

function qualityPanel() {
  return `<div class="dashboard-grid"><section class="panel span-7"><div class="panel-head"><div><h2>质量与缺陷</h2><p>完整性、时效性、口径异常与处理状态</p></div><button class="btn btn-secondary" type="button" data-action="refresh-system">${icon("refresh")}重新检查</button></div><div class="table-wrap"><table class="data-table"><thead><tr><th>检查项</th><th>影响数据</th><th>严重度</th><th>处理建议</th><th>状态</th></tr></thead><tbody><tr><td><strong>宏观披露滞后</strong></td><td>PMI、CPI、M2</td><td><span class="tag tag-warning">中</span></td><td>按披露周期判定，不按日频收盘日告警</td><td><span class="status-cell warning-text">观察</span></td></tr><tr><td><strong>跨资产历史残留</strong></td><td>已移除清单的旧序列</td><td><span class="tag">低</span></td><td>保留备查，不进入当前模型</td><td><span class="status-cell down">已隔离</span></td></tr><tr><td><strong>文本源损坏字符</strong></td><td>新闻语料</td><td><span class="tag tag-warning">中</span></td><td>原文保留，清洗层标记 U+FFFD</td><td><span class="status-cell warning-text">待复核</span></td></tr></tbody></table></div></section><aside class="panel span-5"><div class="panel-head"><h2>质量门禁</h2><span class="tag tag-accent">模型前强制</span></div><div class="panel-body"><div class="detail-grid"><div class="detail-stat"><span>完整性</span><strong>99.2%</strong></div><div class="detail-stat"><span>时效通过</span><strong>25 / 26</strong></div><div class="detail-stat"><span>待人工复核</span><strong class="warning-text">3</strong></div><div class="detail-stat"><span>阻断模型</span><strong>0</strong></div></div><div class="detail-section"><h3>门禁原则</h3><p>缺陷数据不静默进入模型；历史残留与当前清单隔离；所有质量结论保留检查时间与口径。</p></div></div></aside></div>`;
}

function compliancePanel() {
  return `<section class="panel"><div class="panel-head"><div><h2>合规与审计</h2><p>字段分级、导出边界与操作留痕</p></div><button class="btn btn-secondary" type="button" data-action="refresh-system">${icon("refresh")}刷新审计</button></div><div class="table-wrap"><table class="data-table"><thead><tr><th>对象</th><th>分级</th><th>可导出</th><th>可再分发</th><th>审计要求</th></tr></thead><tbody><tr><td><strong>公开行情</strong></td><td>PUBLIC</td><td>是</td><td>是</td><td>记录导出人与时间</td></tr><tr><td><strong>模型中间指标</strong></td><td>INTERNAL</td><td>角色受限</td><td>否</td><td>保留用途与审批链路</td></tr><tr><td><strong>研报原文</strong></td><td>RESTRICTED</td><td>否</td><td>否</td><td>仅在线阅读与水印预览</td></tr><tr><td><strong>风控结论</strong></td><td>RESTRICTED</td><td>否</td><td>否</td><td>操作留痕并定期复核</td></tr></tbody></table></div></section>`;
}

function settingsPanel() {
  return `<div class="dashboard-grid"><section class="panel span-6"><div class="panel-head"><div><h2>系统偏好</h2><p>面向管理员的显示与告警默认值</p></div></div><div class="panel-body"><div class="detail-section"><h3>表格密度</h3><p>默认紧凑模式；正文不低于 16px，表格与辅助信息不低于 14px。</p></div><div class="detail-section"><h3>告警通知</h3><p>服务故障、质量阻断、权限变更分别通知数据负责人与系统管理员。</p></div><button class="btn" type="button" data-action="save-permissions">${icon("check")}保存系统偏好</button></div></section><section class="panel span-6"><div class="panel-head"><div><h2>接口与集成</h2><p>API 文档、MCP 服务与运行环境入口</p></div></div><div class="panel-body"><div class="detail-section"><h3>接口文档</h3><p>仅对授权管理员与开发人员展示，页脚入口保留但不再与业务导航混放。</p></div><div class="detail-section"><h3>服务环境</h3><p>展示 Web、特征、数据、合规与模型服务版本，便于排查环境差异。</p></div><button class="btn btn-secondary" type="button" data-action="refresh-system">${icon("refresh")}检查服务</button></div></section></div>`;
}

function dataGovernanceView() {
  const tabs = [["init", "初始化与补数"], ["pipeline", "接入流水线"], ["assets", "数据资产"], ["quality", "质量与缺陷"], ["compliance", "合规审计"]];
  const active = tabs.some(([key]) => key === systemTab) ? systemTab : "init";
  const content = active === "pipeline" ? ingestPanel() : active === "assets" ? dataAssetsPanel() : active === "quality" ? qualityPanel() : active === "compliance" ? compliancePanel() : initBackfillPanel();
  return `${pageHeading("DATA GOVERNANCE", "数据治理", "统一管理数据资产、接入链路、质量缺陷与合规审计；不混入系统账号与权限配置。", `<span class="demo-note">数据负责人视图</span>`)}<div class="asset-tabs system-tabs" role="tablist" aria-label="数据治理类别">${tabs.map(([key, label]) => `<button class="asset-tab ${active === key ? "is-active" : ""}" type="button" role="tab" aria-selected="${active === key}" data-system-tab="${key}">${label}</button>`).join("")}</div>${content}`;
}

function systemAdminView() {
  const tabs = [["logs", "系统日志"], ["roles", "角色与账号"], ["permissions", "权限管理"], ["preferences", "系统设置"]];
  const active = tabs.some(([key]) => key === systemTab) ? systemTab : "logs";
  const content = active === "roles" ? rolesPanel() : active === "permissions" ? permissionsPanel() : active === "preferences" ? settingsPanel() : logsPanel();
  return `${pageHeading("SYSTEM ADMINISTRATION", "系统管理", "集中处理运行监控、系统日志、账号权限与平台偏好，与数据治理保持边界。", `<span class="demo-note">系统管理员视图</span>`)}<div class="asset-tabs system-tabs" role="tablist" aria-label="系统管理类别">${tabs.map(([key, label]) => `<button class="asset-tab ${active === key ? "is-active" : ""}" type="button" role="tab" aria-selected="${active === key}" data-system-tab="${key}">${label}</button>`).join("")}</div>${content}`;
}

function statusBoardView() {
  return `${pageHeading("MARKET REGIME", "状态看板", "自上而下看宏观、汇率、债券、商品、股票。每层直接写出状态、模型类别、算法，以及决定这个标签的数字。", `<span class="demo-note">演示数据 · 非实盘</span><button class="btn btn-secondary" type="button" data-action="refresh-signals">${icon("refresh")}刷新状态</button>`)}
  <section class="metric-strip" aria-label="五层状态概况"><div class="metric-item"><span>资产层</span><strong>5</strong></div><div class="metric-item"><span>已给出状态</span><strong>5</strong></div><div class="metric-item"><span>留空层</span><strong>0</strong></div><div class="metric-item"><span>证据已核验</span><strong>12</strong></div></section>
  <div class="dashboard-grid">${marketLayers.map((layer, index) => `<section class="panel ${index === marketLayers.length - 1 ? "span-12" : "span-6"}"><div class="panel-head"><div><h2>${layer.name} · ${layer.date}</h2><p>${layer.note}</p></div><span class="tag ${layer.tag}">${layer.state}</span></div><div class="panel-body"><div class="detail-grid"><div class="detail-stat"><span>模型类别</span><strong>${layer.model}</strong></div><div class="detail-stat"><span>决定数字</span><strong>${layer.number}</strong></div></div><div class="detail-section"><h3>算法</h3><p>${layer.algo}</p></div><div class="detail-section"><h3>决定这个标签的数字</h3><p>${layer.evidence}</p></div></div><div class="panel-foot">无数据的层留空，不补造状态；月频指标不按日频观测解读。</div></section>`).join("")}</div>`;
}

function liteBoardView() {
  return `${pageHeading("ONE SCREEN", "一屏看板", "一屏看完股票、汇率、债券、商品与估值快照；公开序列每日两次增量，本页只读已入库数据。", `<button class="btn btn-secondary" type="button" data-action="refresh-lite">${icon("refresh")}重新读取</button>`)}
  <section class="market-ribbon" aria-label="一屏快照">
    <div class="market-quote"><div class="quote-label"><span>沪深300</span><span>PE 13.52</span></div><div class="quote-value"><strong>4,621.08</strong><span class="quote-change up">+0.72%</span></div></div>
    <div class="market-quote"><div class="quote-label"><span>广义美元</span><span>DXY 101.97</span></div><div class="quote-value"><strong>121.32</strong><span class="quote-change up">+0.64%</span></div></div>
    <div class="market-quote"><div class="quote-label"><span>中债 10Y</span><span>10Y−2Y +41bp</span></div><div class="quote-value"><strong>1.82%</strong><span class="quote-change down">-1.4 bp</span></div></div>
    <div class="market-quote"><div class="quote-label"><span>伦敦金</span><span>XAU.LN</span></div><div class="quote-value"><strong>2,756.40</strong><span class="quote-change up">+0.46%</span></div></div>
    <div class="market-quote"><div class="quote-label"><span>股债性价比</span><span>盈利收益率 7.39%</span></div><div class="quote-value"><strong>68%</strong><span class="quote-change up">PE 分位</span></div></div>
  </section>
  <div class="dashboard-grid">
    <section class="panel span-8"><div class="panel-head"><div><h2>估值与性价比</h2><p>沪深300 市盈率分位与盈利收益率</p></div><span class="tag tag-primary">公开序列</span></div><div class="panel-body">${lineChart("allocation")}</div></section>
    <section class="panel span-4"><div class="panel-head"><div><h2>读取口径</h2><p>避免把补数当成模型结论</p></div></div><div class="panel-body"><div class="detail-section"><h3>增量时点</h3><p>公开源每日 08:10 增量外盘与 FRED，18:20 增量境内收盘、快照与估值。</p></div><div class="detail-section"><h3>补数规则</h3><p>正式代码无当日收盘时，由公开序列补上；未收盘不写当日沪深300。</p></div><button class="btn btn-secondary" style="width:100%;margin-top:22px" type="button" data-view="explorer">${icon("arrow-up-right")}进入数据浏览器</button></div></section>
  </div>`;
}

function investBoardView() {
  const tabs = [["classic", "经典版"], ["upgrade", "升级版"]];
  return `${pageHeading("INVESTMENT BOARD", "投资看板", "只展示库内已有数字。状态看板单独负责市场状态，本页负责周期位置、锚点比值与相关性。", `<span class="demo-note">演示数据 · 非实盘</span>`)}
  <div class="asset-tabs" role="tablist" aria-label="投资看板版本">${tabs.map(([key, label]) => `<button class="asset-tab ${investMode === key ? "is-active" : ""}" type="button" role="tab" aria-selected="${investMode === key}" data-invest-mode="${key}">${label}</button>`).join("")}</div>
  <section class="metric-strip" aria-label="核心指标">${investMetrics.map((metric) => `<div class="metric-item"><span>${metric.name}</span><strong>${metric.value}</strong></div>`).join("")}</section>
  <div class="dashboard-grid">
    <section class="panel span-8"><div class="panel-head"><div><h2>${investMode === "upgrade" ? "升级版图形与阈值" : "核心指标读法"}</h2><p>${investMode === "upgrade" ? "每个主题保留图形、读数与阈值依据" : "模块、指标与判断依据"}</p></div></div>
      ${investMode === "upgrade" ? `<div class="panel-body">${lineChart("volatility")}<div class="detail-section"><h3>阈值口径</h3><p>铜金比与金油比以 60 为琥珀线：不高于 40 才走另一侧；股债相关性以 0.2 为界，不高于 -0.2 记为负，中间记近零。</p></div></div>` : `<div class="table-wrap"><table class="data-table"><thead><tr><th>模块</th><th>指标</th><th>原因</th></tr></thead><tbody>${investMetrics.map((metric) => `<tr><td><strong>${metric.name}</strong></td><td>${metric.value}</td><td>${metric.detail}</td></tr>`).join("")}</tbody></table></div>`}
    </section>
    <section class="panel span-4"><div class="panel-head"><div><h2>宏观读数</h2><p>月频指标按统计期展示</p></div></div><div class="table-wrap"><table class="data-table"><thead><tr><th>指标</th><th class="numeric">数值</th><th>统计期</th></tr></thead><tbody>${investMacroRows.map(([name, value, date, note]) => `<tr><td><strong>${name}</strong><br><span class="muted">${note}</span></td><td class="numeric">${value}</td><td>${date}</td></tr>`).join("")}</tbody></table></div></section>
  </div>`;
}

function heatmapView() {
  const band = ["震荡", "震荡", "熊市", "震荡", "震荡", "牛市", "震荡", "熊市", "震荡", "震荡", "牛市", "震荡", "震荡", "熊市", "震荡", "震荡", "牛市", "震荡", "震荡", "震荡"];
  const color = (state) => state === "牛市" ? "var(--up)" : state === "熊市" ? "var(--down)" : "var(--primary)";
  return `${pageHeading("REGIME HEATMAP", "状态热力图", "上半部分为市场状态时间带，默认 HMM，规则基线作对照；下半部分为预选标的 20 日波动。", `<button class="btn btn-secondary" type="button" data-action="refresh-system">${icon("refresh")}刷新热力图</button>`)}
  <form class="query-bar" onsubmit="return false"><div class="field"><label for="heatmap-start">起始</label><input id="heatmap-start" type="date" value="2026-05-06"></div><div class="field"><label for="heatmap-end">结束</label><input id="heatmap-end" type="date" value="2026-10-30"></div><div class="field"><label>窗口状态</label><input value="窗口不足为空，格子留白" readonly></div></form>
  <div class="dashboard-grid">
    <section class="panel span-8"><div class="panel-head"><div><h2>状态时间带</h2><p>HMM 与规则基线对照 · 最近 20 个交易日</p></div><span class="tag">方向粗配对 1.09</span></div>
      <div class="panel-body"><div style="display:flex;flex-wrap:wrap;gap:7px">${band.map((state, index) => `<span title="第 ${index + 1} 个交易日 · ${state}" style="width:26px;height:26px;border-radius:5px;background:${color(state)}"></span>`).join("")}</div>
      <div class="health-summary" style="margin-top:20px"><div class="health-stat"><span>HMM 这段区间</span><strong>熊市 38 · 震荡 82</strong></div><div class="health-stat"><span>规则基线这段区间</span><strong>牛市 25 · 熊市 26 · 震荡 69</strong></div><div class="health-stat"><span>方向粗配对</span><strong>1.09</strong></div></div>
      <div class="detail-section"><h3>一致率口径</h3><p>一致率 = 基线为牛或熊且 HMM 同方向的天数 ÷ 基线为牛或熊的天数。这是方向粗配对，不是分类准确率：两套标签体系不同。</p></div></div></section>
    <section class="panel span-4"><div class="panel-head"><div><h2>图例</h2><p>颜色只表示状态</p></div></div><div class="panel-body"><div class="detail-section"><h3>状态色</h3><p><span class="status-cell up">牛市</span>　<span class="status-cell down">熊市</span>　<span class="status-cell">震荡</span></p></div><div class="detail-section"><h3>使用提醒</h3><p>债券行是收益率序列波动，不要当成价格回报；窗口不足时格子留白，不做插值。</p></div></div></section>
    <section class="panel span-12"><div class="panel-head"><div><h2>横截面 20 日波动</h2><p>预选标的波动对照</p></div></div><div class="table-wrap"><table class="data-table"><thead><tr><th>标的</th><th class="numeric">20 日波动</th><th>说明</th></tr></thead><tbody>${heatmapVolRows.map(([name, value, note]) => `<tr><td><strong>${name}</strong></td><td class="numeric">${value}</td><td>${note}</td></tr>`).join("")}</tbody></table></div></section>
  </div>`;
}

function modelLibraryView() {
  const assets = ["全部", "宏观", "汇率", "债券", "商品", "股票", "交叉"];
  const items = modelLibrary[modelAsset] || [];
  return `${pageHeading("MODEL LIBRARY", "模型库", "按资产查看算法、约束、有效性和启用状态。停用后研究页不再默认列出，按编号仍可读取。", `<span class="demo-note">演示数据 · 非实盘</span>`)}
  <div class="filter-bar"><div class="filter-tabs" aria-label="按资产筛选模型">${assets.map((asset) => `<button class="filter-tab ${modelAsset === asset ? "is-active" : ""}" type="button" data-model-asset="${asset}">${asset}</button>`).join("")}</div><span class="demo-note">共 ${items.length} 个模型</span></div>
  <section class="panel"><div class="panel-head"><div><h2>${modelAsset}模型</h2><p>算法、约束与有效性声明</p></div></div>
    <div class="table-wrap"><table class="data-table"><thead><tr><th>模型</th><th>版本</th><th>算法</th><th>约束</th><th>有效性</th><th></th></tr></thead><tbody>${items.map((model) => `<tr><td style="min-width:150px"><strong>${model.name}</strong></td><td style="white-space:nowrap">${model.version}</td><td style="white-space:nowrap">${model.algo}</td><td>${model.constraint}</td><td>${model.validity}</td><td style="white-space:nowrap"><button class="text-button" type="button" data-action="toggle-model">停用</button> <button class="text-button" type="button" data-action="view-model-result">查看结果</button></td></tr>`).join("")}</tbody></table></div>
    <div class="panel-foot">配置权重不读取联合模型；停用只影响默认列表，不影响已生成结果与审计记录。</div></section>`;
}

function crossResearchView() {
  return `${pageHeading("CROSS ASSET", "交叉研究", "上半是五层已经算好的标签对照，下半是单独训练的联合状态。两边都不改变权益和防御权重。", `<span class="demo-note">演示数据 · 非实盘</span>`)}
  <section class="metric-strip" aria-label="交叉概况"><div class="metric-item"><span>对齐层</span><strong>5</strong></div><div class="metric-item"><span>股票与商品同向</span><strong>25.0%</strong></div><div class="metric-item"><span>可比天数最少</span><strong>0 天</strong></div><div class="metric-item"><span>改变配置权重</span><strong>否</strong></div></section>
  <div class="dashboard-grid">
    <section class="panel span-8"><div class="panel-head"><div><h2>五层标签对齐</h2><p>同一截止日并列各层标签</p></div><button class="text-button" type="button" data-view="status">状态看板${icon("arrow-up-right")}</button></div>
      <div class="table-wrap"><table class="data-table"><thead><tr><th>资产层</th><th>当前标签</th><th>方向研判</th><th>证据截至</th><th></th></tr></thead><tbody>${Object.entries(researchAssets).map(([key, item]) => `<tr><td><strong>${item.tab}</strong></td><td><span class="tag ${key === "commodity" ? "tag-up" : key === "macro" ? "tag-warning" : ""}">${key === "commodity" ? "景气改善" : key === "equity" ? "震荡偏强" : key === "macro" ? "结构性改善" : key === "bond" ? "利差走窄" : "波动回落"}</span></td><td>${item.direction}</td><td>${item.date}</td><td><button class="text-button" type="button" data-research-asset="${key}">研究</button></td></tr>`).join("")}</tbody></table></div></section>
    <section class="panel span-4"><div class="panel-head"><div><h2>联合状态</h2><p>单独训练，不覆盖五层标签</p></div></div><div class="panel-body"><div class="detail-section"><h3>模型边界</h3><p>联合状态用于观察跨资产共振，不直接改写权益与防御权重，也不写成分类准确率。</p></div><div class="detail-section"><h3>对齐规则</h3><p>宏观按发布月对齐，不把月频插成日频观测。</p></div></div></section>
    <section class="panel span-12"><div class="panel-head"><div><h2>同向占比</h2><p>只统计两边都不是中性的交易日</p></div></div><div class="table-wrap"><table class="data-table"><thead><tr><th>对照组合</th><th class="numeric">同向占比</th><th>可比天数</th></tr></thead><tbody>${crossAlignRows.map(([pair, ratio, days]) => `<tr><td><strong>${pair}</strong></td><td class="numeric">${ratio}</td><td>${days}</td></tr>`).join("")}</tbody></table></div><div class="panel-foot">同向占比是描述性对照，不能当成分类准确率，也不进入配置权重。</div></section>
  </div>`;
}

function sponsorView() {
  return `${pageHeading("SPONSOR DATA", "主办方面板", "五组结论来自已落表的计算结果。截至日期是各表最后一个有结论的交易日。", `<button class="btn btn-secondary" type="button" data-action="refresh-sponsor">${icon("refresh")}刷新备查</button>`)}
  <section class="metric-strip" aria-label="主办方数据概况"><div class="metric-item"><span>结果组</span><strong>5</strong></div><div class="metric-item"><span>覆盖资产</span><strong>汇率 · 债券 · 商品 · 股票</strong></div><div class="metric-item"><span>最后截至</span><strong>2026-04-30</strong></div><div class="metric-item"><span>覆盖行情主表</span><strong>否</strong></div></section>
  <section class="panel"><div class="panel-head"><div><h2>主办方计算结果</h2><p>清洗结果保留在备查层，不覆盖行情主表</p></div><span class="tag">演示映射</span></div>
    <div class="table-wrap"><table class="data-table"><thead><tr><th>资产组</th><th>指标</th><th class="numeric">数值</th><th>截至</th><th>说明</th></tr></thead><tbody>${sponsorResults.map((item) => `<tr><td><strong>${item.group}</strong></td><td>${item.metric}</td><td class="numeric">${item.value}</td><td>${item.date}</td><td>${item.note}</td></tr>`).join("")}</tbody></table></div>
    <div class="panel-foot">结构化表进入备查库，研报原文进入对象存储；缺陷按类别汇总，数字来自实际入库。</div></section>`;
}

function initBackfillPanel() {
  return `<div class="dashboard-grid"><section class="panel span-7"><div class="panel-head"><div><h2>完善当前数据</h2><p>只补当前库里还没有的部分</p></div><button class="btn" type="button" data-action="start-backfill">${icon("refresh")}开始完善</button></div>
    <div class="panel-body"><div class="detail-section"><h3>前置说明</h3><p>这一步不从空库开始，已经入库的日线保持原样，不重导也不删除。</p></div><ul class="evidence-list">${backfillSteps.map(([name, desc]) => `<li><strong>${name}</strong><br><span class="muted">${desc}</span></li>`).join("")}</ul></div>
    <div class="panel-foot">演示环境点击后只提示已加入队列，不会触发真实任务。</div></section>
  <section class="panel span-5"><div class="panel-head"><div><h2>基于当前数据计算模型</h2><p>只读补齐后的行情</p></div><button class="btn btn-secondary" type="button" data-action="start-model-calc">${icon("refresh")}开始计算</button></div>
    <div class="panel-body"><div class="detail-section"><h3>跳过规则</h3><p>已经有结果的模型版本会被跳过，避免重复计算与覆盖。</p></div><ul class="evidence-list">${modelCalcSteps.map(([name, desc]) => `<li><strong>${name}</strong><br><span class="muted">${desc}</span></li>`).join("")}</ul></div>
    <div class="panel-foot">正式环境中，模型计算应归入模型运维，与数据补数分开审计。</div></section></div>`;
}

const views = { workbench: workbenchView, status: statusBoardView, lite: liteBoardView, invest: investBoardView, heatmap: heatmapView, signals: signalsView, research: researchView, models: modelLibraryView, cross: crossResearchView, explorer: explorerView, news: newsView, sponsor: sponsorView, "data-governance": dataGovernanceView, "system-admin": systemAdminView };

function render() {
  view.innerHTML = views[currentView]();
  document.querySelectorAll(".nav-item[data-view]").forEach((item) => {
    const active = item.dataset.view === currentView;
    item.classList.toggle("is-active", active);
    if (active) item.setAttribute("aria-current", "page"); else item.removeAttribute("aria-current");
  });
  document.title = `${viewTitles[currentView]}｜桂观智能投研 ${document.documentElement.dataset.theme === "dark" ? "深色" : "浅色"} DEMO`;
  hydrateIcons(view);
}

function navigate(nextView) {
  if (!views[nextView]) return;
  currentView = nextView;
  render();
  window.scrollTo({ top: 0, behavior: "smooth" });
  closeMobileNav();
}

function showToast(message) {
  const toast = document.getElementById("toast");
  clearTimeout(toastTimer);
  toast.textContent = message;
  toast.classList.add("is-visible");
  toastTimer = setTimeout(() => toast.classList.remove("is-visible"), 3000);
}

function openDialog(title, eyebrow, content) {
  dialogTitle.textContent = title;
  dialogEyebrow.textContent = eyebrow;
  dialogContent.innerHTML = content;
  hydrateIcons(dialogContent);
  if (!dialog.open) dialog.showModal();
}

function closeDialog() {
  if (dialog.open) dialog.close();
}

function reportContent() {
  return `<div class="report-preview"><p><strong>报告日期：</strong>2026-10-30　<strong>类型：</strong>跨资产日终研究简报</p><h3>核心判断</h3><p>市场维持震荡框架，权益动量与商品景气出现同向改善，建议由防御均衡转向中性偏多，同时保留 54% 防御风险预算。</p><h3>三项关键证据</h3><ul><li>股票横截面动量因子出现正向变点，模型置信度 0.81。</li><li>铜金比与黄金动量共同确认商品层改善，后验概率 0.76。</li><li>沪深300成交额较二十日均值高 11.6%，提供流动性佐证。</li></ul><h3>风险与反向条件</h3><p>若成交额重新跌破二十日均值、美元指数快速上行，或宏观公布意外逆转，应降低当前信号权重并重新评估组合。</p><p class="demo-note">本简报为静态 DEMO 的演示内容，不构成投资建议。</p></div><div class="dialog-actions"><button class="btn btn-secondary" type="button" data-action="close-dialog">返回工作台</button><button class="btn" type="button" data-action="download-report">${icon("download")}导出 HTML 简报</button></div>`;
}

function openReport() {
  openDialog("跨资产投研简报", "RESEARCH BRIEF", reportContent());
}

function downloadReport() {
  const theme = document.documentElement.dataset.theme;
  const html = `<!doctype html><html lang="zh-CN"><head><meta charset="UTF-8"><meta name="viewport" content="width=device-width,initial-scale=1"><title>桂观跨资产投研简报</title><style>body{max-width:760px;margin:48px auto;padding:0 24px;font:16px/1.9 "Microsoft YaHei",sans-serif;background:${theme === "dark" ? "#111c2d" : "#f9fbfd"};color:${theme === "dark" ? "#e8edf5" : "#18243a"}}h1{font-size:28px}h2{margin-top:28px;font-size:20px}small{color:${theme === "dark" ? "#98a7bb" : "#65738a"}}</style></head><body><small>桂观智能投研 · 演示简报 · 2026-10-30</small><h1>跨资产日终研究简报</h1><h2>核心判断</h2><p>市场维持震荡框架，权益动量与商品景气出现同向改善，建议由防御均衡转向中性偏多，同时保留 54% 防御风险预算。</p><h2>关键证据</h2><ul><li>股票横截面动量因子出现正向变点，模型置信度 0.81。</li><li>铜金比与黄金动量共同确认商品层改善，后验概率 0.76。</li><li>沪深300成交额较二十日均值高 11.6%。</li></ul><h2>风险与反向条件</h2><p>若成交额重新跌破二十日均值、美元指数快速上行，或宏观公布意外逆转，应降低当前信号权重。</p><p><small>本简报为静态 DEMO 的演示内容，不构成投资建议。</small></p></body></html>`;
  const blob = new Blob([html], { type: "text/html;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const anchor = document.createElement("a");
  anchor.href = url;
  anchor.download = "桂观-跨资产投研简报-2026-10-30.html";
  anchor.click();
  URL.revokeObjectURL(url);
  showToast("投研简报已导出为 HTML 文件");
}

const searchEntries = [
  { title: "沪深300 · 000300.SH", meta: "数据浏览器 · 行情与指数", view: "explorer", series: "沪深300", icon: "chart" },
  { title: "股票横截面动量正向变点", meta: "信号中心 · 高优先级", view: "signals", signal: "s1", icon: "signal" },
  { title: "股票研究", meta: "高斯隐马尔可夫 + PELT", view: "research", asset: "equity", icon: "research" },
  { title: "商品研究", meta: "铜金比与黄金动量", view: "research", asset: "commodity", icon: "research" },
  { title: "状态看板", meta: "五层资产状态与决定数字", view: "status", icon: "grid" },
  { title: "一屏看板", meta: "股票 · 汇率 · 债券 · 商品快照", view: "lite", icon: "panel-left" },
  { title: "投资看板", meta: "美林时钟 · 铜金比 · 股债相关性", view: "invest", icon: "chart" },
  { title: "状态热力图", meta: "HMM 与规则基线对照", view: "heatmap", icon: "calendar" },
  { title: "模型库", meta: "算法、约束与有效性", view: "models", icon: "layers" },
  { title: "交叉研究", meta: "五层标签与同向占比", view: "cross", icon: "research" },
  { title: "主办方面板", meta: "已落表计算结果", view: "sponsor", icon: "file" },
  { title: "跨资产状态复核", meta: "资讯证据 · 研究报告", view: "news", news: "n1", icon: "news" },
  { title: "初始化与补数", meta: "数据治理 · 环境初始化", view: "data-governance", system: "init", icon: "database" },
  { title: "接入流水线", meta: "数据治理 · 接入运行", view: "data-governance", system: "pipeline", icon: "database" },
  { title: "系统日志", meta: "系统管理 · 跨域运行事件", view: "system-admin", system: "logs", icon: "settings" }
];

function searchResultsMarkup(entries) {
  if (!entries.length) return '<div class="empty-state">未找到匹配内容，请尝试“沪深300”“动量”或“商品”。</div>';
  return entries.map((entry, index) => `<button class="search-result" type="button" data-search-index="${searchEntries.indexOf(entry)}">${icon(entry.icon)}<span><strong>${entry.title}</strong><span>${entry.meta}</span></span></button>`).join("");
}

function openSearch() {
  openDialog("全局搜索", "COMMAND SEARCH", `<div class="search-input-wrap">${icon("search")}<input id="global-search-input" placeholder="搜索标的、信号、研究或系统功能" autocomplete="off"></div><div class="search-results" id="search-results">${searchResultsMarkup(searchEntries)}</div>`);
  requestAnimationFrame(() => document.getElementById("global-search-input")?.focus());
}

function openRuleDialog() {
  openDialog("新建监控规则", "SIGNAL RULE", `<form id="rule-form"><div class="field"><label for="rule-name">规则名称</label><input id="rule-name" required value="权益动量与成交额共振"></div><div class="field" style="margin-top:16px"><label for="rule-asset">监控资产</label><select id="rule-asset"><option>股票 · 沪深300</option><option>商品 · 铜金比</option><option>债券 · 期限利差</option></select></div><div class="field" style="margin-top:16px"><label for="rule-condition">触发条件</label><textarea id="rule-condition" rows="3">动量因子出现正向变点，且成交额高于二十日均值 10%</textarea></div><div class="dialog-actions"><button class="btn btn-secondary" type="button" data-action="close-dialog">取消</button><button class="btn" type="submit">保存监控规则</button></div></form>`);
}

function closeMobileNav() {
  document.getElementById("sidebar").classList.remove("is-open");
  document.getElementById("sidebar-backdrop").classList.remove("is-visible");
}

function toggleTheme() {
  const root = document.documentElement;
  const next = root.dataset.theme === "dark" ? "light" : "dark";
  root.dataset.theme = next;
  const button = document.getElementById("theme-toggle");
  button.innerHTML = icon(next === "dark" ? "sun" : "moon");
  button.setAttribute("aria-label", `切换至${next === "dark" ? "浅色" : "深色"}主题`);
  document.title = `${viewTitles[currentView]}｜桂观智能投研 ${next === "dark" ? "深色" : "浅色"} DEMO`;
  showToast(`已切换至${next === "dark" ? "深色" : "浅色"}主题`);
}

document.addEventListener("click", (event) => {
  const target = event.target.closest("button, [data-signal]");
  if (!target) return;
  if (target.dataset.view) {
    navigate(target.dataset.view);
    closeDialog();
    return;
  }
  if (target.dataset.researchAsset) {
    currentAsset = target.dataset.researchAsset;
    currentView = "research";
    render();
    closeDialog();
    closeMobileNav();
    return;
  }
  if (target.dataset.signal) {
    currentSignal = target.dataset.signal;
    if (target.dataset.openDetail) currentView = "signals";
    render();
    closeDialog();
    return;
  }
  if (target.dataset.signalFilter) {
    signalFilter = target.dataset.signalFilter;
    render();
    return;
  }
  if (target.dataset.chartMode) {
    chartMode = target.dataset.chartMode;
    render();
    return;
  }
  if (target.dataset.modelIndex) {
    currentModels[currentAsset] = Number(target.dataset.modelIndex);
    render();
    showToast("已切换研究模型，结论与证据上下文已更新");
    return;
  }
  if (target.dataset.series) {
    selectedSeries = target.dataset.series;
    render();
    return;
  }
  if (target.dataset.news) {
    currentNews = target.dataset.news;
    render();
    return;
  }
  if (target.dataset.newsFilter) {
    newsFilter = target.dataset.newsFilter;
    render();
    return;
  }
  if (target.dataset.newsSource) {
    newsSource = target.dataset.newsSource;
    render();
    return;
  }
  if (target.dataset.newsPage) {
    newsPage = target.dataset.newsPage === "next" ? Math.min(newsPage + 1, 9) : Math.max(newsPage - 1, 1);
    render();
    showToast(`已切换到第 ${newsPage} 页演示资讯`);
    return;
  }
  if (target.dataset.investMode) {
    investMode = target.dataset.investMode;
    render();
    return;
  }
  if (target.dataset.modelAsset) {
    modelAsset = target.dataset.modelAsset;
    render();
    return;
  }
  if (target.dataset.explorerChart) {
    explorerChartType = target.dataset.explorerChart;
    render();
    return;
  }
  if (target.dataset.explorerRange) {
    explorerRange = target.dataset.explorerRange;
    render();
    return;
  }
  if (target.dataset.explorerMetric) {
    explorerMetric = target.dataset.explorerMetric;
    render();
    return;
  }
  if (target.dataset.toggleIndex) {
    explorerIndexed = !explorerIndexed;
    render();
    showToast(explorerIndexed ? "已开启指数化：起点设为 100" : "已关闭指数化：回到原始单位");
    return;
  }
  if (target.dataset.systemTab) {
    systemTab = target.dataset.systemTab;
    render();
    return;
  }
  if (target.dataset.searchIndex !== undefined) {
    const entry = searchEntries[Number(target.dataset.searchIndex)];
    if (entry.series) selectedSeries = entry.series;
    if (entry.signal) currentSignal = entry.signal;
    if (entry.asset) currentAsset = entry.asset;
    if (entry.news) currentNews = entry.news;
    if (entry.system) systemTab = entry.system;
    closeDialog();
    navigate(entry.view);
    return;
  }
  const action = target.dataset.action;
  if (!action) return;
  document.getElementById("user-menu").hidden = true;
  document.getElementById("user-button").setAttribute("aria-expanded", "false");
  const actions = {
    "generate-report": openReport,
    "download-report": downloadReport,
    "export-research": downloadReport,
    "close-dialog": closeDialog,
    "customize": () => showToast("视图偏好已打开：本 DEMO 保留默认投研布局"),
    "refresh-signals": () => showToast("信号已刷新：5 条演示信号均为最新状态"),
    "create-rule": openRuleDialog,
    "save-signal": () => showToast("已加入研究清单，可在智能研究中继续核验"),
    "save-query": () => showToast("当前查询已保存为常用研究视图"),
    "save-news": () => showToast("资讯已收藏，并保留与当前研究的关联"),
    "refresh-news": () => showToast("资讯证据已刷新"),
    "refresh-lite": () => showToast("一屏看板已重新读取公开序列快照"),
    "refresh-sponsor": () => showToast("主办方备查结果已刷新，仍不覆盖行情主表"),
    "start-backfill": () => showToast("数据完善已加入执行队列：只补缺失部分，不覆盖已有日线"),
    "start-model-calc": () => showToast("模型计算已加入执行队列：已有结果版本将被跳过"),
    "toggle-model": () => showToast("模型启用状态已切换：停用后研究页不再默认列出"),
    "view-model-result": () => openDialog("模型结果", "MODEL RESULT", '<div class="report-preview"><p><strong>模型：</strong>高斯隐马尔可夫 + PELT 变点</p><p><strong>结果截至：</strong>2026-10-30</p><p>输出状态为震荡偏强，股票层后验：震荡 0.58、牛市 0.27、熊市 0.15；结果已写入研究页并关联 3 条证据。</p></div>'),
    "refresh-system": () => showToast("运行状态已刷新，数据链路正常"),
    "run-pipeline": () => showToast("演示流水线已加入执行队列"),
    "run-model": () => showToast("当前模型已完成复核，结论未发生变化"),
    "log-detail": () => openDialog("运行事件详情", "AUDIT EVENT", '<div class="report-preview"><p><strong>关联 ID：</strong>FT-103018</p><p><strong>事件：</strong>股票变点检测</p><p>输入序列通过完整性校验，模型运行耗时 2.4 秒，识别 1 个有效变点。结果已写入信号中心并关联研究证据。</p></div>'),
    "save-permissions": () => showToast("角色工作区授权已保存"),
    "new-role": () => showToast("新建角色表单将在正式应用中打开"),
    "new-user": () => showToast("新建账号表单将在正式应用中打开"),
    "profile": () => openDialog("个人偏好", "WORKSPACE PREFERENCE", '<div class="report-preview"><p>当前演示采用机构投研默认布局。正式应用可在此配置默认工作区、资产类别、表格密度与主题。</p><p>字号底线已锁定：正文 16px，辅助文字与表格不低于 14px。</p></div>'),
    "about": () => openDialog("关于双主题 DEMO", "DESIGN REFERENCE", `<div class="report-preview"><p>本页面为全新独立设计的金融市场信号识别与智能投研静态 DEMO。所有数字均为演示样例。</p><p>信息架构围绕“信号发现—研究核验—证据追溯—形成观点”组织，采用左侧主导航与顶部全局上下文。</p><div class="dialog-actions"><a class="btn btn-secondary" href="./index.html">打开深色模板</a><a class="btn" href="./light.html">打开浅色模板</a></div></div>`)
  };
  actions[action]?.();
});

document.addEventListener("submit", (event) => {
  if (event.target.id === "assistant-form") {
    event.preventDefault();
    const question = document.getElementById("assistant-question").value.trim() || "当前结论的主要反向条件是什么？";
    openDialog("研究助手 · 证据回答", "EVIDENCE ASSISTANT", `<div class="report-preview"><p><strong>你的问题：</strong>${question.replace(/[<>]/g, "")}</p><h3>基于当前证据的回答</h3><p>当前“中性偏多”结论主要依赖权益动量变点、成交额回升与商品景气确认。若成交额回落至二十日均值以下，或权益价格上行但市场宽度下降，应优先降低权益信号权重。</p><p>回答已关联信号中心与 3 条研究证据；静态 DEMO 不调用外部模型。</p></div>`);
  }
  if (event.target.id === "query-form") {
    event.preventDefault();
    const keyword = document.getElementById("query-keyword").value.trim();
    const match = Object.keys(explorerSeries).find((name) => name.includes(keyword) || explorerSeries[name].code.toLowerCase().includes(keyword.toLowerCase()));
    if (match) selectedSeries = match;
    render();
    showToast(match ? `已更新 ${match} 的演示数据切片` : "未匹配到序列，已保留当前数据视图");
  }
  if (event.target.id === "rule-form") {
    event.preventDefault();
    closeDialog();
    showToast("监控规则已保存，将在下一模型复核时点生效");
  }
});

document.addEventListener("input", (event) => {
  if (event.target.id !== "global-search-input") return;
  const query = event.target.value.trim().toLowerCase();
  const filtered = searchEntries.filter((entry) => `${entry.title}${entry.meta}`.toLowerCase().includes(query));
  document.getElementById("search-results").innerHTML = searchResultsMarkup(filtered);
});

document.addEventListener("keydown", (event) => {
  const tag = document.activeElement?.tagName;
  if (event.key === "/" && !["INPUT", "TEXTAREA", "SELECT"].includes(tag)) {
    event.preventDefault();
    openSearch();
  }
  if (event.key === "Enter" && event.target.matches("tr[data-signal]")) {
    currentSignal = event.target.dataset.signal;
    render();
  }
  if (event.key === "Escape") closeMobileNav();
});

document.getElementById("search-trigger").addEventListener("click", openSearch);
document.getElementById("theme-toggle").addEventListener("click", toggleTheme);
document.getElementById("notification-button").addEventListener("click", () => {
  openDialog("未读信号", "SIGNAL NOTIFICATIONS", `<div class="signal-list">${signals.slice(0, 3).map(signalItem).join("")}</div>`);
});
document.getElementById("dialog-close").addEventListener("click", closeDialog);
dialog.addEventListener("click", (event) => {
  if (event.target === dialog) closeDialog();
});
document.getElementById("mobile-menu").addEventListener("click", () => {
  document.getElementById("sidebar").classList.add("is-open");
  document.getElementById("sidebar-backdrop").classList.add("is-visible");
});
document.getElementById("sidebar-backdrop").addEventListener("click", closeMobileNav);
document.getElementById("user-button").addEventListener("click", (event) => {
  event.stopPropagation();
  const menu = document.getElementById("user-menu");
  menu.hidden = !menu.hidden;
  document.getElementById("user-button").setAttribute("aria-expanded", String(!menu.hidden));
});
document.addEventListener("click", (event) => {
  if (!event.target.closest("#user-button, #user-menu")) {
    document.getElementById("user-menu").hidden = true;
    document.getElementById("user-button").setAttribute("aria-expanded", "false");
  }
});
document.getElementById("collapse-sidebar")?.addEventListener("click", () => {
  const shell = document.getElementById("app-shell");
  shell.classList.toggle("is-collapsed");
  const collapsed = shell.classList.contains("is-collapsed");
  document.getElementById("collapse-sidebar").setAttribute("aria-label", collapsed ? "展开主导航" : "收起主导航");
});

hydrateIcons();
render();
