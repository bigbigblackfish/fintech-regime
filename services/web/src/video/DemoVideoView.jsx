import React, { useEffect, useState } from 'react'
import { apiJson } from '../api.js'

const STAGE_TEXT = {
  QUEUED: '排队中',
  RUNNING: '生成中',
  SUCCEEDED: '已完成',
  FAILED: '失败',
}

const STAGES = [
  { at: 10, label: '采集页面' },
  { at: 25, label: 'LLM 改写文案', needsRewrite: true },
  { at: 30, label: '配音' },
  { at: 58, label: '音轨' },
  { at: 70, label: '架构图' },
  { at: 85, label: '合成' },
  { at: 94, label: '校验' },
]

const ARTIFACT_LABEL = {
  'regime-demo-pro.mp4': 'MP4',
  'NARRATION.json': '文案',
  'timing.json': '时长',
  'narration-original.json': '原文案备份',
  'job.log': '日志',
}

function shortId(id) {
  if (!id) return '—'
  return id.length > 18 ? `${id.slice(0, 10)}…${id.slice(-6)}` : id
}

function StatusTag({ status }) {
  const cls = status === 'SUCCEEDED' ? 'ok' : status === 'FAILED' ? 'fail' : 'run'
  return <span className={`dv-tag ${cls}`}>{STAGE_TEXT[status] || status}</span>
}

export function DemoVideoView() {
  const [status, setStatus] = useState(null)
  const [job, setJob] = useState(null)
  const [opts, setOpts] = useState({
    voice: 'zh-CN-YunyangNeural',
    rate: '-4%',
    rewrite: false,
  })
  const [err, setErr] = useState('')
  const [pollErr, setPollErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const [deletingId, setDeletingId] = useState(null)
  const [reloadKey, setReloadKey] = useState(0)

  useEffect(() => {
    let stop = false
    async function init() {
      try {
        const s = await apiJson('/dvapi/status')
        if (stop) return
        setStatus(s)
        if (s.running?.length) {
          const running = await apiJson(`/dvapi/jobs/${s.running[0]}`)
          if (!stop) setJob(running)
        }
      } catch (e) {
        if (!stop) setErr(e.message)
      }
    }
    init()
    return () => { stop = true }
  }, [reloadKey])

  async function loadStatus() {
    try {
      setStatus(await apiJson('/dvapi/status'))
    } catch (e) {
      setErr(e.message)
    }
  }

  useEffect(() => {
    if (!job || !['QUEUED', 'RUNNING'].includes(job.status)) return undefined
    const timer = setInterval(async () => {
      try {
        const latest = await apiJson(`/dvapi/jobs/${job.id}`)
        setJob(latest)
        setPollErr('')
        if (!['QUEUED', 'RUNNING'].includes(latest.status)) await loadStatus()
      } catch (e) {
        setPollErr('进度连接中断，正在重试…')
      }
    }, 2000)
    return () => clearInterval(timer)
  }, [job?.id, job?.status])

  async function startGenerate() {
    setErr('')
    setBusy(true)
    try {
      const res = await apiJson('/dvapi/generate', {
        method: 'POST',
        body: JSON.stringify(opts),
      })
      setJob(await apiJson(`/dvapi/jobs/${res.job_id}`))
      setConfirming(false)
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  async function deleteRun() {
    if (!deletingId) return
    setErr('')
    setBusy(true)
    try {
      await apiJson(`/dvapi/runs/${deletingId}`, { method: 'DELETE' })
      if (job?.id === deletingId) setJob(null)
      setDeletingId(null)
      setReloadKey((n) => n + 1)
    } catch (e) {
      setErr(e.message)
    } finally {
      setBusy(false)
    }
  }

  const pct = job?.progress ?? 0
  const running = job && ['QUEUED', 'RUNNING'].includes(job.status)
  const activeStage = job?.status === 'SUCCEEDED'
    ? STAGES.length + 1
    : STAGES.reduce((acc, stage, i) => (pct >= stage.at ? i + 1 : acc), 0)

  return (
    <div className="prepare">
      <header className="ingest-page-head">
        <h1 className="ingest-title">演示视频</h1>
      </header>
      <p className="prepare-lead">
        应用更新后，一键采集真实页面、生成旁白并重新合成评委演示视频。生成任务在宿主机执行，约需 3–5 分钟。
      </p>

      <section className="card prepare-card">
        <div className="prepare-card-head"><h2>当前成片</h2></div>
        {status?.current?.file ? (
          <div className="video-current">
            <div className="video-current-row"><span>文件</span><b className="mono">{status.current.file}</b></div>
            <div className="video-current-row"><span>大小</span><b className="mono">{status.current.size_mb} MB</b></div>
            <div className="video-current-row"><span>时长</span><b className="mono">{status.current.duration || '—'}</b></div>
            <div className="video-current-row"><span>分辨率</span><b className="mono">{status.current.resolution || '—'}</b></div>
            <div className="video-current-row"><span>生成时间</span><b>{status.current.updated_at || '—'}</b></div>
            <div className="video-current-row"><span>文案版本</span><b className="mono">{status.current.job_id || '内置文案'}</b></div>
          </div>
        ) : <p className="prepare-msg">尚无成片</p>}
      </section>

      <section className="card prepare-card">
        <div className="prepare-card-head">
          <h2>重新生成</h2>
          <div className="action-bar">
            <button
              type="button"
              className="btn"
              onClick={() => setConfirming(true)}
              disabled={busy || !!status?.running?.length}
            >
              {status?.running?.length ? '已有任务进行中' : '重新生成视频'}
            </button>
          </div>
        </div>
        <div className="llm-form">
          <label className="llm-field">
            <span>旁白音色</span>
            <select value={opts.voice} onChange={(e) => setOpts({ ...opts, voice: e.target.value })}>
              <option value="zh-CN-YunyangNeural">云扬 · 专业男声</option>
              <option value="zh-CN-XiaoxiaoNeural">晓晓 · 温暖女声</option>
              <option value="zh-CN-YunxiNeural">云希 · 阳光男声</option>
            </select>
          </label>
          <label className="llm-field">
            <span>语速</span>
            <select value={opts.rate} onChange={(e) => setOpts({ ...opts, rate: e.target.value })}>
              <option value="-4%">稍慢（-4%）</option>
              <option value="+0%">正常</option>
              <option value="+8%">稍快（+8%）</option>
            </select>
          </label>
          <label className="llm-field llm-check">
            <span>
              <input
                type="checkbox"
                checked={opts.rewrite}
                onChange={(e) => setOpts({ ...opts, rewrite: e.target.checked })}
              />
              调用 LLM 按最新材料改写解说词（需先在「LLM 配置」页配好外部 API）
            </span>
          </label>
        </div>

        {job && (
          <div className="dv-progress" role="status" aria-live="polite">
            <div className="prepare-step-head">
              <span>
                <StatusTag status={job.status} />
                {' '}
                <span className="mono">{shortId(job.id)}</span>
                {' · '}
                {job.stage}
              </span>
              <span className="prepare-percent mono">{pct}%</span>
            </div>
            <div className="dv-progress-track"><div className="dv-progress-in" style={{ width: `${pct}%` }} /></div>
            <ol className="dv-stage-list">
              {STAGES.map((stage, i) => {
                const skipped = stage.needsRewrite && !job.rewrite
                const cls = skipped ? '' : job.status === 'FAILED' && i + 1 === activeStage
                  ? 'is-fail' : i + 1 < activeStage ? 'is-done' : i + 1 === activeStage ? 'is-active' : ''
                return (
                  <li key={stage.label} className={cls}>
                    {skipped ? `${stage.label}（跳过）` : `${i + 1}. ${stage.label}`}
                  </li>
                )
              })}
            </ol>
            {job.message && <p className="prepare-msg">{job.message}</p>}
            {running && <p className="prepare-note">可留在此页，进度自动刷新。</p>}
          </div>
        )}
        {pollErr && <p className="warn">{pollErr}</p>}
        {err && <p className="warn">{err}</p>}
      </section>

      <section className="card prepare-card">
        <div className="prepare-card-head"><h2>历史版本（最近 3 版）</h2></div>
        {status?.history?.length ? (
          <table className="video-history">
            <thead>
              <tr><th>任务</th><th>状态</th><th>阶段</th><th>触发人</th><th>时间</th><th>产物</th><th>操作</th></tr>
            </thead>
            <tbody>
              {status.history.map((h) => (
                <tr key={h.id}>
                  <td className="mono" title={h.id}>{shortId(h.id)}</td>
                  <td><StatusTag status={h.status} /></td>
                  <td>{h.stage || '—'}</td>
                  <td>{h.triggered_by || '—'}</td>
                  <td className="mono">{h.finished_at || h.created_at}</td>
                  <td>
                    <div className="dv-artifacts">
                      {(h.artifacts || []).map((name) => (
                        <a
                          key={name}
                          href={`/dvapi/artifacts/${h.id}/${name}`}
                          target="_blank"
                          rel="noreferrer"
                        >{ARTIFACT_LABEL[name] || name}</a>
                      ))}
                      {!h.artifacts?.length && '—'}
                    </div>
                  </td>
                  <td>
                    <button type="button" className="link" onClick={() => setDeletingId(h.id)}>删除</button>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        ) : <p className="prepare-msg">暂无生成记录</p>}
      </section>

      {confirming && (
        <div className="dv-modal-back" onClick={() => setConfirming(false)}>
          <div className="dv-modal" onClick={(e) => e.stopPropagation()}>
            <h3>确认生成视频</h3>
            <p>
              本次生成将按顺序执行：采集页面 → 文案处理 → 配音 → 音轨 → 架构图 → 合成 → 校验，
              完成后会覆盖当前成片。旧版本归档保留最近 3 版，可随时下载或删除。
            </p>
            <div className="action-bar">
              <button type="button" className="btn" onClick={startGenerate} disabled={busy}>确认生成</button>
              <button type="button" className="btn secondary" onClick={() => setConfirming(false)} disabled={busy}>取消</button>
            </div>
          </div>
        </div>
      )}

      {deletingId && (
        <div className="dv-modal-back" onClick={() => setDeletingId(null)}>
          <div className="dv-modal" onClick={(e) => e.stopPropagation()}>
            <h3>删除历史版本</h3>
            <p>
              将删除任务 <span className="mono">{shortId(deletingId)}</span> 的归档产物与记录，此操作不可恢复。确定继续吗？
            </p>
            <div className="action-bar">
              <button type="button" className="btn" onClick={deleteRun} disabled={busy}>确认删除</button>
              <button type="button" className="btn secondary" onClick={() => setDeletingId(null)} disabled={busy}>取消</button>
            </div>
          </div>
        </div>
      )}
    </div>
  )
}
