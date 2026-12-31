// Playwright 配置 —— 答辩动线 E2E + 1080p 截图集
//
// 三个要点：
// 1. channel: 'chromium' 复用本机 ms-playwright 缓存里的完整版 Chromium。
//    Playwright 默认的无头模式要 chromium_headless_shell，那个没装；
//    指定 channel 后直接用已下载的完整版，不触发任何下载。
// 2. viewport 固定 1920×1080：截图就是赛题要求的 1080p 素材，顺带当回归基线。
// 3. workers: 1：整套栈跑在同一台机器上，串行跑避免并发压垮 ClickHouse
//    （ClickHouse 只有 1GB 内存预算，并发查询会触发 MEMORY_LIMIT_EXCEEDED）。

import { defineConfig } from '@playwright/test'

const baseURL = process.env.E2E_BASE_URL || 'http://localhost:4888'

export default defineConfig({
  testDir: './e2e',
  outputDir: './e2e/.artifacts',
  fullyParallel: false,
  workers: 1,
  forbidOnly: Boolean(process.env.CI),
  retries: process.env.CI ? 1 : 0,
  timeout: 90_000,
  expect: { timeout: 15_000 },
  reporter: [
    ['list'],
    ['html', { outputFolder: 'e2e/.report', open: 'never' }],
  ],
  use: {
    baseURL,
    channel: 'chromium',
    viewport: { width: 1920, height: 1080 },
    locale: 'zh-CN',
    timezoneId: 'Asia/Shanghai',
    trace: 'retain-on-failure',
    screenshot: 'only-on-failure',
    video: 'off',
    actionTimeout: 20_000,
    navigationTimeout: 30_000,
  },
  projects: [
    {
      name: 'chromium-1080p',
      use: { browserName: 'chromium' },
    },
  ],
})
