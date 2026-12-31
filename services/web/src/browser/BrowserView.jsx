import React, { useEffect, useMemo, useRef, useState } from 'react'
import { apiJson } from '../api.js'
import { SeriesChart, finitePoints } from './SeriesChart.jsx'

const CHART_LABEL = {
  line: '折线',
  area: '面积',
  bar: '柱状',
  step: '阶梯',
  stack: '堆叠',
  candle: 'K线',
}

const WINDOWS = [
  ['1y', '近1年'],
  ['3y', '近3年'],
  ['all', '全部'],
]

function isoDaysAgo(days) {
  const date = new Date()
  date.setDate(date.getDate() - days)
  const z = (n) => String(n).padStart(2, '0')
  return `${date.getFullYear()}-${z(date.getMonth() + 1)}-${z(date.getDate())}`
}

function windowStart(windowId) {
  if (windowId === '3y') return isoDaysAgo(365 * 3)
  if (windowId === 'all') return ''
  return isoDaysAgo(365)
}

function errText(ex) {
  const detail = ex?.body?.detail
  if (typeof detail === 'string') return detail
  return ex?.message || '读取失败'
}

function defaultIds(group) {
  return (group?.series || []).map((item) => item.id).slice(0, 4)
}

function toIndex(points) {
  const base = points.find((point) => point.value != null && Number(point.value) !== 0)
  if (!base) return points
  const origin = Number(base.value)
  return points.map((point) => (
    point.value == null ? point : { ...point, value: (Number(point.value) / origin) * 100 }
  ))
}

export function BrowserView() {
  const [catalog, setCatalog] = useState(null)
  const [catalogErr, setCatalogErr] = useState('')
  const [catId, setCatId] = useState('equity')
  const [groupId, setGroupId] = useState('')
  const [selected, setSelected] = useState([])
  const [symbols, setSymbols] = useState([{ symbol: '000300.SH', name: '沪深300' }])
  const [flowCode, setFlowCode] = useState('')
  const [flowName, setFlowName] = useState('')
  const [windowId, setWindowId] = useState('1y')
  const [chartKind, setChartKind] = useState('line')
  const [measure, setMeasure] = useState('close')
  const [indexOn, setIndexOn] = useState(false)
  const [q, setQ] = useState('')
  const [hits, setHits] = useState([])
  const [hint, setHint] = useState('')
  // 当前候选对应的资金流输入，回车时据此判断候选是否已对上这次输入
  const flowHitsQuery = useRef('')
  const [data, setData] = useState(null)
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(false)

  useEffect(() => {
    let cancel = false
    apiJson('/api/v1/browser/catalog')
      .then((body) => { if (!cancel) setCatalog(body) })
      .catch((ex) => { if (!cancel) setCatalogErr(errText(ex)) })
    return () => { cancel = true }
  }, [])

  const category = useMemo(
    () => catalog?.categories?.find((item) => item.id === catId) || catalog?.categories?.[0],
    [catalog, catId],
  )
  const group = category?.groups?.find((item) => item.id === groupId) || category?.groups?.[0]

  // 资金流：进入分类时默认选第一只已入库个股，不展开候选列表
  useEffect(() => {
    if (!category || category.mode !== 'flow' || flowCode) return undefined
    let cancel = false
    apiJson('/api/v1/browser/symbols?scope=flow')
      .then((body) => {
        if (cancel) return
        const first = (body.items || [])[0]
        if (first) {
          setFlowCode(first.symbol)
          setFlowName(first.name || first.symbol)
        }
      })
      .catch(() => {})
    return () => { cancel = true }
  }, [category, flowCode])

  // 资金流：输入即按代码或名称模糊匹配已入库个股；没有匹配时在搜索框下提示。
  const flowQuery = category?.mode === 'flow' ? q.trim() : ''
  useEffect(() => {
    if (category?.mode !== 'flow') return undefined
    if (!flowQuery) {
      setHits([])
      setHint('')
      return undefined
    }
    let cancel = false
    const timer = setTimeout(() => {
      apiJson(`/api/v1/browser/symbols?scope=flow&q=${encodeURIComponent(flowQuery)}`)
        .then((body) => {
          if (cancel) return
          const items = body.items || []
          setHits(items)
          flowHitsQuery.current = flowQuery
          setHint(items.length ? '' : `「${flowQuery}」不在资金流已入库的股票里，请换一个代码或简称。`)
        })
        .catch((ex) => {
          if (cancel) return
          flowHitsQuery.current = flowQuery
          setHits([])
          setHint(errText(ex))
        })
    }, 250)
    return () => { cancel = true; clearTimeout(timer) }
  }, [category, flowQuery])

  const symbolKey = symbols.map((item) => item.symbol).join(',')
  const selectedKey = selected.join(',')

  useEffect(() => {
    if (!catalog || !category) return undefined
    let cancel = false
    const start = windowStart(windowId)
    async function run() {
      setLoading(true)
      setErr('')
      try {
        const params = new URLSearchParams()
        if (start) params.set('start', start)
        let body
        if (category.mode === 'bars') {
          if (!symbols.length) {
            setData(null)
            return
          }
          symbols.forEach((item) => params.append('symbol', item.symbol))
          body = await apiJson(`/api/v1/browser/bars?${params}`)
        } else if (category.mode === 'flow') {
          if (!flowCode) {
            setData(null)
            return
          }
          params.append('id', `flow.${flowCode}`)
          body = await apiJson(`/api/v1/browser/series?${params}`)
        } else {
          if (!selected.length) {
            setData(null)
            return
          }
          selected.forEach((id) => params.append('id', id))
          body = await apiJson(`/api/v1/browser/series?${params}`)
        }
        if (!cancel) setData(body)
      } catch (ex) {
        if (!cancel) {
          setData(null)
          setErr(errText(ex))
        }
      } finally {
        if (!cancel) setLoading(false)
      }
    }
    run()
    return () => { cancel = true }
  }, [catalog, category, symbolKey, selectedKey, flowCode, windowId])

  function openCategory(next) {
    setCatId(next.id)
    setQ('')
    setHits([])
    setHint('')
    setIndexOn(false)
    setMeasure('close')
    setErr('')
    const first = next.groups?.[0]
    if (first) {
      setGroupId(first.id)
      setSelected(defaultIds(first))
      setChartKind(first.chart || 'line')
    } else {
      setGroupId('')
      setSelected([])
      setChartKind(next.chart || 'line')
    }
  }

  function openGroup(next) {
    setGroupId(next.id)
    setSelected(defaultIds(next))
    setChartKind(next.chart || 'line')
    setIndexOn(false)
  }

  function toggleSeries(id) {
    setSelected((current) => {
      if (current.includes(id)) return current.filter((item) => item !== id)
      if (current.length >= 4) {
        setHint('一次最多 4 条')
        return current
      }
      setHint('')
      return [...current, id]
    })
  }

  async function search() {
    if (!category) return
    setHint('')
    const params = new URLSearchParams()
    params.set('q', q.trim())
    params.set('scope', 'instrument')
    params.set('asset_type', 'EQUITY,INDEX')
    try {
      const body = await apiJson(`/api/v1/browser/symbols?${params}`)
      setHits(body.items || [])
      if (!(body.items || []).length) setHint('没有匹配的代码')
    } catch (ex) {
      setHint(errText(ex))
    }
  }

  function noFlowMatch() {
    setHint(`「${q.trim()}」不在资金流已入库的股票里，请换一个代码或简称。`)
  }

  function pickFlow(item) {
    setFlowCode(item.symbol)
    setFlowName(item.name || item.symbol)
    setQ('')
    setHits([])
    setHint('')
  }

  function flowEnter() {
    if (!q.trim()) return
    if (flowHitsQuery.current !== q.trim()) {
      setHint('仍在匹配，请从列表中选择，或稍后再按回车。')
    } else if (hits.length === 1) {
      pickFlow(hits[0])
    } else if (hits.length > 1) {
      setHint('有多条匹配，请从列表中选择一只。')
    } else {
      noFlowMatch()
    }
  }

  function addSymbol(item) {
    setSymbols((current) => {
      if (current.some((row) => row.symbol === item.symbol)) return current
      if (current.length >= 4) {
        setHint('一次最多 4 条')
        return current
      }
      setHint('')
      return [...current, { symbol: item.symbol, name: item.name || item.symbol }]
    })
    setHits([])
  }

  const charts = group?.charts || category?.charts || ['line']
  const indexable = Boolean(group?.indexable || (category?.mode === 'bars' && category?.indexable))
  const effectiveChart = measure === 'amount' ? 'bar' : chartKind
  const showSmall = category?.mode === 'preset' && group?.layout === 'small' && !indexOn
  const apiSeries = data?.series || []

  const plotSeries = useMemo(() => {
    const catalogSeries = group?.series || []
    const rows = []
    apiSeries.forEach((item) => {
      if (item.measures) {
        item.measures.forEach((measureRow) => {
          rows.push({
            name: measureRow.name,
            color: measureRow.color || '',
            unit: item.unit || '元',
            points: measureRow.points || [],
          })
        })
        return
      }
      const meta = catalogSeries.find((row) => row.id === item.id) || {}
      const points = (item.points || []).map((point) => ({
        date: point.date,
        value: measure === 'amount'
          ? point.amount
          : (point.value != null ? point.value : point.close),
        open: point.open,
        high: point.high,
        low: point.low,
        close: point.close,
      }))
      rows.push({
        name: item.name || item.symbol,
        color: meta.color || item.color || '',
        unit: indexOn ? '起点=100' : (measure === 'amount' ? '元' : (item.unit || meta.unit || '')),
        points: indexOn ? toIndex(points) : points,
      })
    })
    return rows
  }, [apiSeries, group, measure, indexOn])

  const candleOk = category?.mode === 'bars' && symbols.length === 1 && measure === 'close'
  const count = finitePoints(plotSeries, effectiveChart === 'candle')
  const units = [...new Set(plotSeries.map((item) => item.unit).filter(Boolean))]
  const sources = [...new Set(apiSeries.map((item) => item.source).filter(Boolean))]
  const axisLabel = apiSeries[0]?.axis_label || (category?.mode === 'preset' && group?.series?.[0]?.frequency ? '发布日' : '交易日')
  const notes = [...new Set(apiSeries.map((item) => item.note).filter(Boolean))]
  const lastDate = plotSeries
    .flatMap((item) => (item.points || []).map((point) => point.date))
    .filter(Boolean)
    .sort()
    .pop()

  return (
    <section className="page browser-page">
      <h2>数据浏览器</h2>
      <p className="muted">按已入库内容分类。时序以图为主，横轴写明交易日或发布日，空值留白。</p>
      {catalogErr && <p className="warn">{catalogErr}</p>}
      {catalog && (
        <div className="browser-cats" role="tablist" aria-label="数据分类">
          {catalog.categories.map((item) => (
            <button
              key={item.id}
              type="button"
              role="tab"
              aria-selected={item.id === category?.id}
              className={item.id === category?.id ? 'active' : ''}
              onClick={() => openCategory(item)}
            >
              {item.name}
            </button>
          ))}
        </div>
      )}
      {category && <p className="muted">{category.note}</p>}

      {category?.mode === 'bars' && (
        <div className="browser-search">
          <div className="browser-anchors">
            {(category.anchors || []).map((item) => (
              <button key={item.symbol} type="button" className="btn secondary" onClick={() => addSymbol(item)}>
                {item.name}
              </button>
            ))}
          </div>
          <div className="browser-search-row">
            <input
              value={q}
              placeholder="代码或简称"
              onChange={(event) => setQ(event.target.value)}
              onKeyDown={(event) => { if (event.key === 'Enter') search() }}
            />
            <button type="button" className="btn secondary" onClick={search}>搜索</button>
          </div>
          {!!hits.length && (
            <ul className="browser-hits">
              {hits.map((item) => (
                <li key={item.symbol}>
                  <button type="button" onClick={() => addSymbol(item)}>
                    {item.name || item.symbol} <span className="muted">{item.symbol}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
          <div className="chips">
            {symbols.map((item) => (
              <span className="chip" key={item.symbol}>
                <b>{item.name}</b> {item.symbol}
                <button type="button" className="browser-x" onClick={() => setSymbols((current) => current.filter((row) => row.symbol !== item.symbol))} aria-label={`移除 ${item.name}`}>×</button>
              </span>
            ))}
          </div>
        </div>
      )}

      {category?.mode === 'flow' && (
        <div className="browser-search">
          <div className="browser-search-row">
            <input
              value={q}
              placeholder="输入代码或简称，如 600519 或 茅台"
              aria-label="资金流股票搜索"
              autoComplete="off"
              aria-autocomplete="list"
              aria-expanded={hits.length > 0}
              aria-controls="browser-flow-hits"
              onChange={(event) => setQ(event.target.value)}
              onKeyDown={(event) => { if (event.key === 'Enter') { event.preventDefault(); flowEnter() } }}
            />
            {flowCode && (
              <span className="browser-current" aria-live="polite">
                当前 {flowName !== flowCode && <b>{flowName}</b>} {flowCode}
              </span>
            )}
          </div>
          {hint && <p className="muted browser-hint" role="status">{hint}</p>}
          {flowCode && hits.length > 0 && (
            <ul className="browser-hits" id="browser-flow-hits" role="listbox" aria-label="匹配的已入库股票">
              {hits.map((item) => (
                <li key={item.symbol} role="option" aria-selected={item.symbol === flowCode}>
                  <button type="button" onClick={() => pickFlow(item)}>
                    {item.name || item.symbol} <span className="muted">{item.symbol}</span>
                  </button>
                </li>
              ))}
            </ul>
          )}
        </div>
      )}

      {category?.mode === 'preset' && (
        <>
          <div className="browser-groups" role="tablist" aria-label="序列分组">
            {(category.groups || []).map((item) => (
              <button
                key={item.id}
                type="button"
                className={item.id === group?.id ? 'active' : ''}
                onClick={() => openGroup(item)}
              >
                {item.name}
              </button>
            ))}
          </div>
          {group?.note && <p className="muted">{group.note}</p>}
          <div className="browser-picks">
            {(group?.series || []).map((item) => (
              <label key={item.id}>
                <input
                  type="checkbox"
                  checked={selected.includes(item.id)}
                  onChange={() => toggleSeries(item.id)}
                />
                <span>{item.name}</span>
                {item.unit && <span className="muted">{item.unit}</span>}
              </label>
            ))}
          </div>
        </>
      )}

      <div className="browser-toolbar">
        {WINDOWS.map(([id, label]) => (
          <button key={id} type="button" className={windowId === id ? 'btn' : 'btn secondary'} onClick={() => setWindowId(id)}>
            {label}
          </button>
        ))}
        {measure !== 'amount' && charts.map((id) => (
          <button
            key={id}
            type="button"
            className={chartKind === id ? 'btn' : 'btn secondary'}
            disabled={id === 'candle' && !candleOk}
            title={id === 'candle' && !candleOk ? 'K线只用于单只股票或指数的收盘' : ''}
            onClick={() => setChartKind(id)}
          >
            {CHART_LABEL[id] || id}
          </button>
        ))}
        {category?.mode === 'bars' && (
          <>
            <button type="button" className={measure === 'close' ? 'btn' : 'btn secondary'} onClick={() => setMeasure('close')}>收盘</button>
            <button type="button" className={measure === 'amount' ? 'btn' : 'btn secondary'} onClick={() => { setMeasure('amount'); setChartKind('bar') }}>成交额</button>
          </>
        )}
        {indexable && (
          <label className="browser-index">
            <input
              type="checkbox"
              checked={indexOn}
              onChange={(event) => setIndexOn(event.target.checked)}
            />
            指数化（起点=100）
          </label>
        )}
      </div>
      {hint && category?.mode !== 'flow' && <p className="muted">{hint}</p>}
      {err && <p className="warn">{err}</p>}
      {loading && <p className="muted">读取中</p>}

      <div className={showSmall ? 'browser-grid' : 'browser-panel'}>
        {!loading && !err && count < 1 && <p className="muted browser-empty">这一窗口没有读数</p>}
        {!loading && !err && count > 0 && effectiveChart !== 'candle' && count < 2 && (effectiveChart === 'line' || effectiveChart === 'area' || effectiveChart === 'step') && (
          <p className="muted browser-empty">点数不足，无法连线</p>
        )}
        {count > 0 && showSmall && plotSeries.map((item) => (
          <div className="browser-panel" key={item.name}>
            <div className="browser-plot-title">{item.name}</div>
            <SeriesChart mode={effectiveChart} series={[item]} />
          </div>
        ))}
        {count > 0 && !showSmall && (effectiveChart === 'candle' || count >= 2 || effectiveChart === 'bar' || effectiveChart === 'stack') && (
          <SeriesChart mode={effectiveChart} series={plotSeries} />
        )}
      </div>

      {!!apiSeries.length && count > 0 && (
        <p className="browser-meta">
          {axisLabel}{lastDate ? ` ${lastDate}` : ''}
          {units.length ? ` · 单位 ${units.join('、')}` : ''}
          {sources.length ? ` · 来源 ${sources.join('、')}` : ''}
          {` · ${count} 个点`}
        </p>
      )}
      {notes.map((note) => <p className="muted" key={note}>{note}</p>)}

      {!!catalog?.unavailable?.length && (
        <details className="browser-gap">
          <summary>尚未入库的指标</summary>
          <ul>
            {catalog.unavailable.map((item) => (
              <li key={item.name}><b>{item.name}</b> {item.reason}</li>
            ))}
          </ul>
        </details>
      )}
    </section>
  )
}
