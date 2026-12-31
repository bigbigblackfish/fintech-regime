import React from 'react'
import { describePipeline } from '../ingestLabels.js'
import { PanelShell } from './PanelShell.jsx'

const DOC_TYPE_LABEL = {
  REPORT: '研报',
  ANNOUNCEMENT: '公告',
  FILING: '财报',
}

export function UnstructPanel({ ingest, triggerBusy, onTrigger, onRefresh }) {
  const summary = [
    ingest.social ? `公众号 ${ingest.social.n} 条` : null,
    ...ingest.docTypes.map((t) => `${DOC_TYPE_LABEL[t.doc_type] || t.doc_type} ${t.n} 份`),
  ].filter(Boolean).join(' · ')

  return (
    <PanelShell
      title="非结构化文本"
      lead="这里只负责采集和入库计数。阅读在侧栏「新闻研报」：财经新闻、公司公告、研究报告。"
      actions={(
        <>
          <button type="button" className="btn secondary" disabled={triggerBusy} onClick={() => onTrigger('MCP_UNSTRUCT')} title={describePipeline('MCP_UNSTRUCT').desc}>
            {describePipeline('MCP_UNSTRUCT').title}
          </button>
          <button type="button" className="btn secondary" onClick={onRefresh}>刷新计数</button>
        </>
      )}
    >
      {summary ? <p className="ingest-highlight">{summary}</p> : <p className="muted">暂无入库计数。</p>}
    </PanelShell>
  )
}
