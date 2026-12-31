import React, { useEffect, useRef, useState } from 'react'
import { apiJson } from '../api.js'
import { ArticleView, PdfMark } from './ArticleView.jsx'
import { SECTIONS, errorText, loadArticle, sentimentClass } from './kinds.js'

const PAGE = 30
const STATE_KEY = 'news-desk-state'

function itemKey(item) {
  return `${item.kind}:${item.id}`
}

/** 读回上次的栏目、来源、页码和选中项。格式不对或存储不可用时返回 null。 */
function readSaved() {
  try {
    const raw = sessionStorage.getItem(STATE_KEY)
    if (!raw) return null
    const saved = JSON.parse(raw)
    const section = SECTIONS.find((item) => item.id === saved?.sectionId)
    if (!section) return null
    const source = section.sources.some(([id]) => id === saved.source) ? saved.source : 'all'
    const offset = Number.isInteger(saved.offset) && saved.offset >= 0 ? saved.offset : 0
    const active = typeof saved.active === 'string' && saved.active.includes(':') ? saved.active : ''
    return { sectionId: section.id, source, offset, active }
  } catch {
    return null
  }
}

export function NewsDesk() {
  const [saved] = useState(readSaved)
  const [sectionId, setSectionId] = useState(saved?.sectionId || 'finance')
  const [source, setSource] = useState(saved?.source || 'all')
  const [offset, setOffset] = useState(saved?.offset || 0)
  const [items, setItems] = useState([])
  const [listErr, setListErr] = useState('')
  const [listLoading, setListLoading] = useState(true)
  const [active, setActive] = useState(saved?.active || '')
  const [detail, setDetail] = useState(null)
  const [readErr, setReadErr] = useState('')
  const [loading, setLoading] = useState(Boolean(saved?.active))
  // 最近一次选中项和已经打开的选中项，供列表读取完成后判断右侧该显示什么
  const activeRef = useRef(saved?.active || '')
  const openedRef = useRef('')
  // 只让最后一次打开请求的结果生效
  const openSeq = useRef(0)

  const section = SECTIONS.find((item) => item.id === sectionId) || SECTIONS[0]

  function clearSelection() {
    activeRef.current = ''
    openedRef.current = ''
    setActive('')
    setDetail(null)
    setReadErr('')
    setLoading(false)
  }

  async function open(item, key = itemKey(item)) {
    const seq = ++openSeq.current
    activeRef.current = key
    openedRef.current = key
    setActive(key)
    setDetail(null)
    setReadErr('')
    setLoading(true)
    try {
      const body = await loadArticle(item.kind, item.id)
      if (seq === openSeq.current) setDetail(body)
      return true
    } catch (e) {
      if (seq === openSeq.current) setReadErr(errorText(e, '原文无法打开'))
      return false
    } finally {
      if (seq === openSeq.current) setLoading(false)
    }
  }

  // 选中项不在当前这一页时，按保存的标识直接打开
  function openByKey(key) {
    const sep = key.indexOf(':')
    return open({ kind: key.slice(0, sep), id: key.slice(sep + 1) }, key)
  }

  function showRight(list) {
    const current = activeRef.current
    if (current && openedRef.current === current) return
    if (current) {
      const hit = list.find((item) => itemKey(item) === current)
      const pending = hit ? open(hit) : openByKey(current)
      if (!hit) {
        // 上次选中的那一条已经打不开，退回到当前页第一条
        pending.then((ok) => { if (!ok && list[0]) open(list[0]) })
      }
      return
    }
    if (list[0]) open(list[0])
  }

  useEffect(() => {
    let cancelled = false
    setListErr('')
    setListLoading(true)
    const query = `section=${encodeURIComponent(sectionId)}&source=${encodeURIComponent(source)}&limit=${PAGE}&offset=${offset}`
    apiJson(`/api/v1/unstruct/items?${query}`)
      .then((body) => {
        if (cancelled) return
        const list = body.items || []
        setItems(list)
        // 保存的页码超出了现有条数时回到第一页；栏目本身为空时不反复重置
        if (!list.length && offset > 0) {
          setOffset(0)
          return
        }
        showRight(list)
      })
      .catch((e) => {
        if (!cancelled) {
          setItems([])
          setListErr(errorText(e, '列表读取失败'))
          if (openedRef.current !== activeRef.current) setLoading(false)
        }
      })
      .finally(() => {
        if (!cancelled) setListLoading(false)
      })
    return () => { cancelled = true }
  }, [sectionId, source, offset])

  // 栏目、来源、页码和选中项随操作保存，离开页面再回来时还原
  useEffect(() => {
    try {
      sessionStorage.setItem(STATE_KEY, JSON.stringify({ sectionId, source, offset, active }))
    } catch { /* 隐私模式等场景忽略 */ }
  }, [sectionId, source, offset, active])

  function pickSection(id) {
    setSectionId(id)
    setSource('all')
    setOffset(0)
    clearSelection()
  }

  function pickSource(id) {
    setSource(id)
    setOffset(0)
    clearSelection()
  }

  return (
    <section className="news-desk">
      <header className="news-top">
        <h2>新闻研报</h2>
        <nav className="news-channels" aria-label="资讯栏目">
          {SECTIONS.map((item) => (
            <button
              key={item.id}
              type="button"
              className={item.id === sectionId ? 'active' : ''}
              onClick={() => pickSection(item.id)}
            >
              {item.label}
            </button>
          ))}
        </nav>
      </header>
      <div className="news-sources" aria-label="来源筛选">
        {section.sources.map(([id, label]) => (
          <button
            key={id}
            type="button"
            className={id === source ? 'active' : ''}
            onClick={() => pickSource(id)}
          >
            {label}
          </button>
        ))}
      </div>
      {listErr && <div className="warn">{listErr}</div>}
      <div className="news-split">
        <div className="news-list">
          {listLoading && <p className="muted news-empty">正在读取。</p>}
          {!listLoading && items.length === 0 && !listErr && <p className="muted news-empty">这一栏还没有记录。</p>}
          {items.map((item) => {
            const key = itemKey(item)
            return (
              <button
                key={key}
                type="button"
                className={active === key ? 'news-row active' : 'news-row'}
                aria-pressed={active === key}
                onClick={() => open(item)}
              >
                <span className="news-time">{item.event_time || ''}</span>
                <span className="news-main">
                  <b>{item.title || '无标题'}</b>
                  <span className="news-sub">
                    {item.render === 'pdf' && <PdfMark />}
                    {item.kind_label && <span>{item.kind_label}</span>}
                    {item.source_name && <span>{item.source_name}</span>}
                    {item.sentiment_text && (
                      <span className={sentimentClass(item.sentiment_text)}>{item.sentiment_text}</span>
                    )}
                  </span>
                </span>
              </button>
            )
          })}
          <div className="unstruct-pager">
            <button type="button" className="btn secondary" disabled={offset === 0} onClick={() => setOffset((n) => Math.max(0, n - PAGE))}>上一页</button>
            <button type="button" className="btn secondary" disabled={items.length < PAGE} onClick={() => setOffset((n) => n + PAGE)}>下一页</button>
          </div>
        </div>
        <ArticleView detail={detail} error={readErr} loading={loading} />
      </div>
    </section>
  )
}
