import React, { useEffect, useState } from 'react'
import { apiJson } from './api.js'

const REGIME_COLOR = { BULL: '#0d7a56', BEAR: '#7c180e', RANGE: '#8a5a10' }

function weightText(value) {
  if (value === null || value === undefined || value === '' || Number(value) === 0) return ''
  return String(value)
}

function ConclusionStrip({ equity }) {
  const asOf = equity?.as_of || ''
  const baseline = equity?.baseline
  const ratio = equity?.oos_is_ratio
  return (
    <div className="conclusion-strip" aria-label="股票层结论">
      <div>
        <span>交易日</span>
        <strong>{asOf || '暂无交易日'}</strong>
      </div>
      <div>
        <span>状态</span>
        <strong style={{ color: equity?.regime ? REGIME_COLOR[equity.regime] : undefined }}>
          {equity?.state || (asOf ? '暂无状态' : '')}
        </strong>
      </div>
      <div>
        <span>后验</span>
        <strong>{equity?.decider_text || ''}</strong>
      </div>
      <div>
        <span>方向</span>
        <strong>{equity?.direction || ''}</strong>
      </div>
      <div>
        <span>权益权重</span>
        <strong>{weightText(equity?.equity_weight)}</strong>
      </div>
      <div>
        <span>防御权重</span>
        <strong>{weightText(equity?.defensive_weight)}</strong>
      </div>
      <div>
        <span>规则基线</span>
        <strong>
          {baseline
            ? `${baseline.label || ''} ${baseline.model_version || ''}${baseline.trade_date ? ` · ${baseline.trade_date}` : ''}`.trim()
            : '该日没有规则基线'}
        </strong>
      </div>
      {ratio !== null && ratio !== undefined && ratio !== '' && (
        <div>
          <span>样本外似然比</span>
          <strong className={Number(ratio) > 1.15 ? 'is-amber' : ''}>{ratio}</strong>
        </div>
      )}
    </div>
  )
}

export function Dashboard({ onAlerts, onMarketTradeDate }) {
  const [board, setBoard] = useState(null)
  const [err, setErr] = useState('')
  const [wsState, setWsState] = useState('正在连接预警')
  const [pushes, setPushes] = useState([])

  useEffect(() => {
    let cancelled = false
    apiJson('/feat/api/v1/model/asset-states')
      .then((body) => { if (!cancelled) setBoard(body) })
      .catch((e) => { if (!cancelled) setErr(e.message || '市场状态加载失败') })
    return () => { cancelled = true }
  }, [])

  useEffect(() => {
    const token = sessionStorage.getItem('regime_token')
    if (!token) return undefined
    const proto = window.location.protocol === 'https:' ? 'wss' : 'ws'
    const ws = new WebSocket(`${proto}//${window.location.host}/ws/alerts?token=${encodeURIComponent(token)}`)
    ws.onopen = () => setWsState('已连接')
    ws.onmessage = (ev) => {
      let msg
      try { msg = JSON.parse(ev.data) } catch { return }
      if (msg.type === 'connected') {
        setWsState(`已连接，规则 ${msg.rules} 条`)
        return
      }
      setPushes((rows) => [msg, ...rows].slice(0, 20))
      if (onAlerts) onAlerts(msg)
    }
    ws.onclose = () => setWsState('连接已断开')
    const timer = setInterval(() => {
      if (ws.readyState === 1) ws.send('ping')
    }, 20000)
    return () => {
      clearInterval(timer)
      ws.close()
    }
  }, [onAlerts])

  const layers = board?.layers || []
  const equity = layers.find((layer) => layer.id === 'equity') || null
  const marketTradeDate = board?.trade_date || ''

  useEffect(() => {
    if (!onMarketTradeDate || !board) return
    onMarketTradeDate(marketTradeDate)
  }, [board, marketTradeDate, onMarketTradeDate])

  return (
    <section>
      <h2>市场特征</h2>
      <p className="muted">
        自上而下看宏观、汇率、债券、商品、股票。每层直接写出状态、模型类别、算法，以及决定这个标签的数字。无数据的层留空，不补造状态。
      </p>
      {err && <div className="warn">{err}</div>}
      <ConclusionStrip equity={equity} />
      <div className="asset-stack">
        {layers.map((layer) => (
          <article className="card asset-card" key={layer.id || layer.title}>
            <div className="asset-head">
              <span className="k">{layer.title}{layer.as_of ? ` · ${layer.as_of}` : ''}</span>
              <b style={{ color: layer.regime ? REGIME_COLOR[layer.regime] : undefined }}>
                {layer.state || '暂无状态'}
                {layer.detail ? <em>{layer.detail}</em> : null}
              </b>
            </div>
            <dl className="asset-meta">
              <dt>模型类别</dt>
              <dd>{layer.model_class || '—'}</dd>
              <dt>算法</dt>
              <dd>{layer.algorithm || '—'}</dd>
              <dt>{layer.decider_label || '决定数字'}</dt>
              <dd>{layer.decider_text || '—'}</dd>
            </dl>
            <p>{layer.sentence || '这一层还没有结果。'}</p>
          </article>
        ))}
        {layers.length === 0 && !err && <p className="muted">正在读取五层状态。</p>}
      </div>
      <div className="card" style={{ marginBottom: 12 }}>
        <div>预警：{wsState}</div>
        {pushes.length === 0
          ? <p className="muted">尚未收到推送。评估在研究工作台发起，未触发时这里保持空白。</p>
          : (
            <ul>
              {pushes.map((p, i) => (
                <li key={i}>{p.fired_at || ''} {p.name || p.rule_id || '预警'} {p.message || ''}</li>
              ))}
            </ul>
          )}
      </div>
    </section>
  )
}
