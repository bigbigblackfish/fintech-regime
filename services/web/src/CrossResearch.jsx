import React, { useEffect, useState } from 'react'
import { apiJson } from './api.js'
import { ModelCard } from './ModelCard.jsx'

export function CrossResearch() {
  const [align, setAlign] = useState(null)
  const [joint, setJoint] = useState(null)
  const [err, setErr] = useState('')

  useEffect(() => {
    let cancelled = false
    apiJson('/feat/api/v1/models/model.cross_align')
      .then((body) => { if (!cancelled) setAlign(body) })
      .catch((e) => { if (!cancelled) setErr(e.message || '对齐加载失败') })
    apiJson('/feat/api/v1/models/model.cross_hmm')
      .then((body) => { if (!cancelled) setJoint(body) })
      .catch((e) => { if (!cancelled) setErr(e.message || '联合模型加载失败') })
    return () => { cancelled = true }
  }, [])

  return (
    <section>
      <h2>交叉研究</h2>
      <p className="muted">上半是五层已经算好的标签对照。下半是单独训练的四维联合状态。两边都不改变权益权重和防御权重。</p>
      {err && <div className="warn">{err}</div>}
      <h3>五层对齐</h3>
      <ModelCard body={align} />
      <h3>联合状态</h3>
      <ModelCard body={joint} />
      <p className="muted">联合模型的标签按四个输入的均值事后命名，不写成牛市或熊市。</p>
    </section>
  )
}
