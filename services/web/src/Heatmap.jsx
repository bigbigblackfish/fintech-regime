import React, { useEffect, useMemo, useState } from 'react'
import { apiJson } from './api.js'
import { ShareBar } from './charts.jsx'

const COLOR = { BULL: '#0d7a56', BEAR: '#7c180e', RANGE: '#8a5a10' }
const NAME = { BULL: '牛市', BEAR: '熊市', RANGE: '震荡' }

const CROSS = [
  { symbol: '000300.SH', name: '沪深300', note: '指数' },
  { symbol: '600519.SH', name: '贵州茅台', note: '股票' },
  { symbol: 'JY:600020005', name: '中债1年收益率', note: '债券。这条序列是收益率，不是价格回报' },
  { symbol: 'JY:1330025173', name: '伦敦金', note: '商品' },
  { symbol: 'JY:110253785', name: '美元兑人民币', note: '汇率' },
]

function mapRegime(label) {
  const text = String(label || '')
  if (!text) return null
  if (text.includes('牛') || text === 'BULL') return 'BULL'
  if (text.includes('熊') || text === 'BEAR') return 'BEAR'
  return 'RANGE'
}

function dayText(value) {
  return String(value || '').slice(0, 10)
}

export function Heatmap() {
  const [frm, setFrm] = useState('2026-04-01')
  const [to, setTo] = useState('2026-09-30')
  const [rows, setRows] = useState([])
  const [notice, setNotice] = useState('')
  const [agreement, setAgreement] = useState(null)
  const [matrix, setMatrix] = useState([])
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    load()
    // 首次进入用默认区间。
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [])

  async function load() {
    setLoading(true)
    setErr('')
    try {
      const [cmp, hmm] = await Promise.all([
        apiJson(`/feat/api/v1/model/compare?frm=${frm}&to=${to}`),
        apiJson(`/feat/api/v1/model/regimes?frm=${frm}&to=${to}&limit=500`),
      ])
      const post = {}
      ;(hmm.series || []).forEach((item) => {
        post[dayText(item.trade_date)] = item
      })
      const band = (cmp.series || []).map((item) => {
        const day = dayText(item.trade_date)
        const h = post[day] || {}
        return {
          day,
          hmm: mapRegime(item.hmm_label),
          hmmLabel: item.hmm_label || h.regime_label || '',
          posterior: h.posterior,
          version: cmp.hmm?.model_version || '',
          base: item.baseline_regime || null,
          baseVersion: item.baseline_model_version || '',
        }
      })
      const days = band.map((item) => item.day)
      const features = await Promise.all(CROSS.map(async (item) => {
        const list = await apiJson(`/api/v1/features?symbol=${encodeURIComponent(item.symbol)}&limit=400`)
        const byDay = {}
        ;(Array.isArray(list) ? list : []).forEach((row) => {
          byDay[dayText(row.trade_date)] = row.vol_20d
        })
        return { ...item, byDay }
      }))
      setRows(band)
      setMatrix(features)
      setNotice(cmp.notice || '')
      setAgreement(cmp.direction_agreement_rate)
    } catch (e) {
      setErr(e.message || '热力图加载失败')
    } finally {
      setLoading(false)
    }
  }

  const shown = useMemo(() => rows.slice(-120), [rows])
  const days = shown.map((item) => item.day)
  const values = []
  matrix.forEach((item) => {
    days.forEach((day) => {
      const v = item.byDay[day]
      if (v !== null && v !== undefined && v !== '') values.push(Number(v))
    })
  })
  const finite = values.filter((v) => Number.isFinite(v))
  const min = finite.length ? Math.min(...finite) : 0
  const max = finite.length ? Math.max(...finite) : 1
  const span = max - min || 1

  function volStyle(value) {
    if (value === null || value === undefined || value === '' || Number.isNaN(Number(value))) {
      return { background: 'transparent' }
    }
    const t = (Number(value) - min) / span
    const alpha = 0.2 + t * 0.75
    return { background: `rgba(26, 95, 208, ${alpha})` }
  }

  const columns = `120px repeat(${Math.max(days.length, 1)}, 10px)`

  function monthLabel(index) {
    const month = shown[index].day.slice(0, 7)
    const prev = index > 0 ? shown[index - 1].day.slice(0, 7) : ''
    return month !== prev ? month : ''
  }

  return (
    <section>
      <h2>状态热力图</h2>
      <p className="muted">
        上半部分是市场状态时间带，默认 HMM，规则基线作对照。颜色只表示牛市、熊市、震荡。
        下半部分是预选标的的 20 日波动。中债序列是收益率，不是价格回报。窗口不足为空，格子留白。
      </p>
      <div className="filters">
        <label>起始<input type="date" value={frm} onChange={(e) => setFrm(e.target.value)} /></label>
        <label>结束<input type="date" value={to} onChange={(e) => setTo(e.target.value)} /></label>
        <button className="btn" type="button" onClick={load} disabled={loading}>{loading ? '加载中' : '刷新'}</button>
      </div>
      {err && <div className="warn">{err}</div>}
      <div className="heat-legends">
        <div>
          <div className="k">状态</div>
          <p>
            <span style={{ color: COLOR.BULL }}>牛市</span>
            {' · '}
            <span style={{ color: COLOR.BEAR }}>熊市</span>
            {' · '}
            <span style={{ color: COLOR.RANGE }}>震荡</span>
            {agreement != null && ` · 方向粗配对 ${agreement}`}
          </p>
        </div>
        <div>
          <div className="k">20 日波动，颜色越深越大</div>
          <p>
            <span className="cell" style={{ display: 'inline-block', background: 'rgba(26, 95, 208, 0.25)' }} />
            {' 低 '}
            <span className="cell" style={{ display: 'inline-block', background: 'rgba(26, 95, 208, 0.95)' }} />
            {' 高 · 空值格子透明'}
          </p>
        </div>
      </div>
      {notice && <p className="muted">{notice}</p>}
      {shown.length === 0
        ? <p className="muted">选择区间后点刷新。没有记录时不补颜色。</p>
        : (
          <>
            <div className="invest-signals">
              <ShareBar
                title="HMM 这段区间"
                parts={['BULL', 'BEAR', 'RANGE'].map((code) => ({
                  name: NAME[code],
                  count: shown.filter((item) => item.hmm === code).length,
                  color: COLOR[code],
                }))}
                caption={`按当前展示的 ${shown.length} 个交易日计数`}
              />
              <ShareBar
                title="规则基线这段区间"
                parts={['BULL', 'BEAR', 'RANGE'].map((code) => ({
                  name: NAME[code],
                  count: shown.filter((item) => item.base === code).length,
                  color: COLOR[code],
                }))}
                caption="与上行 HMM 使用同一批交易日"
              />
            </div>
            <div className="band" style={{ gridTemplateColumns: columns }}>
              <div className="muted">月份</div>
              {shown.map((item, index) => {
                const label = monthLabel(index)
                return (
                  <div className="month-tick" key={`m-${item.day}`}>
                    {label ? <span>{label}</span> : null}
                  </div>
                )
              })}
              <div className="muted">HMM</div>
              {shown.map((item) => (
                <div
                  key={`h-${item.day}`}
                  className="cell"
                  title={`${item.day} 统计模型 ${item.hmmLabel || '无'} 映射 ${item.hmm ? NAME[item.hmm] : '无'} 后验 ${item.posterior ?? '—'} 版本 ${item.version}`}
                  style={{ background: item.hmm ? COLOR[item.hmm] : 'transparent' }}
                />
              ))}
              <div className="muted">规则基线</div>
              {shown.map((item) => (
                <div
                  key={`b-${item.day}`}
                  className="cell"
                  title={`${item.day} 规则基线 ${item.base || '无'} 版本 ${item.baseVersion}`}
                  style={{ background: COLOR[item.base] || 'transparent' }}
                />
              ))}
            </div>
            <h2 style={{ marginTop: 16 }}>横截面 20 日波动</h2>
            <p className="muted">债券行是收益率序列上的波动，不要当成价格回报。</p>
            <div className="band" style={{ gridTemplateColumns: columns }}>
              {matrix.map((item) => (
                <React.Fragment key={item.symbol}>
                  <div className="muted" title={item.note}>{item.name}</div>
                  {days.map((day) => {
                    const value = item.byDay[day]
                    const empty = value === null || value === undefined || value === ''
                    return (
                      <div
                        key={`${item.symbol}-${day}`}
                        className="cell"
                        title={empty ? `${item.name} ${day} 窗口不足，空值` : `${item.name} ${day} 20日波动 ${value}。${item.note}`}
                        style={volStyle(value)}
                      />
                    )
                  })}
                </React.Fragment>
              ))}
            </div>
          </>
        )}
    </section>
  )
}
