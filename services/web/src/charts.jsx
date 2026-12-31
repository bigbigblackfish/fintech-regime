import React from 'react'

const NAVY = '#274da6'
const NAVY_DEEP = '#1c3d86'
const GREEN = '#0d7a56'
const RED = '#7c180e'
const AMBER = '#8a5a10'
const TRACK = '#e7eef9'
const ZERO = '#d5deee'

function finite(value) {
  const num = Number(value)
  return Number.isFinite(num) ? num : null
}

export function FigureList({ figures }) {
  const rows = (figures || []).filter(Boolean)
  if (!rows.length) return null
  return (
    <div className="viz-row">
      {rows.map((fig) => <Figure key={`${fig.kind}-${fig.title}`} fig={fig} />)}
    </div>
  )
}

function Figure({ fig }) {
  if (fig.kind === 'line') return <LineChart {...fig} />
  if (fig.kind === 'meter') return <Meter {...fig} />
  if (fig.kind === 'bars') return <BarChart {...fig} />
  if (fig.kind === 'curve') return <YieldCurve {...fig} />
  if (fig.kind === 'quadrant') return <Quadrant {...fig} />
  if (fig.kind === 'strip') return <StateStrip {...fig} />
  if (fig.kind === 'share') return <ShareBar {...fig} />
  return null
}

export function LineChart({ title, points, guide, caption }) {
  const nums = (points || []).map(finite).filter((num) => num != null)
  if (nums.length < 2) return null
  const guideNum = finite(guide)
  const low = Math.min(...nums, guideNum ?? Infinity)
  const high = Math.max(...nums, guideNum ?? -Infinity)
  const span = high - low || 1
  const w = 280
  const h = 96
  const pad = 8
  const xy = nums.map((num, index) => {
    const x = pad + (index / (nums.length - 1)) * (w - pad * 2)
    const y = pad + (1 - (num - low) / span) * (h - pad * 2)
    return [x, y]
  })
  const guideY = guideNum == null ? null : pad + (1 - (guideNum - low) / span) * (h - pad * 2)
  const last = xy[xy.length - 1]
  return (
    <figure className="viz">
      <figcaption>{title}<strong>{nums[nums.length - 1]}</strong></figcaption>
      <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={title}>
        {guideY != null && <line x1={pad} x2={w - pad} y1={guideY} y2={guideY} stroke={AMBER} strokeDasharray="3 3" />}
        <polyline fill="none" stroke={NAVY} strokeWidth="2" points={xy.map((pair) => pair.join(',')).join(' ')} />
        <circle cx={last[0]} cy={last[1]} r="3.5" fill={NAVY_DEEP} />
      </svg>
      {caption && <p className="viz-note">{caption}</p>}
    </figure>
  )
}

export function Meter({ title, value, min = 0, max = 100, mark, caption }) {
  const num = finite(value)
  if (num == null) return null
  const markNum = finite(mark)
  const lo = Math.min(min, num, markNum ?? num)
  const hi = Math.max(max, num, markNum ?? num)
  const span = hi - lo || 1
  const at = (raw) => ((raw - lo) / span) * 240
  return (
    <figure className="viz">
      <figcaption>{title}<strong>{num}</strong></figcaption>
      <svg viewBox="0 0 240 40" role="img" aria-label={title}>
        <rect x="0" y="16" width="240" height="8" fill={TRACK} />
        {lo < 0 && hi > 0 && <line x1={at(0)} x2={at(0)} y1="10" y2="30" stroke={ZERO} />}
        <rect
          x={Math.min(lo < 0 && hi > 0 ? at(0) : 0, at(num))}
          y="16"
          width={Math.abs(at(num) - (lo < 0 && hi > 0 ? at(0) : 0))}
          height="8"
          fill={num < 0 ? RED : NAVY}
        />
        {markNum != null && <line x1={at(markNum)} x2={at(markNum)} y1="8" y2="32" stroke={AMBER} strokeWidth="1.5" />}
        <circle cx={at(num)} cy="20" r="5" fill={NAVY_DEEP} />
      </svg>
      {caption && <p className="viz-note">{caption}</p>}
    </figure>
  )
}

export function BarChart({ title, unit = '', bars, caption }) {
  const rows = (bars || []).map((bar) => ({ name: bar.name, value: finite(bar.value) })).filter((bar) => bar.value != null)
  if (!rows.length) return null
  const maxAbs = Math.max(...rows.map((bar) => Math.abs(bar.value)), 0.01)
  return (
    <figure className="viz">
      <figcaption>{title}</figcaption>
      <ul className="viz-bars">
        {rows.map((bar) => {
          const width = (Math.abs(bar.value) / maxAbs) * 50
          const positive = bar.value >= 0
          return (
            <li key={bar.name}>
              <span className="viz-bar-name">{bar.name}</span>
              <span className="viz-bar-track">
                <i style={{
                  width: `${width}%`,
                  marginLeft: positive ? '50%' : `${50 - width}%`,
                  background: positive ? GREEN : RED,
                }}
                />
              </span>
              <span className="viz-bar-val">{bar.value > 0 ? '+' : ''}{bar.value}{unit}</span>
            </li>
          )
        })}
      </ul>
      {caption && <p className="viz-note">{caption}</p>}
    </figure>
  )
}

export function YieldCurve({ title, points, caption }) {
  const rows = (points || []).map((point) => ({ name: point.name, value: finite(point.value) })).filter((point) => point.value != null)
  if (rows.length < 2) return null
  const low = Math.min(...rows.map((point) => point.value))
  const high = Math.max(...rows.map((point) => point.value))
  const span = high - low || 0.2
  const w = 280
  const h = 110
  const xy = rows.map((point, index) => {
    const x = 28 + (index / (rows.length - 1)) * (w - 56)
    const y = 16 + (1 - (point.value - low) / span) * (h - 42)
    return { ...point, x, y }
  })
  return (
    <figure className="viz">
      <figcaption>{title}</figcaption>
      <svg viewBox={`0 0 ${w} ${h}`} role="img" aria-label={title}>
        <polyline fill="none" stroke={NAVY} strokeWidth="2" points={xy.map((point) => `${point.x},${point.y}`).join(' ')} />
        {xy.map((point) => (
          <g key={point.name}>
            <circle cx={point.x} cy={point.y} r="4" fill={NAVY_DEEP} />
            <text x={point.x} y={h - 8} textAnchor="middle" fill="#3d4e6e" fontSize="13">{point.name}</text>
            <text x={point.x} y={point.y - 8} textAnchor="middle" fill={NAVY_DEEP} fontSize="13">{point.value}</text>
          </g>
        ))}
      </svg>
      {caption && <p className="viz-note">{caption}</p>}
    </figure>
  )
}

const QUADRANTS = [
  { name: '复苏', hint: '增长走高，通胀走低' },
  { name: '过热', hint: '增长走高，通胀走高' },
  { name: '衰退', hint: '增长走低，通胀走低' },
  { name: '滞胀', hint: '增长走低，通胀走高' },
]

export function Quadrant({ title, cell, caption }) {
  return (
    <figure className="viz">
      <figcaption>{title || '美林时钟'}<strong>{cell || '—'}</strong></figcaption>
      <div className="viz-quad" role="img" aria-label={`${title || '美林时钟'} ${cell || ''}`}>
        {QUADRANTS.map((item) => (
          <div key={item.name} className={item.name === cell ? 'on' : ''}>
            <b>{item.name}</b>
            <small>{item.hint}</small>
          </div>
        ))}
      </div>
      {caption && <p className="viz-note">{caption}</p>}
    </figure>
  )
}

const STRIP_COLOR = { BULL: GREEN, BEAR: RED, RANGE: AMBER }

export function StateStrip({ title, states, caption }) {
  const rows = states || []
  if (!rows.length) return null
  return (
    <figure className="viz">
      <figcaption>{title}</figcaption>
      <div className="viz-strip" role="img" aria-label={title}>
        {rows.map((state, index) => (
          <i key={`${state}-${index}`} style={{ background: STRIP_COLOR[state] || TRACK }} />
        ))}
      </div>
      {caption && <p className="viz-note">{caption}</p>}
    </figure>
  )
}

export function ShareBar({ title, parts, caption }) {
  const rows = (parts || []).filter((part) => part.count > 0)
  const total = rows.reduce((sum, part) => sum + part.count, 0)
  if (!total) return null
  return (
    <figure className="viz">
      <figcaption>{title}</figcaption>
      <div className="viz-share" role="img" aria-label={title}>
        {rows.map((part) => (
          <div key={part.name} style={{ width: `${(part.count / total) * 100}%`, background: part.color }}>
            {part.count / total >= 0.14 ? `${part.name} ${part.count}` : ''}
          </div>
        ))}
      </div>
      {caption && <p className="viz-note">{caption}</p>}
    </figure>
  )
}
