import React, { useCallback, useEffect, useState } from 'react'
import { api } from './api.js'

const API = (typeof __API_BASE__ !== 'undefined' && __API_BASE__) || ''
const POLL_MS = 60_000

function formatDrift(sec) {
  if (sec == null || Number.isNaN(sec)) return '—'
  const a = Math.abs(sec)
  if (a < 1) return `${sec >= 0 ? '+' : ''}${sec.toFixed(2)}s`
  if (a < 120) return `${sec >= 0 ? '+' : ''}${sec.toFixed(0)}s`
  if (a < 7200) return `${sec >= 0 ? '+' : ''}${(sec / 60).toFixed(1)} 分钟`
  return `${sec >= 0 ? '+' : ''}${(sec / 3600).toFixed(1)} 小时`
}

const LEVEL_LABEL = {
  ok: '时钟正常',
  warn: '时钟偏离',
  critical: '需要校时',
  unknown: '时钟未知',
}

export function ClockStatusBanner({ compact = false }) {
  const [body, setBody] = useState(null)
  const [err, setErr] = useState('')
  const [open, setOpen] = useState(false)

  const load = useCallback(async () => {
    try {
      const clientEpoch = Date.now() / 1000
      const res = await api(`${API}/api/v1/ops/clock?client_epoch=${encodeURIComponent(clientEpoch)}`)
      const data = await res.json().catch(() => ({}))
      if (!res.ok) throw new Error(data.detail || `HTTP ${res.status}`)
      setBody(data)
      setErr('')
      if (data.status === 'warn' || data.status === 'critical') setOpen(true)
    } catch (e) {
      setErr(e.message || '时钟状态不可读')
      setBody(null)
    }
  }, [])

  useEffect(() => {
    load()
    const t = setInterval(load, POLL_MS)
    return () => clearInterval(t)
  }, [load])

  if (err && !body) {
    return (
      <div className="clock-status clock-status-unknown" role="status">
        <span>时钟状态不可读：{err}</span>
        <button type="button" className="btn secondary clock-status-refresh" onClick={load}>重试</button>
      </div>
    )
  }
  if (!body) return null

  const level = body.status || 'unknown'
  const drift = body.drift?.browser_minus_svc_sec
  const mysqlDrift = body.drift?.mysql_minus_svc_sec
  const needsSync = level === 'warn' || level === 'critical'

  return (
    <div className={`clock-status clock-status-${level}${compact ? ' clock-status-compact' : ''}`} role="status">
      <div className="clock-status-row">
        <strong className="clock-status-label">{LEVEL_LABEL[level] || LEVEL_LABEL.unknown}</strong>
        <span className="clock-status-meta">
          浏览器相对服务 {formatDrift(drift)}
          {mysqlDrift != null && (
            <> · MySQL 相对服务 {formatDrift(mysqlDrift)}</>
          )}
        </span>
        {!compact && (
          <span className="clock-status-times muted">
            服务上海 {body.server_shanghai || '—'} · UTC {body.server_utc || '—'}
          </span>
        )}
        <div className="clock-status-actions-bar">
          <button
            type="button"
            className="linkish"
            onClick={() => setOpen((v) => !v)}
            aria-expanded={open}
          >
            {open ? '收起' : (needsSync ? '操作建议' : '说明')}
          </button>
          <button type="button" className="btn secondary clock-status-refresh" onClick={load}>刷新</button>
        </div>
      </div>
      {open && Array.isArray(body.actions) && body.actions.length > 0 && (
        <ol className="clock-status-hints">
          {body.actions.map((a) => (
            <li key={a}>
              {a.includes('sync-docker-clock.ps1') ? (
                <>
                  在仓库根目录执行：
                  <code className="mono">{body.sync_command}</code>
                </>
              ) : a}
            </li>
          ))}
        </ol>
      )}
    </div>
  )
}
