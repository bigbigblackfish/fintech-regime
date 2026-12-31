import React from 'react'
import { ABOUT_INTRO, ABOUT_TABLE_HEADERS, TECH_STACK_LAYERS } from './about/techStackData.js'

export function AboutView({ onBack }) {
  return (
    <div className="page about-page">
      <header className="ingest-page-head about-head">
        <div>
          <h1 className="ingest-title">{ABOUT_INTRO.title}</h1>
          {ABOUT_INTRO.paragraphs.map((p, i) => (
            <p
              key={i}
              className={i === 0 ? 'about-lead about-lead-primary muted' : 'about-lead muted'}
            >
              {p}
            </p>
          ))}
        </div>
        {onBack && (
          <button type="button" className="btn secondary" onClick={onBack}>返回</button>
        )}
      </header>

      <section className="about-section">
        <h2 className="tech-layer-title">技术栈与版本说明</h2>
        {TECH_STACK_LAYERS.map((block) => (
          <div className="tech-layer" key={block.layer}>
            <h3 className="about-subtitle">{block.layer}</h3>
            <div className="ingest-table-plain">
              <table className="grid-table ingest-user-table ingest-overview-table">
                <thead>
                  <tr>
                    {ABOUT_TABLE_HEADERS.map((h) => (
                      <th key={h}>{h}</th>
                    ))}
                  </tr>
                </thead>
                <tbody>
                  {block.components.map((c) => (
                    <tr key={c.name}>
                      <td><strong>{c.name}</strong></td>
                      <td className="mono nowrap">{c.version}</td>
                      <td className="ingest-cell-wrap">{c.role}</td>
                      <td className="mono nowrap about-container-id">
                        {c.container ? (
                          <span className="about-docker-tag" title="docker compose container_name">
                            {c.container}
                          </span>
                        ) : (
                          <span className="muted">—</span>
                        )}
                      </td>
                      <td className="ingest-cell-wrap ingest-tech">{c.deploy}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        ))}
      </section>
    </div>
  )
}
