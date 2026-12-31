import React, { useCallback, useEffect, useRef, useState } from 'react'
import { api } from './api.js'
import { ClockStatusBanner } from './ClockStatusBanner.jsx'

const API = (typeof __API_BASE__ !== 'undefined' && __API_BASE__) || ''
const DOMAINS = ['', 'ingestion', 'gyzq', 'feature', 'alert', 'web', 'system']

function todayShanghai() {
  const parts = new Intl.DateTimeFormat('en-CA', {
    timeZone: 'Asia/Shanghai',
    year: 'numeric',
    month: '2-digit',
    day: '2-digit',
  }).formatToParts(new Date())
  const get = (t) => parts.find((p) => p.type === t)?.value || '01'
  return `${get('year')}-${get('month')}-${get('day')}`
}

function shiftDay(iso, delta) {
  const [y, m, d] = iso.split('-').map(Number)
  const dt = new Date(Date.UTC(y, m - 1, d + delta))
  return dt.toISOString().slice(0, 10)
}

export function OpsRunLogsView() {
  const [date, setDate] = useState(todayShanghai)
  const [domain, setDomain] = useState('')
  const [items, setItems] = useState([])
  const [events, setEvents] = useState([])
  const [active, setActive] = useState('')
  const [err, setErr] = useState('')
  const autoBack = useRef(true)

  const load = useCallback(async () => {
    setErr('')
    try {
      const q = new URLSearchParams({ date })
      if (domain) q.set('domain', domain)
      const res = await api(`${API}/api/v1/ops/logs?${q}`)
      const body = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`)
      const rows = body.items || []
      if (!rows.length && autoBack.current) {
        autoBack.current = false
        const prev = shiftDay(date, -1)
        if (prev !== date) {
          setDate(prev)
          return
        }
      }
      setItems(rows)
      setEvents([])
      setActive('')
    } catch (e) {
      setErr(e.message || '日志不可读')
      setItems([])
    }
  }, [date, domain])

  useEffect(() => { load() }, [load])

  async function openTrace(traceId) {
    setActive(traceId)
    try {
      const res = await api(`${API}/api/v1/ops/logs/${encodeURIComponent(traceId)}/events`)
      const body = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`)
      setEvents(body.events || [])
    } catch (e) {
      setErr(e.message || '事件不可读')
      setEvents([])
    }
  }

  return (
    <div className="page">
      <header className="page-head">
        <div>
          <h1>运行日志</h1>
          <p className="muted">跨域业务运行事件（接入、国元数据、特征、预警等）。合规审计仍在数据接入 · 合规页。</p>
        </div>
        <div className="page-actions">
          <label className="muted">
            日期
            <input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </label>
          <label className="muted">
            域
            <select value={domain} onChange={(e) => setDomain(e.target.value)}>
              {DOMAINS.map((d) => (
                <option key={d || 'all'} value={d}>{d || '全部'}</option>
              ))}
            </select>
          </label>
          <button type="button" className="btn secondary" onClick={load}>刷新</button>
        </div>
      </header>
      {err && <div className="warn">{err}</div>}
      <ClockStatusBanner />
      {!items.length && !err && <p className="muted">该日暂无运行事件。可改日期或域后刷新。</p>}
      {!!items.length && (
      <div className="ingest-table-plain catalog-scroll">
        <table className="grid-table ingest-user-table">
          <thead>
            <tr>
              {['域', '关联 ID', '状态', '事件', '错误', '摘要'].map((h) => <th key={h}>{h}</th>)}
            </tr>
          </thead>
          <tbody>
            {items.map((row) => (
              <tr key={`${row.domain}-${row.trace_id}`}>
                <td className="mono">{row.domain}</td>
                <td className="mono">
                  <button type="button" className="linkish" onClick={() => openTrace(row.trace_id)}>
                    {row.trace_id}
                  </button>
                </td>
                <td>{row.status || '—'}</td>
                <td className="num">{row.event_count}</td>
                <td className="num">{row.error_count}</td>
                <td>{row.summary || '—'}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
      )}
      {active && (
        <section>
          <h3>事件 · {active}</h3>
          <ol className="ingest-log-event-list">
            {events.map((ev) => (
              <li key={`${ev.trace_id}-${ev.seq}`}>
                <span className="mono">{ev.ts}</span> · <strong>{ev.level}</strong> · {ev.domain}/{ev.phase} — {ev.message}
              </li>
            ))}
          </ol>
        </section>
      )}
    </div>
  )
}
