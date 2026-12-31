import { apiJson } from '../api.js'

export const SECTIONS = [
  {
    id: 'finance',
    label: '财经新闻',
    sources: [
      ['all', '全部'],
      ['news', '财经新闻'],
      ['hot_topic', '热议'],
      ['social', '公众号'],
      ['tweet', '科技推文'],
    ],
  },
  {
    id: 'company',
    label: '公司公告',
    sources: [
      ['all', '全部'],
      ['announcement', '公告'],
      ['filing', '财报'],
    ],
  },
  {
    id: 'research',
    label: '研究报告',
    sources: [
      ['all', '全部'],
      ['report', '研报'],
      ['research_note', '研报片段'],
    ],
  },
]

export function sentimentClass(text) {
  if (text === '正面') return 'sent-pos'
  if (text === '负面') return 'sent-neg'
  if (text === '混杂') return 'sent-mix'
  if (text === '中性') return 'sent-neu'
  return ''
}

export function errorText(err, fallback) {
  const detail = err?.body?.detail
  if (typeof detail === 'string' && detail) return detail
  if (detail && typeof detail.message === 'string') return detail.message
  return err?.message || fallback
}

export function loadArticle(kind, id) {
  return apiJson(`/api/v1/unstruct/items/${encodeURIComponent(kind)}/${encodeURIComponent(id)}`)
}
