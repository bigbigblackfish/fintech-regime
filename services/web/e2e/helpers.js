// E2E 公共件：账号、登录、答辩动线定义、失败请求收集、截图。
//
// 为什么不用 Playwright 的 storageState 复用登录态：
// 前端把 token 放在 sessionStorage（services/web/src/api.js），
// 而 storageState 只保存 cookie 和 localStorage，sessionStorage 不会被持久化。
// 所以这里走真实 UI 登录，一个 context 里登录一次、串行走完全部页面。

import { readFileSync, mkdirSync } from 'node:fs'
import { resolve, dirname } from 'node:path'
import { fileURLToPath } from 'node:url'

const here = dirname(fileURLToPath(import.meta.url))
const repoRoot = resolve(here, '..', '..', '..')

function readEnvFile(file) {
  const out = {}
  try {
    for (const line of readFileSync(file, 'utf8').split(/\r?\n/)) {
      if (!line || line.trim().startsWith('#')) continue
      const i = line.indexOf('=')
      if (i < 0) continue
      out[line.slice(0, i).trim()] = line.slice(i + 1).trim()
    }
  } catch {
    /* 没有 .env 就纯走环境变量 */
  }
  return out
}

const env = readEnvFile(resolve(repoRoot, '.env'))

export const E2E_USER = process.env.E2E_USER || env.E2E_USER || 'admin'
export const E2E_PASSWORD = process.env.E2E_PASSWORD || env.E2E_PASSWORD || env.ADMIN_PASSWORD || ''
export const SHOT_DIR = resolve(here, 'screenshots')

/**
 * 答辩主线九站 —— 按「先看全景、再下钻」的叙事顺序排。
 * menu 是侧栏按钮的 title 属性（前端用 item.label 渲染），比按钮文案稳，
 * 因为按钮里同时有展开态（nav-full）和收起态（nav-short）两份文本。
 */
export const MAIN_TOUR = [
  { slug: '01-dashboard', menu: '市场特征', title: '市场特征', root: '.asset-stack' },
  { slug: '03-invest-board', menu: '跨资产读数', title: '跨资产读数', root: '.invest-board', minCanvas: 4 },
  { slug: '04-heatmap', menu: '状态热力图', title: '状态热力图', root: '.invest-signals' },
  { slug: '02-lite-board', menu: '市场概况', title: '市场概况', root: '.lite-board', minCanvas: 4 },
  { slug: '05-news', menu: '新闻研报', title: '新闻研报', root: '.news-desk' },
  { slug: '06-browser', menu: '数据浏览器', title: '数据浏览器', root: '.browser-page' },
  { slug: '07-gyzq-board', menu: '国元数据', title: '国元数据', root: '.gyzq-board' },
  { slug: '08-model-library', menu: '模型库', title: '模型库', root: '.choice-row', minText: 'model.' },
  { slug: '09-cross-research', menu: '交叉研究', title: '交叉研究', root: '.card' },
]

/** 补充页面 —— 答辩不一定讲，但同样要能开得出来、不能报错。 */
export const EXTRA_TOUR = [
  // 2026-12-31：升级板并入投资看板（页内视图切换），独立站移除
  { slug: '11-ingest', menu: '数据接入', title: '数据接入' },
  { slug: '12-run-logs', menu: '运行日志', title: '运行日志' },
]

/**
 * 研究空间五页 —— 单独成一组，因为它们共用 /api/v1/gyzq/conclusions。
 * 2026-11-01 这个接口在 ClickHouse 内存吃紧时返回 500，汇率/商品/宏观三页
 * 直接崩；债券与股票当时侥幸没触发，所以五页必须一起进回归。
 */
export const RESEARCH_TOUR = [
  { slug: '13-research-macro', menu: '宏观研究', title: '宏观研究', root: '.research-block' },
  { slug: '14-research-fx', menu: '汇率研究', title: '汇率研究', root: '.research-block' },
  { slug: '15-research-bond', menu: '债券研究', title: '债券研究', root: '.research-block' },
  { slug: '16-research-commodity', menu: '商品研究', title: '商品研究', root: '.research-block' },
  { slug: '17-research-equity', menu: '股票研究', title: '股票研究', root: '.research-block' },
]

export async function login(page) {
  if (!E2E_PASSWORD) {
    throw new Error('拿不到口令：请设置 E2E_PASSWORD，或在仓库根 .env 里提供 ADMIN_PASSWORD')
  }
  await page.goto('/', { waitUntil: 'domcontentloaded' })
  await page.waitForSelector('form.login', { timeout: 30_000 })
  await page.fill('form.login input[autocomplete="username"]', E2E_USER)
  await page.fill('form.login input[type="password"]', E2E_PASSWORD)
  await Promise.all([
    page.waitForSelector('nav.side', { timeout: 30_000 }),
    page.click('form.login button[type="submit"]'),
  ])
  // 菜单是登录后异步拉的，等第一项渲染出来再动
  await page.waitForSelector('nav.side .nav-group button', { timeout: 30_000 })
}

/** 收集失败的网络请求与未捕获的 JS 异常。favicon 的 404 忽略。 */
export function watchFailures(page) {
  const failures = []
  const pageErrors = []
  page.on('response', (res) => {
    if (res.status() >= 400 && !res.url().includes('favicon.ico')) {
      failures.push(`${res.status()} ${res.request().method()} ${res.url()}`)
    }
  })
  page.on('pageerror', (err) => pageErrors.push(err.message))
  return { failures, pageErrors }
}

export function ensureShotDir() {
  mkdirSync(SHOT_DIR, { recursive: true })
  return SHOT_DIR
}
