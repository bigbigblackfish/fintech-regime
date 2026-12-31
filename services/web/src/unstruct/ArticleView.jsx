import React, { useEffect, useState } from 'react'
import DOMPurify from 'dompurify'
import { marked } from 'marked'
import { api } from '../api.js'
import { sentimentClass } from './kinds.js'

marked.setOptions({ gfm: true, breaks: true })

function safeHref(url) {
  const text = String(url || '').trim()
  return /^https?:\/\//i.test(text) ? text : ''
}

export function PdfMark() {
  return (
    <span className="news-pdf-mark" title="正文为 PDF">
      <svg viewBox="0 0 28 32" width="13" height="15" aria-hidden="true">
        <path d="M5 1.5h12.2L24.5 9v21.5H5z" fill="#fff" stroke="currentColor" strokeWidth="1.4" />
        <path d="M17 1.5V9h7.5" fill="none" stroke="currentColor" strokeWidth="1.4" />
        <path d="M5 22h19.5v8.5H5z" fill="currentColor" />
        <text x="14.7" y="28.4" textAnchor="middle" fontSize="6.2" fontFamily="sans-serif" fill="#fff" fontWeight="700">PDF</text>
      </svg>
      <span>PDF</span>
    </span>
  )
}

export function ArticleView({ detail, error, loading }) {
  const [pdfUrl, setPdfUrl] = useState('')
  const [pdfErr, setPdfErr] = useState('')

  useEffect(() => {
    if (!detail || detail.render !== 'pdf' || !detail.file_path) {
      setPdfUrl('')
      setPdfErr('')
      return undefined
    }
    let cancelled = false
    let objectUrl = ''
    setPdfErr('')
    setPdfUrl('')
    api(detail.file_path)
      .then(async (res) => {
        if (!res.ok) {
          const body = await res.json().catch(() => ({}))
          const detailText = typeof body.detail === 'string' ? body.detail : '文件无法打开'
          throw new Error(detailText)
        }
        const blob = await res.blob()
        const typed = blob.type ? blob : new Blob([blob], { type: 'application/pdf' })
        if (cancelled) return
        objectUrl = URL.createObjectURL(typed)
        setPdfUrl(objectUrl)
      })
      .catch((e) => {
        if (!cancelled) setPdfErr(e.message || '文件无法打开')
      })
    return () => {
      cancelled = true
      if (objectUrl) URL.revokeObjectURL(objectUrl)
    }
  }, [detail])

  if (loading) return <p className="muted">正在打开。</p>
  if (error) return <div className="warn">{error}</div>
  if (!detail) return <p className="muted news-placeholder">从左侧选择一条阅读。</p>

  const href = safeHref(detail.url)
  return (
    <article className="unstruct-article">
      <h3>{detail.title || '无标题'}</h3>
      <p className="unstruct-meta">
        {detail.kind_label && <span>{detail.kind_label}</span>}
        {detail.event_time && <span>{detail.event_time}</span>}
        {detail.source_name && <span>{detail.source_name}</span>}
        {detail.symbol && <span>{detail.symbol}</span>}
        {detail.sentiment_text && (
          <span className={sentimentClass(detail.sentiment_text)}>{detail.sentiment_text}</span>
        )}
      </p>
      {detail.render === 'html' && (
        <div
          className="unstruct-html"
          dangerouslySetInnerHTML={{ __html: DOMPurify.sanitize(detail.body || '') }}
        />
      )}
      {detail.render === 'markdown' && (
        <div
          className="unstruct-md"
          dangerouslySetInnerHTML={{ __html: DOMPurify.sanitize(marked.parse(detail.body || '', { async: false })) }}
        />
      )}
      {detail.render === 'pdf' && (
        pdfErr ? <div className="warn">{pdfErr}</div>
          : pdfUrl ? <iframe className="unstruct-frame" title={detail.title || 'PDF'} src={pdfUrl} />
            : <p className="muted">正在载入文件。</p>
      )}
      {detail.render === 'link' && (
        href
          ? <p>这一条没有入库正文。<a href={href} target="_blank" rel="noreferrer">{href}</a></p>
          : <p className="muted">这一条没有正文，也没有外链。</p>
      )}
      {detail.source_clipped && (
        <p className="muted">库里的正文到这里为止，采集时没有留下更长全文。</p>
      )}
      {detail.truncated && <p className="muted">正文较长，此处只显示前 20 万字。</p>}
    </article>
  )
}
