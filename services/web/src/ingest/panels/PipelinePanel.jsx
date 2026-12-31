import React from 'react'
import { describeDataset, describeJob, describePipeline, describeWatermarkStatus } from '../ingestLabels.js'
import { PIPELINE_GROUPS } from '../pipelines.js'
import { PanelShell } from './PanelShell.jsx'

export function PipelinePanel({ ingest, triggerBusy, onTrigger }) {
  return (
    <PanelShell
      title="流水线调度"
      lead="在此手工触发一次采集或入库（写入队列，不阻塞页面）。日常自动任务见「运行概览」计划表；执行依赖 ingestion-worker。"
    >
      {PIPELINE_GROUPS.map((g) => (
        <div className="ingest-pipeline-group" key={g.id}>
          <div className="ingest-pipeline-head">
            <h3>{g.title}</h3>
            <p className="muted">{g.hint}</p>
          </div>
          <div className="ingest-pipeline-btns">
            {g.pipelines.map((p) => {
              const pl = describePipeline(p)
              return (
                <button
                  key={p}
                  type="button"
                  className="btn secondary ingest-pipeline-btn"
                  disabled={triggerBusy}
                  title={pl.desc}
                  onClick={() => onTrigger(p)}
                >
                  <span className="ingest-pipeline-btn-title">{pl.title}</span>
                  <span className="ingest-pipeline-btn-code mono">{pl.code}</span>
                </button>
              )
            })}
          </div>
        </div>
      ))}

      {ingest.triggerMsg && (
        <div className="ingest-toast" role="status">{ingest.triggerMsg}</div>
      )}

      <h3 className="ingest-section-title">数据水位</h3>
      <p className="ingest-section-hint muted">各数据集已入库的最新交易日（或周期）与行数，用于判断是否需要补数。</p>
      <div className="ingest-table-plain">
        <table className="grid-table ingest-user-table">
          <thead>
            <tr>
              {['数据内容', '范围/标的', '最新水位', '行数', '状态'].map((h) => (
                <th key={h}>{h}</th>
              ))}
            </tr>
          </thead>
          <tbody>
            {ingest.watermarks.length === 0
              ? <tr><td colSpan={5}>暂无水位记录</td></tr>
              : ingest.watermarks.map((w, i) => {
                const ds = describeDataset(w.dataset)
                return (
                  <tr key={i}>
                    <td>
                      {ds.title}
                      <div className="ingest-tech mono">{w.dataset}</div>
                    </td>
                    <td>{w.target || '—'}</td>
                    <td>{w.last_period_end || '—'}</td>
                    <td>{w.row_count}</td>
                    <td>{describeWatermarkStatus(w.status)}</td>
                  </tr>
                )
              })}
          </tbody>
        </table>
      </div>

      <h3 className="ingest-section-title">作业历史</h3>
      <div className="ingest-table-plain">
        {ingest.jobs.length === 0 ? (
          <p className="muted ingest-pad">暂无</p>
        ) : (
          <table className="grid-table ingest-user-table">
            <thead>
              <tr>
                {['时间', '任务类型', '结果', '摘要'].map((h) => (
                  <th key={h}>{h}</th>
                ))}
              </tr>
            </thead>
            <tbody>
              {ingest.jobs.map((j, i) => {
                const d = describeJob(j)
                return (
                  <tr key={i}>
                    <td className="mono nowrap">{j.created_at}</td>
                    <td>
                      {d.pipelineTitle}
                      <div className="ingest-tech mono">{d.tech}</div>
                    </td>
                    <td>{d.statusLabel}</td>
                    <td>{j.message ? String(j.message).slice(0, 120) : '—'}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        )}
      </div>
    </PanelShell>
  )
}
