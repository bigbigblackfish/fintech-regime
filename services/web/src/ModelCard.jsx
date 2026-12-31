import React from 'react'

const EFF = {
  effective: '有效',
  limited: '有限',
  unevaluated: '未评估',
  blocked: '未拟合',
}

export function effectivenessText(status) {
  return EFF[status] || status || '—'
}

export function ModelCard({ body }) {
  if (!body) return <p className="muted">正在读取模型。</p>
  if (body.status === 'NO_DATA') {
    return (
      <article className="card">
        <span className="k">{body.version || '模型'}</span>
        <b>结果留空</b>
        <p>{body.message || body.sentence || '这一项还没有可展示的数字。'}</p>
        {body.constraints && <p className="muted">{body.constraints}</p>}
      </article>
    )
  }
  return (
    <article className="card">
      <span className="k">
        {body.version} · {body.as_of || '—'} · <span className={`eff-${body.effectiveness_status || 'unevaluated'}`}>{effectivenessText(body.effectiveness_status)}</span>
      </span>
      <b>{body.state || body.title}</b>
      <dl className="asset-meta">
        <dt>算法</dt>
        <dd>{body.algorithm || '—'}</dd>
        <dt>说明</dt>
        <dd>{body.explanation || '—'}</dd>
        <dt>约束</dt>
        <dd>{body.constraints || '—'}</dd>
        <dt>决定数字</dt>
        <dd>{body.decider ? `${body.decider.name} ${body.decider.value ?? '—'}` : '—'}</dd>
      </dl>
      <p>{body.sentence}</p>
      {body.effectiveness_note && <p className="muted">{body.effectiveness_note}</p>}
      {body.evidence?.length > 0 && (
        <table className="grid-table">
          <thead>
            <tr><th>证据</th><th>数值</th><th>说明</th></tr>
          </thead>
          <tbody>
            {body.evidence.map((row) => (
              <tr key={row.name}>
                <td>{row.name}</td>
                <td>{row.value}</td>
                <td>{row.note}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {body.segments?.length > 0 && (
        <table className="grid-table">
          <thead>
            <tr><th>段</th><th>起</th><th>止</th><th>天数</th><th>段内日均</th></tr>
          </thead>
          <tbody>
            {body.segments.map((row) => (
              <tr key={row.segment_id}>
                <td>{row.segment_id}</td>
                <td>{row.start_date}</td>
                <td>{row.end_date}</td>
                <td>{row.n_days}</td>
                <td>{row.seg_mean}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {body.scores?.length > 0 && (
        <table className="grid-table">
          <thead>
            <tr><th>代码</th><th>得分</th></tr>
          </thead>
          <tbody>
            {body.scores.map((row) => (
              <tr key={row.symbol}>
                <td>{row.symbol}</td>
                <td>{row.score}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
      {body.layers?.length > 0 && (
        <table className="grid-table">
          <thead>
            <tr><th>层</th><th>标签</th><th>截至</th></tr>
          </thead>
          <tbody>
            {body.layers.map((row) => (
              <tr key={row.name}>
                <td>{row.name}</td>
                <td>{row.state}</td>
                <td>{row.as_of}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </article>
  )
}
