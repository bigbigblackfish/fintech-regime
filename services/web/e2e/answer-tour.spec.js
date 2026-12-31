// 答辩动线 E2E —— 九站主线 + 补充页。
//
// 跑法（services/web 目录下）：
//   npm run e2e            跑全部
//   npm run e2e -- --grep 主线   只跑主线
//
// 产出：
//   e2e/screenshots/*.png   1920×1080 截图集，可直接当演示视频分镜
//   e2e/.report/index.html  HTML 报告
//
// 断言口径（都是稳定语义，不做像素比对，避免行情数据每天变导致假失败）：
//   1. 菜单项点得开，页面标题出现
//   2. 该页的关键容器真的渲染出来了
//   3. 没有任何 4xx/5xx 请求、没有未捕获的 JS 异常
//
// 第 3 条是这轮 E2E 的主要价值：2026-11-01 就是靠它抓出
// /api/v1/gyzq/conclusions 在 ClickHouse 内存吃紧时返回 500。

import { test, expect } from '@playwright/test'
import {
  login,
  watchFailures,
  ensureShotDir,
  MAIN_TOUR,
  EXTRA_TOUR,
  RESEARCH_TOUR,
} from './helpers.js'

let context
let page
let failures
let pageErrors

test.beforeAll(async ({ browser }) => {
  context = await browser.newContext({
    viewport: { width: 1920, height: 1080 },
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
  })
  page = await context.newPage()
  failures = []
  pageErrors = []
  await login(page)
})

test.afterAll(async () => {
  if (context) await context.close()
})

/** 进入一页并等它渲染完。 */
async function openView(spec) {
  const button = page.locator(`nav.side button[title="${spec.menu}"]`)
  await expect(button).toBeVisible()
  await button.click()
  const content = page.locator('main.content')
  await expect(content).toBeVisible()
  await expect(
    content.getByText(spec.title, { exact: spec.exact !== false }).first(),
  ).toBeVisible({ timeout: 20_000 })
  if (spec.root) {
    await expect(content.locator(spec.root).first()).toBeVisible()
  }
  if (spec.minCanvas) {
    // echarts 是异步初始化的：标题先出现，canvas 后到。先等第一个 canvas 出来再数。
    await expect(content.locator('canvas').first()).toBeVisible({ timeout: 20_000 })
    const canvasCount = await content.locator('canvas').count()
    expect(canvasCount, `页面 ${spec.menu} 的图表数量不足`).toBeGreaterThanOrEqual(spec.minCanvas)
  }
  if (spec.minText) {
    // 列表是异步拉的：标题和容器先渲染，条目后到。这里必须等文本出现再断言，
    // 否则会偶发地拿还没填内容的容器去比对。
    await expect(
      content.getByText(spec.minText, { exact: false }).first(),
    ).toBeVisible({ timeout: 20_000 })
  }
  // 等图表画完再截图，否则截到半张
  await page.waitForTimeout(1200)
}

function makeSuite(name, tour) {
  test.describe(name, () => {
    for (const spec of tour) {
      test(`${spec.slug} ${spec.menu}`, async () => {
        const before = failures.length
        const beforeErr = pageErrors.length
        await openView(spec)

        const shot = `${ensureShotDir()}/${spec.slug}.png`
        await page.screenshot({ path: shot })

        const newFailures = failures.slice(before)
        const newErrors = pageErrors.slice(beforeErr)
        expect(newErrors, `页面 ${spec.menu} 出现未捕获 JS 异常`).toEqual([])
        expect(newFailures, `页面 ${spec.menu} 有失败请求`).toEqual([])
      })
    }
  })
}

makeSuite('答辩主线九站', MAIN_TOUR)
makeSuite('补充页面', EXTRA_TOUR)
makeSuite('研究空间五页', RESEARCH_TOUR)
