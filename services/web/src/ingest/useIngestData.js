import { useEffect, useState, useCallback, useRef } from 'react'
import { api } from '../api.js'
import { schedulePipeline } from './ingestLabels.js'

const API = (typeof __API_BASE__ !== 'undefined' && __API_BASE__) || ''
const COMP = (typeof __COMP_BASE__ !== 'undefined' && __COMP_BASE__) || '/comp'

const emptyXaRow = () => ({
  asset_class: 'COMMODITY',
  code: '',
  name: '',
  unit: '',
  lo: 0,
  hi: 1,
  selection_reason: '',
})

export function useIngestData() {
  const [health, setHealth] = useState({})
  const [tsSummary, setTsSummary] = useState(null)
  const [bars, setBars] = useState([])
  const [policies, setPolicies] = useState([])
  const [audit, setAudit] = useState([])
  const [disclosure, setDisclosure] = useState(null)
  const [err, setErr] = useState(null)
  const [ingest, setIngest] = useState({
    watermarks: [], jobs: [], schedules: [], scheduleConflicts: [], scheduleConflictSummary: null,
    scheduleRuns: {}, triggerMsg: null,
    series: [], recent: [], crossassetCfg: null, xaDraft: [], xaMsg: null,
    social: null, socialRows: [], documents: [], docTypes: [],
  })
  const [qualityReport, setQualityReport] = useState(null)
  const [qualityMsg, setQualityMsg] = useState(null)
  const [triggerBusy, setTriggerBusy] = useState(false)
  const startingSchedules = useRef(new Set())

  useEffect(() => {
    const get = (u) =>
      api(u).then((r) => {
        if (!r.ok) {
          const e = new Error(`HTTP ${r.status}`)
          e.url = u
          throw e
        }
        return r.json()
      })
    const calls = [
      ['data/health', get(`${API}/health`).then((h) => setHealth({ data: h.status }))],
      ['data/ts', get(`${API}/api/v1/ingestion/timeseries-summary`).then(setTsSummary)],
      ['data/bars', get(`${API}/api/v1/bars?symbol=600519.SH&limit=5`).then(setBars)],
      ['comp/policies', get(`${COMP}/api/v1/policies`).then(setPolicies)],
      ['comp/audit', get(`${COMP}/api/v1/audit?limit=10`).then(setAudit)],
      ['comp/notice', get(`${COMP}/api/v1/disclosure/notice`).then(setDisclosure)],
      ['ingest/wm', get(`${API}/api/v1/ingestion/watermarks`).then((d) => setIngest((s) => ({ ...s, watermarks: d.items || [] })))],
      ['ingest/jobs', get(`${API}/api/v1/ingestion/jobs?limit=8`).then((d) => setIngest((s) => ({ ...s, jobs: d.items || [] })))],
      ['ingest/sch', get(`${API}/api/v1/ingestion/schedules`).then((d) => setIngest((s) => ({
        ...s,
        schedules: d.items || [],
        scheduleConflicts: d.conflicts || [],
        scheduleConflictSummary: d.conflict_summary || null,
      })))],
      ['ingest/xa', get(`${API}/api/v1/ingestion/crossasset-snapshot?limit=18`).then((d) => setIngest((s) => ({ ...s, series: d.series || [], recent: d.recent || [] })))],
      ['ingest/xaCfg', get(`${API}/api/v1/ingestion/crossasset-targets`).then((d) => setIngest((s) => ({
        ...s,
        crossassetCfg: d,
        xaDraft: (d.indicators || []).map((x) => ({ ...x })),
      })))],
      ['ingest/un', get(`${API}/api/v1/ingestion/unstruct-snapshot?limit=8`).then((d) => setIngest((s) => ({ ...s, social: d.social || null, socialRows: d.social_rows || [], documents: d.documents || [], docTypes: d.by_type || [] })))],
    ]
    Promise.allSettled(calls.map(([, p]) => p)).then((rs) => {
      rs.forEach((r, i) => {
        if (r.status === 'rejected') setErr(`接口未就绪 ${calls[i][0]} → ${r.reason.message} @ ${r.reason.url || '?'}`)
      })
    })
  }, [])

  const loadQualityReport = useCallback(async () => {
    setQualityMsg('正在根据最新探针生成报告…')
    try {
      const res = await api(`${API}/api/v1/quality/report`)
      const body = await res.json()
      if (!res.ok) throw new Error(body.detail || `HTTP ${res.status}`)
      setQualityReport(body)
      setQualityMsg(null)
    } catch (e) {
      setQualityReport(null)
      setQualityMsg(e.message)
    }
  }, [])

  const refreshUnstruct = useCallback(async () => {
    const res = await api(`${API}/api/v1/ingestion/unstruct-snapshot?limit=8`)
    const d = await res.json()
    if (!res.ok) return
    setIngest((s) => ({
      ...s,
      social: d.social || null,
      socialRows: d.social_rows || [],
      documents: d.documents || [],
      docTypes: d.by_type || [],
    }))
  }, [])

  const refreshCrossasset = useCallback(async () => {
    const [snap, cfg] = await Promise.all([
      api(`${API}/api/v1/ingestion/crossasset-snapshot?limit=18`).then((r) => r.json()),
      api(`${API}/api/v1/ingestion/crossasset-targets`).then((r) => r.json()),
    ])
    setIngest((s) => ({
      ...s,
      series: snap.series || [],
      recent: snap.recent || [],
      crossassetCfg: cfg,
      xaDraft: (cfg.indicators || []).map((x) => ({ ...x })),
    }))
  }, [])

  const refreshJobs = useCallback(async () => {
    const jr = await api(`${API}/api/v1/ingestion/jobs?limit=12`)
    const jobs = await jr.json()
    setIngest((s) => ({ ...s, jobs: jobs.items || s.jobs }))
  }, [])

  const refreshSchedules = useCallback(async () => {
    const res = await api(`${API}/api/v1/ingestion/schedules`)
    const d = await res.json().catch(() => ({}))
    if (!res.ok) return
    setIngest((s) => ({
      ...s,
      schedules: d.items || [],
      scheduleConflicts: d.conflicts || [],
      scheduleConflictSummary: d.conflict_summary || null,
    }))
  }, [])

  const previewSchedule = useCallback(async (scheduleId, patch) => {
    const res = await api(`${API}/api/v1/ingestion/schedules/preview`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        schedule_id: scheduleId,
        run_at: patch.run_at,
        enabled: patch.enabled,
      }),
    })
    const body = await res.json().catch(() => ({}))
    if (!res.ok) {
      const err = new Error(typeof body.detail === 'string' ? body.detail : (body.detail?.message || `HTTP ${res.status}`))
      err.code = res.status
      throw err
    }
    return body
  }, [])

  const saveSchedule = useCallback(async (scheduleId, patch) => {
    const res = await api(`${API}/api/v1/ingestion/schedules/${encodeURIComponent(scheduleId)}`, {
      method: 'PATCH',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        run_at: patch.run_at,
        enabled: patch.enabled,
        acknowledge_conflicts: !!patch.acknowledge_conflicts,
        operator: 'web-ui',
      }),
    })
    const body = await res.json().catch(() => ({}))
    if (!res.ok) {
      const detail = body.detail
      const err = new Error(
        typeof detail === 'string'
          ? detail
          : (detail?.message || `HTTP ${res.status}`),
      )
      err.code = res.status
      err.conflicts = detail?.conflicts || []
      throw err
    }
    setIngest((s) => ({
      ...s,
      schedules: body.items || s.schedules,
      scheduleConflicts: body.conflicts || [],
      scheduleConflictSummary: body.conflict_summary || null,
    }))
    return body
  }, [])

  async function pollIngestionJob(jobId, onSuccess) {
    for (let i = 0; i < 40; i += 1) {
      await new Promise((r) => setTimeout(r, 3000))
      const jr = await api(`${API}/api/v1/ingestion/jobs?limit=12`)
      const jobs = await jr.json()
      const job = (jobs.items || []).find((j) => j.job_id === jobId)
      if (!job) continue
      if (job.status === 'SUCCEEDED' || job.status === 'FAILED') {
        setIngest((s) => ({ ...s, triggerMsg: `${job.pipeline} · ${job.status}`, jobs: jobs.items || s.jobs }))
        if (job.status === 'SUCCEEDED' && onSuccess) await onSuccess()
        return
      }
      setIngest((s) => ({ ...s, triggerMsg: `${job.pipeline} · ${job.status}` }))
    }
  }

  const startSchedule = useCallback(async (schedule) => {
    const id = schedule.schedule_id
    if (startingSchedules.current.has(id)) return
    startingSchedules.current.add(id)
    const pipeline = schedulePipeline(schedule)
    setIngest((s) => ({
      ...s,
      scheduleRuns: { ...s.scheduleRuns, [id]: { status: 'QUEUED', message: '已入队' } },
    }))
    const res = await api(`${API}/api/v1/ingestion/trigger`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ pipeline, schedule_id: id, operator: 'web-ui' }),
    })
    const body = await res.json().catch(() => ({}))
    if (!res.ok) {
      startingSchedules.current.delete(id)
      const message = body.detail || '未能入队'
      setIngest((s) => ({
        ...s,
        scheduleRuns: { ...s.scheduleRuns, [id]: { status: 'FAILED', message } },
      }))
      return
    }
    const jobId = body.job_id
    setIngest((s) => ({
      ...s,
      scheduleRuns: { ...s.scheduleRuns, [id]: { status: 'QUEUED', jobId, message: '已入队' } },
      jobs: [{
        job_id: jobId,
        schedule_id: id,
        pipeline,
        status: 'QUEUED',
        created_at: '刚刚',
        message: '',
      }, ...s.jobs.filter((job) => job.job_id !== jobId)],
    }))
    for (let i = 0; i < 180; i += 1) {
      await new Promise((r) => setTimeout(r, 3000))
      const jr = await api(`${API}/api/v1/ingestion/jobs?limit=30`)
      const jobs = await jr.json().catch(() => ({}))
      const items = jobs.items || []
      const job = items.find((row) => row.job_id === jobId)
      if (!job) continue
      setIngest((s) => ({
        ...s,
        jobs: items,
        scheduleRuns: {
          ...s.scheduleRuns,
          [id]: { status: job.status, jobId, message: job.message || '' },
        },
      }))
      if (job.status === 'SUCCEEDED' || job.status === 'FAILED' || job.status === 'CANCELLED') {
        startingSchedules.current.delete(id)
        return
      }
    }
    startingSchedules.current.delete(id)
  }, [])

  const triggerIngestion = useCallback(async (pipeline) => {
    setTriggerBusy(true)
    try {
      const res = await api(`${API}/api/v1/ingestion/trigger`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ pipeline, operator: 'web-ui' }),
      })
      const body = await res.json()
      setIngest((s) => ({ ...s, triggerMsg: res.ok ? `已排队 ${body.job_id}` : JSON.stringify(body) }))
      if (!res.ok) return
      const refresh = pipeline === 'MCP_UNSTRUCT' ? refreshUnstruct
        : (pipeline === 'MCP_CROSSASSET' || pipeline === 'MCP_CROSSASSET_BACKFILL') ? refreshCrossasset
          : pipeline === 'ETL_LOAD' || pipeline === 'INCREMENTAL' ? refreshJobs
            : null
      if (refresh) await pollIngestionJob(body.job_id, refresh)
      else await refreshJobs()
    } finally {
      setTriggerBusy(false)
    }
  }, [refreshCrossasset, refreshJobs, refreshUnstruct])

  const saveCrossassetTargets = useCallback(async () => {
    setIngest((s) => ({ ...s, xaMsg: '正在保存清单…' }))
    const res = await api(`${API}/api/v1/ingestion/crossasset-targets`, {
      method: 'PUT',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        indicators: ingest.xaDraft,
        excluded: ingest.crossassetCfg?.excluded || [],
        selection_policy: ingest.crossassetCfg?.selection_policy || {},
      }),
    })
    const body = await res.json()
    if (!res.ok) {
      setIngest((s) => ({ ...s, xaMsg: body.detail || JSON.stringify(body) }))
      return
    }
    setIngest((s) => ({ ...s, xaMsg: `已保存 ${body.indicator_count} 条代表指标` }))
    await refreshCrossasset()
  }, [ingest.crossassetCfg, ingest.xaDraft, refreshCrossasset])

  const updateXaRow = useCallback((index, field, value) => {
    setIngest((s) => ({
      ...s,
      xaDraft: s.xaDraft.map((row, i) => (i === index ? { ...row, [field]: value } : row)),
    }))
  }, [])

  const removeXaRow = useCallback((index) => {
    setIngest((s) => ({ ...s, xaDraft: s.xaDraft.filter((_, i) => i !== index) }))
  }, [])

  const addXaRow = useCallback(() => {
    setIngest((s) => ({ ...s, xaDraft: [...s.xaDraft, emptyXaRow()] }))
  }, [])

  const tryExport = useCallback(async () => {
    const res = await api(`${COMP}/api/v1/disclosure/check`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        resource: 'weekly_regime_report',
        payload: { symbol: '600519.SH', regime: 'BEAR', confidence: 0.87, pmi_staleness_days: 10 },
      }),
    })
    const body = await res.json()
    setDisclosure({ status: res.status, ...(res.ok ? body : body.detail || body) })
    const ar = await api(`${COMP}/api/v1/audit?limit=10`)
    if (ar.ok) {
      const rows = await ar.json()
      setAudit(Array.isArray(rows) ? rows : [])
    }
  }, [])

  const downloadReport = useCallback(async () => {
    const res = await api(`${API}/api/v1/quality/report.md`)
    if (!res.ok) {
      setQualityMsg(`下载失败 HTTP ${res.status}`)
      return
    }
    const text = await res.text()
    const blob = new Blob([text], { type: 'text/markdown' })
    const url = URL.createObjectURL(blob)
    const a = document.createElement('a')
    a.href = url
    a.download = 'quality-report.md'
    a.click()
    URL.revokeObjectURL(url)
  }, [])

  return {
    health,
    tsSummary,
    bars,
    policies,
    audit,
    disclosure,
    err,
    ingest,
    qualityReport,
    qualityMsg,
    triggerBusy,
    loadQualityReport,
    refreshUnstruct,
    refreshCrossasset,
    refreshJobs,
    refreshSchedules,
    previewSchedule,
    saveSchedule,
    triggerIngestion,
    startSchedule,
    saveCrossassetTargets,
    updateXaRow,
    removeXaRow,
    addXaRow,
    tryExport,
    downloadReport,
  }
}
