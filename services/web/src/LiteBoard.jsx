import React, { useEffect, useMemo, useRef, useState } from 'react'
import * as echarts from 'echarts/core'
import { LineChart } from 'echarts/charts'
import { GridComponent, MarkLineComponent, MarkPointComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'
import { apiJson } from './api.js'

echarts.use([
  LineChart,
  GridComponent,
  MarkLineComponent,
  MarkPointComponent,
  TooltipComponent,
  CanvasRenderer,
])

const NAVY = '#274da6'
const GOLD = '#b8860b'
const INK = '#1a2744'
const MUTED = '#6a7a96'
const GRID = '#e3ebf5'
const FONT = 'PingFang SC, Microsoft YaHei, sans-serif'

function finite(value) {
  const num = Number(value)
  return Number.isFinite(num) ? num : null
}

function lineOption(fig) {
  const points = (fig?.points || []).map(finite)
  const dates = fig?.dates || []
  if (points.filter((num) => num != null).length < 2) return null
  const last = points.length - 1
  const guide = finite(fig.guide)
  return {
    animationDuration: 280,
    tooltip: {
      trigger: 'axis',
      backgroundColor: INK,
      borderWidth: 0,
      textStyle: { color: '#fff', fontSize: 13, fontFamily: FONT },
      formatter(params) {
        const row = params?.[0]
        if (!row) return ''
        const day = dates[row.dataIndex] || ''
        return `${day}<br/>${row.data}`
      },
    },
    grid: { left: 46, right: 12, top: 16, bottom: 22 },
    xAxis: {
      type: 'category',
      data: dates.length === points.length ? dates : points.map((_, index) => index + 1),
      axisLabel: {
        color: MUTED,
        fontSize: 13,
        fontFamily: FONT,
        formatter(value, index) {
          const step = Math.max(1, Math.floor(points.length / 3))
          if (index !== 0 && index !== last && index % step !== 0) return ''
          return String(value).slice(5)
        },
      },
      axisLine: { lineStyle: { color: GRID } },
      axisTick: { show: false },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: { color: MUTED, fontSize: 13, fontFamily: FONT },
      splitLine: { lineStyle: { color: GRID } },
    },
    series: [{
      type: 'line',
      data: points,
      symbol: 'none',
      smooth: 0.15,
      lineStyle: { width: 1.6, color: NAVY },
      areaStyle: { color: 'rgba(39, 77, 166, 0.08)' },
      markPoint: {
        symbol: 'circle',
        symbolSize: 6,
        itemStyle: { color: NAVY },
        label: { show: true, position: 'top', color: INK, fontSize: 13, fontFamily: FONT },
        data: [{ coord: [last, points[last]], value: points[last] }],
      },
      markLine: guide == null ? undefined : {
        symbol: 'none',
        silent: true,
        lineStyle: { color: GOLD, type: 'dashed' },
        label: {
          color: GOLD,
          fontSize: 13,
          formatter: fig.guide_label || '参考',
        },
        data: [{ yAxis: guide }],
      },
    }],
  }
}

function FillLine({ figure }) {
  const ref = useRef(null)
  const chartRef = useRef(null)
  const option = useMemo(() => lineOption(figure), [figure])

  useEffect(() => {
    if (!ref.current || !option) return undefined
    const chart = echarts.init(ref.current, null, { renderer: 'canvas' })
    chartRef.current = chart
    const observer = new ResizeObserver(() => chart.resize())
    observer.observe(ref.current)
    return () => {
      observer.disconnect()
      chart.dispose()
      chartRef.current = null
    }
  }, [option])

  useEffect(() => {
    if (option) chartRef.current?.setOption(option, true)
  }, [option])

  if (!option) return <p className="muted lite-empty">序列不足，图留空。</p>
  return <div ref={ref} className="lite-canvas" />
}

function LiteCard({ module }) {
  const figure = (module.figures || [])[0]
  return (
    <article className="lite-card">
      <header className="lite-head">
        <h3>{module.title}</h3>
        <b className={module.tone || ''}>
          {module.big || '—'}
          {module.unit === '%' ? <em>%</em> : null}
        </b>
      </header>
      <div className="lite-chips">
        {(module.chips || []).map((chip) => (
          <span key={chip.text} className={chip.tone || ''}>{chip.text}</span>
        ))}
      </div>
      <div className="lite-chart">
        <FillLine figure={figure} />
      </div>
      <p className="lite-detail">{module.detail}</p>
    </article>
  )
}

export function LiteBoard() {
  const [board, setBoard] = useState(null)
  const [err, setErr] = useState('')
  const [loading, setLoading] = useState(true)

  function load() {
    setLoading(true)
    setErr('')
    apiJson('/feat/api/v1/model/lite-board')
      .then((body) => {
        setBoard(body)
        setLoading(false)
      })
      .catch((error) => {
        setErr(error.message || '市场概况加载失败')
        setLoading(false)
      })
  }

  useEffect(() => { load() }, [])

  return (
    <section className="lite-board">
      <div className="term-banner lite-banner">
        <h2>市场概况</h2>
        <p>
          行情日 {board?.quote_date || '尚未入库'}
          {board?.as_of ? ` · 读取日 ${board.as_of}` : ''}
          {board?.refresh ? ` · ${board.refresh}` : ''}
        </p>
        <button type="button" className="btn secondary lite-reload" onClick={load} disabled={loading}>
          {loading ? '读取中' : '重新读取'}
        </button>
      </div>
      {err && <div className="warn">{err}</div>}
      {!board && !err && <p className="muted">正在读取市场概况。</p>}
      {board && (
        <div className="lite-grid">
          {(board.modules || []).map((module) => (
            <LiteCard key={module.id} module={module} />
          ))}
        </div>
      )}
    </section>
  )
}
