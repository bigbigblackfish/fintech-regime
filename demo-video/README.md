# 具备竞争优势的应用演示视频——制作要求与执行步骤

> 更新时间：2026-12-31 —— 新闻镜头固定采公告 PDF；主办方脱敏研报不入镜，见分镜「选材」说明。
> 适用对象：上海科技大学第一届金融科技竞赛「金融市场状态识别与智能投研平台」参赛作品
> 本文所有命令、路径、参数均取自本项目真实配置（截至 2026-11-20），可直接照抄执行；数据取自运行中的真实页面，不使用虚构占位。
> 当前成片：`regime-demo-pro.mp4`（4 分 40 秒 / 1920×1080 / H.264+AAC / 仅旁白无背景音乐）。采集须等页面数据加载完成后再截图。

## 平台化触发（推荐，应用更新后用）

项目已在「系统管理」新增 **LLM 配置** 与 **演示视频** 两个菜单，可在网页上一键重建视频，无需手工跑脚本：

1. 启动宿主机 agent：`bash demo-video/agent/start.sh`（仅监听 127.0.0.1:8099，需 `.env` 的 `LLM_CONFIG_SECRET`）；
2. 管理员登录平台 → 系统管理 → **LLM 配置**：填外部 API 的 URL / KEY / 模型名 → 测试连通（不走自有网关）；
3. 系统管理 → **演示视频**：选音色/语速、可选「调用 LLM 改写文案」→ 重新生成 → 看进度 → 下载产物；
4. 每次生成归档到 `demo-video/runs/<job_id>/`，自动保留最近 3 版。

前端经 Vite `/dvapi` 代理直连宿主机 agent；脚本仍在宿主机原地运行（Playwright/FFmpeg/edge-tts 都在宿主机），feature-svc 容器不参与。详细设计见 `docs/41-系统管理新增LLM配置与演示视频功能-规划.md`。下文为**纯手工制作**流程，供脱离平台时独立使用。

---

## 1. 目标与定位

演示视频在初赛材料评审中占 **20% 权重**（赛题通知 §5.1），是唯一能「让评委在几分钟内看懂系统全貌」的动态材料。它不是录屏堆砌，而是**在硬约束内，用真实画面 + 清晰叙事 + 可听觉讲解，证明三件事**：

1. 系统真的跑得起来（规避「无法启动」淘汰红线的主观印象风险）；
2. 架构设计合理、模型应用有据（对应高权重评分维度）；
3. 工程规范、交付完整（一键启动、测试、API）。

**硬约束**（赛题通知 §4.1、§4.3）：

| 项目 | 要求 | 本成片 |
|---|---|---|
| 格式 | MP4 | ✅ |
| 分辨率 | 1080p（1920×1080） | ✅ |
| 时长 | ≤ 5 分钟 | ✅ 4:12，留 48 秒余量 |
| 必含内容 | **功能演示 + 架构说明** | ✅ 15 个功能镜头 + 2 个架构镜头 |

> ⚠️ 「架构说明」是赛题明确必含项，缺此项直接失分。本片用两张自绘架构图 + 对应解说词覆盖（见 §4 步骤 5）。

---

## 2. 优势判定标准

### 2.1 赛题评分维度 → 视频落点映射

| 评分维度（§5.2） | 视频中如何体现 | 本片对应镜头 |
|---|---|---|
| 系统架构设计（高权重） | 架构说明镜头，讲清分层与数据流 | `arch:framework`、`arch:topology` |
| 模型应用适配性（高权重） | 展示状态识别结果、画像解释、连续运行 | 状态看板、热力图、模型库、交叉研究 |
| 数据库设计 | 讲清存储选型与分区策略 | 架构图数据底座层、数据浏览器 |
| 编码质量及性能 | 展示运行日志、可观测性、响应时间读数 | 运行日志、一屏看板 |
| 工程规范 | 展示一键启动、测试与覆盖率、API 完备 | 片尾卡（228 项测试 / 覆盖率 52% / REST+GraphQL+WebSocket） |
| AI 协作规范 | 解说词注明方法来源、数字可追溯 | 全片字幕与文案 note |

### 2.2 高分片 vs 平庸片（评委视角）

| 维度 | ❌ 平庸做法 | ✅ 优势做法（本片标准） |
|---|---|---|
| 画面来源 | 静态 PPT 截图、示意图 | Playwright 实时登录真实系统采集，带真实数据 |
| 架构说明 | 口播「我们用了微服务」无图 | 两张 1080p 架构图，逐层讲清数据→特征→模型→服务 |
| 音画关系 | 固定时长镜头 + 无关音乐 | 先配音后定时长，旁白讲完正好切画面 |
| 音轨 | 嘈杂音乐压过人声 | 纯旁白、音量 -0.2dB 峰值不削波，无干扰 |
| 字幕 | 大段文字铺满屏幕 | 一行主标题 + 编号角标，半透明底条不挡数据 |
| 数据 | 虚构「准确率 99%」 | 所有数字取自 README / 技术方案真实状态，性能不虚报 |
| 节奏 | 一镜到底无起伏 | 片头→痛点→架构→三任务→亮点→收尾，18 段递进 |

### 2.3 三条自检红线（视频层面）

- ✗ 画面与解说不符（讲数据底座却显示新闻页）→ 音画严格按 `timing.json` 绑定；
- ✗ 出现 5 分钟超时 → 成片必须实测时长；
- ✗ 数字无法追溯 → 文案 note 字段写明依据，性能类结论宁可不写。

---

## 3. 制作要求清单（交付前逐项勾选）

**内容要求**
- [ ] 含片头（赛事名 + 系统名）与片尾（亮点总结）
- [ ] ≥2 个架构说明镜头，覆盖分层架构与服务拓扑
- [ ] 功能演示覆盖三大任务：数据接入（任务一）、特征与状态识别（任务二）、可视化服务（任务三）
- [ ] 解说词有叙事结构，不是页面报幕

**技术要求**
- [ ] MP4 / 1920×1080 / H.264 视频 / AAC 音频 / ≤5 分钟
- [ ] 字幕中文无乱码、无裁切
- [ ] 完整解码 0 错误
- [ ] 音量峰值 ≤ -1dB（不削波）、均值 -30~-20dB

**数据真实性**
- [ ] 画面来自真实运行的系统（非 mock / 非设计稿）
- [ ] 字幕数字可追溯到 README / 技术方案 / 页面读数
- [ ] 未宣称未经验证的性能达标结论

**音频要求**
- [ ] 旁白清晰、与画面同步（每段旁白落在该镜头时间内）
- [ ] 无背景音乐干扰（用户明确要求；若需音乐须低音量 ducking）
- [ ] 音轨时长与视频时长一致（误差 < 0.1s）

---

## 4. 执行步骤 SOP

### 前置：工具链核验

| 工具 | 本机路径 / 版本 | 用途 |
|---|---|---|
| 完整版 FFmpeg | `C:\Users\MR\AppData\Local\com.minimax.hub\current\resources\ffmpeg\ffmpeg.exe`（6.1.1，含 libx264 / drawtext / xfade / zoompan） | 合成、字幕、转场 |
| Playwright Chromium | `channel: 'chromium'`，浏览器在 `C:\Users\MR\AppData\Local\ms-playwright\chromium-1255` | 采集真实页面 |
| edge-tts | 官方 PyPI 源安装：`python -m pip install --index-url https://pypi.org/simple edge-tts` | 神经网络配音 |
| Python（含 numpy） | `C:\ShTech\量化\.venv-test\Scripts\python.exe` | 音轨处理 |
| 中文字体 | `C:\Windows\Fonts\msyh.ttc`（常规）、`msyhbd.ttc`（粗体） | drawtext 字幕 |

> ⚠️ Playwright 自带的 FFmpeg 是精简版（仅 VP9/WebM，无 H.264 / 字幕 / concat），**不可**用于合成 MP4。
> 服务前置：`http://localhost:4888/`（Vite 前端，代理后端）须已启动并可用 `.env` 中账号登录。

```bash
# 核验 FFmpeg 能力
FF="/c/Users/MR/AppData/Local/com.minimax.hub/current/resources/ffmpeg/ffmpeg.exe"
"$FF" -hide_banner -encoders 2>&1 | grep libx264
"$FF" -hide_banner -filters 2>&1 | grep -E "drawtext|zoompan|concat"
```

### 步骤 1：撰写文案与分镜（`NARRATION.json`）

**目标**：在 5 分钟内把「为什么做→做了什么→怎么做到→做得怎样」讲完。

**结构模板**（本片 18 段 / 1102 字）：

| 段落 | 内容 | 时长占比 |
|---|---|---|
| 0 | 片头（系统名 + 赛事名） | ~5s |
| 1–2 | 痛点引入 + 方案总览 | ~30s |
| 3–4 | **架构说明**（四层架构 + 服务拓扑） | ~35s |
| 5–14 | 功能演示（按三大任务分组） | ~2min40s |
| 15–16 | 亮点与成果（时点正确性、合规、测试） | ~25s |
| 17 | 片尾（一键启动 + 总结） | ~7s |

**字段结构**（每段）：

```json
{
  "id": "03",
  "visual": "arch:framework",
  "text": "系统按四层组织。上层接入行情、宏观与舆情研报。下面是存储底座：MySQL 管理元数据，ClickHouse 按月分区保存时序……",
  "subtitle": "架构说明 · 四层架构与存储选型",
  "target_dur": 15
}
```

- `visual` 取值：`card:intro` / `card:outro` / `arch:framework` / `arch:topology` / `shot:<截图 slug>`
- `text` 为旁白原文，`subtitle` 为屏幕字幕（须精简到一行）
- `target_dur` 只是预期，实际镜头时长由步骤 3 的配音时长决定
- 文案依据写在顶层 `note` 字段，数字均可追溯

### 步骤 2：采集真实页面（`capture.mjs`）

**目标**：从运行中的系统采集 1920×1080 截图，保证画面真实、数据最新。

```bash
cd /c/ShTech/量化/demo-video
node capture.mjs
```

脚本行为：
- 读取 `../.env` 的 `E2E_USER` / `E2E_PASSWORD`（回退 `ADMIN_PASSWORD`）登录 `http://localhost:4888/`
- 按 `TOUR` 数组逐页点击侧栏菜单，等到该页业务数据出现后再截图（加载文案消失、关键卡片/图表/列表就绪；新闻页会打开首条以便右侧正文可见）
- 每页截图到 `frames/shots/<slug>.png`，记录 `frames/capture-meta.json`
- 捕获 HTTP ≥400 请求与 JS 异常，写入 `failures` / `pageErrors`
- 任一页数据未就绪则该页记失败并以非 0 退出，避免把空白页写进成片

**验收**：输出 `采集完成 {"total":15,"ok":15,"failures":0,"pageErrors":0}`。若某页失败，先看 `capture-meta.json` 里的 error，通常是菜单 title 不匹配、接口未返回，或等待超时。

### 步骤 3：生成配音并校准时长（`generate-tts.py` → `timing.json`）

**目标**：实现音画同步——**先定稿文案，再按每段配音的真实时长反推镜头停留时长**。

```bash
python generate-tts.py
```

脚本行为：
- 用 `NARRATION.json` 的 `voice`（`zh-CN-YunyangNeural`）与 `rate`（`-4%`）逐段生成 `frames/audio/vo-<id>.mp3`
- 用 FFmpeg 读每段实际时长 `vo_dur`
- **镜头时长 = 配音时长 + 0.9s 留白**（段首 0.35s + 段尾 0.55s），写入 `timing.json`
- 打印总时长：`TOTAL vo=235.7s shot=251.9s = 4.20min`

**这是音画同步的核心**：不要用固定秒数切镜头。改文案后必须重跑本步，`timing.json` 是所有下游步骤的唯一时长来源。

### 步骤 4：生成纯旁白音轨（`make-audio.py`）

**目标**：把 18 段配音按 `timing.json` 的时间轴拼成完整音轨，输出 `frames/final-audio.m4a`。

```bash
/c/ShTech/量化/.venv-test/Scripts/python.exe make-audio.py
```

脚本行为：
- 每段起点 = 之前镜头时长之和 + 0.35s，用 numpy 浮点数组叠加到 `vo-track.wav`
- 经 `volume=1.15,alimiter=limit=0.95` 轻微提升并限峰值，编码为 AAC 192k → `final-audio.m4a`

> 用户明确要求去掉背景音乐，脚本已简化为纯旁白。**不要**再加入背景音乐 / ducking；若将来确需音乐，须先征得同意，且音乐音量需低于人声 12dB 以上。

### 步骤 5：制作架构说明画面（`render-arch.mjs`）

**目标**：产出两张 1920×1080 架构图（`frames/arch-framework.png`、`frames/arch-topology.png`）。

```bash
node render-arch.mjs
```

**关键决策**：原 `deploy/demo-diagrams/*.svg`（mermaid 生成）在 Chromium 下字体度量异常、文字溢出节点框，因此改为 **HTML/CSS 自绘**，深蓝科技风，与解说词逐层对应：

- 框架图四层：数据接入 → 存储底座 → 特征与模型 → 服务与工作台
- 拓扑图：数据服务 / 特征服务 / 预警服务 / 合规服务 + 数据流向

**验收**：用图片查看工具核对文字清晰、节点对齐、无裁切无重叠。

### 步骤 6：合成画面与音轨（`build-final.sh`）

**目标**：按 `timing.json` 逐段生成镜头，拼接后与音轨合并成片。

```bash
bash build-final.sh
```

脚本行为：
1. 从 `NARRATION.json` 生成字幕文本文件到 `frames/subs/cap-<id>.txt`
2. 生成片头片尾卡（`card-intro.png` / `card-outro.png`）
3. 逐段套滤镜：`zoompan` 缓慢推近（架构图/卡片用静态 `scale`）+ 底部半透明字幕条 + 顶部装饰线 + 右上角编号 + 首尾淡入淡出 → `frames/final-segments/<id>.mp4`
4. concat 拼接为 `frames/video-only.mp4`
5. 与 `frames/final-audio.m4a` 合并（视频流 copy 不重编码）→ `regime-demo-pro.mp4`

**成片参数**：`-c:v libx264 -preset veryfast -crf 20 -pix_fmt yuv420p`，25fps；`-c:a aac -b:a 192k`；`-movflags +faststart`。

### 步骤 7：校验与交付

```bash
FF="/c/Users/MR/AppData/Local/com.minimax.hub/current/resources/ffmpeg/ffmpeg.exe"

# 1) 规格
"$FF" -hide_banner -i regime-demo-pro.mp4 2>&1 | grep -E "Duration|Stream"

# 2) 完整解码（无输出即通过）
"$FF" -hide_banner -v error -i regime-demo-pro.mp4 -f null -

# 3) 音量
"$FF" -hide_banner -i regime-demo-pro.mp4 -af volumedetect -f null - 2>&1 | grep -E "mean_volume|max_volume"

# 4) 抽帧人工核对（片头 / 架构 / 中段 / 尾段）
for t in 3 65 150 235; do
  "$FF" -hide_banner -loglevel error -ss $t -i regime-demo-pro.mp4 -frames:v 1 -y "frames/check-$t.png"
done
```

**本片校验结果**：4:11.88 / 1920×1080 / H.264+AAC / 解码 0 错误 / 均值 -25.6dB、峰值 -0.2dB。

### 步骤 8：备份与交付

- 成片：`regime-demo-pro.mp4`（当前交付版）
- 带音乐旧版备份：`regime-demo-with-bgm.mp4`（如需找回）
- 初版无声成片：`regime-demo.mp4`（3:25）
- 交付时说明：时长、结构、制作方式、验证结果；用播放器实听一次音轨。

---

## 5. 音画同步核心方法

```
文案定稿(NARRATION.json)
      │
      ▼
edge-tts 逐段配音 ──► 测每段真实时长 vo_dur
      │
      ▼
shot_dur = vo_dur + 0.9s 留白 ──► timing.json（唯一时长源）
      ├──► generate-audio: 按 shot_dur 累计定位每段旁白
      └──► build-final:   按 shot_dur 生成每个镜头
```

**要点**：
- 配音语速固定（本片 `rate=-4%`），字数决定时长；一段 100 字约 30 秒。
- 5 分钟上限要倒推总字数：约 **1100 字**对应 4 分 12 秒（含留白），超过需删减文案。
- 改任一段文案 → 重跑步骤 3（配音+timing）→ 步骤 4（音轨）→ 步骤 6（合成），三步缺一不可，否则音画错位。

---

## 6. 踩坑与解法（实战记录）

| 现象 | 根因 | 解法 |
|---|---|---|
| Playwright 自带 FFmpeg 合成 MP4 报未知编码器 | 精简版仅 VP9/WebM | 改用 MiniMax Hub 完整版 FFmpeg 6.1.1 |
| `drawtext` 报 "Both text and text file provided" | bash 脚本里 fontfile 写成 `C\\:/...`（双反斜杠）吞掉 textfile 参数 | 写**单反斜杠** `C\:/Windows/Fonts/msyhbd.ttc` |
| 字幕含半角 `%` 报 "Stray %" | drawtext 把 `%` 当转义符 | 改用全角 `％`（视觉一致）或 `%%` |
| 中文标点了乱码 / shell 报错 | 命令行内联文本被 shell 转义 | 字幕统一写入纯文本文件，用 `textfile=` 读取 |
| mermaid SVG 架构图文字溢出节点 | Chromium 下字体度量异常 | HTML/CSS 自绘架构图 |
| 4888 的 `/api/v1/model/*` 返回前端 HTML | Vite 只代理部分路径 | 字幕数据改取页面真实读数（截图可见） |
| Node ESM 导入 playwright-core 失败 | 路径格式不对（`/c/...` 不适用） | 用相对路径 `../services/web/node_modules/playwright-core/index.mjs` |
| 音轨比画面短一截 | 音轨未含段间留白 | 音轨按 `timing.json` 的 `shot_dur` 累计定位，不用纯配音拼接 |

---

## 7. 质量检查清单（交付前）

| # | 检查项 | 命令 / 方法 | 通过标准 |
|---|---|---|---|
| 1 | 格式与分辨率 | `ffprobe` / `ffmpeg -i` | MP4 / 1920×1080 / H.264 |
| 2 | 时长 | 同上 | ≤ 5:00 |
| 3 | 音频编码 | 同上 | AAC，非空轨道 |
| 4 | 完整解码 | `ffmpeg -v error -i ... -f null -` | 0 错误 |
| 5 | 音量 | `volumedetect` | 峰值 ≤ -1dB，均值 -30~-20dB |
| 6 | 音画同步 | 抽帧 + 对照 timing.json | 旁白内容与该镜头画面一致 |
| 7 | 片头片尾 | 抽帧 | 文字清晰无乱码 |
| 8 | 架构镜头 | 抽帧 | 图清晰、字幕正常、无裁切 |
| 9 | 必含项 | 人工 | 功能演示 ✔ 架构说明 ✔ |
| 10 | 数据真实性 | 对照 README / 页面 | 数字可追溯、无虚构 |
| 11 | 实听 | 播放器播放 | 旁白清晰、无音乐干扰 |

---

## 8. 产物清单与重跑

| 文件 | 作用 | 何时重跑 |
|---|---|---|
| `NARRATION.json` | 文案、音色、字幕、预期时长 | 改文案 / 改叙事 |
| `capture.mjs` | 采集真实页面截图 | 页面改版 / 数据更新 |
| `render-arch.mjs` | 自绘架构图 | 架构变更 |
| `generate-tts.py` | 配音 + 测时长 → `timing.json` | 文案变更（必跑） |
| `make-audio.py` | 纯旁白音轨 `final-audio.m4a` | 配音变更（必跑） |
| `build-final.sh` | 合成成片 | 画面 / 音轨 / timing 变更（必跑） |
| `timing.json` | 音画时长对齐表（生成物） | 由步骤 3 生成，勿手改 |
| `SHOTLIST.md` | 初版分镜清单（参考） | 仅需了解镜头来源时查阅 |

**完整重跑链**（改文案后）：

```bash
cd /c/ShTech/量化/demo-video
python generate-tts.py                                   # 新配音 + timing
/c/ShTech/量化/.venv-test/Scripts/python.exe make-audio.py  # 新音轨
bash build-final.sh                                      # 新成片
# 若页面也变了，先跑 node capture.mjs；架构变了先跑 node render-arch.mjs
```

**若换音色 / 语速**：只改 `NARRATION.json` 的 `voice` / `rate`，再跑上述三步。可用音色：`zh-CN-YunyangNeural`（专业男声，本片）、`zh-CN-XiaoxiaoNeural`（温暖女声）、`zh-CN-YunxiNeural`（阳光男声）。离线备选：系统 SAPI 中文 Huihui。

---

## 附录 A：时长分配模板

| 段落 | 目标秒数 | 备注 |
|---|---|---|
| 片头 | 5 | 系统名 + 赛事名 |
| 痛点 + 总览 | 30 | 建立问题意识 |
| 架构说明 | 35 | 必含项，两图 |
| 功能演示 | 160 | 三大任务分组 |
| 亮点成果 | 25 | 测试 / 覆盖率 / API |
| 片尾 | 7 | 一键启动 + 总结 |
| **合计** | **262** | 硬上限 300，留 38s 缓冲 |

> 实际按配音时长校准后本片为 252s；模板值用于写文案时估算字数。

## 附录 B：分镜脚本模板

复制以下结构到 `NARRATION.json` 的 `segments`：

```json
{
  "id": "<两位编号，00=片头，17=片尾>",
  "visual": "shot:<截图 slug> | arch:framework | arch:topology | card:intro | card:outro",
  "text": "<旁白原文，口语化，一段一个意思，80~120 字>",
  "subtitle": "<屏幕字幕，≤20 字，一行显示>",
  "target_dur": <预期秒数，约等于 字数/3.5>
}
```

命名规范：截图 slug 与 `capture.mjs` 的 `TOUR` 数组、`SHOTLIST.md` 分镜表保持一致，避免 `build-final.sh` 找不到图片。
