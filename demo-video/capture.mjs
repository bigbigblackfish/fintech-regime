// 演示视频素材采集：登录 4888 前端，按分镜逐页导航并截图 1920×1080。
// 复用 services/web/e2e/helpers.js 的账号与九站动线定义，保证与回归口径一致。
// 每页等到业务数据出现后再截图，避免把「正在读取」或空白页写进成片。
import { chromium } from '../services/web/node_modules/playwright-core/index.mjs'
import { readFileSync, existsSync, mkdirSync, writeFileSync } from 'node:fs'

function readEnv(file) {
  const out = {}
  if (!existsSync(file)) return out
  for (const line of readFileSync(file, 'utf8').split(/\r?\n/)) {
    if (!line || line.trim().startsWith('#')) continue
    const i = line.indexOf('=')
    if (i < 0) continue
    out[line.slice(0, i).trim()] = line.slice(i + 1).trim()
  }
  return out
}

const env = readEnv('../.env')
const user = process.env.E2E_USER || env.E2E_USER || 'admin'
const password = process.env.E2E_PASSWORD || env.E2E_PASSWORD || env.ADMIN_PASSWORD || ''
if (!password) throw new Error('拿不到口令')

const LOADING_RE = /正在读取|读取中|加载中|正在载入/

// 需要采集的页面（slug -> 侧栏菜单 title）；顺序与 SHOTLIST.md 一致
// ready：数据到位后才会出现的选择器；minCanvas：图表画布下限
const TOUR = [
  { slug: '01-dashboard', menu: '市场特征', title: '市场特征', root: '.asset-stack', ready: '.asset-card' },
  { slug: '03-invest-board', menu: '跨资产读数', title: '跨资产读数', root: '.invest-board', minCanvas: 4 },
  // 2026-12-31：升级板并入投资看板（页内「完整依据」视图），独立站移除
  { slug: '04-heatmap', menu: '状态热力图', title: '状态热力图', root: '.invest-signals', ready: '.band .cell' },
  { slug: '02-lite-board', menu: '市场概况', title: '市场概况', root: '.lite-board', minCanvas: 4 },
  {
    slug: '05-news',
    menu: '新闻研报',
    title: '新闻研报',
    root: '.news-desk',
    newsSection: '公司公告',
    newsSource: '公告',
    newsOpen: 'pdf',
  },
  { slug: '06-browser', menu: '数据浏览器', title: '数据浏览器', root: '.browser-page', minCanvas: 1 },
  { slug: '07-gyzq-board', menu: '国元数据', title: '国元数据', root: '.gyzq-board', ready: '.gyzq-board .cards .card', timeout: 60000 },
  { slug: '08-model-library', menu: '模型库', title: '模型库', root: '.choice-row', minText: 'model.', ready: 'article.card' },
  { slug: '09-cross-research', menu: '交叉研究', title: '交叉研究', root: '.card', ready: 'article.card' },
  { slug: '13-research-macro', menu: '宏观研究', title: '宏观研究', root: '.research-block', ready: 'article.card' },
  { slug: '16-research-commodity', menu: '商品研究', title: '商品研究', root: '.research-block', ready: 'article.card' },
  { slug: '17-research-equity', menu: '股票研究', title: '股票研究', root: '.research-block', ready: 'article.card' },
  { slug: '11-ingest', menu: '数据接入', title: '数据接入', ready: '.ingest-section-title' },
  { slug: '12-run-logs', menu: '运行日志', title: '运行日志', ready: 'table tbody tr' },
]

async function waitLoadingGone(page, timeout) {
  await page.waitForFunction((reSrc) => {
    const re = new RegExp(reSrc)
    const main = document.querySelector('main.content')
    if (!main) return false
    for (const el of main.querySelectorAll('p, span, button')) {
      const text = (el.textContent || '').trim()
      if (!text || !re.test(text)) continue
      const style = window.getComputedStyle(el)
      if (style.display === 'none' || style.visibility === 'hidden') continue
      return false
    }
    return true
  }, LOADING_RE.source, { timeout })
}

async function openReadableNews(content) {
  const rows = content.locator('.news-row')
  const n = await rows.count()
  const limit = Math.min(n, 12)
  for (let i = 0; i < limit; i += 1) {
    await rows.nth(i).click({ timeout: 10000 })
    await content.locator('.unstruct-article h3').first().waitFor({ timeout: 20000 })
    const article = content.locator('.unstruct-article')
    const text = ((await article.innerText()) || '').trim()
    const htmlPane = await article.locator('.unstruct-html, .unstruct-md, iframe.unstruct-frame').count()
    if (htmlPane > 0 && text.length > 40 && !/<[a-zA-Z][^>]*>/.test(text)) return
  }
  throw new Error('新闻正文未渲染成可读文本')
}

/** 公告 PDF：左侧栏目切好后列表会默认打开第一条；若 blob 未载入则顺序试下一行（不采主办方脱敏研报）。 */
async function openFirstPdfNews(content, page, timeout) {
  const rows = content.locator('.news-row')
  await rows.first().waitFor({ timeout })
  const frame = content.locator('.unstruct-article iframe.unstruct-frame')
  const n = await rows.count()
  const limit = Math.min(n, 12)
  for (let i = 0; i < limit; i += 1) {
    await rows.nth(i).click({ timeout: 10000 })
    await content.locator('.unstruct-article h3').first().waitFor({ timeout: 20000 })
    try {
      await frame.waitFor({ timeout: 25000 })
      await page.waitForTimeout(1200)
      return
    } catch {
      /* 该条可能无正文或 MinIO 缺失，试下一条 */
    }
  }
  throw new Error('公告 PDF 未在右侧 iframe 渲染')
}

async function waitReady(page, content, spec) {
  const timeout = spec.timeout || 45000
  if (spec.root) await content.locator(spec.root).first().waitFor({ timeout })
  await waitLoadingGone(page, timeout)
  if (spec.minCanvas) {
    await content.locator('canvas').nth(spec.minCanvas - 1).waitFor({ timeout })
  }
  if (spec.minText) {
    await content.getByText(spec.minText, { exact: false }).first().waitFor({ timeout })
  }
  if (spec.ready) {
    await content.locator(spec.ready).first().waitFor({ timeout })
  }
  if (spec.newsSection) {
    const ch = content.locator('.news-channels').getByRole('button', { name: spec.newsSection, exact: true })
    await ch.click({ timeout: 10000 })
    await content.locator('.news-channels button.active', { hasText: spec.newsSection }).waitFor({ timeout: 10000 })
    await waitLoadingGone(page, timeout)
  }
  if (spec.newsSource) {
    const sourceBtn = content.locator('.news-sources').getByRole('button', { name: spec.newsSource, exact: true })
    await sourceBtn.click({ timeout: 10000 })
    await content.locator('.news-sources button.active', { hasText: spec.newsSource }).waitFor({ timeout: 10000 })
    await content.locator('.news-empty', { hasText: '正在读取。' }).waitFor({ state: 'visible', timeout: 5000 }).catch(() => {})
    await waitLoadingGone(page, timeout)
    const sourceLabel = spec.newsSource
    await page.waitForFunction((label) => {
      const active = document.querySelector('.news-sources button.active')
      if (!active || !(active.textContent || '').includes(label)) return false
      const rows = [...document.querySelectorAll('.news-row')]
      if (!rows.length) return false
      if (label === '财经新闻') {
        return rows.every((row) => !(row.innerText || '').includes('<'))
      }
      return true
    }, sourceLabel, { timeout })
  } else if (spec.newsSection) {
    await content.locator('.news-row').first().waitFor({ timeout })
  }
  if (spec.newsOpen === 'pdf') {
    await openFirstPdfNews(content, page, timeout)
  } else if (spec.newsOpen === 'readable' || spec.openFirstNews) {
    await openReadableNews(content)
  }
  await waitLoadingGone(page, timeout)
  await page.waitForTimeout(800)
}

mkdirSync('./frames/shots', { recursive: true })
const browser = await chromium.launch({ channel: 'chromium', headless: true })
const context = await browser.newContext({
  viewport: { width: 1920, height: 1080 },
  locale: 'zh-CN',
  timezoneId: 'Asia/Shanghai',
})
const page = await context.newPage()
const failures = []
const pageErrors = []
page.on('response', (res) => {
  if (res.status() >= 400 && !res.url().includes('favicon.ico')) failures.push(`${res.status()} ${res.url()}`)
})
page.on('pageerror', (e) => pageErrors.push(e.message))

await page.goto('http://localhost:4888/', { waitUntil: 'domcontentloaded' })
await page.waitForSelector('form.login', { timeout: 30000 })
await page.fill('form.login input[autocomplete="username"]', user)
await page.fill('form.login input[type="password"]', password)
await Promise.all([
  page.waitForSelector('nav.side', { timeout: 30000 }),
  page.click('form.login button[type="submit"]'),
])
await page.waitForSelector('nav.side .nav-group button', { timeout: 30000 })
console.log('登录成功')

const meta = {}
for (const spec of TOUR) {
  try {
    const button = page.locator(`nav.side button[title="${spec.menu}"]`)
    await button.click({ timeout: 15000 })
    const content = page.locator('main.content')
    await content.waitFor({ state: 'visible', timeout: 20000 })
    await content.getByText(spec.title, { exact: spec.exact !== false }).first().waitFor({ timeout: 20000 })
    await waitReady(page, content, spec)
    const shot = `./frames/shots/${spec.slug}.png`
    await page.screenshot({ path: shot })
    meta[spec.slug] = { title: spec.title, menu: spec.menu, shot, ok: true }
    console.log(`OK  ${spec.slug} ${spec.menu}`)
  } catch (err) {
    meta[spec.slug] = { title: spec.title, menu: spec.menu, ok: false, error: err.message.slice(0, 200) }
    console.log(`ERR ${spec.slug} ${spec.menu}: ${err.message.slice(0, 120)}`)
  }
}

writeFileSync('./frames/capture-meta.json', JSON.stringify({ meta, failures, pageErrors }, null, 2))
const ok = Object.values(meta).filter((m) => m.ok).length
console.log('采集完成', JSON.stringify({ total: TOUR.length, ok, failures: failures.length, pageErrors: pageErrors.length }))
await context.close()
await browser.close()
if (ok !== TOUR.length) process.exit(1)
