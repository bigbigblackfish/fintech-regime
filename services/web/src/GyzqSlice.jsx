import React, { useEffect, useState } from 'react'
import { apiJson } from './api.js'

function weightText(body, name) {
  const row = (body?.structure?.weights || []).find((item) => item.asset_name === name)
  return row ? row.weight_text : '没有该序列的权重'
}

export function GyzqSlice({ assetId }) {
  const [body, setBody] = useState(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    let cancelled = false
    apiJson('/feat/api/v1/gyzq/conclusions')
      .then((next) => { if (!cancelled) setBody(next) })
      .catch((e) => { if (!cancelled) setErr(e.message || '结论加载失败') })
    return () => { cancelled = true }
  }, [assetId])

  if (err) return <p className="warn">{err}</p>
  if (!body || body.status !== 'OK') return <p className="muted">国元数据计算结果尚未返回。</p>

  return (
    <section className="gyzq-slice">
      <h3>国元数据计算结果</h3>
      {assetId === 'bond' && (
        <table className="grid-table">
          <tbody>
            <tr><td>10年减1年</td><td className="num gyzq-figure">{body.curve.spread_text}</td></tr>
            <tr><td>状态</td><td>{body.curve.label}</td></tr>
            <tr><td>5年</td><td className="num gyzq-figure">{body.curve.yield_5y_text || '空'}</td></tr>
            <tr><td>30年</td><td className="num gyzq-figure">{body.curve.yield_30y_text || '空'}</td></tr>
            <tr><td>截至</td><td className="num">{body.curve.as_of}</td></tr>
          </tbody>
        </table>
      )}
      {assetId === 'macro' && (
        <div>
          <table className="grid-table">
            <tbody>
              <tr><td>意外合计</td><td className="num gyzq-figure">{body.surprise.surprise_text}</td></tr>
              <tr><td>使用条数</td><td className="num gyzq-figure">{body.surprise.n_used}</td></tr>
              <tr><td>截至</td><td className="num">{body.surprise.as_of}</td></tr>
            </tbody>
          </table>
          <p className="muted">国家编码未翻译。</p>
        </div>
      )}
      {assetId === 'commodity' && (
        <table className="grid-table">
          <tbody>
            <tr><td>伦敦金现货指数</td><td className="num gyzq-figure">{weightText(body, '伦敦金现货指数')}</td></tr>
            <tr><td>COMEX铜期货</td><td className="num gyzq-figure">{weightText(body, 'COMEX铜期货')}</td></tr>
            <tr><td>截至</td><td className="num">{body.structure.as_of}</td></tr>
          </tbody>
        </table>
      )}
      {assetId === 'fx' && (
        <table className="grid-table">
          <tbody>
            <tr><td>美元指数DXY</td><td className="num gyzq-figure">{weightText(body, '美元指数DXY')}</td></tr>
            <tr><td>截至</td><td className="num">{body.structure.as_of}</td></tr>
          </tbody>
        </table>
      )}
      {assetId === 'equity' && (
        <table className="grid-table">
          <tbody>
            <tr><td>沪深300</td><td className="num gyzq-figure">{weightText(body, '沪深300')}</td></tr>
            <tr><td>标普500</td><td className="num gyzq-figure">{weightText(body, '标普500')}</td></tr>
            <tr><td>同向比例</td><td className="num gyzq-figure">{body.hmm.agree_rate_text}</td></tr>
            <tr><td>重叠日数</td><td className="num gyzq-figure">{body.hmm.overlap_days}</td></tr>
            <tr><td>截至</td><td className="num">{body.structure.as_of}</td></tr>
          </tbody>
        </table>
      )}
    </section>
  )
}
