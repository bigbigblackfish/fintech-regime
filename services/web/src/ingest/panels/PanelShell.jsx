import React from 'react'

/** 分屏统一页眉：标题 + 一句说明 + 可选操作区 */
export function PanelShell({ title, lead, actions, children, variant }) {
  const panelClass = variant === 'overview'
    ? 'ingest-panel ingest-panel--overview'
    : 'ingest-panel'
  return (
    <div className={panelClass}>
      <header className="ingest-panel-head">
        <div>
          <h2>{title}</h2>
          {lead && <p className="muted ingest-lead">{lead}</p>}
        </div>
        {actions && <div className="ingest-panel-actions">{actions}</div>}
      </header>
      <div className="ingest-panel-body">{children}</div>
    </div>
  )
}
