import React, { useEffect, useState } from 'react'
import { describeJobStatus } from './ingestLabels.js'

function elapsedLabel(started, now) {
  if (!started) return ''
  const raw = String(started).trim()
  const hasZone = /[zZ]$|[+-]\d{2}:?\d{2}$/.test(raw)
  const t = Date.parse(hasZone ? raw : `${raw.replace(' ', 'T')}Z`)
  if (!Number.isFinite(t)) return ''
  const mins = Math.max(0, Math.round((now - t) / 60000))
  if (mins < 1) return '不到 1 分钟'
  return `已进行 ${mins} 分钟`
}

function warehousePhase(message) {
  const text = String(message || '')
  const head = text.match(/warehouse equity=(\d+) index=(\d+) batches=(\d+) end=(\d{4}-\d{2}-\d{2})/)
  if (head) {
    return {
      ratio: 0,
      subRatio: null,
      round: `本轮 0/${head[3]} 批`,
      text: `开始补齐：股票 ${head[1]} 只、指数 ${head[2]} 只未到 ${head[4]}，共 ${head[3]} 批`,
    }
  }

  // 旧版日志未带 warehouse i/n，至少把降级分项说清楚。
  const legacyFb = text.match(
    /^fallback\s+(\w+)\s+(\d+)\s+(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})/,
  )
  if (legacyFb) {
    return {
      ratio: null,
      subRatio: null,
      round: '',
      text: `${legacyFb[1]} 逐只降级 · 待补 ${legacyFb[2]} 只 · ${legacyFb[3]} 至 ${legacyFb[4]}（批次序号需重启任务后可见）`,
    }
  }

  const m = text.match(/warehouse\s+(\d+)\/(\d+)(?:\s+(.+))?/)
  if (!m) return null

  const current = Number(m[1])
  const total = Number(m[2])
  const rest = String(m[3] || '').trim()
  const pct = total ? Math.round((current / total) * 100) : 0
  const ratio = total ? current / total : null
  const round = `本轮 ${current}/${total} 批（${pct}%）`

  const fb = rest.match(/fallback\s+(\w+)\s+(\d+)\/(\d+)/)
  if (fb) {
    const done = Number(fb[2])
    const need = Number(fb[3])
    const subPct = need ? Math.round((done / need) * 100) : 0
    const now = (rest.match(/now=(\S+)/) || [])[1]
    const window = (rest.match(/(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})/) || [])
    const bits = [
      `${fb[1]} 逐只降级 ${done}/${need}（${subPct}%）`,
      window[1] ? `${window[1]} 至 ${window[2]}` : '',
      now ? `当前 ${now}` : '',
    ].filter(Boolean)
    return { ratio, subRatio: need ? done / need : null, round, text: bits.join(' · ') }
  }

  const miss = rest.match(/fallback\s+(\w+)\s+miss=(\d+)\s+ok=(\d+)/)
  if (miss) {
    return {
      ratio,
      subRatio: 1,
      round,
      text: `${miss[1]} 降级结束 · 成功 ${miss[3]} · 缺口 ${miss[2]}`,
    }
  }

  const filled = rest.match(/fallback\s+(\w+)\s+filled\s+(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})/)
  if (filled) {
    return {
      ratio,
      subRatio: 1,
      round,
      text: `${filled[1]} 降级已取回 ${filled[2]} 至 ${filled[3]}`,
    }
  }

  const fetch = rest.match(/fetch\s+(\w+)\s+(\d+)\s+(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})/)
  if (fetch) {
    return {
      ratio,
      subRatio: null,
      round,
      text: `${fetch[1]} 批量取 ${fetch[2]} 只 · ${fetch[3]} 至 ${fetch[4]}`,
    }
  }

  const saved = rest.match(/saved\s+source=(\w+)\s+rows=(\d+)/)
  if (saved) {
    return {
      ratio,
      subRatio: 1,
      round,
      text: `已落盘 ${saved[1]} ${Number(saved[2]).toLocaleString('zh-CN')} 行`,
    }
  }

  if (/\bskip\b/.test(rest)) {
    return { ratio, subRatio: 1, round, text: '本批磁盘已齐，跳过' }
  }

  if (/\bgap\b/.test(rest)) {
    const n = (rest.match(/gap(?:-all)?\s+(\d+)/) || [])[1]
    return {
      ratio,
      subRatio: 1,
      round,
      text: n ? `本批仍缺 ${n} 只` : '本批仍有缺口',
    }
  }

  const batch = rest.match(
    /^(EQUITY_WAREHOUSE|INDEX_WAREHOUSE)\s+(?:股票|指数)\s+(\d+)\s+(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})/,
  ) || rest.match(
    /^(EQUITY_WAREHOUSE|INDEX_WAREHOUSE)\s+(\d+)\s+(\d{4}-\d{2}-\d{2})\.\.(\d{4}-\d{2}-\d{2})/,
  )
  if (batch) {
    const kind = batch[1].startsWith('INDEX') ? '指数日线' : '股票日线'
    return {
      ratio,
      subRatio: null,
      round,
      text: `${kind} 第 ${current}/${total} 批 · 本批 ${batch[2]} 只 · ${batch[3]} 至 ${batch[4]}`,
    }
  }

  return {
    ratio,
    subRatio: null,
    round,
    text: rest.slice(0, 120) || round,
  }
}

function failureReason(message) {
  const text = String(message || '')
  const runtime = (text.match(/RuntimeError: ([^\n]+)/) || [])[1] || ''
  const uncovered = runtime.match(/未铺到 (\d{4}-\d{2}-\d{2})/)
  if (uncovered) {
    const list = (runtime.match(/缺代码 \[([^\]]*)\]/) || [])[1] || ''
    const count = list.split(',').map((s) => s.trim()).filter(Boolean).length
    return count
      ? `行情未铺到 ${uncovered[1]}，缺 ${count} 只代码，该批未入库`
      : `行情未铺到 ${uncovered[1]}，该批未入库`
  }
  if (runtime) return runtime.slice(0, 160)
  const covered = text.split('|').map((s) => s.trim()).find((s) => s.includes('已覆盖最近收盘日'))
  if (covered) return covered
  const line = text.split('\n').map((s) => s.trim()).filter(Boolean).pop()
  if (!line || line.startsWith('File ') || line.startsWith('Traceback')) return ''
  return line.slice(0, 160)
}

export function RunProgress({ run }) {
  const [now, setNow] = useState(() => Date.now())
  const done = run.status === 'SUCCEEDED' || run.status === 'FAILED' || run.status === 'CANCELLED'
  const running = run.status === 'RUNNING' || run.status === 'QUEUED'

  useEffect(() => {
    if (!running) return undefined
    const id = window.setInterval(() => setNow(Date.now()), 15000)
    return () => window.clearInterval(id)
  }, [running])

  const label = describeJobStatus(run.status)
  const warehouse = warehousePhase(run.message)
  const phase = running && run.message && !String(run.message).includes('Traceback')
    ? (warehouse?.text || String(run.message).slice(0, 160))
    : ''
  const detail = run.status === 'FAILED' || run.status === 'SUCCEEDED'
    ? failureReason(run.message)
    : ''
  const elapsed = running ? elapsedLabel(run.started_at, now) : ''
  const measured = running && warehouse?.ratio != null
  const subMeasured = running && warehouse?.subRatio != null
  const headline = [label, elapsed, warehouse?.round].filter(Boolean).join(' · ')
  const subline = phase || detail

  return (
    <div className="sched-progress" role="status" aria-live="polite">
      <div className="sched-progress-track" title="本轮批次进度（取数落盘；库内覆盖数要等写入后才变）">
        <div
          className={`sched-progress-bar${running && !measured ? ' is-running' : ''}${measured ? ' is-measured' : ''}${run.status === 'FAILED' ? ' is-fail' : ''}${done && run.status !== 'FAILED' ? ' is-done' : ''}`}
          style={measured ? { width: `${Math.round(warehouse.ratio * 100)}%` } : undefined}
        />
      </div>
      {subMeasured ? (
        <div className="sched-progress-track is-sub" title="当前批次内降级进度">
          <div
            className="sched-progress-bar is-measured is-sub"
            style={{ width: `${Math.round(warehouse.subRatio * 100)}%` }}
          />
        </div>
      ) : null}
      <div className="sched-progress-copy">
        <span className="sched-progress-head" title={run.message || undefined}>{headline}</span>
        {subline ? (
          <span className="sched-progress-detail" title={run.message || undefined}>{subline}</span>
        ) : null}
        {running && measured ? (
          <span className="sched-progress-hint">库内「落后 x/总数」要等本轮写入后才刷新</span>
        ) : null}
      </div>
    </div>
  )
}
