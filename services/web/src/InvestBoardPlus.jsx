// 2026-12-31：原「投资看板升级板」独立页并入投资看板（菜单 10→9）。
// 本文件改为纯展示组件 InvestBoardFull：接收 board，不再自取数、不再自带页头；
// 由 InvestBoard 的「完整依据 / 紧凑读数」视图切换渲染。
import React from 'react'
import { EChartFigureList } from './echartsFigures.jsx'

const SECTION = {
  macro: '宏观 · 增长、通胀与流动性',
  equity: '股票 · 宽基相对表现',
  bond: '债券 · 国债收益率曲线',
  fx: '汇率 · 美元兑人民币中间价',
  commodity: '商品 · 伦敦金、布伦特、LME铜',
}

function quoteTone(value) {
  const text = String(value || '').trim()
  if (text.startsWith('+')) return 'up'
  if (text.startsWith('-')) return 'down'
  return ''
}

function SignalCard({ row }) {
  return (
    <article className="plus-card">
      <div className="plus-k">{row.name}</div>
      <div className="plus-hero">{row.value || '—'}</div>
      <EChartFigureList figures={row.figures} density="comfort" />
      {row.detail ? <p className="plus-basis">{row.detail}</p> : null}
    </article>
  )
}

function ModuleCard({ mod }) {
  const items = mod.items || []
  return (
    <article className="plus-card">
      <h3>{SECTION[mod.id] || mod.title}</h3>
      {items.length === 0 ? <p className="muted">这一模块还没有可计算的数字。</p> : (
        <div className="plus-metrics">
          {items.map((item) => (
            <div className="plus-metric" key={item.name}>
              <div className="plus-metric-name">{item.name}</div>
              <div className={`plus-metric-value ${quoteTone(item.value)}`}>{item.value}</div>
              <p className="plus-metric-note">{item.note}</p>
            </div>
          ))}
        </div>
      )}
      <EChartFigureList figures={mod.figures} density="comfort" />
    </article>
  )
}

export function InvestBoardFull({ board }) {
  const modules = Object.fromEntries((board?.modules || []).map((item) => [item.id, item]))
  const top = ['macro'].map((id) => modules[id]).filter(Boolean)
  const mid = ['equity', 'bond'].map((id) => modules[id]).filter(Boolean)
  const bottom = ['fx', 'commodity'].map((id) => modules[id]).filter(Boolean)

  return (
    <section className="invest-plus">
      <div className="plus-sig">
        {(board.signals || []).map((row) => <SignalCard key={row.name} row={row} />)}
      </div>
      {top.map((mod) => <ModuleCard key={mod.id} mod={mod} />)}
      <div className="plus-pair">
        {mid.map((mod) => <ModuleCard key={mod.id} mod={mod} />)}
      </div>
      <div className="plus-pair">
        {bottom.map((mod) => <ModuleCard key={mod.id} mod={mod} />)}
      </div>
      <article className="plus-card">
        <h3>文档中有、当前库里没有</h3>
        <p className="plus-lead">{board.refresh}</p>
        <table className="grid-table plus-gap">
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
      </article>
    </section>
  )
}
