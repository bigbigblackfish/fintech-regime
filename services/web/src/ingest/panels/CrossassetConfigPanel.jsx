import React from 'react'
import { ASSET_CLASS_LABEL } from '../ingestLabels.js'
import { PanelShell } from './PanelShell.jsx'

export function CrossassetConfigPanel({
  ingest, triggerBusy, onSave, onBackfill, onIncremental, onAdd, onUpdate, onRemove,
}) {
  const policy = ingest.crossassetCfg?.selection_policy?.principle

  return (
    <PanelShell
      title="多资产 · 代表清单"
      lead="从聚源宏观行业库中挑选少量债券、商品、汇率代表序列。请用 plain 语言填写「筛选理由」供评委理解；保存后可手工回补历史，或由每日 18:00 自动任务增量更新。"
      actions={(
        <>
          <button type="button" className="btn" onClick={onSave}>保存清单</button>
          <button type="button" className="btn secondary" disabled={triggerBusy} onClick={onBackfill}>全历史回补</button>
          <button type="button" className="btn secondary" disabled={triggerBusy} onClick={onIncremental}>增量拉取</button>
          <button type="button" className="btn secondary" onClick={onAdd}>添加指标</button>
        </>
      )}
    >
      {policy && <p className="ingest-callout">{policy}</p>}
      {ingest.xaMsg && <div className="ingest-toast" role="status">{ingest.xaMsg}</div>}

      {ingest.xaDraft.length === 0 ? (
        <div className="ingest-empty">
          <p>清单为空</p>
          <p className="muted">从聚源 MacroIndustryData 检索指标 code 后点击「添加指标」。</p>
          <button type="button" className="btn secondary" onClick={onAdd}>添加第一条</button>
        </div>
      ) : (
        <div className="xa-cards">
          {ingest.xaDraft.map((row, idx) => (
            <article className="xa-card" key={`${row.code}-${idx}`}>
              <header className="xa-card-head">
                <select
                  value={row.asset_class}
                  aria-label="资产类别"
                  onChange={(e) => onUpdate(idx, 'asset_class', e.target.value)}
                >
                  {['FX', 'BOND', 'COMMODITY'].map((c) => (
                    <option key={c} value={c}>{ASSET_CLASS_LABEL[c] || c}</option>
                  ))}
                </select>
                <button type="button" className="btn ghost-inline" onClick={() => onRemove(idx)}>删除</button>
              </header>
              <div className="xa-grid">
                <label>
                  指标代码
                  <input value={row.code} onChange={(e) => onUpdate(idx, 'code', e.target.value)} placeholder="聚源 code" />
                </label>
                <label>
                  名称
                  <input value={row.name} onChange={(e) => onUpdate(idx, 'name', e.target.value)} />
                </label>
                <label>
                  单位
                  <input value={row.unit} onChange={(e) => onUpdate(idx, 'unit', e.target.value)} />
                </label>
                <label className="xa-span-2">
                  筛选理由
                  <input
                    value={row.selection_reason || ''}
                    onChange={(e) => onUpdate(idx, 'selection_reason', e.target.value)}
                    placeholder="为何选该指标、与策略/赛题的关系"
                  />
                </label>
                <label>
                  量级下限
                  <input type="number" step="any" value={row.lo} onChange={(e) => onUpdate(idx, 'lo', Number(e.target.value))} />
                </label>
                <label>
                  量级上限
                  <input type="number" step="any" value={row.hi} onChange={(e) => onUpdate(idx, 'hi', Number(e.target.value))} />
                </label>
              </div>
            </article>
          ))}
        </div>
      )}

      {(ingest.crossassetCfg?.excluded || []).length > 0 && (
        <>
          <h3 className="ingest-section-title">已排除（口径不可用）</h3>
          <ul className="job-list">
            {ingest.crossassetCfg.excluded.map((e) => (
              <li key={e.code}>{e.code} {e.name} — {e.reason}</li>
            ))}
          </ul>
        </>
      )}
    </PanelShell>
  )
}
