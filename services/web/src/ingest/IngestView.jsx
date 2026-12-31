import React, { useEffect, useState } from 'react'

const SUBNAV_COLLAPSED_KEY = 'regime-ingest-subnav-collapsed'
import { INGEST_SECTIONS } from './pipelines.js'
import { useIngestData } from './useIngestData.js'
import { OverviewPanel } from './panels/OverviewPanel.jsx'
import { PipelinePanel } from './panels/PipelinePanel.jsx'
import { CrossassetConfigPanel } from './panels/CrossassetConfigPanel.jsx'
import { CrossassetDataPanel } from './panels/CrossassetDataPanel.jsx'
import { UnstructPanel } from './panels/UnstructPanel.jsx'
import { QualityPanel } from './panels/QualityPanel.jsx'
import { CompliancePanel } from './panels/CompliancePanel.jsx'
import { GyzqPanel } from './panels/GyzqPanel.jsx'
import { BaseDataPanel } from './panels/BaseDataPanel.jsx'
import { UpdateLogsPanel } from './panels/UpdateLogsPanel.jsx'
import { ClockStatusBanner } from '../ClockStatusBanner.jsx'

class PanelErrorBoundary extends React.Component {
  constructor(props) {
    super(props)
    this.state = { error: null }
  }

  static getDerivedStateFromError(error) {
    return { error }
  }

  render() {
    if (this.state.error) {
      const message = String(this.state.error.message || '渲染失败').slice(0, 180)
      return <div className="warn">这一屏出错了，其他分屏仍可切换。{message}</div>
    }
    return this.props.children
  }
}

export function IngestView({ initialSection = 'overview' }) {
  const [section, setSection] = useState(initialSection)
  const [subnavCollapsed, setSubnavCollapsed] = useState(() => {
    try { return localStorage.getItem(SUBNAV_COLLAPSED_KEY) === '1' } catch { return false }
  })
  const data = useIngestData()

  useEffect(() => {
    setSection(initialSection)
  }, [initialSection])

  useEffect(() => {
    try { localStorage.setItem(SUBNAV_COLLAPSED_KEY, subnavCollapsed ? '1' : '0') } catch { /* ignore */ }
  }, [subnavCollapsed])

  const current = INGEST_SECTIONS.find((s) => s.id === section) || INGEST_SECTIONS[0]

  function renderPanel() {
    switch (section) {
      case 'overview':
        return (
          <OverviewPanel
            health={data.health}
            tsSummary={data.tsSummary}
            ingest={data.ingest}
            onRefreshJobs={data.refreshJobs}
            onStartSchedule={data.startSchedule}
            onPreviewSchedule={data.previewSchedule}
            onSaveSchedule={data.saveSchedule}
          />
        )
      case 'catalog':
        return <BaseDataPanel />
      case 'update-logs':
        return <UpdateLogsPanel />
      case 'pipeline':
        return (
          <PipelinePanel
            ingest={data.ingest}
            triggerBusy={data.triggerBusy}
            onTrigger={data.triggerIngestion}
          />
        )
      case 'crossasset-config':
        return (
          <CrossassetConfigPanel
            ingest={data.ingest}
            triggerBusy={data.triggerBusy}
            onSave={data.saveCrossassetTargets}
            onBackfill={() => data.triggerIngestion('MCP_CROSSASSET_BACKFILL')}
            onIncremental={() => data.triggerIngestion('MCP_CROSSASSET')}
            onAdd={data.addXaRow}
            onUpdate={data.updateXaRow}
            onRemove={data.removeXaRow}
          />
        )
      case 'crossasset-data':
        return (
          <CrossassetDataPanel
            ingest={data.ingest}
            onRefresh={data.refreshCrossasset}
          />
        )
      case 'unstruct':
        return (
          <UnstructPanel
            ingest={data.ingest}
            triggerBusy={data.triggerBusy}
            onTrigger={data.triggerIngestion}
            onRefresh={data.refreshUnstruct}
          />
        )
      case 'gyzq':
        return <GyzqPanel />
      case 'quality':
        return (
          <QualityPanel
            qualityReport={data.qualityReport}
            qualityMsg={data.qualityMsg}
            onLoad={data.loadQualityReport}
            onDownload={data.downloadReport}
          />
        )
      case 'compliance':
        return (
          <CompliancePanel
            bars={data.bars}
            policies={data.policies}
            audit={data.audit}
            disclosure={data.disclosure}
            onExport={data.tryExport}
          />
        )
      default:
        return null
    }
  }

  return (
    <div className="page ingest-page">
      <header className="ingest-page-head">
        <div>
          <h1 className="ingest-title">数据接入</h1>
          <p className="muted">管理数据从外部进入平台的全流程：自动计划、手工补数、跨资产配置、质量与合规。投研看板仅展示已算好的结果。</p>
        </div>
      </header>

      {data.err && <div className="warn">{data.err}</div>}
      <ClockStatusBanner />

      <div className={`ingest-layout${subnavCollapsed ? ' subnav-collapsed' : ''}`}>
        <nav className="ingest-subnav" aria-label="数据接入分屏">
          <button
            type="button"
            className="ingest-subnav-toggle"
            onClick={() => setSubnavCollapsed((c) => !c)}
            title={subnavCollapsed ? '展开分屏导航' : '收起分屏导航'}
            aria-expanded={!subnavCollapsed}
          >
            <span aria-hidden="true">{subnavCollapsed ? '»' : '«'}</span>
            {!subnavCollapsed && <span>收起</span>}
          </button>
          {INGEST_SECTIONS.map((s) => (
            <button
              key={s.id}
              type="button"
              className={section === s.id ? 'active' : ''}
              onClick={() => setSection(s.id)}
              title={`${s.label} — ${s.desc}`}
            >
              <span className="ingest-subnav-label">{s.label}</span>
              <span className="ingest-subnav-short">{s.short}</span>
              <span className="ingest-subnav-desc">{s.desc}</span>
            </button>
          ))}
        </nav>
        <div className="ingest-main" key={section}>
          <p className="sr-only">{current.desc}</p>
          <PanelErrorBoundary>
            {renderPanel()}
          </PanelErrorBoundary>
        </div>
      </div>
    </div>
  )
}
