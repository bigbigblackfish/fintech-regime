import React from 'react'
import { ASSET_CLASS_LABEL } from '../ingestLabels.js'
import { PanelShell } from './PanelShell.jsx'

export function CrossassetDataPanel({ ingest, onRefresh }) {
  return (
    <PanelShell
      title="多资产 · 入库快照"
      lead="查看债券、商品、汇率代表指标是否已写入时序库。「在清单」为否表示历史数据仍在库内，但当前配置已移除该指标。"
      actions={(
        <button type="button" className="btn secondary" onClick={onRefresh}>刷新快照</button>
      )}
    >
      <div className="ingest-table-plain">
        <table className="grid-table">
          <thead>
            <tr>
              {['类别', '指标', '最新日期', '最新值', '单位', '行数', '在清单'].map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {ingest.series.length === 0
              ? (
                <tr>
                  <td colSpan={7}>尚未入库。请先在「多资产 · 清单」保存配置，再执行全历史回补或等待计划任务。</td>
                </tr>
              )
              : ingest.series.map((s) => (
                <tr key={s.symbol}>
                  <td>{ASSET_CLASS_LABEL[s.asset_type] || s.asset_type}</td>
                  <td title={s.selection_reason || ''}>{s.name}</td>
                  <td>{s.latest_date}</td>
                  <td>{s.latest_close}</td>
                  <td>{s.unit}</td>
                  <td>{s.row_count}</td>
                  <td>{s.in_config ? '是' : '否（历史残留）'}</td>
                </tr>
              ))}
          </tbody>
        </table>
      </div>

      {ingest.recent.length > 0 && (
        <>
          <h3 className="ingest-section-title">近期交易日点位</h3>
          <div className="ingest-table-plain">
            <table className="grid-table">
              <thead>
                <tr>
                  {['类别', '指标', '交易日', '数值'].map((h) => (
                    <th key={h}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {ingest.recent.map((r, i) => (
                  <tr key={i}>
                    <td>{ASSET_CLASS_LABEL[r.asset_type] || r.asset_type}</td>
                    <td>{r.name}</td>
                    <td>{r.trade_date}</td>
                    <td>{r.close}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        </>
      )}
    </PanelShell>
  )
}
