/** 运行概览：ods.market_bar 业务摘要文案 */
export function formatTsSummary(summary) {
  if (!summary || summary.status !== 'OK') {
    return { title: '时序行情（ODS）', value: '—', hint: summary?.error ? '库未就绪' : '暂无汇总' }
  }
  const latest = summary.latest_trade_date || '—'
  const eq = summary.equity_symbols ?? '—'
  const idx = summary.index_symbols ?? '—'
  const rows = summary.row_count != null
    ? Number(summary.row_count).toLocaleString('zh-CN')
    : '—'
  return {
    title: '时序行情（ODS）',
    value: `最新交易日 ${latest}`,
    hint: `股票 ${eq} · 指数 ${idx} · 约 ${rows} 行`,
  }
}
