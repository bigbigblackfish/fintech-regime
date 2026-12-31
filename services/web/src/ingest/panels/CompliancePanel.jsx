import React from 'react'
import { PanelShell } from './PanelShell.jsx'

const CLS = { PUBLIC: 'tag-pub', INTERNAL: 'tag-int', RESTRICTED: 'tag-res' }
const CLASS_LABEL = { PUBLIC: '公开', INTERNAL: '内部', RESTRICTED: '受限' }

export function CompliancePanel({ bars, policies, audit, disclosure, onExport }) {
  return (
    <PanelShell
      title="合规与审计"
      lead="演示数据如何分级、谁能导出、操作如何留痕。下方样例展示「收盘价在何时对系统可见」，体现时点正确性。"
      actions={(
        <button type="button" className="btn" onClick={onExport}>按当前角色试导出</button>
      )}
    >
      <h3 className="ingest-section-title">时点样例（600519.SH）</h3>
      <div className="ingest-table-plain">
        <table className="grid-table">
          <thead>
            <tr>
              {['标的', '交易日', '收盘价', '可得时刻', '数据分级'].map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {bars.length === 0
              ? <tr><td colSpan={5}>暂无数据</td></tr>
              : bars.map((b, i) => (
                <tr key={i}>
                  <td>{b.symbol}</td>
                  <td>{b.trade_date}</td>
                  <td>{b.close}</td>
                  <td className="mono">{b.available_at}</td>
                  <td><span className={CLS[b.data_class] || ''}>{CLASS_LABEL[b.data_class] || b.data_class}</span></td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>

      <h3 className="ingest-section-title">合规策略</h3>
      <div className="ingest-table-plain">
        <table className="grid-table">
          <thead>
            <tr>
              {['字段', '分级', '可导出', '可再分发', '依据'].map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {policies.map((p, i) => (
              <tr key={i}>
                <td className="mono">{p.field}</td>
                <td>{p.data_class}</td>
                <td>{p.export_allowed ? '是' : '否'}</td>
                <td>{p.redistribution_allowed ? '是' : '否'}</td>
                <td>{p.rationale}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>

      <p className="muted ingest-footnote">角色来自登录令牌。分析师可导出内部字段；实习生会被拒绝。可退出后换账号验证。</p>

      {disclosure && (
        <>
          {disclosure.boundaries && (
            <>
              <h3 className="ingest-section-title">使用边界</h3>
              <ul className="job-list">
                {disclosure.boundaries.map((b, i) => <li key={i}>{b}</li>)}
              </ul>
            </>
          )}
          <h3 className="ingest-section-title">导出结果</h3>
          <pre className="dump">{JSON.stringify(disclosure, null, 2)}</pre>
        </>
      )}

      <h3 className="ingest-section-title">审计轨迹</h3>
      {audit.length === 0
        ? <p className="muted">暂无记录。试导出后将产生留痕。</p>
        : (
          <ul className="job-list ingest-job-list">
            {audit.map((a, i) => (
              <li key={i}>{a.occurred_at}　{a.actor}　{a.action}　→ {a.result}</li>
            ))}
          </ul>
        )}
    </PanelShell>
  )
}
