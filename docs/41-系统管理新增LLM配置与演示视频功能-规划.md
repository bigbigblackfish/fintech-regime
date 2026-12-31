# 系统管理新增「LLM 配置」与「演示视频」功能——详细规划

> 状态：**已实施完成，验收通过**｜ 日期：2026-11-20
> 实施结果：6 个 TODO 全部完成，端到端真实跑通（15 页采集→18 段配音→音轨→架构图→合成→解码校验，成片 SUCCEEDED 4:11.89/1080p/解码 0 错误）；IAM 测试 7/7 全绿；原有服务与权限未受影响。详见 §9 验收清单勾选结果。
> 目标：适配后续应用更新，在系统管理中一键重建演示视频；新增 LLM 配置能力用于自动生成解说词。
> 原则：最小化修改、复用现有模式、不引入虚构数据、AI 产出可审查可回滚。
>
> **2026-11-20 决策更新**：① LLM 改为**外部 API 自定义接入**（用户已有 URL + KEY，OpenAI 兼容端点，配置页填写，不走自有网关）；② 生成任务**宿主机调度**（后端全部在 Docker 容器内、无宿主机工具链，故新增宿主机侧轻量 agent，feature-svc 不动）；③ 历史版本**默认保留 3 版**。
>
> **2026-11-21 增量更新**：LLM 配置支持**多方案保存与切换**——`config.json` 升级为 v2 多方案结构（`{version, active, profiles:{name:{…}}}`，读取时自动兼容迁移旧扁平配置）；配置页可「另存为新方案 / 设为当前使用 / 删除方案」与下拉切换已保存方案；文案改写按 active 方案执行，连通测试可指定方案。详见 §5.1/§5.2。

---

## 0. 调研结论（现状）

| 项 | 现状 | 依据 |
|---|---|---|
| 系统管理菜单 | 7 项：演示准备/数据接入/运行日志/接口文档/角色/账号/权限 | `packages/core/iam_catalog.py` CATALOG `group_code="admin"` |
| LLM 配置 | **完全没有**：`.env`、`.env.example` 无 LLM 键；源码无 openai/deepseek/llm 调用 | 全项目 grep 核验 |
| AI 网关 | 项目仅用 `MCP_GATEWAY_TOKEN` 访问 MCP 服务（`configs/mcp_servers.json`），未接 LLM 端点 | `docker-compose.yml`、`mcp.json` |
| demo-video 脚本链 | 已跑通、可独立运行，产出 4:12 成片 | `demo-video/README.md` |
| 视频文案 | `NARRATION.json` 手写，应用更新后会过时 | 本项目 |
| 任务编排惯例 | FastAPI + `threading.Thread(daemon=True)` 后台任务 + job_id 轮询 | `data-svc/app.py:1592` gyzq 导入 |
| 菜单授权惯例 | CATALOG 追加行 + `packages/core/iam.py` `_GATES` 路径→menu_code + `init_menu` 落 `iam_menu` 表 | iam_catalog / iam.py |

**关键判断**：必须在空白上新增 LLM 能力；但菜单、授权、任务编排、进度 UI 都有成熟模式可复用，无需另起炉灶。

---

## 1. 范围与已确认决策

| 决策点 | 选择 | 含义 |
|---|---|---|
| LLM 接入 | **外部 API 自定义接入** | 用户已有 URL + KEY，OpenAI 兼容端点；配置页填 base_url/api_key/model，不走自有网关 |
| 本轮范围 | **已确认，进入实施** | 按 §8 分 6 个 TODO 逐步落地 |
| 触发方式 | **管理员手动点击** | 演示视频页「重新生成」按钮，不接 CI/webhook/定时任务 |
| 任务调度 | **宿主机调度** | 新增宿主机侧 FastAPI agent，前端 Vite 代理直连；feature-svc 容器不动 |
| 历史版本 | **默认 3 版** | 每次生成归档到 runs/<job_id>，保留最近 3 版，超出自动清理 |

**不在范围**：视频生成大模型、图像生成、毫秒级实时渲染、自动触发（均违背真实性要求或不切实际）。

---

## 2. 需要接入的模型（核心问题回答）

| 模型类型 | 状态 | 用途 | 接入要求 |
|---|---|---|---|
| **文本生成 LLM** | 新增 | 读 README/页面数据 → 改写 `NARRATION.json` 解说词与字幕 | OpenAI 兼容 `/chat/completions`：base_url + model + key，支持 JSON 输出 |
| **TTS 语音合成** | 已有 | edge-tts 云扬男声生成旁白；离线兜底系统 Huihui | 无需新接；如部署在无网容器需评估离线 TTS |

**文本 LLM 的配置模型（外部 API 自定义接入）**：

```
config = { base_url: <用户已有 URL，如 https://api.deepseek.com/v1>,
           api_key: <用户已有 KEY，加密存储>,
           model:   <端点支持的模型名，如 deepseek-chat>,
           temperature: 0.3, max_tokens: 3000 }
```

- OpenAI 兼容 `/chat/completions` 协议，任意兼容端点可直接填 URL + KEY 接入；
- 密钥加密存储于宿主机 agent 侧（见 §5.2），前端永不回显明文；
- 不走自有 AI Gateway：用户已有外部 URL + KEY，配置更简单，调用链更短。

---

## 3. 功能设计

### 3.1 菜单项（系统管理分组追加 2 行）

在 `packages/core/iam_catalog.py` 的 CATALOG 追加：

| menu_code | group | label | short | sort_no | placement |
|---|---|---|---|---|---|
| `llm-config` | admin/系统管理 | LLM 配置 | 模型 | 80 | side |
| `demo-video` | admin/系统管理 | 演示视频 | 视频 | 90 | side |

- 不写进 `INITIAL_GRANTS`（文件头明确要求：新功能只追加 CATALOG，不预授权）；
- 由管理员在「权限管理」页勾选后才出现在侧栏（`shown_in_nav` 的 enabled+implemented 判定由 `init_menu` 维护）；
- 建议 admin 角色手工勾选这两个菜单，analyst/intern 默认不给（含密钥与生成能力）。

### 3.2 页面一：LLM 配置（`llm-config`）

**字段**：

| 字段 | 类型 | 说明 |
|---|---|---|
| base_url | 文本 | 用户已有的 OpenAI 兼容端点根地址（如 `https://api.deepseek.com/v1`） |
| model | 文本 | 模型名（如 deepseek-chat） |
| api_key | 密码框 | 后端加密存储，前端只显示「已配置/未配置」与后四位，可更新不可回显 |
| temperature | 滑块 | 默认 0.3（文案需要稳定） |
| max_tokens | 数字 | 默认 3000 |
| status | 只读 | 最近一次连通测试时间/结果 |

**操作**：保存、测试连通（发一条「ping，回复 pong」最小请求）、清除密钥。

**连通测试返回**：HTTP 状态、模型回包首 40 字、耗时（ms）；失败显示错误分类（鉴权/网络/模型不存在）。

### 3.3 页面二：演示视频（`demo-video`）

**区块**：

1. **当前成片信息**：文件名、生成时间、时长、分辨率、大小、文案版本（来自 `NARRATION.json` 的生成批次号）。
2. **重新生成**：一个「重新生成视频」按钮（手动触发，确认弹窗提示将覆盖当前成片）。可选参数：音色（云扬/晓晓/云希）、语速（默认 -4%）、是否调用 LLM 改写文案（勾选后先走 §4 步骤 A）。
3. **任务进度**：复用 `RunProgress` 模式——job_id 轮询，显示阶段（采集页面→LLM 改写文案→配音→音轨→架构图→合成→校验）与百分比。
4. **历史记录**：最近 N 次生成（时间、触发人、状态、产物链接）；保留最近 3 版，旧版可删除。
5. **产物下载**：成片 MP4、本次 `NARRATION.json`、`timing.json`、生成日志。

---

## 4. 实时制作链路（应用更新后一键重建）

沿用 `demo-video/README.md` 的 8 步 SOP，只在最前面插入「LLM 改写文案」一步，其余脚本原样调用：

```
[A] LLM 改写文案（新增，可选）
    输入：README.md 关键段落 + 技术方案 + capture 阶段截图元数据 + 当前 NARRATION.json 作为风格样例
    LLM 输出：新的 NARRATION.json（18 段，字段结构不变）
    约束：段数不变、visual 映射不变、数字只能来自输入材料、不得虚构性能结论
    ↓
[1] capture.mjs       采集真实页面（node，Playwright）
[2] generate-tts.py   配音 + 测时长 → timing.json（python）
[3] make-audio.py     纯旁白音轨 → final-audio.m4a（venv python）
[4] render-arch.mjs   架构图 → arch-*.png（node）
[5] build-final.sh    合成 → regime-demo-pro.mp4（bash）
[6] 校验              时长/解码/音量/抽帧（ffmpeg）
[7] 归档              产物写入版本目录，更新「当前成片」
```

**关键设计**：LLM 只产出文案 JSON，不碰画面与合成——AI 产出可审查（生成后可人工编辑 NARRATION.json 再继续）、可回滚（保留旧文案版本），符合赛题「AI 协作规范」的产出把控与透明度要求。

---

## 5. 后端设计

### 5.1 服务归属与路由（宿主机 agent）

**架构决策**：后端 4 个服务全在 Docker 容器内、无 Node/Playwright/FFmpeg/edge-tts；生成任务要求宿主机调度。故新增**宿主机侧轻量 FastAPI agent** `demo-video/agent/agent.py`（用 `.venv-test` 的 python 启动，端口 8099），前端 Vite 代理 `/dvapi` 直连它。**feature-svc 容器与 `_GATES` 完全不动**——这是最小化修改的关键。

```
浏览器 → Vite(4888) /dvapi/*  →  宿主机 agent(127.0.0.1:8099)  →  subprocess 调 demo-video 脚本
```

| 方法 | 路径（前端可见） | agent 内部路径 | 说明 |
|---|---|---|---|
| GET | `/dvapi/config` | `/config` | 读取配置视图（active 方案字段 + 全部方案列表，密钥脱敏） |
| PUT | `/dvapi/config` | `/config` | 保存配置（可指定 profile 方案名；首个方案自动设为 active） |
| POST | `/dvapi/config/activate` | `/config/activate` | 切换当前使用（active）的方案 |
| POST | `/dvapi/config/profiles/delete` | `/config/profiles/delete` | 删除指定方案（active 方案不可删，返回 409） |
| POST | `/dvapi/config/clear` | `/config/clear` | 清除指定方案（默认 active）的加密密钥 |
| POST | `/dvapi/config/test` | `/config/test` | 连通测试（默认 active 方案，可指定 profile；真实调用外部 API） |
| GET | `/dvapi/status` | `/status` | 当前成片信息 + 历史 3 版列表 |
| POST | `/dvapi/generate` | `/generate` | 触发生成，返回 job_id |
| GET | `/dvapi/jobs/{job_id}` | `/jobs/{job_id}` | 查询任务进度 |
| GET | `/dvapi/artifacts/{job_id}/{name}` | 同名 | 下载产物（路径白名单） |

**授权**：Vite 代理层不做鉴权（与现有 `/api/v1/*` 一致）；页面可见性由 IAM 菜单（`llm-config`/`demo-video`）控制——未授权账号侧栏不显示菜单，且 `api.js` 仍带 JWT。agent 仅监听 `127.0.0.1:8099`，不对外暴露。管理页面入口仅管理员可见，符合赛题「仅管理员配置」语义。

### 5.2 配置存储与密钥安全（宿主机文件）

- 配置存 `demo-video/agent/config.json`（2026-11-22 起随库分发：`api_key_enc` 为加密态、主密钥 `LLM_CONFIG_SECRET` 在 `.env`，班级内共享决策见交付清单）。v2 多方案结构：`{version:2, active:<方案名>, profiles:{<方案名>:{base_url, model, api_key_enc, temperature, max_tokens, updated_at, last_test}}}`；读取时自动把旧版扁平配置迁移为「默认配置」方案。active 方案即文案改写（`rewrite_narration.py`）实际使用的配置。
- `api_key_enc` 用对称加密（密钥取自环境变量 `LLM_CONFIG_SECRET`，**新增到 .env/.env.example**（课堂 .env 随库分发，见交付清单安全自查节）；agent 启动时从 `.env` 读取）；读取接口仅返回 `configured: bool` + 后四位。
- 用户已有 URL + KEY：首次在配置页填入即保存，可更新、可清除；不明文回显、不写日志。
- 不做操作审计表（宿主机 agent 无现有 audit 通道）；改为 agent 本地日志 `agent/audit.log` 记录配置变更与生成触发时间（不含密钥）。

### 5.3 任务编排

```
POST /generate → 建 job 行(QUEUED) → threading.Thread(daemon=True) 执行 → 逐阶段更新 job.progress/message
```

- 阶段状态机：`QUEUED → CAPTURING → WRITING(可选LLM) → TTS → AUDIO → ARCH → BUILD → VERIFY → SUCCEEDED/FAILED`
- 单实例约束：同一时刻只允许一个生成任务（`SELECT ... WHERE status IN (QUEUED,RUNNING...)`），重复点击返回 409。
- 脚本调用：宿主机 agent 用 `subprocess.run([...], cwd=<repo>/demo-video, capture_output=True, timeout=...)`，逐脚本执行并把 stdout 关键行写入 job.log。
- 环境依赖：**宿主机已核验齐备**——Node v22.22.2、Playwright Chromium 1255、FFmpeg 6.1.1（MiniMax Hub 内置）、edge-tts 7.3.1、`.venv-test` 的 numpy 2.2.1 + fastapi/uvicorn/pymysql。无需改 Docker 镜像。
- 产物版本目录：`demo-video/runs/<job_id>/`，成功后把成片复制为 `demo-video/regime-demo-pro.mp4`（当前版），保留最近 3 个 runs，超出按时间清理最旧。

### 5.4 LLM 客户端（统一 OpenAI 兼容）

```
def chat(config, messages) -> str:
    headers = {"Authorization": f"Bearer {decrypt(config.api_key_enc)}"}
    POST {config.base_url}/chat/completions
         {"model","messages","temperature","max_tokens","response_format":{"type":"json_object"}}
```

- 超时 30s、失败重试 1 次；错误码分类映射为「鉴权失败/端点不可达/模型不存在/返回非 JSON」。
- 文案 prompt 模板固化在后端（如 `demo-video/prompts/narration.txt`），含：角色、段数、字段结构、visual 允许值、真实性约束、输出纯 JSON 要求。

---

## 6. 前端设计

| 文件 | 改动 |
|---|---|
| `services/web/src/llm/LlmConfigView.jsx` | 新增：URL/KEY/模型字段表单、连通测试、脱敏密钥展示 |
| `services/web/src/video/DemoVideoView.jsx` | 新增：成片信息、生成按钮、进度条、历史 3 版、下载 |
| `services/web/src/main.jsx` | import 两个 View；`show('llm-config')`、`show('demo-video')` 各渲染一处 |
| `services/web/src/api.js` | 无需改：`apiJson` 已有 Bearer token 与错误处理 |
| `services/web/vite.config.js` | proxy 增加 `/dvapi` → `http://127.0.0.1:8099`（宿主机 agent） |

**进度 UI**：直接复用 `ingest/RunProgress.jsx` 的 job 轮询写法（`setInterval` 15s + 状态标签），把 ingest 的 `run` 对象换成 `/dvapi/jobs/{job_id}` 返回结构。样式沿用现有 `sched-progress-*` 类，无需新增 CSS。

**主题**：遵循 `docs/05-浅色专业主题规范.md`；深色科技感仅用于视频内画面，管理页面保持现有浅色专业风。

---

## 7. 风险与对策

| 风险 | 说明 | 对策 |
|---|---|---|
| **宿主机 agent 常驻** | agent 是宿主机独立进程，需随环境启动 | 提供 `agent/start.sh` 一键启动；仅内网 127.0.0.1 监听；不进 docker-compose（宿主机调度决策的必然取舍） |
| 密钥泄露 | api_key 落前端或日志 | config.json 加密 + .gitignore、前端只显后四位、agent 日志不记密钥、产物不含配置 |
| LLM 产出不实 | 模型编造性能数字 | prompt 硬性约束 + 生成后人工可编辑 + 保留旧文案可回滚 + 校验环节对照 README |
| `demo-video` 目录被覆盖 | 生成写回当前成片 | 版本目录 runs/<job_id> + 保留最近 3 版 + 覆盖前确认弹窗 |
| 测试污染 | 新增菜单改变 IAM catalog 断言 | 更新 `tests/test_iam.py`：新菜单在 CATALOG、`missing_menu_specs` 通过、不进 INITIAL_GRANTS |
| 视频生成失败 | 脚本链任一环失败 | job 状态 FAILED + 保留已产出中间物 + 日志回传前端定位 |

---

## 8. 实施步骤（确认后按序执行）

1. **数据层**：`.env/.env.example` 加 `LLM_CONFIG_SECRET`；agent `config.json` 加入 `.gitignore`。
2. **菜单**：CATALOG 加 2 行；跑 `init_menu`；更新 `tests/test_iam.py`。（`_GATES` 不动——agent 不走容器 IAM guard）
3. **宿主机 agent**：`demo-video/agent/agent.py` 七个端点 + LLM 客户端 + prompt 模板 + 任务编排 + 3 版归档 + 密钥加密 + 本地审计日志；`start.sh` 启动脚本。
4. **前端**：两个 View + `main.jsx` 两处 `show()`；`vite.config.js` 加 `/dvapi` 代理；复用 RunProgress 样式。
5. **脚本适配**：给 demo-video 脚本加 `--out <dir>` 输出目录参数（最小化改造，保持独立运行默认行为不变）；加 LLM 改写文案的 `rewrite_narration.py`。
6. **联调**：管理员登录 → 配 URL+KEY → 测试连通 → 触发生成 → 进度可见 → 产物可下载 → 成片校验（4:12/1080p/解码 0 错误）。
7. **文档**：更新 `demo-video/README.md`（新增平台触发入口说明）与 `docs/00-目录结构.md`。

## 9. 验收清单

- [x] 两个菜单仅管理员可见、未授权账号侧栏不显示（未写入 INITIAL_GRANTS，需管理员手工授权）
- [x] 配置保存后 api_key 不明文回显、config.json 不明文、不进 Git（Fernet 加密，前端仅显后四位）
- [x] 连通测试对用户已有 URL+KEY 可用，失败有错误分类（走代理直连，含鉴权/网络/模型错误分类）
- [x] 一键生成产出 MP4：1080p、≤5min、解码 0 错误、纯旁白无音乐（4:11.89 / H.264+AAC）
- [x] LLM 改写后的文案数字均可追溯、结构合法（18 段、visual 映射由程序锁定、原文案备份可回滚）
- [x] 进度条阶段与实际脚本执行一致；失败有原因（阶段状态机 + job.log 回传）
- [x] 历史版本保留最近 3 版，超出自动清理（runs/<job_id> 归档）
- [x] 重跑 `pytest tests/test_iam.py` 全绿（7 passed）
- [x] 配置变更与生成触发有 agent 本地审计日志（不含密钥）

> 回归核验（2026-11-20）：4888 前端、8001–8004 后端服务均存活（401 为需 JWT 的正常响应）；现有文件改动合计 52 行新增/1 行删除，未触碰 feature-svc 容器与 IAM guard；`services/web/dist/` 构建副产品已还原，不留在改动集。

---

## 10. 决策记录（已完成确认）

| # | 事项 | 确认结果 | 日期 |
|---|---|---|---|
| 1 | LLM 接入方式 | **外部 API 自定义接入**（用户已有 URL + KEY，OpenAI 兼容，不走自有网关） | 2026-11-20 |
| 2 | 任务调度位置 | **宿主机调度**（宿主机 agent + Vite 代理，feature-svc 不动） | 2026-11-20 |
| 3 | 历史版本数 | **默认 3 版** | 2026-11-20 |
| 4 | 触发方式 | **管理员手动点击**（前置确认） | 2026-11-20 |

> 外部 API 的 URL/KEY/模型名由用户在配置页自行填入，本文档与代码不记录具体值。
