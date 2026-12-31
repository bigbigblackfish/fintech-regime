import React, { useEffect, useState } from 'react'
import { apiJson } from './api.js'
import { EChartFigureList } from './echartsFigures.jsx'
import { InvestBoardFull } from './InvestBoardPlus.jsx'

// 2026-12-31：原「投资看板升级板」并入本页（菜单 10→9）：同一端点、同一数据，
// 页内「完整依据 / 紧凑读数」切换；完整依据为默认（信息超集），选择记忆在本地。
const VIEW_KEY = 'invest-board-view'

const CHART_RANK = ['quadrant', 'bars', 'curve', 'line', 'meter']

function primaryFigure(figures) {
  const rows = figures || []
  for (const kind of CHART_RANK) {
    const found = rows.find((fig) => fig.kind === kind)
    if (found) return found
  }
  return null
}

function quoteTone(value) {
  const text = String(value || '').trim()
  if (text.startsWith('+')) return 'up'
  if (text.startsWith('-')) return 'down'
  return ''
}

function SignalCard({ row }) {
  const figures = row.figures || []
  const primary = primaryFigure(figures)
  const meters = figures.filter((fig) => fig.kind === 'meter' && fig !== primary)
  return (
    <article className="term-panel">
      <div className="term-head">
        <span className="k">{row.name}</span>
        <b>{row.value || '—'}</b>
      </div>
      {meters.length > 0 && (
        <div className="term-chips">
          {meters.map((fig) => (
            <span key={fig.title}>{fig.title} {fig.value}</span>
          ))}
        </div>
      )}
      <EChartFigureList figures={primary ? [primary] : []} density="terminal" />
      <p className="term-detail" title={row.detail}>{row.detail}</p>
    </article>
  )
}

const SECTION = {
  macro: '宏观 · 增长、通胀与流动性',
  equity: '股票 · 宽基相对表现',
  bond: '债券 · 国债收益率曲线',
  fx: '汇率 · 美元兑人民币中间价',
  commodity: '商品 · 伦敦金、布伦特、LME铜',
}

function ModuleCard({ title, section, items, figures }) {
  const primary = primaryFigure(figures)
  const beside = primary && (primary.kind === 'line' || primary.kind === 'meter')
  return (
    <article className="term-panel">
      <div className="term-head">
        <span className="k">{section || title}</span>
        {section && title && section !== title ? <span className="muted">{title}</span> : null}
      </div>
      <div className={beside ? 'term-split' : undefined}>
        {items.length === 0 ? <p className="muted">这一模块还没有可计算的数字。</p> : (
          <div className="term-quotes">
            {items.map((item) => (
              <div className="term-quote" key={item.name} title={item.note}>
                <span className="name">{item.name}</span>
                <span className={`val ${quoteTone(item.value)}`}>{item.value}</span>
                <span className="note">{item.note}</span>
              </div>
            ))}
          </div>
        )}
        <EChartFigureList figures={primary ? [primary] : []} density="terminal" />
      </div>
    </article>
  )
}

export function InvestBoard() {
  const [board, setBoard] = useState(null)
  const [err, setErr] = useState('')
  const [view, setView] = useState(() => {
    try { return localStorage.getItem(VIEW_KEY) === 'compact' ? 'compact' : 'full' } catch { return 'full' }
  })

  useEffect(() => {
    let cancelled = false
    apiJson('/feat/api/v1/model/invest-board')
      .then((body) => { if (!cancelled) setBoard(body) })
      .catch((e) => { if (!cancelled) setErr(e.message || '跨资产读数加载失败') })
    return () => { cancelled = true }
  }, [])

  const switchView = (next) => {
    setView(next)
    try { localStorage.setItem(VIEW_KEY, next) } catch { /* 隐私模式等场景忽略 */ }
  }

  const modules = Object.fromEntries((board?.modules || []).map((item) => [item.id, item]))
  const top = ['macro', 'equity', 'bond'].map((id) => modules[id]).filter(Boolean)
  const bottom = ['fx', 'commodity'].map((id) => modules[id]).filter(Boolean)

  return (
    <section className="invest-board">
      <div className="term-banner">
        <h2>跨资产读数</h2>
        <p>
          {view === 'full'
            ? '只展示库内已有数字。每个主题保留图形、读数和完整依据。「市场特征」页单独负责市场状态。'
            : '只展示库内已有数字。「市场特征」页单独负责市场状态。'}
          {board?.refresh ? ` ${board.refresh}` : ''}
          {board?.as_of ? ` 读取日 ${board.as_of}。` : ''}
        </p>
        <div className="invest-view-toggle" role="group" aria-label="看板视图切换">
          <button
            type="button"
            className={`btn secondary${view === 'full' ? ' active' : ''}`}
            aria-pressed={view === 'full'}
            onClick={() => switchView('full')}
          >
            完整依据
          </button>
          <button
            type="button"
            className={`btn secondary${view === 'compact' ? ' active' : ''}`}
            aria-pressed={view === 'compact'}
            onClick={() => switchView('compact')}
          >
            紧凑读数
          </button>
        </div>
      </div>
      {err && <div className="warn">{err}</div>}
      {!board && !err && <p className="muted">正在读取跨资产读数。</p>}
      {board && view === 'full' && <InvestBoardFull board={board} />}
      {board && view === 'compact' && (
        <>
          <div className="term-strip">
            {(board.signals || []).map((row) => <SignalCard key={row.name} row={row} />)}
          </div>
          <div className="term-grid">
            {top.map((mod) => (
              <ModuleCard key={mod.id} title={mod.title} section={SECTION[mod.id]} items={mod.items || []} figures={mod.figures} />
            ))}
          </div>
          <div className="term-grid two">
            {bottom.map((mod) => (
              <ModuleCard key={mod.id} title={mod.title} section={SECTION[mod.id]} items={mod.items || []} figures={mod.figures} />
            ))}
          </div>
          <h3 className="invest-gap-title">文档中有、当前库里没有</h3>
          <table className="grid-table">
            <thead>
              <tr>{['模块', '指标', '原因'].map((h) => <th key={h}>{h}</th>)}</tr>
            </thead>
            <tbody>
              {(board.missing || []).map((row) => (
                <tr key={`${row.module}-${row.name}`}>
                  <td>{row.module}</td>
                  <td>{row.name}</td>
                  <td>{row.reason}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </>
      )}
    </section>
  )
}
