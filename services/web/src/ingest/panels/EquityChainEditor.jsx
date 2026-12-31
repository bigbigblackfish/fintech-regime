import React, { useCallback, useEffect, useState } from 'react'
import { api } from '../../api.js'

const API = (typeof __API_BASE__ !== 'undefined' && __API_BASE__) || ''

function iso(day) {
  const local = new Date(day.getTime() - day.getTimezoneOffset() * 60000)
  return local.toISOString().slice(0, 10)
}

function defaultWindow() {
  const end = new Date()
  const start = new Date(end.getTime() - 60 * 24 * 60 * 60 * 1000)
  return { start: iso(start), end: iso(end) }
}

export function EquityChainEditor() {
  const [chain, setChain] = useState(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [window, setWindow] = useState(defaultWindow)
  const [probe, setProbe] = useState(null)
  const [symbol, setSymbol] = useState('600519.SH')
  const [health, setHealth] = useState(null)

  const load = useCallback(async () => {
    const res = await api(`${API}/api/v1/ingestion/source-chain`)
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`)
    setChain(data.items || [])
  }, [])

  const loadHealth = useCallback(async () => {
    try {
      const res = await api(`${API}/api/v1/quality/mcp-health`)
      if (!res.ok) return
      const data = await res.json().catch(() => ({}))
      setHealth(data.servers || [])
    } catch { /* 健康分是建议信息，读不到就留白 */ }
  }, [])

  useEffect(() => {
    let alive = true
    load().catch((error) => {
      if (alive) setErr(error.message || '取数链不可读')
    })
    loadHealth()
    return () => { alive = false }
  }, [load, loadHealth])

  async function send(path, body) {
    setBusy(true)
    setErr('')
    try {
      const res = await api(`${API}/api/v1/ingestion/source-chain/${path}`, {
        method: 'POST',
        body: JSON.stringify({ ...body, operator: 'web-ui' }),
      })
      const data = await res.json().catch(() => ({}))
      if (!res.ok) {
        setErr(typeof data.detail === 'string' ? data.detail : '未能保存')
        return
      }
      if (path === 'probe') {
        setProbe(data.rows || [])
        setChain(data.chain || [])
      } else {
        setChain(data.items || [])
      }
    } catch (error) {
      setErr(error.message || '未能保存')
    } finally {
      setBusy(false)
    }
  }

  const items = chain || []
  const byServer = {}
  for (const row of health || []) byServer[row.server_key] = row
  const hintServers = items
    .filter((item) => item.enabled && byServer[item.server_key])
    .sort((a, b) => (byServer[b.server_key].score || 0) - (byServer[a.server_key].score || 0))
  const hintLine = hintServers
    .map((item, index) => {
      const h = byServer[item.server_key]
      return `${index + 1}. ${item.source_code}（等级 ${h.grade}${h.grade === 'D' ? '，持续异常建议后移或停用' : ''}）`
    })
    .join(' → ')
  return (
    <div className="chain-editor">
      {hintLine && (
        <div className="chain-probe">
          建议顺序（按 30 天健康分，仅供参考不自动调整）：{hintLine}
        </div>
      )}
      {items.map((item, index) => {
        const probeRow = item.last_probe
        return (
          <div className="chain-row" key={item.adapter_id}>
            <div className="mono">
              {index + 1}. {item.source_code} {item.tool_name}
              <span className="chain-role">{item.role === 'daily' ? '日常' : '历史'}</span>
              <span className="chain-role">{item.enabled ? '启用' : '停用'}</span>
            </div>
            {probeRow && (
              <div className="chain-probe">
                最近测试 {probeRow.symbol} {probeRow.status} {probeRow.elapsed_ms} ms {probeRow.row_count} 行 {probeRow.created_at}
              </div>
            )}
            <div className="chain-actions">
              <button type="button" className="btn secondary" disabled={busy || index === 0} onClick={() => send('move', { adapter_id: item.adapter_id, direction: 'up' })}>上移</button>
              <button type="button" className="btn secondary" disabled={busy || index === items.length - 1} onClick={() => send('move', { adapter_id: item.adapter_id, direction: 'down' })}>下移</button>
              <button
                type="button"
                className="btn secondary"
                disabled={busy}
                onClick={() => send('enabled', { adapter_id: item.adapter_id, enabled: !item.enabled })}
              >
                {item.enabled ? '停用' : '启用'}
              </button>
            </div>
          </div>
        )
      })}
      <div className="chain-probe-form">
        <input value={symbol} onChange={(event) => setSymbol(event.target.value)} aria-label="测试代码" />
        <input type="date" value={window.start} onChange={(event) => setWindow({ ...window, start: event.target.value })} aria-label="测试起始日" />
        <input type="date" value={window.end} onChange={(event) => setWindow({ ...window, end: event.target.value })} aria-label="测试结束日" />
        <button type="button" className="btn secondary" disabled={busy} onClick={() => send('probe', { symbol, start: window.start, end: window.end })}>
          {busy ? '测试中' : '取数测试'}
        </button>
      </div>
      {err && <div className="chain-error">{err}</div>}
      {probe && (
        <table className="chain-result">
          <thead>
            <tr>
              {['来源', '耗时', '行数', '状态', '开高低收', '收盘', '成交量', '成交额'].map((title) => <th key={title}>{title}</th>)}
            </tr>
          </thead>
          <tbody>
            {probe.map((row) => (
              <tr key={row.adapter_id}>
                <td>{row.source_code}</td>
                <td>{row.elapsed_ms} ms</td>
                <td>{row.row_count}</td>
                <td>{row.status}</td>
                <td>{row.ohlc_note}</td>
                <td>{row.close_note}</td>
                <td>{row.volume_note}</td>
                <td>{row.amount_note}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
