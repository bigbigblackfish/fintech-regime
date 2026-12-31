/** 每类资产一个研究空间。新模型或新工具加在对应列表里即可。 */

export const RESEARCH_SPACES = [
  {
    id: 'macro',
    title: '宏观研究',
    lead: '只研究月频宏观序列。模型与工具都挂在这一页，新算法加进模型列表即可。',
    defaultModel: 'macro-factor',
    defaultTool: 'evidence',
    models: [
      {
        id: 'macro-factor',
        name: '静态因子',
        status: 'ready',
        source: 'layer',
      },
      {
        id: 'macro-ms',
        name: '因子上的马尔可夫切换',
        status: 'slot',
        modelClass: '马尔可夫切换',
        algorithm: '对月频第一主成分的得分做两状态切换',
        input: '本页静态因子已经算出的得分序列',
      },
    ],
    tools: [
      { id: 'evidence', name: '发布与陈旧度' },
      { id: 'features', name: '已登记特征', bucket: 'macro' },
    ],
  },
  {
    id: 'fx',
    title: '汇率研究',
    lead: '只研究美元兑人民币中间价。模型与工具都挂在这一页。',
    defaultModel: 'fx-ms',
    defaultTool: 'evidence',
    models: [
      {
        id: 'fx-ms',
        name: '两状态马尔可夫切换',
        status: 'ready',
        source: 'layer',
      },
      {
        id: 'fx-slope',
        name: '水平趋势斜率',
        status: 'slot',
        modelClass: '趋势规则',
        algorithm: '中间价对时间的一元线性斜率，再对照自身历史分位',
        input: '美元兑人民币中间价水平',
      },
    ],
    tools: [
      { id: 'evidence', name: '中间价与波动' },
    ],
  },
  {
    id: 'bond',
    title: '债券研究',
    lead: '只研究国债收益率曲线。收盘列是收益率。模型与工具都挂在这一页。',
    defaultModel: 'bond-spread',
    defaultTool: 'evidence',
    models: [
      {
        id: 'bond-spread',
        name: '期限利差分位',
        status: 'ready',
        source: 'layer',
      },
      {
        id: 'bond-ms',
        name: '利差上的马尔可夫切换',
        status: 'slot',
        modelClass: '马尔可夫切换',
        algorithm: '对 5 年减 1 年的利差做两状态切换',
        input: '1 年与 5 年国债收益率',
      },
    ],
    tools: [
      { id: 'evidence', name: '曲线数字' },
      { id: 'features', name: '已登记特征', bucket: 'bond' },
    ],
  },
  {
    id: 'commodity',
    title: '商品研究',
    lead: '只研究黄金、布伦特和铜这三条锚。单位不同，不放进同一个状态模型。',
    defaultModel: 'cmd-ratio',
    defaultTool: 'evidence',
    models: [
      {
        id: 'cmd-ratio',
        name: '铜金比与黄金动量',
        status: 'ready',
        source: 'layer',
      },
      {
        id: 'cmd-ms',
        name: '单序列两状态切换',
        status: 'slot',
        modelClass: '马尔可夫切换',
        algorithm: '对单一商品的对数变动做两状态切换',
        input: '须先指定一条序列。三条锚的单位不同，接入前不能混在一个模型里',
      },
    ],
    tools: [
      { id: 'evidence', name: '锚点数字' },
    ],
  },
  {
    id: 'equity',
    title: '股票研究',
    lead: '只研究股票与指数。市场状态、变点、规则基线和横截面打分分开选择，结果互不混称。',
    defaultModel: 'eq-hmm',
    defaultTool: 'features',
    models: [
      {
        id: 'eq-hmm',
        name: '高斯隐马尔可夫',
        status: 'ready',
        source: 'layer',
      },
      {
        id: 'eq-pelt',
        name: 'PELT 变点',
        status: 'ready',
        source: 'changepoint',
        modelClass: '变点',
        algorithm: '指数日收益上的 PELT，版本 pelt-l2-v1',
      },
      {
        id: 'eq-baseline',
        name: '规则基线',
        status: 'ready',
        source: 'baseline',
        modelClass: '规则基线',
        algorithm: 'regime-rule-v1。与隐马尔可夫模型分列，不合并成一个标签',
      },
      {
        id: 'eq-factor',
        name: '横截面因子',
        status: 'ready',
        source: 'factors',
        modelClass: '横截面打分',
        algorithm: '等权标准化因子，版本 xs-factor-v1',
      },
    ],
    tools: [
      { id: 'features', name: '已登记特征', bucket: 'equity' },
      { id: 'pca', name: '主成分' },
      { id: 'anomalies', name: '异常' },
      { id: 'hot', name: '单标的核对' },
      { id: 'evaluate', name: '按模型评估' },
    ],
  },
]

export function spaceById(assetId) {
  return RESEARCH_SPACES.find((item) => item.id === assetId) || null
}
