import React, { useEffect, useState } from 'react'
import { apiJson } from './api.js'

// 五组结论的说明文字。结论句与数字来自接口，这里只放不随数据变化的算法说明。
const BLOCKS = [
  {
    key: 'hmm',
    title: '跨资产状态',
    table: 'ads.gyzq_state',
    versionName: '跨资产状态模型 第 1 版',
    method: '用七个日频序列估计三状态模型：沪深300、标普500、美元指数、伦敦金、COMEX铜、比特币六个收盘的日收益率，加上中国10年期国债收益率的日变动。模型把交易日分成三类，按沪深300在各类的平均收益由低到高命名为熊市、震荡、牛市，再按波动高低加注高波动或低波动。',
    extra: '这里只用国元数据的序列，与平台用行情主库计算的沪深300状态是两套结果，两者并列对照。',
    reading: (row) => (
      `当前状态为「${row.label}」，后验 ${row.posterior_text}。后验越接近 1，模型对这一天的状态判断越有把握。`
      + `与沪深300现有状态在重叠的 ${row.overlap_days} 个交易日里，方向相同的比例为 ${row.agree_rate_text}。`
      + '这是方向一致的频率，不是分类准确率。'
    ),
  },
  {
    key: 'curve',
    title: '期限利差',
    table: 'ads.gyzq_curve',
    versionName: '期限利差 第 1 版',
    method: '取中国10年期国债收益率减1年期国债收益率的水平之差，以全部历史利差的三分位点为切点，把每一天分成倒挂、平坦、陡峭三档。',
    extra: '',
    reading: (row) => (
      `当前利差为 ${row.spread_text} 个百分点。历史下三分位是 ${row.cut_lo_text}，上三分位是 ${row.cut_hi_text}：`
      + `利差低于下三分位记为倒挂，高于上三分位记为陡峭，两者之间记为平坦，当前为「${row.label}」。`
      + '这里的倒挂指利差处在历史最低的三分之一区间，不要求利差为负。'
    ),
  },
  {
    key: 'structure',
    title: '相关结构',
    table: 'ads.gyzq_structure',
    versionName: '相关结构 第 1 版',
    method: '对六个收盘序列的日收益率做主成分分析，取第一主成分，也就是六类资产共同波动最大的方向。解释方差是这一方向占总波动的比例。60日平均绝对相关是六类资产两两相关系数绝对值的平均值。',
    extra: '',
    reading: (row) => (
      `第一主成分解释了六类资产总波动的 ${fmtPercent(row.explained_var)}。`
      + (row.mean_abs_corr_60_text
        ? `最近 60 个交易日的平均绝对相关为 ${row.mean_abs_corr_60_text}，越接近 1 表示同涨同跌越明显。`
        : '最近 60 个交易日的平均绝对相关为空，样本窗口还不满。')
      + '权重由全部样本一次估计，各日相同。权重为正的资产与共同方向同向波动，为负的反向波动；绝对值越大，对共同方向的贡献越大。'
    ),
  },
  {
    key: 'surprise',
    title: '公布意外',
    table: 'ads.gyzq_surprise',
    versionName: '宏观公布意外 第 1 版',
    method: '宏观事件日历里每条公布带前值、预测值和实际值。先算实际值减预测值，再除以该指标历史上这一差值的波动幅度，得到这条公布的意外值。然后把同一天各条公布的意外值直接相加，得到当天的合计。',
    extra: '进入计算的条件：前值、预测值、实际值都不为空，且同一指标至少有 2 次公布。合计没有按国家或指标重要程度加权，只反映实际值与预测值的差，不能直接读成利好或利空。结论句里的「国家编码保持原值」指国家只保留原始编码，没有翻译成国名，也没有按国家分组。',
    reading: (row) => (
      `合计为 ${row.surprise_text}，当天纳入 ${row.n_used} 条公布。`
      + '合计为 0 表示这些公布整体与预期持平，大于 0 表示实际值合计高于预测，小于 0 表示低于预测。'
    ),
  },
  {
    key: 'liquidity',
    title: '成交额流动性',
    table: 'ads.gyzq_liquidity',
    versionName: '成交额流动性 第 1 版',
    method: '把商品期货的日成交额合计与它近 60 个交易日（含当日）的均值和波动相比，得到标准化分数。0 表示与近期均值相当。',
    extra: '',
    reading: (row) => (
      `当前分数为 ${row.zscore_text}。分数低于 -1 记为偏紧，高于 1 记为偏松，其余记为正常，当前为「${row.label}」。`
      + '分数衡量的是成交额相对近期水平的高低，不是资金面的直接度量。'
    ),
  },
]

const ROLE_LABEL = {
  hmm_obs: '状态模型观测',
  curve: '期限利差',
  reference: '仅作参考，不参与计算',
  excluded: '未入模',
}

function fmtPercent(value) {
  const num = Number(value)
  if (!Number.isFinite(num)) return '空'
  return `${(num * 100).toFixed(1)}%`
}

export function GyzqBoard({ onOpenIngest }) {
  const [body, setBody] = useState(null)
  const [err, setErr] = useState('')
  const [open, setOpen] = useState(false)

  useEffect(() => {
    let cancelled = false
    apiJson('/feat/api/v1/gyzq/conclusions')
      .then((next) => { if (!cancelled) setBody(next) })
      .catch((e) => { if (!cancelled) setErr(e.message || '结论加载失败') })
    return () => { cancelled = true }
  }, [])

  const ready = body?.status === 'OK'

  return (
    <section className="gyzq-board">
      <h2>国元数据</h2>
      <p className="muted">
        把主办方提供的序列整理成五组结论，每张卡片依次给出结论句、计算方法和读法。
        全部结论读取库里已落表的计算结果，页面打开时不重新计算。空值留白，不补造数字。
      </p>
      {err && <div className="warn">{err}</div>}
      {body && body.status !== 'OK' && <p className="muted">{body.message || '尚无结论'}</p>}
      {ready && (
        <div className="cards">
          {BLOCKS.map((block) => {
            const row = body[block.key]
            return (
              <article className="card gyzq-card" key={block.key}>
                <div className="k">{block.title}</div>
                <p className="gyzq-sentence">{row.sentence}</p>
                <p><span className="gyzq-tag">怎么算：</span>{block.method}</p>
                <p><span className="gyzq-tag">怎么读：</span>{block.reading(row)}</p>
                {block.key === 'structure' && (
                  <p className="gyzq-figure">
                    <span className="gyzq-tag">权重：</span>
                    {(row.weights || []).map((item) => `${item.asset_name} ${item.weight_text}`).join(' · ') || '空'}
                  </p>
                )}
                {block.extra && <p>{block.extra}</p>}
                <p className="muted gyzq-figure gyzq-card-meta">
                  模型版本 {row.model_version}（{block.versionName}） · 截至 {row.as_of} · 结果表 {block.table}
                </p>
              </article>
            )
          })}
        </div>
      )}
      {ready && (
        <section className="gyzq-legend" aria-label="卡片下方三项的含义">
          <h3>卡片下方三项的含义</h3>
          <dl>
            <dt>模型版本</dt>
            <dd>
              产生这组结果的计算版本，名字由模型内容、gyzq 和版本号组成。例如 macro-surprise-gyzq-v1 是「宏观公布意外模型 第 1 版」。
              版本不变时，同一份输入得到同一份结果。每次重算会先清空结果表再写入，所以表里只有最近一次计算的结果。
            </dd>
            <dt>截至</dt>
            <dd>
              这张结果表里最后一个有结论的日期，不是打开页面的日期。各组的输入序列截止日不同，所以五张卡片的截至日期不一样。
            </dd>
            <dt>结果表</dt>
            <dd>
              这组结论在库里的存放位置，页面只读取这张表。期限利差、成交额流动性、公布意外的逐日数值，可以在数据浏览器的「国元数据序列」分类里查看。
            </dd>
          </dl>
        </section>
      )}
      {ready && (
        <div>
          <button type="button" className="btn secondary" onClick={() => setOpen((v) => !v)}>
            {open ? '收起计算说明' : '展开计算说明'}
          </button>
          {open && (
            <div>
              <h3>输入序列</h3>
              <p className="muted">各组结论用到的序列。起始和结束是该序列在库里的首尾日期，行数是交易日个数，空值是没有取到数值的交易日个数。角色一栏说明这条序列参与了哪一组结论。</p>
              <table className="grid-table">
                <thead>
                  <tr><th>名称</th><th>字段</th><th>角色</th><th>起始</th><th>结束</th><th>行数</th><th>空值</th></tr>
                </thead>
                <tbody>
                  {body.inputs.map((row) => (
                    <tr key={`${row.asset_name}-${row.role}`}>
                      <td>{row.asset_name}</td>
                      <td>{row.value_kind}</td>
                      <td>{ROLE_LABEL[row.role] || row.role}</td>
                      <td className="num">{row.date_min}</td>
                      <td className="num">{row.date_max}</td>
                      <td className="num">{row.row_count}</td>
                      <td className="num">{row.null_rows}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              <h3>空值规则</h3>
              <p className="muted">取不到数值时，各组结论如何处理。</p>
              <p>{body.null_rule}</p>
              <h3>未入模</h3>
              <p className="muted">已经入库、但没有进入任何一组结论的数据，以及原因。</p>
              <table className="grid-table">
                <thead>
                  <tr><th>对象</th><th>原因</th></tr>
                </thead>
                <tbody>
                  {body.excluded.map((row) => (
                    <tr key={row.object_name}>
                      <td>{row.object_name}</td>
                      <td>{row.reason}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {onOpenIngest && (
                <button type="button" className="btn secondary" onClick={onOpenIngest}>
                  在数据接入里查看缺陷
                </button>
              )}
            </div>
          )}
        </div>
      )}
    </section>
  )
}
