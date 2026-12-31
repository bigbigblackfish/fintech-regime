import { chromium } from '../services/web/node_modules/playwright-core/index.mjs'
import { readFileSync, existsSync } from 'node:fs'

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
if (!password) throw new Error('no password')

const browser = await chromium.launch({ channel: 'chromium', headless: true })
const context = await browser.newContext({
  viewport: { width: 1920, height: 1080 },
  locale: 'zh-CN',
  timezoneId: 'Asia/Shanghai',
  recordVideo: { dir: './frames', size: { width: 1920, height: 1080 } },
})
const page = await context.newPage()
const errors = []
page.on('pageerror', (e) => errors.push(e.message))
await page.goto('http://localhost:4888/', { waitUntil: 'domcontentloaded' })
await page.waitForSelector('form.login', { timeout: 30000 })
await page.fill('form.login input[autocomplete="username"]', user)
await page.fill('form.login input[type="password"]', password)
await Promise.all([
  page.waitForSelector('nav.side', { timeout: 30000 }),
  page.click('form.login button[type="submit"]'),
])
await page.waitForSelector('nav.side .nav-group button', { timeout: 30000 })
await page.waitForTimeout(1500)
await page.screenshot({ path: './frames/smoke.png' })
console.log(JSON.stringify({ url: page.url(), title: await page.title(), errors, menus: await page.locator('nav.side button[title]').count() }))
await context.close()
await browser.close()
