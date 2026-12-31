import React, { useEffect, useMemo, useState } from 'react'
import { formatTsSummary } from '../formatTsSummary.js'
import { describeJob, describeSchedule } from '../ingestLabels.js'
import { RunProgress } from '../RunProgress.jsx'
import { PanelShell } from './PanelShell.jsx'

const JOB_PREVIEW = 5
// 概览是预览：失败作业的 stdout 可达数千字符，窄摘要列会折成上百行撑爆右栏。
// 这里压空白并截断，全文经 title 悬停与「更新日志/流水线调度」查看。
const MESSAGE_PREVIEW = 140

function previewMessage(text) {
  const flat = String(text).replace(/\s+/g, ' ').trim()
  return flat.length > MESSAGE_PREVIEW ? `${flat.slice(0, MESSAGE_PREVIEW)}…` : flat
}

function formatEndHint(s) {
  if (s.flexible || s.clock_start_minute == null || s.clock_end_minute == null) return null
  const end = s.clock_end_minute
  return `约至 ${String(Math.floor(end / 60)).padStart(2, '0')}:${String(end % 60).padStart(2, '0')}`
}

export function OverviewPanel({
  health,
  tsSummary,
  ingest,
  onRefreshJobs,
  onStartSchedule,
  onPreviewSchedule,
  onSaveSchedule,
}) {
  const wmOk = ingest.watermarks.filter((w) => w.status === 'OK' || w.status === 'READY').length
  const wmTotal = ingest.watermarks.length
  const jobPreview = ingest.jobs.slice(0, JOB_PREVIEW)
  const ts = formatTsSummary(tsSummary)
  const conflicts = ingest.scheduleConflicts || []
  const hardConflicts = conflicts.filter((c) => c.severity === 'hard')
  const softConflicts = conflicts.filter((c) => c.severity === 'soft')

  const [editingId, setEditingId] = useState(null)
  const [draftRunAt, setDraftRunAt] = useState('')
  const [draftEnabled, setDraftEnabled] = useState(true)
  const [previewConflicts, setPreviewConflicts] = useState(null)
  const [saveMsg, setSaveMsg] = useState(null)
  const [busy, setBusy] = useState(false)

  const editing = useMemo(
    () => (ingest.schedules || []).find((s) => s.schedule_id === editingId) || null,
    [editingId, ingest.schedules],
  )

  useEffect(() => {
    if (!editing) return
    setDraftRunAt(editing.run_at || '')
    setDraftEnabled(!!editing.enabled)
    setPreviewConflicts(null)
    setSaveMsg(null)
  }, [editing])

  async function runPreview(runAt, enabled) {
    if (!editing || !onPreviewSchedule) return
    setBusy(true)
    setSaveMsg(null)
    try {
      const body = await onPreviewSchedule(editing.schedule_id, {
        run_at: runAt,
        enabled,
      })
      setPreviewConflicts(body?.conflicts || [])
    } catch (e) {
      setSaveMsg(e.message || '预览失败')
    } finally {
      setBusy(false)
    }
  }

  async function handleSave(force = false) {
    if (!editing || !onSaveSchedule) return
    setBusy(true)
    setSaveMsg(null)
    try {
      const body = await onSaveSchedule(editing.schedule_id, {
        run_at: draftRunAt.trim(),
        enabled: draftEnabled,
        acknowledge_conflicts: force,
      })
      setSaveMsg(body?.forced ? '已强制保存（仍有时间窗重叠）' : '已保存')
      setPreviewConflicts(body?.conflicts || [])
      setEditingId(null)
    } catch (e) {
      if (e.code === 409 && e.conflicts) {
        setPreviewConflicts(e.conflicts)
        setSaveMsg(e.message || '存在时间窗冲突')
      } else {
        setSaveMsg(e.message || '保存失败')
      }
    } finally {
      setBusy(false)
    }
  }

  const shownConflicts = previewConflicts != null ? previewConflicts : conflicts
  const shownHard = shownConflicts.filter((c) => c.severity === 'hard')

  return (
    <PanelShell
      variant="overview"
      title="运行概览"
      lead="左侧为全部自动计划（可改时刻并检测冲突），右侧为最近作业预览；完整作业历史见「流水线调度」。"
      actions={(
        <button type="button" className="btn secondary" onClick={onRefreshJobs}>刷新作业</button>
      )}
    >
      <div className="ingest-stat-row ingest-stat-row-fill">
        <div className="ingest-stat">
          <span className="k">数据服务</span>
          <b className={health.data === 'ok' ? 'ok-text' : ''}>{health.data === 'ok' ? '正常' : (health.data || '—')}</b>
        </div>
        <div className="ingest-stat ingest-stat-wide">
          <span className="k">{ts.title}</span>
          <b>{ts.value}</b>
          <span className="ingest-stat-sub muted">{ts.hint}</span>
        </div>
        <div className="ingest-stat">
          <span className="k">水位正常的数据集</span>
          <b>{wmTotal ? `${wmOk} / ${wmTotal}` : '—'}</b>
        </div>
        <div className="ingest-stat">
          <span className="k">跨资产已入库序列</span>
          <b>{ingest.series.length}</b>
        </div>
      </div>

      <div className="ingest-overview-columns">
        <section className="ingest-overview-col">
          <h3 className="ingest-section-title">计划任务</h3>
          {(hardConflicts.length > 0 || softConflicts.length > 0) && !editing && (
            <div className={`sched-conflict-banner ${hardConflicts.length ? 'hard' : 'soft'}`}>
              {hardConflicts.length > 0 ? (
                <p>
                  检测到 <strong>{hardConflicts.length}</strong> 组硬冲突（时间窗重叠，worker 串行会排队）。
                  点「编辑」可调整时刻。
                </p>
              ) : (
                <p>有软提示 {softConflicts.length} 条（依赖时序或不定时刻计划），一般可接受。</p>
              )}
              <ul>
                {(hardConflicts.length ? hardConflicts : softConflicts.slice(0, 3)).map((c, i) => (
                  <li key={`${c.a}-${c.b}-${i}`}>{c.message}</li>
                ))}
              </ul>
            </div>
          )}
          {ingest.schedules.length > 0 ? (
            <div className="ingest-table-plain catalog-scroll">
              <table className="grid-table ingest-user-table ingest-overview-table">
                <thead>
                  <tr>
                    {['任务', '执行节奏', '预估时长', '更新内容', '状态'].map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {ingest.schedules.map((s) => {
                    const d = describeSchedule(s)
                    const open = (ingest.jobs || []).find((job) => (
                      job.schedule_id === s.schedule_id && (job.status === 'QUEUED' || job.status === 'RUNNING')
                    ))
                    const run = ingest.scheduleRuns?.[s.schedule_id] || (open ? { status: open.status, jobId: open.job_id } : null)
                    const rowBusy = run && (run.status === 'QUEUED' || run.status === 'RUNNING')
                    const endHint = formatEndHint(s)
                    const inConflict = hardConflicts.some(
                      (c) => c.a === s.schedule_id || c.b === s.schedule_id,
                    )
                    return (
                      <tr key={s.schedule_id} className={inConflict ? 'sched-row-conflict' : undefined}>
                        <td className="ingest-col-task">
                          <strong>{d.title}</strong>
                          <div className="ingest-tech mono">{d.tech}</div>
                        </td>
                        <td className="nowrap">
                          {d.timing}
                          {endHint && <div className="ingest-tech muted">{endHint}</div>}
                        </td>
                        <td className="nowrap">
                          {s.estimated_label || '—'}
                          {s.duration_samples > 0 && (
                            <div className="ingest-tech muted">近 {s.duration_samples} 次</div>
                          )}
                        </td>
                        <td className="ingest-col-dataset">
                          {d.dataset}
                          <div className="ingest-tech mono">{s.dataset}</div>
                        </td>
                        <td className="ingest-status-cell">
                          <span className="sched-status-line">
                            {/* 状态文字自带颜色通道（启用 muted/停用警示）；动作统一描边图标 */}
                            <span className={`sched-status-text ${d.enabled ? 'is-on' : 'is-off'}`}>
                              {d.enabled ? '启用' : '停用'}
                            </span>
                            <button
                              type="button"
                              className="btn secondary sched-run"
                              title={`编辑${d.title}`}
                              aria-label={`编辑${d.title}`}
                              disabled={!onSaveSchedule}
                              onClick={() => setEditingId(s.schedule_id)}
                            >
                              <svg viewBox="0 0 12 12" aria-hidden="true"><path d="M8.3 1.9a1.35 1.35 0 0 1 1.9 1.9L4.3 9.7l-2.5.6.6-2.5Z" /></svg>
                            </button>
                            <button
                              type="button"
                              className="btn secondary sched-run"
                              title={`立即执行${d.title}`}
                              aria-label={`立即执行${d.title}`}
                              disabled={rowBusy || !onStartSchedule}
                              onClick={() => onStartSchedule(s)}
                            >
                              <svg viewBox="0 0 12 12" aria-hidden="true"><polygon points="3,1.5 10.5,6 3,10.5" /></svg>
                            </button>
                          </span>
                          {run && <RunProgress run={run} />}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="muted ingest-block-empty">暂无计划任务。</p>
          )}

          {editing && (
            <div className="sched-edit-panel">
              <h4 className="ingest-section-title">
                编辑 · {describeSchedule(editing).title}
                <span className="ingest-title-extra muted mono"> {editing.schedule_id}</span>
              </h4>
              <p className="muted sched-edit-hint">
                预估时长 {editing.estimated_label || '—'}
                {editing.duration_source === 'history' ? '（历史作业）' : '（默认/混合）'}。
                时刻用 HH:MM；不定时刻可写「每 30 分钟」。worker 串行，重叠窗会排队。
              </p>
              <div className="sched-edit-row">
                <label>
                  执行时刻
                  <input
                    className="sched-edit-input mono"
                    value={draftRunAt}
                    onChange={(e) => setDraftRunAt(e.target.value)}
                    onBlur={() => runPreview(draftRunAt.trim(), draftEnabled)}
                    maxLength={16}
                    disabled={busy}
                  />
                </label>
                <label className="sched-edit-check">
                  <input
                    type="checkbox"
                    checked={draftEnabled}
                    onChange={(e) => {
                      const next = e.target.checked
                      setDraftEnabled(next)
                      runPreview(draftRunAt.trim(), next)
                    }}
                    disabled={busy}
                  />
                  启用
                </label>
                <button
                  type="button"
                  className="btn secondary"
                  disabled={busy}
                  onClick={() => runPreview(draftRunAt.trim(), draftEnabled)}
                >
                  检测冲突
                </button>
                <button
                  type="button"
                  className="btn"
                  disabled={busy}
                  onClick={() => handleSave(false)}
                >
                  保存
                </button>
                {shownHard.length > 0 && (
                  <button
                    type="button"
                    className="btn secondary"
                    disabled={busy}
                    onClick={() => handleSave(true)}
                    title="明知重叠仍保存"
                  >
                    强制保存
                  </button>
                )}
                <button
                  type="button"
                  className="btn secondary"
                  disabled={busy}
                  onClick={() => setEditingId(null)}
                >
                  取消
                </button>
              </div>
              {saveMsg && <p className={`sched-edit-msg ${shownHard.length ? 'warn' : ''}`}>{saveMsg}</p>}
              {shownConflicts.length > 0 && (
                <ul className="sched-conflict-list">
                  {shownConflicts.map((c, i) => (
                    <li key={`${c.a}-${c.b}-${i}`} className={c.severity === 'hard' ? 'hard' : 'soft'}>
                      {c.severity === 'hard' ? '硬冲突' : '提示'}：{c.message}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
        </section>

        <section className="ingest-overview-col ingest-overview-col-jobs">
          <h3 className="ingest-section-title">
            最近作业
            {ingest.jobs.length > JOB_PREVIEW && (
              <span className="ingest-title-extra muted">（最近 {JOB_PREVIEW} 条）</span>
            )}
          </h3>
          {jobPreview.length > 0 ? (
            <div className="ingest-table-plain catalog-scroll">
              <table className="grid-table ingest-user-table ingest-overview-table">
                <thead>
                  <tr>
                    {['时间', '任务类型', '结果', '摘要'].map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {jobPreview.map((j, i) => {
                    const d = describeJob(j)
                    return (
                      <tr key={i}>
                        <td className="mono ingest-time-cell">
                          {/* 日期/钟点各自不断行，只允许在两者之间换行（避免 hyphen 断成三行） */}
                          <span>{String(j.created_at).slice(0, 10)}</span>{' '}
                          <span>{String(j.created_at).slice(11)}</span>
                        </td>
                        <td className="ingest-col-task">
                          {d.pipelineTitle}
                          <div className="ingest-tech mono">{d.tech}</div>
                        </td>
                        <td className="nowrap">{d.statusLabel}</td>
                        <td className="ingest-cell-wrap" title={j.message ? String(j.message) : undefined}>
                          {j.message ? previewMessage(String(j.message)) : '—'}
                        </td>
                      </tr>
                    )
                  })}
                </tbody>
              </table>
            </div>
          ) : (
            <p className="muted ingest-block-empty">暂无作业。请确认 ingestion-worker 已启动。</p>
          )}
        </section>
      </div>
    </PanelShell>
  )
}
