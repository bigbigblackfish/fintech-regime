// 用 HTML/CSS 绘制两张清晰的架构说明图，渲染为 1920x1080 PNG。
// 原 mermaid SVG 在 Chromium 下字体度量异常、文字溢出节点，故改为自绘。
import { chromium } from '../services/web/node_modules/playwright-core/index.mjs'

const framework = `<!doctype html><html><head><meta charset="utf-8"><style>
*{box-sizing:border-box;margin:0;padding:0}
body{width:1920px;height:1080px;background:#0a1120;color:#dce6f2;font-family:'Microsoft YaHei',sans-serif;overflow:hidden}
.bar{position:absolute;top:0;left:0;width:1920px;height:6px;background:#1e4e79}
.label{position:absolute;top:40px;left:76px;color:#9fc4ea;font-size:27px;letter-spacing:2px}
.title{position:absolute;top:88px;left:76px;color:#fff;font-size:46px;font-weight:700}
.canvas{position:absolute;top:170px;left:76px;width:1768px;height:860px;display:flex;flex-direction:column;gap:18px}
.row{display:flex;align-items:stretch;gap:20px;justify-content:center}
.layer{position:relative;border:1px solid #23405f;border-radius:12px;background:#0e1a2c;padding:16px 18px 18px;display:flex;flex-direction:column}
.layer .cap{position:absolute;top:-13px;left:18px;background:#0a1120;padding:0 10px;color:#5fa8e0;font-size:17px;font-weight:700;letter-spacing:1px}
.cards{display:flex;gap:14px;flex:1;align-items:center}
.card{flex:1;min-width:0;background:#14263d;border:1px solid #2d4a68;border-radius:9px;padding:14px 12px;text-align:center;color:#eaf2fb;font-size:19px;font-weight:600;line-height:1.4}
.card small{display:block;color:#89a9c9;font-size:14px;font-weight:400;margin-top:5px;line-height:1.35}
.L1{width:780px;height:118px}.L2{width:1180px;height:118px}.L3{width:1500px;height:140px}.L4{width:1768px;height:150px}
.arrow{color:#3d6b96;font-size:22px;text-align:center;line-height:6px}
.flow{position:absolute;right:76px;top:40px;color:#5f7d9e;font-size:15px}
</style></head><body>
<div class="bar"></div><div class="label">架构说明 · 四层架构</div><div class="title">从多源数据到投研服务，四层解耦</div>
<div class="canvas">
  <div class="row"><div class="layer L1"><div class="cap">① 数据接入 · DATA SOURCE</div><div class="cards">
    <div class="card">行情日线<small>A股 / 指数 / 债券 / 商品 / 汇率</small></div>
    <div class="card">宏观指标<small>PMI / CPI / M2 / Shibor</small></div>
    <div class="card">舆情研报<small>新闻 / 公告 / PDF</small></div>
  </div></div></div>
  <div class="arrow">▼</div>
  <div class="row"><div class="layer L2"><div class="cap">② 存储底座 · STORAGE</div><div class="cards">
    <div class="card">ClickHouse<small>时序行情 · 按月分区</small></div>
    <div class="card">MySQL<small>元数据 / 特征 / 队列</small></div>
    <div class="card">Redis<small>热特征缓存</small></div>
    <div class="card">MinIO<small>非结构化文档</small></div>
  </div></div></div>
  <div class="arrow">▼</div>
  <div class="row"><div class="layer L3"><div class="cap">③ 特征与模型 · FEATURE &amp; MODEL</div><div class="cards">
    <div class="card">日频特征<small>波动 / 动量 / 相关 / 风险</small></div>
    <div class="card">PCA 降维<small>市场级共同因子</small></div>
    <div class="card">HMM 状态识别<small>牛 / 熊 / 震荡 · 后验概率</small></div>
    <div class="card">异常与变点<small>异常检测 / PELT 分段</small></div>
  </div></div></div>
  <div class="arrow">▼</div>
  <div class="row"><div class="layer L4"><div class="cap">④ 服务与呈现 · SERVICE &amp; UI</div><div class="cards">
    <div class="card">数据服务<small>REST · 行情 / 质量 / 血缘</small></div>
    <div class="card">特征服务<small>REST + GraphQL</small></div>
    <div class="card">预警服务<small>规则引擎 · WebSocket</small></div>
    <div class="card">自研 Web<small>看板 / 热力图 / 研究</small></div>
  </div></div></div>
</div></body></html>`

const topology = `<!doctype html><html><head><meta charset="utf-8"><style>
*{box-sizing:border-box;margin:0;padding:0}
body{width:1920px;height:1080px;background:#0a1120;color:#dce6f2;font-family:'Microsoft YaHei',sans-serif;overflow:hidden}
.bar{position:absolute;top:0;left:0;width:1920px;height:6px;background:#1e4e79}
.label{position:absolute;top:40px;left:76px;color:#9fc4ea;font-size:27px;letter-spacing:2px}
.title{position:absolute;top:88px;left:76px;color:#fff;font-size:46px;font-weight:700}
.zone{position:absolute;border:1px dashed #2a4562;border-radius:14px}
.zt{position:absolute;color:#5fa8e0;font-size:16px;font-weight:700;letter-spacing:1px}
.node{position:absolute;background:#14263d;border:1px solid #2d4a68;border-radius:10px;padding:12px 14px;text-align:center;font-size:19px;font-weight:600;color:#eaf2fb;line-height:1.35}
.node small{display:block;color:#89a9c9;font-size:13px;font-weight:400;margin-top:4px}
.node.hl{background:#173353;border-color:#3d78ad}
.node.store{background:#102a24;border-color:#2e6b58;color:#d6f2e6}
.node.store small{color:#7fbca6}
.lbl{position:absolute;color:#6f92b6;font-size:14px}
</style></head><body>
<div class="bar"></div><div class="label">架构说明 · 服务拓扑</div><div class="title">微服务分层，统一存储，实时推送</div>
<div class="zone" style="top:170px;left:76px;width:1768px;height:250px"></div>
<div class="zt" style="top:182px;left:96px">接入与计算层</div>
<div class="node" style="top:220px;left:120px;width:300px">Kafka 消息队列<small>行情 / 事件流</small></div>
<div class="node" style="top:220px;left:470px;width:300px">Flink 实时计算<small>日窗特征 · Checkpoint</small></div>
<div class="node" style="top:220px;left:820px;width:300px">批处理 ETL<small>特征宽表 / 模型试算</small></div>
<div class="node" style="top:220px;left:1170px;width:300px">质量探针<small>完整 / 一致 / 时效</small></div>
<div class="node" style="top:220px;left:1520px;width:290px">采集 Worker<small>多源入队与调度</small></div>
<div class="lbl" style="top:348px;left:96px">▼　统一数据模型与分层入库　▼</div>
<div class="zone" style="top:440px;left:76px;width:1768px;height:230px"></div>
<div class="zt" style="top:452px;left:96px">存储层</div>
<div class="node store" style="top:492px;left:120px;width:330px">ClickHouse<small>ODS / DWS / ADS 分层</small></div>
<div class="node store" style="top:492px;left:500px;width:330px">MySQL<small>元数据 / 审计 / 特征目录</small></div>
<div class="node store" style="top:492px;left:880px;width:330px">Redis<small>热特征 / 短缓存</small></div>
<div class="node store" style="top:492px;left:1260px;width:330px">MinIO<small>PDF / 公告 / 研报</small></div>
<div class="zone" style="top:690px;left:76px;width:1768px;height:230px"></div>
<div class="zt" style="top:702px;left:96px">服务与呈现层</div>
<div class="node hl" style="top:742px;left:120px;width:330px">数据服务 8001<small>REST · 行情 / 质量 / 血缘</small></div>
<div class="node hl" style="top:742px;left:500px;width:330px">特征服务 8002<small>REST + GraphQL · HMM</small></div>
<div class="node hl" style="top:742px;left:880px;width:330px">预警服务 8003<small>规则引擎 · WebSocket 推送</small></div>
<div class="node hl" style="top:742px;left:1260px;width:330px">合规服务 8004<small>分级 / 披露 / 审计</small></div>
<div class="lbl" style="top:700px;left:1640px">Web 工作台 5173</div>
</body></html>`

const browser = await chromium.launch({ channel: 'chromium', headless: true })
const page = await browser.newPage({ viewport: { width: 1920, height: 1080 }, deviceScaleFactor: 1 })
for (const [html, out] of [[framework, './frames/arch-framework.png'], [topology, './frames/arch-topology.png']]) {
  await page.setContent(html, { waitUntil: 'load' })
  await page.waitForTimeout(400)
  await page.screenshot({ path: out })
  console.log('rendered', out)
}
await browser.close()
