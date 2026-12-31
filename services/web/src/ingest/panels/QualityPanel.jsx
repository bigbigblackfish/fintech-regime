import React from 'react'
import { PanelShell } from './PanelShell.jsx'

export function QualityPanel({ qualityReport, qualityMsg, onLoad, onDownload }) {
  return (
    <PanelShell
      title="质量监控报告"
      lead="按 ClickHouse 中最新质量探针即时生成报告，覆盖完整性、时效、股票池覆盖等维度；数字均来自真实探针，非写死模板。"
      actions={(
        <>
          <button type="button" className="btn" onClick={onLoad}>生成报告</button>
          <button type="button" className="btn secondary" onClick={onDownload}>下载 Markdown</button>
        </>
      )}
    >
      {qualityMsg && <div className="ingest-toast" role="status">{qualityMsg}</div>}

      {!qualityReport && !qualityMsg && (
        <div className="ingest-empty">
          <p>尚未生成报告</p>
          <p className="muted">生成后本屏展示维度汇总与越界项；明细表可在下方滚动查看。</p>
        </div>
      )}

      {qualityReport && (
        <>
          <p className="ingest-highlight">
            {qualityReport.title} · 探针 {qualityReport.probe_checked_at || '无'}
            · 指标 {qualityReport.summary.metrics} 项，越界 {qualityReport.summary.breached} 项
          </p>

          <div className="ingest-table-plain">
            <table className="grid-table">
              <thead>
                <tr>
                  {['维度', '指标数', '越界', '赛题要求'].map((h) => (
                    <th key={h}>{h}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {qualityReport.dimensions.filter((d) => d.total > 0).map((d) => (
                  <tr key={d.dimension}>
                    <td>{d.dimension}</td>
                    <td>{d.total}</td>
                    <td>{d.breached}</td>
                    <td>{qualityReport.required_dimensions.some((x) => x.name === d.dimension) ? '是' : '扩展'}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <h3 className="ingest-section-title">MCP 链路健康</h3>
          {!qualityReport.mcp_health?.available ? (
            <p className="muted">尚未探测。每周自动探测一次（initialize 握手），也可在调度计划手动触发。</p>
          ) : (
            <div className="ingest-table-plain">
              <table className="grid-table">
                <thead>
                  <tr>
                    {['MCP 源', '等级', '成功率', 'p90 延迟', '样本', '最近状态', '最近探测', '最近异常'].map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {qualityReport.mcp_health.servers.map((s) => (
                    <tr key={s.server_key}>
                      <td className="mono">{s.server_key}</td>
                      <td>{`等级 ${s.grade}`}</td>
                      <td>{`${Math.round((s.success_rate || 0) * 100)}%`}</td>
                      <td>{s.p90_ms != null ? `${s.p90_ms} ms` : '—'}</td>
                      <td>{s.samples}</td>
                      <td>{s.last_status || '—'}</td>
                      <td className="mono">{s.last_checked_at || '—'}</td>
                      <td>{s.last_error_brief || '—'}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          )}

          <h3 className="ingest-section-title">越界项</h3>
          {qualityReport.breaches.length === 0
            ? <p className="muted">无</p>
            : (
              <ul className="job-list">
                {qualityReport.breaches.map((r, i) => (
                  <li key={i}>
                    {r.dataset} / {r.dimension} / {r.metric_name}：值 {r.metric_value}，阈值 {r.threshold}。{r.detail}
                  </li>
                ))}
              </ul>
            )}

          <h3 className="ingest-section-title">分数据集明细</h3>
          <div className="ingest-table-plain">
            {qualityReport.datasets.map((block) => (
              <div key={block.dataset} className="ingest-dataset-block">
                <h4>{block.dataset}</h4>
                <table className="grid-table">
                  <thead>
                    <tr>
                      {['结果', '维度', '指标', '值', '阈值', '说明'].map((h) => (
                        <th key={h}>{h}</th>
                      ))}
                    </tr>
                  </thead>
                  <tbody>
                    {block.items.map((r, i) => (
                      <tr key={i}>
                        <td>{r.is_breached ? '越界' : '通过'}</td>
                        <td>{r.dimension}</td>
                        <td>{r.metric_name}</td>
                        <td>{r.metric_value}</td>
                        <td>{r.threshold}</td>
                        <td>{r.detail}</td>
                      </tr>
                    ))}
                  </tbody>
                </table>
              </div>
            ))}
          </div>

          {qualityReport.scope_notes?.length > 0 && (
            <ul className="job-list ingest-notes">
              {qualityReport.scope_notes.map((n, i) => <li key={i}>{n}</li>)}
            </ul>
          )}
        </>
      )}
    </PanelShell>
  )
}
