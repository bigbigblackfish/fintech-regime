import React, { useEffect, useMemo, useState } from 'react'
import { apiJson } from './api.js'
import { ModelCard, effectivenessText } from './ModelCard.jsx'

function driveClass(status) {
  if (status === '已对齐' || status === '现算') return 'eff-effective'
  if (status === '数据新于计算' || status === '计算新于数据') return 'eff-limited'
  if (status === '缺结果' || status === '缺数据') return 'eff-blocked'
  return ''
}

function DriveFacts({ drive }) {
  if (!drive) return null
  return (
    <dl className="asset-meta drive-facts">
      <dt>计算时间</dt>
      <dd>{drive.computed_text || '—'}</dd>
      <dt>所需数据</dt>
      <dd>
        <span className={driveClass(drive.data_status)}>{drive.data_status || '—'}</span>
        {drive.data_text ? `。${drive.data_text}` : ''}
      </dd>
      <dt>时间差</dt>
      <dd>{drive.lag_note || '—'}</dd>
      <dt>计算调度</dt>
      <dd>{drive.schedule || '—'}</dd>
    </dl>
  )
}

const ASSETS = [
  ['', '全部'],
  ['macro', '宏观'],
  ['fx', '汇率'],
  ['bond', '债券'],
  ['commodity', '商品'],
  ['equity', '股票'],
  ['cross', '交叉'],
]

export function ModelLibrary() {
  const [asset, setAsset] = useState('')
  const [rows, setRows] = useState(null)
  const [openId, setOpenId] = useState('')
  const [detail, setDetail] = useState(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState('')

  useEffect(() => {
    let cancelled = false
    setRows(null)
    const query = asset ? `?asset_class=${asset}` : ''
    apiJson(`/feat/api/v1/models/catalog${query}`)
      .then((body) => { if (!cancelled) setRows(body.models || []) })
      .catch((e) => { if (!cancelled) setErr(e.message || '目录加载失败') })
    return () => { cancelled = true }
  }, [asset])

  useEffect(() => {
    if (!openId) return undefined
    let cancelled = false
    setDetail(null)
    apiJson(`/feat/api/v1/models/${openId}`)
      .then((body) => { if (!cancelled) setDetail(body) })
      .catch((e) => { if (!cancelled) setDetail({ status: 'NO_DATA', message: e.message }) })
    return () => { cancelled = true }
  }, [openId])

  const listed = useMemo(() => rows || [], [rows])

  async function toggle(row) {
    setBusy(row.model_id)
    setErr('')
    try {
      const body = await apiJson(`/feat/api/v1/models/${row.model_id}`, {
        method: 'PATCH',
        body: JSON.stringify({ enabled: !row.enabled }),
      })
      const next = body.model
      setRows((current) => (current || []).map((item) => (item.model_id === next.model_id ? next : item)))
    } catch (e) {
      setErr(e.message || '没有改成')
    } finally {
      setBusy('')
    }
  }

  return (
    <section>
      <h2>模型库</h2>
      <p className="muted">按资产查看算法、约束、有效性和启用。每条同时给出计算时间、所需数据的更新状态，以及两者的时间差和调度。停用后研究页不再默认列出，按编号仍可读取。配置权重不读取联合模型。</p>
      {err && <div className="warn">{err}</div>}
      <div className="choice-row" role="group" aria-label="资产">
        {ASSETS.map(([id, name]) => (
          <button
            key={id || 'all'}
            type="button"
            className={`choice-btn${asset === id ? ' active' : ''}`}
            onClick={() => setAsset(id)}
          >
            {name}
          </button>
        ))}
      </div>
      {rows == null && <p className="muted">正在读取目录。</p>}
      {listed.map((row) => (
        <article className="card" key={row.model_id}>
          <span className="k">{row.model_id} · {row.version}</span>
          <b>{row.title}</b>
          <dl className="asset-meta">
            <dt>算法</dt>
            <dd>{row.algorithm}</dd>
            <dt>约束</dt>
            <dd>{row.constraints}</dd>
            <dt>有效性</dt>
            <dd className={`eff-${row.effectiveness_status}`}>{effectivenessText(row.effectiveness_status)}。{row.effectiveness_note}</dd>
          </dl>
          <p className="muted">{row.explanation}</p>
          <DriveFacts drive={row.drive} />
          <div className="choice-row">
            <button type="button" className="btn secondary" disabled={busy === row.model_id} onClick={() => toggle(row)}>
              {row.enabled ? '停用' : '启用'}
            </button>
            <button type="button" className="btn secondary" onClick={() => setOpenId(row.model_id)}>
              查看结果
            </button>
          </div>
          {openId === row.model_id && <ModelCard body={detail} />}
        </article>
      ))}
    </section>
  )
}
