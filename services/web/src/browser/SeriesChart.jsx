import React, { useEffect, useMemo, useRef } from 'react'
import * as echarts from 'echarts/core'
import { BarChart, CandlestickChart, LineChart } from 'echarts/charts'
import {
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  TooltipComponent,
} from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

echarts.use([
  BarChart,
  CandlestickChart,
  LineChart,
  DataZoomComponent,
  GridComponent,
  LegendComponent,
  TooltipComponent,
  CanvasRenderer,
])

const PALETTE = ['#274da6', '#7c180e', '#8a5a10', '#0d7a56', '#895fa5', '#3a68ae']
const ROLE = { up: '#d32029', down: '#109868', flat: '#8a9bb5' }
const INK = '#1a2744'
const MUTED = '#6a7a96'
const GRID = '#e3ebf5'
const FONT = 'PingFang SC, Microsoft YaHei, sans-serif'

function colorOf(item, index) {
  if (item.color && ROLE[item.color]) return ROLE[item.color]
  return PALETTE[index % PALETTE.length]
}

function formatNum(value) {
  const num = Number(value)
  if (!Number.isFinite(num)) return ''
  const abs = Math.abs(num)
  if (abs >= 1e8) return `${(num / 1e8).toFixed(2)}亿`
  if (abs >= 1e4) return `${(num / 1e4).toFixed(2)}万`
  if (abs >= 100) return num.toFixed(2)
  if (abs >= 1) return num.toFixed(2)
  return num.toFixed(4)
}

function align(series) {
  const seen = new Set()
  const dates = []
  series.forEach((item) => {
    ;(item.points || []).forEach((point) => {
      if (!point.date || seen.has(point.date)) return
      seen.add(point.date)
      dates.push(point.date)
    })
  })
  dates.sort()
  return dates
}

function column(item, dates) {
  const map = new Map((item.points || []).map((point) => [point.date, point]))
  return dates.map((date) => map.get(date) || null)
}

function axisTip() {
  return {
    trigger: 'axis',
    backgroundColor: INK,
    borderWidth: 0,
    textStyle: { color: '#fff', fontSize: 13, fontFamily: FONT },
  }
}

function buildOption(mode, series) {
  const rows = (series || []).filter((item) => (item.points || []).length)
  if (!rows.length) return null
  const dates = align(rows)
  if (!dates.length) return null
  const base = {
    animationDuration: 280,
    legend: {
      type: 'scroll',
      top: 0,
      textStyle: { color: MUTED, fontSize: 13, fontFamily: FONT },
    },
    grid: { left: 58, right: 16, top: 32, bottom: 54 },
    xAxis: {
      type: 'category',
      data: dates,
      axisLabel: {
        color: MUTED,
        fontSize: 13,
        fontFamily: FONT,
        hideOverlap: true,
        formatter: (value) => String(value).slice(5),
      },
      axisLine: { lineStyle: { color: GRID } },
      axisTick: { show: false },
    },
    dataZoom: [
      { type: 'inside' },
      { type: 'slider', height: 16, bottom: 8, borderColor: GRID },
    ],
  }

  if (mode === 'candle') {
    const item = rows[0]
    const data = column(item, dates).map((point) => (
      point && point.open != null && point.close != null && point.low != null && point.high != null
        ? [point.open, point.close, point.low, point.high]
        : '-'
    ))
    if (!data.some((row) => row !== '-')) return null
    return {
      ...base,
      legend: { show: false },
      tooltip: {
        ...axisTip(),
        formatter(params) {
          const row = params?.[0]
          if (!row || row.data === '-') return row?.axisValue || ''
          const [open, close, low, high] = row.data
          return `${row.axisValue}<br/>开 ${formatNum(open)} 收 ${formatNum(close)}<br/>高 ${formatNum(high)} 低 ${formatNum(low)}`
        },
      },
      yAxis: {
        type: 'value',
        scale: true,
        axisLabel: { color: MUTED, fontSize: 13, fontFamily: FONT },
        splitLine: { lineStyle: { color: GRID } },
      },
      series: [{
        type: 'candlestick',
        name: item.name,
        data,
        itemStyle: {
          color: '#d32029',
          color0: '#109868',
          borderColor: '#d32029',
          borderColor0: '#109868',
        },
      }],
    }
  }

  const plotted = rows.map((item, index) => {
    const color = colorOf(item, index)
    const values = column(item, dates).map((point) => (
      point && point.value != null && Number.isFinite(Number(point.value))
        ? { value: Number(point.value), unit: item.unit || '' }
        : null
    ))
    const seriesType = mode === 'bar' || mode === 'stack' ? 'bar' : 'line'
    const entry = {
      name: item.name,
      type: seriesType,
      data: values,
      itemStyle: { color },
      connectNulls: false,
    }
    if (seriesType === 'line') {
      entry.symbol = 'none'
      entry.lineStyle = { width: 1.6, color }
      entry.smooth = mode === 'step' ? false : 0.12
      if (mode === 'step') entry.step = 'end'
      if (mode === 'area') entry.areaStyle = { color, opacity: 0.16 }
    }
    if (mode === 'stack') entry.stack = 'total'
    return entry
  })

  return {
    ...base,
    tooltip: {
      ...axisTip(),
      formatter(params) {
        const list = Array.isArray(params) ? params : [params]
        const head = list[0]?.axisValue || ''
        const lines = list.map((row) => {
          const raw = row.data && typeof row.data === 'object' ? row.data.value : row.data
          const unit = row.data && typeof row.data === 'object' ? row.data.unit : ''
          const text = formatNum(raw)
          return `${row.marker}${row.seriesName} ${text}${unit && text ? ` ${unit}` : ''}`
        })
        return [head, ...lines].join('<br/>')
      },
    },
    yAxis: {
      type: 'value',
      scale: mode !== 'stack',
      axisLabel: { color: MUTED, fontSize: 13, fontFamily: FONT },
      splitLine: { lineStyle: { color: GRID } },
    },
    series: plotted,
  }
}

export function SeriesChart({ mode, series }) {
  const ref = useRef(null)
  const option = useMemo(() => buildOption(mode, series), [mode, series])

  useEffect(() => {
    const el = ref.current
    if (!el || !option) return undefined
    const chart = echarts.init(el)
    chart.setOption(option, true)
    const observer = new ResizeObserver(() => chart.resize())
    observer.observe(el)
    return () => {
      observer.disconnect()
      chart.dispose()
    }
  }, [option])

  if (!option) return null
  return <div ref={ref} className="browser-plot" />
}

export function finitePoints(series, candle) {
  return (series || []).reduce((count, item) => {
    const points = item.points || []
    if (candle) {
      return count + points.filter((point) => point.open != null && point.close != null).length
    }
    return count + points.filter((point) => point.value != null && Number.isFinite(Number(point.value))).length
  }, 0)
}
