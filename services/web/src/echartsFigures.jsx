import React, { useEffect, useMemo, useRef } from 'react'
import * as echarts from 'echarts/core'
import { BarChart, CustomChart, GaugeChart, LineChart } from 'echarts/charts'
import { GridComponent, MarkLineComponent, MarkPointComponent, TitleComponent, TooltipComponent } from 'echarts/components'
import { CanvasRenderer } from 'echarts/renderers'

echarts.use([
  BarChart,
  CustomChart,
  GaugeChart,
  LineChart,
  GridComponent,
  MarkLineComponent,
  MarkPointComponent,
  TitleComponent,
  TooltipComponent,
  CanvasRenderer,
])

const UP = '#d32029'
const DOWN = '#109868'
const NAVY = '#1f4e92'
const GOLD = '#b8860b'
const INK = '#1a2744'
const MUTED = '#6a7a96'
const GRID = '#e3ebf5'
const FONT = 'PingFang SC, Microsoft YaHei, sans-serif'

const QUADS = [
  { name: '复苏', hint: '增长走高，通胀走低', x: 0, y: 1, color: '#1f4e92' },
  { name: '过热', hint: '增长走高，通胀走高', x: 1, y: 1, color: '#d32029' },
  { name: '衰退', hint: '增长走低，通胀走低', x: 0, y: 0, color: '#5c6b82' },
  { name: '滞胀', hint: '增长走低，通胀走高', x: 1, y: 0, color: '#b8860b' },
]

function finite(value) {
  const num = Number(value)
  return Number.isFinite(num) ? num : null
}

function tooltip() {
  return {
    backgroundColor: '#1a2744',
    borderWidth: 0,
    textStyle: { color: '#ffffff', fontSize: 13, fontFamily: FONT },
  }
}

function titleOf(text, subtext) {
  return {
    text,
    subtext: subtext || '',
    left: 0,
    top: 0,
    itemGap: 2,
    textStyle: { fontSize: 13, fontWeight: 500, color: MUTED, fontFamily: FONT },
    subtextStyle: { fontSize: 13, color: GOLD, fontFamily: FONT },
  }
}

function lineOption(fig, dense) {
  const points = (fig.points || []).map(finite).filter((num) => num != null)
  if (points.length < 2) return null
  const last = points.length - 1
  const guide = finite(fig.guide)
  return {
    animationDuration: 400,
    title: dense ? { show: false } : titleOf(fig.title),
    tooltip: { ...tooltip(), trigger: 'axis' },
    grid: dense
      ? { left: 36, right: 8, top: 8, bottom: 14 }
      : { left: 52, right: 16, top: 36, bottom: 18 },
    xAxis: { type: 'category', show: false, data: points.map((_, index) => index + 1) },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: { color: MUTED, fontSize: 13, fontFamily: FONT },
      splitLine: { lineStyle: { color: GRID } },
    },
    series: [{
      type: 'line',
      name: fig.title,
      data: points,
      symbol: 'none',
      smooth: 0.2,
      lineStyle: { width: 2, color: NAVY },
      areaStyle: {
        color: new echarts.graphic.LinearGradient(0, 0, 0, 1, [
          { offset: 0, color: 'rgba(31, 78, 146, 0.28)' },
          { offset: 1, color: 'rgba(31, 78, 146, 0.02)' },
        ]),
      },
      markPoint: {
        symbol: 'circle',
        symbolSize: dense ? 6 : 8,
        itemStyle: { color: NAVY },
        label: { show: !dense, position: 'top', color: INK, fontSize: 13, fontFamily: FONT },
        data: [{ coord: [last, points[last]], value: points[last] }],
      },
      markLine: guide == null ? undefined : {
        symbol: 'none',
        silent: true,
        lineStyle: { color: GOLD, type: 'dashed' },
        label: { color: GOLD, fontSize: 13, formatter: '参考' },
        data: [{ yAxis: guide }],
      },
    }],
  }
}

function barsOption(fig, dense) {
  const rows = (fig.bars || [])
    .map((bar) => ({ name: bar.name, value: finite(bar.value) }))
    .filter((bar) => bar.value != null)
  if (!rows.length) return null
  const unit = fig.unit || ''
  return {
    animationDuration: 400,
    title: dense ? { show: false } : titleOf(fig.title, unit === '%' ? '红为涨，绿为跌' : ''),
    tooltip: { ...tooltip(), trigger: 'axis', axisPointer: { type: 'shadow' } },
    grid: {
      left: 4,
      right: dense ? 52 : 64,
      top: dense ? 6 : (unit === '%' ? 46 : 32),
      bottom: 4,
      containLabel: true,
    },
    xAxis: {
      type: 'value',
      axisLabel: { color: MUTED, fontSize: 13, fontFamily: FONT, formatter: (value) => `${value}${unit}` },
      splitLine: { lineStyle: { color: GRID } },
    },
    yAxis: {
      type: 'category',
      inverse: true,
      data: rows.map((row) => row.name),
      axisTick: { show: false },
      axisLine: { show: false },
      axisLabel: { color: INK, fontSize: 13, fontFamily: FONT },
    },
    series: [{
      type: 'bar',
      barWidth: dense ? 8 : 10,
      data: rows.map((row) => ({
        value: row.value,
        itemStyle: {
          color: row.value >= 0 ? UP : DOWN,
          borderRadius: row.value >= 0 ? [0, 3, 3, 0] : [3, 0, 0, 3],
        },
        label: {
          show: !dense,
          position: row.value >= 0 ? 'right' : 'insideRight',
          distance: 6,
          color: row.value >= 0 ? INK : '#ffffff',
          fontSize: 13,
          fontFamily: FONT,
          formatter: `${row.value > 0 ? '+' : ''}${row.value}${unit}`,
        },
      })),
      markLine: {
        symbol: 'none',
        silent: true,
        lineStyle: { color: '#c5d0e0' },
        label: { show: false },
        data: [{ xAxis: 0 }],
      },
    }],
  }
}

function curveOption(fig, dense) {
  const rows = (fig.points || [])
    .map((point) => ({ name: point.name, value: finite(point.value) }))
    .filter((point) => point.value != null)
  if (rows.length < 2) return null
  return {
    animationDuration: 400,
    title: dense ? { show: false } : titleOf(fig.title),
    tooltip: tooltip(),
    grid: dense
      ? { left: 40, right: 8, top: 12, bottom: 20 }
      : { left: 48, right: 16, top: 48, bottom: 28 },
    xAxis: {
      type: 'category',
      data: rows.map((row) => row.name),
      axisTick: { show: false },
      axisLine: { lineStyle: { color: GRID } },
      axisLabel: { color: MUTED, fontSize: 13, fontFamily: FONT },
    },
    yAxis: {
      type: 'value',
      scale: true,
      axisLabel: { color: MUTED, fontSize: 13, fontFamily: FONT },
      splitLine: { lineStyle: { color: GRID } },
    },
    series: [{
      type: 'line',
      data: rows.map((row) => row.value),
      smooth: 0.15,
      symbol: 'circle',
      symbolSize: 8,
      lineStyle: { width: 2, color: NAVY },
      itemStyle: { color: GOLD, borderColor: NAVY, borderWidth: 2 },
      label: { show: true, position: 'top', color: INK, fontSize: 13, fontFamily: FONT },
    }],
  }
}

function meterOption(fig, dense) {
  const value = finite(fig.value)
  if (value == null) return null
  const min = finite(fig.min) ?? 0
  const max = finite(fig.max) ?? 100
  const mark = finite(fig.mark)
  const span = max - min || 1
  const axisColor = []
  if (mark != null && mark > min && mark < max) {
    axisColor.push([(mark - min) / span, '#d5deee'], [1, NAVY])
  } else {
    axisColor.push([1, NAVY])
  }
  return {
    animationDuration: 400,
    series: [{
      type: 'gauge',
      min,
      max,
      startAngle: 200,
      endAngle: -20,
      radius: dense ? '86%' : '92%',
      center: ['50%', dense ? '64%' : '58%'],
      progress: { show: true, width: 12, itemStyle: { color: NAVY } },
      axisLine: { lineStyle: { width: 12, color: axisColor } },
      pointer: { length: '58%', width: 4, itemStyle: { color: INK } },
      axisTick: { show: !dense, distance: 2, length: 4, lineStyle: { color: '#9aabc4' } },
      splitLine: { distance: 2, length: dense ? 6 : 8, lineStyle: { color: MUTED } },
      axisLabel: { show: !dense, distance: 12, color: MUTED, fontSize: 13, fontFamily: FONT },
      anchor: { show: true, showAbove: true, size: dense ? 6 : 8, itemStyle: { color: INK } },
      title: { show: !dense, offsetCenter: [0, '78%'], fontSize: 13, color: MUTED, fontFamily: FONT },
      detail: {
        valueAnimation: true,
        offsetCenter: [0, dense ? '34%' : '48%'],
        fontSize: dense ? 14 : 18,
        fontWeight: 650,
        color: NAVY,
        fontFamily: FONT,
        formatter: (raw) => String(raw),
      },
      data: [{ value, name: fig.title || '' }],
    }],
  }
}

function quadrantOption(fig, dense) {
  const active = fig.cell
  return {
    animationDuration: 400,
    title: dense ? { show: false } : titleOf(fig.title || '美林时钟', active || ''),
    tooltip: { ...tooltip(), trigger: 'item' },
    grid: dense
      ? { left: 58, right: 6, top: 4, bottom: 20 }
      : { left: 64, right: 12, top: 46, bottom: 28 },
    xAxis: {
      type: 'category',
      data: ['通胀走低', '通胀走高'],
      axisTick: { show: false },
      axisLine: { show: false },
      axisLabel: { color: MUTED, fontSize: 13, fontFamily: FONT },
    },
    yAxis: {
      type: 'category',
      data: ['增长走低', '增长走高'],
      axisTick: { show: false },
      axisLine: { show: false },
      axisLabel: { color: MUTED, fontSize: 13, fontFamily: FONT },
    },
    series: [{
      type: 'custom',
      coordinateSystem: 'cartesian2d',
      renderItem(params, api) {
        const cell = QUADS[params.dataIndex]
        const on = cell.name === active
        const point = api.coord([cell.x, cell.y])
        const size = api.size([1, 1])
        const width = size[0] - 8
        const height = size[1] - 8
        return {
          type: 'group',
          children: [
            {
              type: 'rect',
              shape: { x: point[0] - width / 2, y: point[1] - height / 2, width, height, r: 2 },
              style: { fill: on ? cell.color : '#f4f7fb', stroke: cell.color, lineWidth: on ? 0 : 1 },
            },
            {
              type: 'text',
              style: {
                x: point[0],
                y: point[1],
                text: dense ? cell.name : `${cell.name}\n${cell.hint}`,
                fill: on ? '#ffffff' : INK,
                align: 'center',
                verticalAlign: 'middle',
                fontSize: 13,
                fontWeight: dense ? 650 : 400,
                lineHeight: 16,
                fontFamily: FONT,
              },
            },
          ],
        }
      },
      data: QUADS.map((cell) => ({ value: [cell.x, cell.y], name: `${cell.name}：${cell.hint}` })),
    }],
  }
}

function buildOption(fig, dense) {
  if (fig.kind === 'line') return lineOption(fig, dense)
  if (fig.kind === 'bars') return barsOption(fig, dense)
  if (fig.kind === 'curve') return curveOption(fig, dense)
  if (fig.kind === 'meter') return meterOption(fig, dense)
  if (fig.kind === 'quadrant') return quadrantOption(fig, dense)
  return null
}

function paneHeight(fig, density) {
  if (density === 'comfort') {
    if (fig.kind === 'bars') return Math.max(210, ((fig.bars || []).length * 36) + 72)
    if (fig.kind === 'quadrant') return 268
    if (fig.kind === 'curve') return 240
    if (fig.kind === 'meter') return 210
    return 200
  }
  const dense = density === 'terminal'
  if (!dense) {
    if (fig.kind === 'bars') return Math.max(148, ((fig.bars || []).length * 28) + 56)
    if (fig.kind === 'quadrant') return 220
    if (fig.kind === 'curve') return 188
    return 176
  }
  if (fig.kind === 'bars') return Math.max(78, ((fig.bars || []).length * 18) + 22)
  if (fig.kind === 'quadrant') return 132
  if (fig.kind === 'curve') return 112
  if (fig.kind === 'meter') return 108
  return 84
}

function EChartPane({ option, height, label, caption }) {
  const ref = useRef(null)
  const chartRef = useRef(null)

  useEffect(() => {
    const chart = echarts.init(ref.current, null, { renderer: 'canvas' })
    chartRef.current = chart
    const observer = new ResizeObserver(() => chart.resize())
    observer.observe(ref.current)
    return () => {
      observer.disconnect()
      chart.dispose()
      chartRef.current = null
    }
  }, [])

  useEffect(() => {
    try {
      chartRef.current?.setOption(option, true)
    } catch (err) {
      console.error(err)
    }
  }, [option])

  return (
    <figure className="echart-pane">
      <div ref={ref} className="echart-canvas" style={{ height }} role="img" aria-label={label} />
      {caption ? <p className="viz-note">{caption}</p> : null}
    </figure>
  )
}

function EChartFigure({ fig, density }) {
  const compact = density === 'terminal'
  const option = useMemo(() => buildOption(fig, compact), [fig, compact])
  if (!option) return null
  return (
    <EChartPane
      option={option}
      height={paneHeight(fig, density)}
      label={fig.title || fig.kind}
      caption={compact ? '' : fig.caption}
    />
  )
}

export function EChartFigureList({ figures, density }) {
  const rows = (figures || []).filter(Boolean)
  if (!rows.length) return null
  const compact = density === 'terminal'
  return (
    <div className={compact ? 'term-charts' : 'viz-row'}>
      {rows.map((fig) => (
        <EChartFigure key={`${fig.kind}-${fig.title}`} fig={fig} density={density} />
      ))}
    </div>
  )
}
