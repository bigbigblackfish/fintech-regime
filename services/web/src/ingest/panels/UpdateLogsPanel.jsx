import React, { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../api.js'
import { PanelShell } from './PanelShell.jsx'

const API = (typeof __API_BASE__ !== 'undefined' && __API_BASE__) || ''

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

export function UpdateLogsPanel() {
  const [date, setDate] = useState(todayShanghai)
  const [items, setItems] = useState([])
  const [events, setEvents] = useState([])
  const [active, setActive] = useState('')
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(false)
  const autoBack = useRef(true)

  const load = useCallback(async () => {
    setLoading(true)
    setErr('')
    try {
      const res = await api(`${API}/api/v1/ingestion/update-logs?date=${encodeURIComponent(date)}`)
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
    } finally {
      setLoading(false)
    }
  }, [date])

  useEffect(() => { load() }, [load])

  async function openTrace(traceId) {
    setActive(traceId)
    setErr('')
    try {
      const res = await api(`${API}/api/v1/ingestion/update-logs/${encodeURIComponent(traceId)}/events`)
      const body = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`)
      setEvents(body.events || [])
    } catch (e) {
      setErr(e.message || '事件不可读')
      setEvents([])
    }
  }

  return (
    <PanelShell
      title="更新日志"
      lead="按上海自然日查看数据接入作业的过程事件。进度条仍只显示最后一行；审核与排查以本页事件为准。"
      actions={(
        <div className="ingest-panel-actions-row">
          <label className="muted">
            日期
            <input type="date" value={date} onChange={(e) => setDate(e.target.value)} />
          </label>
          <button type="button" className="btn secondary" onClick={load} disabled={loading}>刷新</button>
        </div>
      )}
    >
      {err && <div className="warn">{err}</div>}
      {!items.length && !loading && !err && <p className="muted">该日暂无接入更新事件。</p>}
      {!!items.length && (
        <div className="ingest-table-plain catalog-scroll">
          <table className="grid-table ingest-user-table">
            <thead>
              <tr>
                {['作业', '流水线', '状态', '事件', '错误', '最近', '摘要'].map((h) => <th key={h}>{h}</th>)}
              </tr>
            </thead>
            <tbody>
              {items.map((row) => (
                <tr key={row.trace_id} className={active === row.trace_id ? 'is-active' : undefined}>
                  <td className="mono nowrap">
                    <button type="button" className="linkish" onClick={() => openTrace(row.trace_id)}>
                      {row.trace_id}
                    </button>
                  </td>
                  <td className="mono">{row.pipeline || '—'}</td>
                  <td>{row.status || '—'}</td>
                  <td className="num">{row.event_count}</td>
                  <td className="num">{row.error_count}</td>
                  <td className="mono nowrap">{row.last_ts || '—'}</td>
                  <td className="catalog-def">{row.summary || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {active && (
        <section className="ingest-log-events">
          <h3 className="ingest-section-title">事件 · {active}</h3>
          {!events.length && <p className="muted">无事件行。</p>}
          <ol className="ingest-log-event-list">
            {events.map((ev) => (
              <li key={`${ev.trace_id}-${ev.seq}`}>
                <span className="mono">{ev.ts}</span>
                {' · '}
                <strong>{ev.level}</strong>
                {' · '}
                <span className="mono">{ev.phase}</span>
                {ev.source ? ` · ${ev.source}` : ''}
                {' — '}
                {ev.message}
              </li>
            ))}
          </ol>
        </section>
      )}
    </PanelShell>
  )
}
