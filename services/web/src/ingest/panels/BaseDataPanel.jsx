import React, { useCallback, useEffect, useRef, useState } from 'react'
import { api } from '../../api.js'
import { RunProgress } from '../RunProgress.jsx'
import { EquityChainEditor } from './EquityChainEditor.jsx'
import { PanelShell } from './PanelShell.jsx'

const API = (typeof __API_BASE__ !== 'undefined' && __API_BASE__) || ''

function countCell(value) {
  if (value == null || value === '') return '—'
  const n = Number(value)
  if (!Number.isFinite(n)) return '—'
  return n.toLocaleString('zh-CN')
}

function briefError(detail, status) {
  const text = typeof detail === 'string' ? detail : ''
  if (text.includes('Code: 241') || text.includes('MEMORY_LIMIT')) {
    return '行情汇总超出 ClickHouse 内存上限，清单未能整页返回'
  }
  return (text || `HTTP ${status}`).slice(0, 180)
}

function statusClass(status) {
  if (status === '已更新') return 'is-ok'
  if (status === '静态备查') return 'is-static'
  if (status === '无数据') return 'is-empty'
  if (typeof status === 'string' && status.startsWith('已更新')) return 'is-ok'
  if (typeof status === 'string' && status.startsWith('待披露')) return 'is-static'
  if (typeof status === 'string' && status.startsWith('部分更新')) return 'is-lag'
  return 'is-lag'
}

function sleep(ms) {
  return new Promise((resolve) => setTimeout(resolve, ms))
}

export function BaseDataPanel() {
  const [body, setBody] = useState(null)
  const [err, setErr] = useState(null)
  const [runs, setRuns] = useState({})
  const alive = useRef(true)
  const busyIds = useRef(new Set())
  const abortFollow = useRef(new Set())

  const loadCatalog = useCallback(async () => {
    const res = await api(`${API}/api/v1/ingestion/base-catalog`)
    const data = await res.json().catch(() => ({}))
    if (!res.ok) throw new Error(briefError(data.detail, res.status))
    return data
  }, [])

  const followJob = useCallback(async (scheduleId, jobId) => {
    let missed = 0
    let ticks = 0
    while (alive.current) {
      await sleep(3000)
      if (!alive.current) return
      if (abortFollow.current.has(scheduleId)) {
        abortFollow.current.delete(scheduleId)
        return
      }
      const jr = await api(`${API}/api/v1/ingestion/jobs?limit=30`)
      const jobs = await jr.json().catch(() => ({}))
      const job = (jobs.items || []).find((row) => row.job_id === jobId)
      if (!job) {
        missed += 1
        if (missed >= 10) {
          setRuns((prev) => ({
            ...prev,
            [scheduleId]: { ...(prev[scheduleId] || {}), status: 'FAILED', jobId, message: '作业记录不可读' },
          }))
          return
        }
        continue
      }
      missed = 0
      ticks += 1
      setRuns((prev) => ({
        ...prev,
        [scheduleId]: {
          status: job.status,
          jobId,
          message: job.message || '',
          started_at: job.started_at || prev[scheduleId]?.started_at || '',
          tick: ticks,
        },
      }))
      // 取数阶段库内覆盖数通常不变；仍定时刷新，变换/入库后整体状态会动。
      if (ticks % 5 === 0) {
        try {
          const data = await loadCatalog()
          if (alive.current) setBody(data)
        } catch { /* 运行中刷新失败不打断跟进 */ }
      }
      if (job.status === 'SUCCEEDED' || job.status === 'FAILED' || job.status === 'CANCELLED') {
        try {
          const data = await loadCatalog()
          if (alive.current) setBody(data)
        } catch { /* 进度已结束，库存刷新失败不盖掉结果 */ }
        return
      }
    }
  }, [loadCatalog])

  async function startUpdate(action) {
    const id = action.schedule_id
    if (!id || busyIds.current.has(id)) return
    busyIds.current.add(id)
    abortFollow.current.delete(id)
    setRuns((prev) => ({ ...prev, [id]: { status: 'QUEUED', message: '已入队' } }))
    try {
      const res = await api(`${API}/api/v1/ingestion/trigger`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          pipeline: action.pipeline,
          schedule_id: id,
          operator: 'web-ui',
        }),
      })
      const payload = await res.json().catch(() => ({}))
      if (!res.ok) {
        setRuns((prev) => ({
          ...prev,
          [id]: { status: 'FAILED', message: payload.detail || '未能入队' },
        }))
        return
      }
      const jobId = payload.job_id
      setRuns((prev) => ({ ...prev, [id]: { status: 'QUEUED', jobId, message: '已入队', started_at: '' } }))
      await followJob(id, jobId)
    } catch (e) {
      if (alive.current) {
        setRuns((prev) => ({
          ...prev,
          [id]: { status: 'FAILED', message: e.message || '未能入队' },
        }))
      }
    } finally {
      busyIds.current.delete(id)
    }
  }

  async function restartUpdate(action) {
    const id = action.schedule_id
    if (!id) return
    abortFollow.current.add(id)
    busyIds.current.delete(id)
    setRuns((prev) => ({
      ...prev,
      [id]: {
        ...(prev[id] || {}),
        status: 'CANCELLED',
        message: '正在中断卡住的作业…',
      },
    }))
    try {
      const res = await api(`${API}/api/v1/ingestion/cancel`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({
          schedule_id: id,
          job_id: runs[id]?.jobId || undefined,
          operator: 'web-ui',
          message: '页面重新启动：中断卡住的排队或执行中作业',
        }),
      })
      const payload = await res.json().catch(() => ({}))
      if (!res.ok) {
        setRuns((prev) => ({
          ...prev,
          [id]: { status: 'FAILED', message: payload.detail || '未能中断' },
        }))
        return
      }
      setRuns((prev) => ({
        ...prev,
        [id]: {
          status: 'CANCELLED',
          jobId: prev[id]?.jobId,
          message: payload.count
            ? `已中断 ${payload.count} 条，正在重新入队`
            : '无卡住的作业，正在重新入队',
        },
      }))
      await startUpdate(action)
    } catch (e) {
      if (alive.current) {
        setRuns((prev) => ({
          ...prev,
          [id]: { status: 'FAILED', message: e.message || '未能重新启动' },
        }))
      }
    }
  }

  useEffect(() => {
    alive.current = true
    let cancelled = false
    Promise.all([
      loadCatalog(),
      api(`${API}/api/v1/ingestion/jobs?limit=30`).then((r) => r.json()).catch(() => ({})),
    ])
      .then(([data, jobs]) => {
        if (cancelled) return
        setBody(data)
        const seen = {}
        for (const job of jobs.items || []) {
          const id = job.schedule_id
          if (!id || seen[id]) continue
          seen[id] = {
            status: job.status,
            jobId: job.job_id,
            message: job.message || '',
            started_at: job.started_at || '',
          }
        }
        const open = {}
        for (const item of data.items || []) {
          const id = item.action?.schedule_id
          if (!id || !seen[id] || open[id]) continue
          open[id] = seen[id]
          if (seen[id].status === 'QUEUED' || seen[id].status === 'RUNNING') {
            busyIds.current.add(id)
            followJob(id, seen[id].jobId).finally(() => busyIds.current.delete(id))
          }
        }
        if (Object.keys(open).length) setRuns(open)
      })
      .catch((e) => { if (!cancelled) setErr(e.message || '清单不可读') })
    return () => {
      cancelled = true
      alive.current = false
    }
  }, [followJob, loadCatalog])

  const items = body?.items || []
  const categories = []
  for (const item of items) {
    if (!categories.includes(item.category)) categories.push(item.category)
  }

  return (
    <PanelShell
      title="基础数据"
      lead="任务一的数据清单。行数和日期来自当前库。个股/指数日线只跟踪「活跃池」；宏观按日/月/季分列，月度「最新」是统计期末（法定披露多为次月10日），不能按日频3天判定。播放启动更新；卡住用重新启动。国元备查无这些按钮。"
    >
      {err && <div className="warn">{err}</div>}
      {(body?.warnings || []).map((line, index) => (
        <div className="warn" key={`${index}-${line}`}>{line}</div>
      ))}
      {!body && !err && <p className="muted">正在读取库存…</p>}
      {body && (
        <p className="ingest-section-hint muted">
          统计日 {body.asof}。已接入数据源 {body.loaded_servers?.length || 0} 个
          {body.loaded_servers?.length ? `：${body.loaded_servers.join('、')}` : ''}。
          退市/停更见「静态备查」。宏观·月/季按披露周期判定，勿把统计期末当成日频收盘日。
        </p>
      )}
      {categories.map((category) => {
        const rowsInCategory = items.filter((item) => item.category === category).length
        return (
        <section key={category} className="catalog-section">
          <h3 className="ingest-section-title catalog-section-title">
            <span>{category}</span>
            <span className="catalog-section-count">{rowsInCategory} 个数据集</span>
          </h3>
          <div className="ingest-table-plain catalog-scroll">
            <table className="grid-table ingest-user-table catalog-table">
              <thead>
                <tr>
                  {['数据集', '主要来源', '行数', '范围', '最早', '最新', '更新', '口径', '取数降级', '存放'].map((h) => (
                    <th key={h}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {items.filter((item) => item.category === category).map((item) => {
                  const action = item.action
                  const run = action ? runs[action.schedule_id] : null
                  const busy = run && (run.status === 'QUEUED' || run.status === 'RUNNING')
                  return (
                    <tr key={`${category}-${item.name}`}>
                      <td className="nowrap">{item.name}</td>
                      <td className="mono">{item.primary_source}</td>
                      <td className="num">{countCell(item.rows)}</td>
                      <td className="num">{countCell(item.symbols)}</td>
                      <td className="mono nowrap">{item.earliest || '—'}</td>
                      <td className="mono nowrap">{item.latest || '—'}</td>
                      <td className="catalog-status-cell">
                        <span className="sched-status-line">
                          <span className={`catalog-status ${statusClass(item.status)}`}>{item.status}</span>
                          {action && (
                            <>
                              <button
                                type="button"
                                className="btn secondary sched-run"
                                title={`立即执行${action.label}`}
                                aria-label={`立即执行${action.label}`}
                                disabled={busy}
                                onClick={() => startUpdate(action)}
                              >
                                <svg viewBox="0 0 12 12" aria-hidden="true"><polygon points="3,1.5 10.5,6 3,10.5" /></svg>
                              </button>
                              <button
                                type="button"
                                className="btn secondary sched-run sched-restart"
                                title={busy ? `重新启动${action.label}（中断卡住的作业）` : `重新启动${action.label}`}
                                aria-label={`重新启动${action.label}`}
                                onClick={() => restartUpdate(action)}
                              >
                                <svg viewBox="0 0 12 12" aria-hidden="true">
                                  <path d="M10.5 6A4.5 4.5 0 1 1 6 1.5" fill="none" stroke="currentColor" strokeWidth="1.4" strokeLinecap="round" />
                                  <path d="M6 0.6 L7.6 2.4 L5.2 2.8 Z" fill="currentColor" />
                                </svg>
                              </button>
                            </>
                          )}
                        </span>
                        {run && <RunProgress run={run} />}
                      </td>
                      <td className="catalog-def">
                        {item.definition}
                        {item.note ? <div className="ingest-tech">{item.note}</div> : null}
                      </td>
                      <td className="catalog-def catalog-fallback">
                        {item.name === '个股日线'
                          ? <EquityChainEditor />
                          : (
                            <>
                              {item.fallback?.length
                                ? <div className="catalog-fallback-chain mono">{item.fallback.join(' → ')}</div>
                                : null}
                              <div className="catalog-fallback-desc">
                                {item.fallback_desc
                                  || (item.status === '静态备查'
                                    ? '静态备查：不外部取数，无降级链。'
                                    : (item.fallback?.length ? '空结果或报错时按序换下一源。' : '沿主要来源写入；无应用内 MCP 多源降级链。'))}
                              </div>
                            </>
                          )}
                      </td>
                      <td className="mono catalog-def">{item.storage}</td>
                    </tr>
                  )
                })}
              </tbody>
            </table>
          </div>
        </section>
        )
      })}
    </PanelShell>
  )
}
