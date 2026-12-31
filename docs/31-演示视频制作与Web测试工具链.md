# 31 · 演示视频制作与 Web 测试工具链

> 面向答辩准备的两件事：**演示视频**（赛题硬指标：MP4 / 1080p / 5 分钟以内）
> 和 **Web 回归测试**（Playwright E2E + 1080p 截图集）。
> 两者共用同一批产物：E2E 跑出来的截图集就是视频分镜。

---

## 一、演示视频

### 1.1 赛题硬指标与本仓库的守门脚本

赛题对演示视频的三条要求，逐条对应到脚本里的检查项：

| 赛题要求 | 检查项 | 判定 |
| :--- | :--- | :--- |
| 格式 MP4 | 格式为 MP4 | `ftyp` 品牌属于 MP4 家族 |
| 1080p | 分辨率为 1920×1080 | 视频轨 sample entry 的宽高 |
| 5 分钟以内 | 时长不超过 300 秒 | `mvhd` 的 duration / timescale |

`delivery/check_video.py` 直接解析 MP4 容器（`moov` / `mvhd` / `tkhd` / `stsd`），
**不依赖 ffprobe**，所以在没有 ffmpeg 的同学机器上也能跑。

```powershell
# 质检（退出码 0 = 通过，1 = 有项目不通过）
python delivery/check_video.py 录屏.mp4

# 严格一点，留 5 秒余量
python delivery/check_video.py --max-seconds 295 录屏.mp4

# 机器可读
python delivery/check_video.py --json 录屏.mp4
```

> 这道闸门不是摆设。2026-10-25 交付评审时，仓库根目录那两个哈希文件名的 mp4
> 实测是 **960×576 / 960×640**，而且长度 42 分钟 / 18 分钟，
> 两条硬指标都不满足。当时没有自动校验，靠人肉看才拦住。

### 1.2 录制：OBS Studio（本机已装 32.2.2）

选 OBS 的三个理由：来源可分离（录错了不用重录整段）、直接输出 MP4 (H.264)、
支持热键录制。

推荐设置：

| 项 | 值 | 说明 |
| :--- | :--- | :--- |
| 基础分辨率 / 输出分辨率 | 1920×1080 | 赛题要的就是这个，别用别的 |
| 帧率 | **30 fps** | 60 fps 只会让体积翻倍，评委看不出来，却更容易顶破 5 分钟 |
| 编码器 | x264 / H.264 | 与质检脚本的判定一致 |
| 码率 | 6000–8000 Kbps、关键帧间隔 2 秒 | 5 分钟约 250–300 MB |
| 输出格式 | **MP4 / H.264**（不要 MKV） | 直接落盘就是可交的文件 |
| 容器 | 媒体播放 → MP4 | |
| 录像路径 | 固定到一个目录 | OBS 默认带日期文件名，容易攒出一堆"哈希名.mp4" |

来源布局建议（OBS 的「场景」功能）：

- 场景 1「浏览器」：只放浏览器窗口，1920×1080 全屏
- 场景 2「人 + 屏幕」：浏览器铺满 + 摄像头小窗放右下角
- 场景 3「收尾」：PowerPoint 或 README 的项目概览页

热键建议：录/停一个键、切场景一个键。翻页和操作节奏由讲解人控制。

### 1.3 剪辑与字幕：剪映 CapCut（Windows 版）

自动中文字幕是它最大的价值——赛题视频常有大量中文旁白，
剪映一键出字幕并烧录，省掉手工听写。可用功能：自动字幕、关键帧、变速、
片段裁剪。缺点是云功能要联网；只用剪辑与字幕即可，不必开 AI 特效。

### 1.4 压制：ffmpeg（按需装，或用本机已有的）

如果录出来的片子分辨率/时长不合规，用 ffmpeg 一次性修好：

```bash
ffmpeg -i 录屏.mp4 \
  -vf "scale=1920:1080" \
  -c:v libx264 -crf 20 -preset medium \
  -c:a aac -b:a 128k \
  -movflags +faststart \
  -t 290 \
  成片.mp4
```

- `-crf 20` 质量与体积的平衡点（越小越清晰、体积越大）
- `-movflags +faststart` 把 moov 挪到文件头，浏览器和播放器能秒开
- `-t 290` 直接压到 4 分 50 秒，留 10 秒余量

> 本机 PATH 里没有 ffmpeg。Playwright 自带一个（`%LOCALAPPDATA%\ms-playwright\ffmpeg-1011\ffmpeg-win64.exe`），
> 但那是**精简版**，只认 webm，解不了 MP4、也不支持 `-movflags`，不能拿来转码。
> 要转 MP4 请装完整版 ffmpeg。

### 1.5 五分钟怎么分

按答辩动线的九站排，给出建议配比：

| 段落 | 建议时长 | 讲什么 |
| :--- | :--- | :--- |
| 开场：系统与团队 | 20 s | 赛题要求、我们做了什么、栈是什么 |
| 一屏看板 | 40 s | 一屏看清市场状态——这是最强的一屏，先亮它 |
| 投资看板 + 升级板 | 50 s | 美林时钟、横截面信号、库里真实数据对照文档 |
| 状态热力图 | 25 s | 横截面分布与拥挤度 |
| 新闻资讯 | 25 s | 舆情接入与可追溯性 |
| 数据浏览器 | 35 s | 任一序列从哪来、怎么下钻 |
| 主办方面板 | 35 s | 主办方五组结论，口径与可得时刻 |
| 模型库 + 交叉研究 | 40 s | 模型资产登记、跨资产交叉 |
| 数据接入 / 运行日志 | 15 s | 数据是活的可追溯的 |
| 收尾 | 15 s | 一句话说清技术选型的关键取舍 |
| **合计** | **300 s** | 留 10 s 余量 → `-t 290` |

录制建议：**分段落录**，每段单独一个文件，最后在剪映里拼。
全程一条命中的话，中间任何一处卡顿都要整段重来。

---

## 二、Web 回归测试（Playwright E2E）

### 2.1 跑法

```bash
cd services/web
npm install                # 首次
npm run e2e                # 全部 17 页
npm run e2e -- --grep 主线  # 只跑答辩主线九站
npm run e2e -- --ui        # 带界面调试
```

产物：

| 路径 | 内容 |
| :--- | :--- |
| `services/web/e2e/screenshots/*.png` | **1920×1080 截图集**，17 张，直接当视频分镜 |
| `services/web/e2e/.report/index.html` | HTML 报告 |
| `services/web/e2e/.artifacts/` | 失败时的 trace 与截图 |

### 2.2 为什么是 Playwright

- 本机已全局装好 1.62.0，Chromium 1234 已下载，**跑起来不用再下任何东西**
- 配置里写死 `channel: 'chromium'`，复用完整版 Chromium；
  不指定的话 Playwright 默认要 `chromium_headless_shell`，那个没装会直接报错
- 自带 1920×1080 截图与录像能力，视频素材和回归基线一份产出

### 2.3 断言口径

刻意**不做像素比对**——行情数据每天变，像素基线必然天天假失败。改用稳定语义：

1. 侧栏菜单点得开，页面标题出现
2. 该页的关键容器真的渲染出来（`root` 选择器）
3. **没有任何 4xx/5xx 请求**（`favicon.ico` 除外），没有未捕获的 JS 异常

第 3 条价值最大。2026-11-01 就是靠它抓出
`GET /api/v1/gyzq/conclusions` 在 ClickHouse 内存吃紧时返回 500，
汇率 / 商品 / 宏观三页直接崩——答辩时正好点进去就废。

### 2.4 页面分组

| 组 | 页数 | 内容 |
| :--- | :--- | :--- |
| 答辩主线九站 | 9 | 状态看板 → 一屏看板 → 投资看板 → 状态热力图 → 新闻资讯 → 数据浏览器 → 主办方面板 → 模型库 → 交叉研究 |
| 补充页面 | 3 | 投资看板升级版、数据接入、运行日志 |
| 研究空间五页 | 5 | 宏观、汇率、债券、商品、股票 |

研究空间五页单独成组，因为它们共用 `/api/v1/gyzq/conclusions`——
这个接口一旦出问题，五页里会有几页崩，必须一起进回归。

### 2.5 加新页面

`services/web/e2e/helpers.js` 里的三张表（`MAIN_TOUR` / `EXTRA_TOUR` / `RESEARCH_TOUR`）
各加一条即可：

```js
{ slug: '18-新页面', menu: '侧栏按钮的 title', title: '页面标题', root: '.容器类名' }
```

- `menu` 用侧栏按钮的 `title` 属性（前端渲染的是 `item.label`），比按钮文案稳，
  因为按钮里同时有展开态和收起态两份文本
- `title` 默认精确匹配；标题带后缀时加 `exact: false`
- `root` 选该页真实存在的容器类名（用浏览器控制台查）
- `minCanvas` / `minText` 可选，用于图表页和模型列表页的额外断言

### 2.6 账号与地址

- 地址：`E2E_BASE_URL`，默认 `http://localhost:4888`（`.env` 里的 `WEB_PORT`）
- 账号：`E2E_USER` / `E2E_PASSWORD`，默认从仓库根 `.env` 的 `ADMIN_PASSWORD` 取
- 前端把 token 放在 **sessionStorage**，而 Playwright 的 `storageState` 只保存
  cookie 和 localStorage，所以登录态没法复用——脚本因此在一个 context 里登录一次、
  串行走完全部页面

---

## 三、两条门禁怎么接进交付审核

```powershell
# 单元测试 + 覆盖率
$env:PYTHONPATH='packages/core'
python -m pytest tests/ -q --cov=packages --cov=services

# 前端 E2E
cd services/web; npm run e2e

# 视频成片
python delivery/check_video.py 成片.mp4
```

三者都可以挂到 `deploy/audit/check_delivery.sh` 里作为提交前的自检。
