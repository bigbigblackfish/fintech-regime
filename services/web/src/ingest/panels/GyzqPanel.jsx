import React, { useCallback, useEffect, useState } from 'react'
import { apiJson } from '../../api.js'
import { PanelShell } from './PanelShell.jsx'

const DATASETS = [
  ['asset_price', '目标资产价格'],
  ['indicator_set1', '指标集1'],
  ['macro_calendar', '宏观经济日历'],
  ['fut_turnover', '期货日成交额'],
  ['asset_code', '代码对照'],
  ['asset_daily', '清洗后价格'],
]

const CATEGORY_NOTES = {
  中国权益: 'GYZQ 分中国权益，平台统一映射 INDEX',
  全球权益: 'GYZQ 分全球权益，平台统一映射 INDEX',
  另类: '平台无「另类」枚举，比特币映射为 COMMODITY',
  全球债券: '价格表给的是收益率序列（field_name=yield）',
  外汇: '库内另有 LITE:* 不同代码的同类序列，不并入重叠',
  大宗商品: '库内另有 LITE:* / JY:* 不同代码的同类序列，不并入重叠',
}

export function GyzqPanel() {
  const [snap, setSnap] = useState(null)
  const [prov, setProv] = useState(null)
  const [err, setErr] = useState('')
  const [busy, setBusy] = useState(false)
  const [dataset, setDataset] = useState('asset_price')
  const [rows, setRows] = useState(null)
  const [klass, setKlass] = useState('全部')

  const load = useCallback(async () => {
    try {
      setSnap(await apiJson('/api/v1/ingestion/gyzq'))
      setErr('')
    } catch (e) {
      setErr(e.message || '读取失败')
    }
  }, [])

  useEffect(() => { load() }, [load])

  useEffect(() => {
    let alive = true
    apiJson('/api/v1/ingestion/gyzq/provenance')
      .then((body) => { if (alive) setProv(body) })
      .catch(() => { /* 溯源读不到就整段留白 */ })
    return () => { alive = false }
  }, [])

  useEffect(() => {
    if (snap?.job?.status !== 'running') return undefined
    const t = setInterval(load, 3000)
    return () => clearInterval(t)
  }, [snap?.job?.status, load])

  async function run(action) {
    setBusy(true)
    setErr('')
    try {
      await apiJson('/api/v1/ingestion/gyzq/run', {
        method: 'POST',
        body: JSON.stringify({ action }),
      })
      await load()
    } catch (e) {
      setErr(e.message || '操作失败')
    } finally {
      setBusy(false)
    }
  }

  async function show(id) {
    setDataset(id)
    setRows(null)
    try {
      setRows(await apiJson(`/api/v1/ingestion/gyzq/browse?dataset=${id}&limit=20`))
    } catch (e) {
      setErr(e.message || '查阅失败')
    }
  }

  const defects = snap?.defects || []
  const classes = ['全部', ...Array.from(new Set(defects.map((d) => d.class)))]
  const shown = klass === '全部' ? defects : defects.filter((d) => d.class === klass)
  const running = snap?.job?.status === 'running'

  return (
    <PanelShell
      title="国元数据"
      lead="国元证券提供的结构化表进入备查库 gyzq_ods，研报原文进入 MinIO。清洗结果在 dwd.gyzq_*，不覆盖行情主表。缺陷按类别汇总，数字来自实际入库。"
      actions={(
        <>
          <button type="button" className="btn" disabled={busy || running} onClick={() => run('all')}>导入并清洗</button>
          <button type="button" className="btn secondary" disabled={busy || running} onClick={() => run('verify')}>核验</button>
          <button type="button" className="btn secondary" disabled={busy || running} onClick={() => run('reset')}>重置</button>
        </>
      )}
    >
      {err && <div className="warn">{err}</div>}
      {snap?.job && (
        <p className="muted">
          进度：{snap.job.status || 'idle'}
          {snap.job.step ? ` · ${snap.job.step}` : ''}
          {snap.job.message ? ` · ${snap.job.message}` : ''}
        </p>
      )}

      <ol className="gyzq-chain">
        {(snap?.chain || []).map((step) => (
          <li key={step.id}><b>{step.title}</b><span>{step.detail}</span></li>
        ))}
      </ol>
      {snap?.note && <p className="muted">{snap.note}</p>}

      <table className="grid-table">
        <thead>
          <tr>
            <th>数据集</th>
            <th>备查位置</th>
            <th>源基线</th>
            <th>已落地</th>
            <th>清洗行数</th>
          </tr>
        </thead>
        <tbody>
          {(snap?.datasets || []).map((d) => (
            <tr key={d.id}>
              <td>{d.title}</td>
              <td>{d.target}</td>
              <td className="num">{fmt(d.baseline_rows)}</td>
              <td className="num">{fmt(d.loaded_rows)}</td>
              <td className="num">{fmt(snap?.clean_rows?.[d.id])}</td>
            </tr>
          ))}
        </tbody>
      </table>

      {prov && (
        <>
          <h3>数据分类溯源</h3>
          <p className="muted">
            存量 {fmt(prov.stats.row_total)} 行：投研展示 {prov.stats.dataset_displayed}/{prov.stats.dataset_total} 个数据集（{prov.stats.dataset_pct}），
            展示链路行数 {fmt(prov.stats.row_displayed)}（{prov.stats.row_pct}）。
            桥接 {prov.bridge.total} 个标的：有价格 {prov.bridge.priced} 个，与基础行情同代码重叠 {prov.stats.bridge_overlap} 个（{prov.stats.bridge_overlap_pct}），入模序列 {prov.stats.model_series} 个。
            展示只算投研页面；重叠只认同一 Wind 代码。
          </p>
          <table className="grid-table">
            <thead>
              <tr>
                <th>数据集</th>
                <th>分级</th>
                <th>清洗落点</th>
                <th>投研展示去向</th>
                <th>与基础数据的关系</th>
              </tr>
            </thead>
            <tbody>
              {(prov.datasets || []).map((d) => (
                <tr key={d.id}>
                  <td>{d.title}</td>
                  <td>{d.data_class || '—'}</td>
                  <td className="mono">{d.clean_table || '—'}</td>
                  <td>{d.displayed ? (d.consumers || []).join('；') : '仅备查'}</td>
                  <td>{d.relation || '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <h3>分类标识对照</h3>
          <table className="grid-table">
            <thead>
              <tr><th>GYZQ 类别</th><th>平台资产类型</th><th>标的数</th><th>缺失</th><th>备注</th></tr>
            </thead>
            <tbody>
              {(prov.categories || []).map((c) => (
                <tr key={`${c.category}-${c.asset_type}`}>
                  <td>{c.category}</td>
                  <td>{c.asset_type}</td>
                  <td className="num">{c.assets}</td>
                  <td className="num">{c.missing || '—'}</td>
                  <td>{CATEGORY_NOTES[c.category] || ''}</td>
                </tr>
              ))}
            </tbody>
          </table>
          <h3>与基础行情的重叠</h3>
          <table className="grid-table">
            <thead>
              <tr><th>标的</th><th>Wind 代码</th><th>基础库行数</th><th>基础库日期范围</th><th>重叠交易日</th></tr>
            </thead>
            <tbody>
              {(prov.bridge.matched || []).length === 0 && (
                <tr><td colSpan={5}>桥接标的与基础行情库无同代码重叠。</td></tr>
              )}
              {(prov.bridge.matched || []).map((m) => (
                <tr key={m.wind_code}>
                  <td>{m.asset_name}</td>
                  <td className="mono">{m.wind_code}</td>
                  <td className="num">{fmt(m.base_rows)}</td>
                  <td className="mono">{m.base_date_min} ~ {m.base_date_max}</td>
                  <td className="num">{m.overlap_days ?? '—'}</td>
                </tr>
              ))}
            </tbody>
          </table>
          {prov.bridge.missing_names && prov.bridge.missing_names.length > 0 && (
            <p className="muted">缺失标的：{prov.bridge.missing_names.join('、')}（源状态缺失，不补数）。</p>
          )}
        </>
      )}

      <h3>源数据缺陷</h3>
      <div className="gyzq-filters">
        {classes.map((c) => (
          <button key={c} type="button" className={c === klass ? 'btn' : 'btn secondary'} onClick={() => setKlass(c)}>{c}</button>
        ))}
      </div>
      <table className="grid-table">
        <thead>
          <tr><th>类别</th><th>数据集</th><th>说明</th><th>行数</th><th>样例</th></tr>
        </thead>
        <tbody>
          {shown.length === 0 && <tr><td colSpan={5}>导入完成后在这里按类别列出。</td></tr>}
          {shown.map((d, i) => (
            <tr key={`${d.class}-${i}`}>
              <td>{d.class}</td>
              <td>{d.dataset}</td>
              <td>{d.title}</td>
              <td className="num">{fmt(d.row_count)}</td>
              <td>{d.sample}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <h3>分类查阅</h3>
      <p className="muted">财经新闻、公众号、研报和资金流研报在侧栏「新闻研报」里阅读。</p>
      <div className="gyzq-filters">
        {DATASETS.map(([id, label]) => (
          <button key={id} type="button" className={id === dataset ? 'btn' : 'btn secondary'} onClick={() => show(id)}>{label}</button>
        ))}
      </div>
      {rows && (
        <div className="ingest-table-plain">
          <table className="grid-table">
            <thead>
              <tr>{(rows.columns || []).map((c) => <th key={c}>{c}</th>)}</tr>
            </thead>
            <tbody>
              {(rows.rows || []).map((r, i) => (
                <tr key={i}>
                  {(rows.columns || []).map((c) => <td key={c}>{showCell(r[c])}</td>)}
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </PanelShell>
  )
}

function fmt(n) {
  if (n === null || n === undefined || n === '') return '—'
  return Number(n).toLocaleString('zh-CN')
}

function showCell(v) {
  if (v === null || v === undefined) return ''
  const s = String(v)
  return s.length > 180 ? s.slice(0, 180) : s
}
