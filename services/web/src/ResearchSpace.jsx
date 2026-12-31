import React, { useEffect, useMemo, useState } from 'react'
import { BarChart, FigureList, LineChart, ShareBar, StateStrip } from './charts.jsx'
import { apiJson } from './api.js'
import { spaceById } from './researchSpaces.js'
import { ModelCard, effectivenessText } from './ModelCard.jsx'
import { GyzqSlice } from './GyzqSlice.jsx'

const EQUITY_CATS = ['分布', '动量', '相关性', '风险']
const CHOICE_KEY = 'research-choice:'

const shared = {
  board: null,
  catalog: null,
  boardTask: null,
  catalogTask: null,
}

function loadBoard() {
  if (shared.board) return Promise.resolve(shared.board)
  if (!shared.boardTask) {
    shared.boardTask = apiJson('/feat/api/v1/model/asset-states')
      .then((body) => { shared.board = body; return body })
      .catch((err) => { shared.boardTask = null; throw err })
  }
  return shared.boardTask
}

function loadCatalog() {
  if (shared.catalog) return Promise.resolve(shared.catalog)
  if (!shared.catalogTask) {
    shared.catalogTask = apiJson('/feat/api/v1/features')
      .then((body) => { shared.catalog = body; return body })
      .catch((err) => { shared.catalogTask = null; throw err })
  }
  return shared.catalogTask
}

function layerOf(feature) {
  if (feature.feature_name === 'bond_yield_10y') return 'bond'
  if (feature.category === '宏观') return 'macro'
  if (EQUITY_CATS.includes(feature.category)) return 'equity'
  return 'other'
}

function readTool(space) {
  try {
    const raw = sessionStorage.getItem(CHOICE_KEY + space.id)
    const parsed = raw ? JSON.parse(raw) : {}
    const toolOk = space.tools.some((item) => item.id === parsed.toolId)
    return toolOk ? parsed.toolId : space.defaultTool
  } catch {
    return space.defaultTool
  }
}

function dayText(value) {
  return String(value || '').slice(0, 10) || '—'
}

function FeatureTable({ rows }) {
  if (!rows.length) {
    return <p className="muted">这一类资产在特征目录里没有单独字段。</p>
  }
  return (
    <table className="grid-table">
      <thead>
        <tr>{['名称', '显示名', '类别', '版本', '状态', '说明'].map((h) => <th key={h}>{h}</th>)}</tr>
      </thead>
      <tbody>
        {rows.map((item) => (
          <tr key={`${item.feature_name}-${item.feature_version || ''}`}>
            <td>{item.feature_name}</td>
            <td>{item.display_name}</td>
            <td>{item.category}</td>
            <td>{item.feature_version || '—'}</td>
            <td>{item.status}</td>
            <td>{item.description || '—'}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function EvidenceTable({ rows }) {
  if (!rows || !rows.length) return <p className="muted">这一模型还没有证据数字。</p>
  return (
    <table className="grid-table">
      <thead>
        <tr>{['证据', '数值', '说明'].map((h) => <th key={h}>{h}</th>)}</tr>
      </thead>
      <tbody>
        {rows.map((row) => (
          <tr key={row.name}>
            <td>{row.name}</td>
            <td>{row.value}</td>
            <td>{row.note}</td>
          </tr>
        ))}
      </tbody>
    </table>
  )
}

function ChoiceRow({ label, items, selected, onSelect, statusOf }) {
  return (
    <div className="research-block">
      <h3>{label}</h3>
      <div className="choice-row" role="group" aria-label={label}>
        {items.map((item) => (
          <button
            key={item.id}
            type="button"
            className={`choice-btn${item.id === selected ? ' active' : ''}`}
            onClick={() => onSelect(item.id)}
            aria-pressed={item.id === selected}
          >
            {item.name}
            <small>{statusOf(item)}</small>
          </button>
        ))}
      </div>
    </div>
  )
}

function LayerResult({ layer }) {
  if (!layer) return <p className="muted">这一层状态还没有返回。</p>
  return (
    <article className="card asset-card">
      <div className="asset-head">
        <span className="k">{layer.as_of ? `截至 ${layer.as_of}` : '状态'}</span>
        <b>
          {layer.state || '暂无状态'}
          {layer.detail ? <em>{layer.detail}</em> : null}
        </b>
      </div>
      <div className={layer.figures?.length ? 'asset-split' : undefined}>
        <div>
          <dl className="asset-meta">
            <dt>模型类别</dt>
            <dd>{layer.model_class || '—'}</dd>
            <dt>算法</dt>
            <dd>{layer.algorithm || '—'}</dd>
            <dt>{layer.decider_label || '决定数字'}</dt>
            <dd>{layer.decider_text || '—'}</dd>
          </dl>
          <p>{layer.sentence || '这一层还没有结果。'}</p>
        </div>
        <FigureList figures={layer.figures} />
      </div>
    </article>
  )
}

function SlotResult({ model }) {
  return (
    <article className="card">
      <span className="k">尚未接入</span>
      <b>结果留空</b>
      <dl className="asset-meta">
        <dt>模型类别</dt>
        <dd>{model.modelClass}</dd>
        <dt>算法</dt>
        <dd>{model.algorithm}</dd>
        <dt>准备接入的输入</dt>
        <dd>{model.input}</dd>
      </dl>
      <p>该算法已列在本资产的可选模型里。计算还没有接入，本页不补造数字。</p>
    </article>
  )
}

function BaselineResult({ layer }) {
  const row = layer?.baseline
  if (!row) return <p className="muted">规则基线还没有写入。</p>
  return (
    <article className="card asset-card">
      <span className="k">{row.model_version} · {row.trade_date}</span>
      <b>{row.label}</b>
      <dl className="asset-meta">
        <dt>模型类别</dt>
        <dd>{row.model_class}</dd>
        <dt>算法</dt>
        <dd>规则基线 {row.model_version}，代码 {row.regime}</dd>
        <dt>决定数字</dt>
        <dd>{row.label}</dd>
      </dl>
      <p>这是规则基线自己的标签，与隐马尔可夫模型的标签分列。</p>
      {row.regime && (
        <StateStrip title="规则基线" states={[row.regime]} caption={row.label} />
      )}
    </article>
  )
}

function ChangepointResult({ summary, detail }) {
  const segments = detail?.segments || []
  return (
    <div>
      <article className="card asset-card">
        <span className="k">{summary?.model_version || 'pelt-l2-v1'}</span>
        <b>{summary ? `${summary.n_segments} 段` : '分段未返回'}</b>
        <dl className="asset-meta">
          <dt>模型类别</dt>
          <dd>变点</dd>
          <dt>算法</dt>
          <dd>指数日收益上的 PELT。变点数由惩罚项决定。</dd>
          <dt>决定数字</dt>
          <dd>{summary ? `最近一段到 ${summary.end_date}，段内日均收益 ${summary.seg_mean}` : '—'}</dd>
        </dl>
        {summary && summary.n_segments <= 1 && <p>当前惩罚下变点没有拆出新段。</p>}
        {segments.length > 0 && (
          <ShareBar
            title="分段长度"
            parts={segments.map((row, index) => ({
              name: `段${row.segment_id}`,
              count: Number(row.n_days) || 0,
              color: ['#274da6', '#0d7a56', '#8a5a10', '#7c180e', '#895fa5'][index % 5],
            }))}
            caption="长度按天数"
          />
        )}
      </article>
      {segments.length > 0 && (
        <table className="grid-table">
          <thead>
            <tr>{['段', '开始', '结束', '天数', '段内均值', '段起点'].map((h) => <th key={h}>{h}</th>)}</tr>
          </thead>
          <tbody>
            {segments.map((row) => (
              <tr key={row.segment_id}>
                <td>{row.segment_id}</td>
                <td>{dayText(row.start_date)}</td>
                <td>{dayText(row.end_date)}</td>
                <td>{row.n_days}</td>
                <td>{row.seg_mean}</td>
                <td>{row.is_changepoint_start ? '是' : '否'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {detail?.notice && <p className="muted">{detail.notice}</p>}
    </div>
  )
}

function FactorResult({ body }) {
  if (!body) return <p className="muted">正在读取横截面得分。</p>
  if (body.status !== 'OK') return <p className="muted">{body.message || '该交易日没有因子得分。'}</p>
  return (
    <div>
      <article className="card asset-card">
        <span className="k">{body.model_version} · {body.trade_date}</span>
        <b>{body.count} 只</b>
        <dl className="asset-meta">
          <dt>模型类别</dt>
          <dd>横截面打分</dd>
          <dt>算法</dt>
          <dd>等权标准化因子。个股得分不是另一套牛熊标签。</dd>
          <dt>决定数字</dt>
          <dd>综合分，从高到低</dd>
        </dl>
        <BarChart
          title="综合分"
          bars={(body.scores || []).slice(0, 12).map((row) => ({ name: row.symbol, value: Number(row.score) }))}
          caption="本页按分数从高到低取前 12 只"
        />
      </article>
      <table className="grid-table">
        <thead>
          <tr>{['代码', '综合分', '有效因子数'].map((h) => <th key={h}>{h}</th>)}</tr>
        </thead>
        <tbody>
          {(body.scores || []).map((row) => (
            <tr key={row.symbol}>
              <td>{row.symbol}</td>
              <td>{row.score}</td>
              <td>{row.n_valid_factors}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function ModelDesk() {
  const [rules, setRules] = useState(null)
  const [evalMsg, setEvalMsg] = useState('')

  useEffect(() => {
    let cancelled = false
    apiJson('/alert/api/v1/rules')
      .then((body) => { if (!cancelled) setRules(Array.isArray(body) ? body : (body.rules || [])) })
      .catch(() => { if (!cancelled) setRules([]) })
    return () => { cancelled = true }
  }, [])

  async function evaluate() {
    setEvalMsg('正在按最新 HMM 评估…')
    try {
      const body = await apiJson('/alert/api/v1/evaluate/model', { method: 'POST' })
      if (!body.count) setEvalMsg('本次未触发。变点未确认或连续天数未达到规则要求时，不会推送。')
      else setEvalMsg(`触发 ${body.count} 条。推送出现在投研「市场特征」页。`)
    } catch (e) {
      setEvalMsg(e.message || '评估失败')
    }
  }

  return (
    <div className="card">
      <div>当前参数：配置规则 regime-rule-v1。异常阈值 3.5。训练窗截止 2025-06-30。市场中位数只用股票和指数。</div>
      <div className="muted" style={{ marginTop: 6 }}>
        预警规则 {rules ? rules.length : '—'} 条
        {rules && rules.length > 0 ? `：${rules.map((rule) => rule.name || rule.id).join('、')}` : ''}
      </div>
      <button className="btn" type="button" onClick={evaluate} style={{ marginTop: 8 }}>按模型评估</button>
      {evalMsg && <p className="muted">{evalMsg}</p>}
    </div>
  )
}

function HotTool() {
  const [symbol, setSymbol] = useState('600519.SH')
  const [hot, setHot] = useState(null)
  const [err, setErr] = useState('')

  async function loadHot() {
    setErr('')
    try {
      setHot(await apiJson(`/feat/api/v1/features/hot?symbol=${encodeURIComponent(symbol)}`))
    } catch (e) {
      setHot(null)
      setErr(e.message || '热特征查询失败')
    }
  }

  return (
    <div>
      <p className="muted">核对某一只证券的热特征。这是股票研究的工具，不替代上面选中的市场模型。</p>
      <div className="filters">
        <label>代码<input value={symbol} onChange={(e) => setSymbol(e.target.value)} /></label>
        <button className="btn" type="button" onClick={loadHot}>查询</button>
      </div>
      {err && <div className="warn">{err}</div>}
      {hot && (
        <div className="card">
          <div>缓存 {hot.cache || '—'} · 本次耗时 {hot.latency_ms ?? '—'} 毫秒</div>
          <div className="muted">{hot.message || ''}</div>
          {hot.feature && (
            <div>
              {hot.feature.trade_date} · 版本 {hot.feature.feature_version} ·
              1日收益 {hot.feature.ret_1d ?? '空'} · 20日波动 {hot.feature.vol_20d ?? '空'} ·
              20日动量 {hot.feature.mom_20d ?? '空'}
            </div>
          )}
        </div>
      )}
    </div>
  )
}

export function ResearchSpace({ assetId }) {
  const space = spaceById(assetId)
  const [modelId, setModelId] = useState('')
  const [toolId, setToolId] = useState(() => (space ? readTool(space) : ''))
  const [modelRows, setModelRows] = useState(null)
  const [modelBody, setModelBody] = useState(null)
  const [board, setBoard] = useState(shared.board)
  const [catalog, setCatalog] = useState(shared.catalog)
  const [err, setErr] = useState('')
  const [pca, setPca] = useState(null)
  const [anomalies, setAnomalies] = useState(null)

  useEffect(() => {
    if (!space) return undefined
    setToolId(readTool(space))
    setErr('')
    setModelBody(null)
    return undefined
  }, [space])

  useEffect(() => {
    let cancelled = false
    setModelRows(null)
    apiJson(`/feat/api/v1/models/catalog?asset_class=${assetId}`)
      .then((body) => {
        if (cancelled) return
        const rows = (body.models || []).filter((item) => item.enabled && (item.publish_to || []).includes('research'))
        setModelRows(rows)
        setModelId((current) => (rows.some((item) => item.model_id === current) ? current : (rows[0]?.model_id || '')))
      })
      .catch((e) => { if (!cancelled) setErr(e.message || '模型目录加载失败') })
    return () => { cancelled = true }
  }, [assetId])

  useEffect(() => {
    if (!modelId) return undefined
    let cancelled = false
    setModelBody(null)
    apiJson(`/feat/api/v1/models/${modelId}`)
      .then((body) => { if (!cancelled) setModelBody(body) })
      .catch((e) => { if (!cancelled) setModelBody({ status: 'NO_DATA', message: e.message || '模型结果留空' }) })
    return () => { cancelled = true }
  }, [modelId])

  useEffect(() => {
    if (!space || !modelId) return undefined
    const toolOk = space.tools.some((item) => item.id === toolId)
    if (!toolOk) return undefined
    sessionStorage.setItem(CHOICE_KEY + space.id, JSON.stringify({ modelId, toolId }))
    return undefined
  }, [space, modelId, toolId])

  useEffect(() => {
    let cancelled = false
    loadBoard().then((body) => { if (!cancelled) setBoard(body) }).catch((e) => {
      if (!cancelled) setErr(e.message || '状态加载失败')
    })
    loadCatalog().then((body) => { if (!cancelled) setCatalog(body) }).catch((e) => {
      if (!cancelled) setErr(e.message || '特征目录加载失败')
    })
    return () => { cancelled = true }
  }, [assetId])

  const modelChoices = (modelRows || []).map((item) => ({ id: item.model_id, name: item.title, effectiveness_status: item.effectiveness_status }))
  const tool = space?.tools.find((item) => item.id === toolId) || space?.tools[0]
  const layer = (board?.layers || []).find((item) => item.id === assetId) || null

  useEffect(() => {
    if (assetId !== 'equity' || tool?.id !== 'pca' || pca) return undefined
    let cancelled = false
    apiJson('/feat/api/v1/model/pca?limit=12')
      .then((body) => { if (!cancelled) setPca(body) })
      .catch(() => { if (!cancelled) setPca({ status: 'NO_DATA' }) })
    return () => { cancelled = true }
  }, [assetId, tool?.id, pca])

  useEffect(() => {
    if (assetId !== 'equity' || tool?.id !== 'anomalies' || anomalies) return undefined
    let cancelled = false
    apiJson('/feat/api/v1/model/anomalies?limit=20')
      .then((body) => { if (!cancelled) setAnomalies(body) })
      .catch(() => { if (!cancelled) setAnomalies({ status: 'NO_DATA', anomalies: [] }) })
    return () => { cancelled = true }
  }, [assetId, tool?.id, anomalies])

  const featureRows = useMemo(() => {
    const rows = catalog?.features || []
    if (!tool || tool.id !== 'features') return []
    return rows.filter((item) => layerOf(item) === tool.bucket)
  }, [catalog, tool])

  const otherRows = useMemo(() => {
    if (assetId !== 'equity' || tool?.id !== 'features') return []
    return (catalog?.features || []).filter((item) => layerOf(item) === 'other')
  }, [assetId, catalog, tool])

  if (!space) return <p className="muted">没有这一类资产的研究空间。</p>

  return (
    <section>
      <h2>{space.title}</h2>
      <p className="muted">{space.lead}</p>
      <GyzqSlice assetId={assetId} />
      {err && <div className="warn">{err}</div>}

      <ChoiceRow
        label="模型"
        items={modelChoices}
        selected={modelId}
        onSelect={setModelId}
        statusOf={(item) => effectivenessText(item.effectiveness_status)}
      />
      {modelRows == null && <p className="muted">正在读取模型。</p>}
      {modelRows != null && modelRows.length === 0 && <p className="muted">这一类没有已启用的模型。</p>}
      {modelId && <ModelCard body={modelBody} />}

      <ChoiceRow
        label="工具"
        items={space.tools}
        selected={tool?.id}
        onSelect={setToolId}
        statusOf={() => '本页工具'}
      />
      {tool?.id === 'evidence' && <EvidenceTable rows={layer?.evidence} />}
      {tool?.id === 'features' && catalog == null && (
        <p className="muted">正在读取特征目录。</p>
      )}
      {tool?.id === 'features' && catalog != null && (
        <div>
          {assetId === 'equity' ? (
            EQUITY_CATS.map((cat) => (
              <div key={cat}>
                <h3>{cat}</h3>
                <FeatureTable rows={featureRows.filter((item) => item.category === cat)} />
              </div>
            ))
          ) : (
            <FeatureTable rows={featureRows} />
          )}
          {otherRows.length > 0 && (
            <div>
              <h3>其余已登记特征</h3>
              <FeatureTable rows={otherRows} />
            </div>
          )}
          <p className="muted">
            目录来源 {catalog?.source || '—'}，全库 {catalog?.count ?? '—'} 条。本页列出其中 {featureRows.length + otherRows.length} 条。
          </p>
        </div>
      )}
      {tool?.id === 'pca' && (
        <div>
          <LineChart
            title="PC1"
            points={(pca?.series || []).slice(-80).map((row) => Number(row.pc1))}
            caption="最近一段第一主成分得分"
          />
          <table className="grid-table">
            <thead>
              <tr>{['交易日', 'PC1', 'PC2', '主成分数', '解释方差', '训练窗'].map((h) => <th key={h}>{h}</th>)}</tr>
            </thead>
            <tbody>
              {(pca?.series || []).map((row) => (
                <tr key={String(row.trade_date)}>
                  <td>{dayText(row.trade_date)}</td>
                  <td>{row.pc1}</td>
                  <td>{row.pc2}</td>
                  <td>{row.n_components}</td>
                  <td>{row.explained_variance}</td>
                  <td>{row.is_train ? '是' : '否'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">
            降维，版本 {pca?.model_version || 'pca-market-v1'}。市场中位数只用股票和指数。训练窗截止 2025-06-30。
            {pca?.status === 'NO_DATA' ? ` ${pca.message || '尚未写入 PCA 结果'}` : ''}
          </p>
        </div>
      )}
      {tool?.id === 'anomalies' && (
        <div>
          <BarChart
            title="异常分数"
            bars={(anomalies?.anomalies || []).slice(0, 12).map((row) => ({
              name: `${dayText(row.trade_date)} ${row.series || ''}`,
              value: Number(row.score),
            }))}
            caption="阈值 3.5。柱长只比较本页列出的分数"
          />
          <table className="grid-table">
            <thead>
              <tr>{['交易日', '序列', '分数', '方法'].map((h) => <th key={h}>{h}</th>)}</tr>
            </thead>
            <tbody>
              {(anomalies?.anomalies || []).map((row, i) => (
                <tr key={`${row.trade_date}-${i}`}>
                  <td>{dayText(row.trade_date)}</td>
                  <td>{row.series}</td>
                  <td>{row.score}</td>
                  <td>{row.method}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <p className="muted">稳健统计，版本 {anomalies?.model_version || 'robust-mad-v1'}。阈值 3.5。</p>
        </div>
      )}
      {tool?.id === 'hot' && <HotTool />}
      {tool?.id === 'evaluate' && <ModelDesk />}
    </section>
  )
}
