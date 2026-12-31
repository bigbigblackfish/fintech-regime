import React, { useEffect, useState } from 'react'
import { apiJson } from './api.js'

const STATE_TEXT = {
  pending: '等待',
  running: '进行中',
  done: '完成',
  skipped: '已有，跳过',
  error: '未完成',
}

export function PrepareView() {
  const [dataJob, setDataJob] = useState(null)
  const [modelJob, setModelJob] = useState(null)
  const [dataErr, setDataErr] = useState('')
  const [modelErr, setModelErr] = useState('')

  useEffect(() => {
    let stop = false
    apiJson('/api/v1/demo/data').then((body) => { if (!stop) setDataJob(body) }).catch((e) => {
      if (!stop) setDataErr(e.message)
    })
    apiJson('/feat/api/v1/demo/model').then((body) => { if (!stop) setModelJob(body) }).catch((e) => {
      if (!stop) setModelErr(e.message)
    })
    return () => { stop = true }
  }, [])

  useEffect(() => {
    if (dataJob?.status !== 'running') return undefined
    const timer = setInterval(() => {
      apiJson('/api/v1/demo/data').then(setDataJob).catch((e) => setDataErr(e.message))
    }, 1500)
    return () => clearInterval(timer)
  }, [dataJob?.status])

  useEffect(() => {
    if (modelJob?.status !== 'running') return undefined
    const timer = setInterval(() => {
      apiJson('/feat/api/v1/demo/model').then(setModelJob).catch((e) => setModelErr(e.message))
    }, 1500)
    return () => clearInterval(timer)
  }, [modelJob?.status])

  async function runData() {
    setDataErr('')
    try {
      setDataJob(await apiJson('/api/v1/demo/data/start', { method: 'POST', body: '{}' }))
    } catch (e) {
      setDataErr(e.message)
    }
  }

  async function runModel() {
    setModelErr('')
    try {
      setModelJob(await apiJson('/feat/api/v1/demo/model/start', { method: 'POST', body: '{}' }))
    } catch (e) {
      setModelErr(e.message)
    }
  }

  return (
    <div className="prepare">
      <header className="ingest-page-head">
        <h1 className="ingest-title">演示准备</h1>
      </header>
      <p className="prepare-lead">
        这两步都不从空库开始，也不走自动采集和模型调度。数据补齐只填当前还没有的指数、汇率、债券、商品、宏观和资讯，已经入库的日线保持原样。模型计算只读补齐后的行情，已经有结果的版本会跳过。
      </p>
      <div className="prepare-grid">
        <JobCard
          title="完善当前数据"
          action="开始完善"
          job={dataJob}
          error={dataErr}
          busy={dataJob?.status === 'running'}
          onRun={runData}
        />
        <JobCard
          title="基于当前数据计算模型"
          action="开始计算"
          job={modelJob}
          error={modelErr}
          busy={modelJob?.status === 'running'}
          onRun={runModel}
        />
      </div>
    </div>
  )
}

function JobCard({ title, action, job, error, busy, onRun }) {
  const percent = job?.percent || 0
  return (
    <section className="card prepare-card">
      <div className="prepare-card-head">
        <h2>{title}</h2>
        <button className="btn" type="button" onClick={onRun} disabled={busy}>
          {busy ? '进行中' : action}
        </button>
      </div>
      <p className="prepare-msg">{job?.message || '正在读取步骤说明'}</p>
      <div className="prepare-bar" aria-valuenow={percent} aria-valuemin={0} aria-valuemax={100}>
        <span style={{ width: `${percent}%` }} />
      </div>
      <p className="prepare-percent">{percent}%</p>
      {error && <p className="warn">{error}</p>}
      <ol className="prepare-steps">
        {(job?.steps || []).map((step) => (
          <li key={step.id} className={`prepare-step is-${step.state}`}>
            <div className="prepare-step-head">
              <h3>{step.title}</h3>
              <span>{STATE_TEXT[step.state] || step.state}</span>
            </div>
            <p>{step.explain}</p>
            <div className="prepare-bar slim">
              <span style={{ width: `${step.progress || 0}%` }} />
            </div>
            {step.note && <p className="prepare-note">{step.note}</p>}
          </li>
        ))}
      </ol>
    </section>
  )
}
