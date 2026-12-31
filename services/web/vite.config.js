import { defineConfig } from 'vite'
import react from '@vitejs/plugin-react'

// ============================================================
// 前端接口基址策略
//
// 不用「前端硬编码后端绝对地址」——那样会同时踩两个坑：
//   1. 跨源：页面在 127.0.0.1:5173，若接口基址是 localhost 就是不同源；
//   2. IPv6：macOS 上 localhost 先解析成 ::1，而容器发布端口常只监听 IPv4，
//      浏览器 fetch 直接抛 TypeError: Failed to fetch。
//
// 解法：dev server 做反向代理，浏览器只发同源相对路径请求，
// 由 vite 在容器网络内转发到对应服务，从根上消除 CORS 与 localhost 歧义。
// 生产构建另有服务端 CORSMiddleware 兜底（见 services/*/service/app.py）。
// ============================================================

const DATA_SVC = process.env.DATA_SVC_URL || 'http://data-svc:8001'
const COMP_SVC = process.env.COMP_SVC_URL || 'http://compliance-svc:8004'
const FEAT_SVC = process.env.FEAT_SVC_URL || 'http://feature-svc:8002'
const ALERT_SVC = process.env.ALERT_SVC_URL || 'http://alert-svc:8003'
// 演示视频 agent 跑在宿主机（Nov/Playwright/FFmpeg 在宿主机），容器内经 host.docker.internal 访问。
const DV_AGENT = process.env.DV_AGENT_URL || 'http://host.docker.internal:8099'

export default defineConfig({
  plugins: [react()],
  server: {
    host: '0.0.0.0',
    port: 5173,
    strictPort: true,
    proxy: {
      // data-svc：/health、/ready、/api/v1/bars ...
      '/api/v1/demo': { target: DATA_SVC, changeOrigin: true },
      '/api/v1/bars': { target: DATA_SVC, changeOrigin: true },
      '/api/v1/browser': { target: DATA_SVC, changeOrigin: true },
      '/api/v1/breadth': { target: DATA_SVC, changeOrigin: true },
      '/api/v1/ingestion': { target: DATA_SVC, changeOrigin: true },
      '/api/v1/unstruct': { target: DATA_SVC, changeOrigin: true },
      '/api/v1/ops': { target: DATA_SVC, changeOrigin: true },
      '/api/v1/mcp': { target: DATA_SVC, changeOrigin: true },
      '/api/v1/features': { target: DATA_SVC, changeOrigin: true },
      '/api/v1/quality': { target: DATA_SVC, changeOrigin: true },
      '/api/v1/lineage': { target: DATA_SVC, changeOrigin: true },
      '/health': { target: DATA_SVC, changeOrigin: true },
      '/ready': { target: DATA_SVC, changeOrigin: true },
      // 特征服务与数据服务都有 /api/v1/features，浏览器用前缀分开。
      '/feat': {
        target: FEAT_SVC,
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/feat/, ''),
      },
      '/alert': {
        target: ALERT_SVC,
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/alert/, ''),
      },
      '/ws/alerts': {
        target: ALERT_SVC,
        changeOrigin: true,
        ws: true,
      },
      // compliance-svc：前端统一加 /comp 前缀，这里剥掉再转发
      '/comp': {
        target: COMP_SVC,
        changeOrigin: true,
        rewrite: (p) => p.replace(/^\/comp/, '')
      },
      // 演示视频宿主机 agent：/dvapi/config、/dvapi/generate ...
      '/dvapi': {
        target: DV_AGENT,
        changeOrigin: true,
        headers: { 'X-DV-Token': process.env.DV_AGENT_TOKEN || '' },
        rewrite: (p) => p.replace(/^\/dvapi/, ''),
      }
    }
  },
  // 保留构建期注入能力：显式设置 VITE_API_BASE 时以其为准（脱离 dev server 部署）
  define: {
    __API_BASE__: JSON.stringify(process.env.VITE_API_BASE || ''),
    __COMP_BASE__: JSON.stringify(process.env.VITE_COMP_BASE || '/comp')
  }
})