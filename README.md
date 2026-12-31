# 金融市场状态识别与智能投研平台

多资产市场状态监控与投研工作台：多资产行情、宏观指标与舆情接入后分层存储，经日频特征计算与参数冻结的对角高斯隐马尔可夫模型识别市场状态（牛市、熊市、震荡），规则基线分表存放供并列核对；数据、特征、预警、合规四个服务与自研 React 工作台对外提供查询、推送与权限边界。

本仓库是该平台的当前实现。使用对象是投资分析人员与研究人员。市场状态和方向判断会写明依据。

> **最近更新：2027-01-01** —— README 重写为纯应用描述，技术口径对齐库内实测（口径日 2026-12-31，2027-01-01 复测一致）；交付验收与提交打包说明见 `delivery/00-交付清单.md`，本文只描述应用本身。

进度与缺口以 [项目总览](docs/00-项目总览与TODO-v2.0.md) 为准；操作说明见 [系统使用说明](docs/06-系统使用说明.md)；文档与目录索引见 [目录结构](docs/00-目录结构.md)。

---

## 1. 功能与实现现状

| 能力层 | 当前状态 | 在本仓库中的位置 |
| :--- | :--- | :--- |
| 数据接入与统一存储 | 部分完成：债券、商品、汇率为配置序列，舆情为批量入库 | docker-compose.yml；deploy/seed/realdata；packages/core |
| 特征与市场状态 | 批处理宽表为研究口径；流式作业同公式对齐、尚未落库 | deploy/flink；deploy/seed/realdata/model_lib；services/alert-svc |
| 服务与工作台 | 功能已接上，性能未压测 | services/data-svc、feature-svc、alert-svc、compliance-svc、web |

### 1.1 数据接入与存储

已落地：

- 编排中包含 MySQL、Redis、Kafka、ClickHouse、MinIO，以及 Flink 与业务服务。采集进程 ingestion-worker 是编排内服务，随栈拉起并常驻消费作业队列。
- 时序数据在 ClickHouse，按月分区，分层为 ODS、DWD、DWS、ADS。元数据、接入队列与审计在 MySQL；新闻、公告、财报、研报等非结构化清单也在 MySQL。
- 股票与指数日频、PMI、CPI、M2、Shibor，以及新闻历史已入库。宏观与行情按可得时点拼接，特征带陈旧度。涨跌家数在 ods.market_breadth，个股资金流在 ods_fund_flow_daily，指数估值在 ods_index_valuation_daily。
- 质量探针覆盖完整性、准确性、一致性、时效性四个维度，结果在 ods.data_quality_metric。2026-12-31 口径实测 103 行（2027-01-01 复测一致）：完整性 35、准确性 26、一致性 24、时效性 18。2026-12-09 复核覆盖 dwd.bar_daily、dwd.macro_indicator、ods.market_bar、ods.macro_indicator、dws.daily_features、dws.stock_factor_score、ads.regime_hmm、ads.changepoint_segment 八个 dataset。
- 接入水位、调度计划和作业队列可查询，也可手工入队。2026-12-09 在跑 8 条计划：一屏序列 08:10 与 19:15、MCP 链路健康 11:00（每日保险触发，执行器按周节流，每周真实探测一次）、行情 17:30、跨资产 19:05、资金流 19:25、非结构 19:35、日报 21:00。每晚 DAILY_REPORT 生成核对日报。水位按数据集和目标分行，股票、指数、跨资产各有截止日，调度增量显式带目标，不只看被最新资产撑高的汇总行。2026-12-31 口径：股票、指数、债券日线止于 2026-12-30，商品与汇率汇总可见到 2026-12-31，特征宽表日期到 2026-12-31。
- 物理明细层为 dwd.bar_daily 与 dwd.macro_indicator。贴源表保留多版本，明细层每个主键一行。2026-12-31 口径实测明细行情 7,673,328 行（约 767 万，2027-01-01 复测一致），宏观明细 1,679 行。行情查询和跨资产快照读明细层。
- 股票指数、债券商品汇率、公告财报研报先映射到统一模型，校验通过后再入库。债券收盘列仍是收益率水平。

2026-12-31 口径复核仍在库中的样本（dws.bar_symbol_span 标的级汇总，2027-01-01 复测一致）：股票 6,077 个标的、7,635,278 行（2021-01-04 至 2026-12-30，均长约 1,256 日，5,894 只不少于 250 日）；指数 171 个、30,371 行；债券 4 条收益率、2,225 行；商品 6 条、4,197 行；汇率 5 条、1,256 行。合计 6,263 个标的、约 767 万行；dwd.bar_daily 全表计数 7,673,328，与汇总合计相差 1 行，来自汇总刷新时点。比 2026-10-08 扩池（505 个标的、36.3 万行）增长一个数量级。股票是长历史、宽覆盖的正式样本；指数多数历史较短，市场状态使用其中足够长的市场序列，而不是 171 条指数的平均长度。资讯 11,923 条，情感覆盖全部条目（词典法）：新闻 9,622、热点 1,486、研报正文 66、社媒 749。文档为公告 246 份、研报 194 份、财报 14 份。合作方 1,000 份研报 md 已按 SHA256 一致性入 MinIO，元数据在 regime.gyzq_research_doc。

当前边界：

- 债券、商品、汇率是配置好的指标（当前分别为 4 条、6 条、5 条），不是全市场行情。明细见 [接入进度检查](docs/09-任务一进度检查.md)。
- 舆情与非结构化是短窗口抽样批量入库，不是实时流。国内卖方研报 PDF 没有下载权限。
- 备链路（packages/core/backup_feed、deploy/seed/backup，方案见 [备用数据链路设计](docs/17-备用数据链路设计方案.md)）按影子表加白名单提升补缺：宏观备源与新浪滚动新闻已提升入主表；研报 PDF 过 compliance-svc 审计（RESTRICTED，100% 留痕，全文导出 403 阻断已实测）；跨资产快照与舆情代理变量（股东户数、机构调研、龙虎榜）影子存档，近似口径是否提升留人工决策；北向资金无备源，ods 层当前也没有北向资金表。
- 公众号与文档表仍未被质量探针单列覆盖：2026-12-09 实测探针 dataset 里没有 ods_news 与 ods_document，是否覆盖要看后续按 metric_name 逐项确认。
- Kafka 到 Flink 的链路承接的是行情样例入库，不是舆情实时流。Flink 自身不在容器重建后恢复作业；2026-12-20 起 compose 的 flink-init 一次性容器会在 up 时检测并补交缺失作业。

### 1.2 特征与市场状态

已落地：

- 日频特征由批处理写入 dws.daily_features，覆盖股票、指数、债券、商品、汇率。2026-12-31 口径实测 real-feat-v1 共 635,296 行、6,128 个标的（2027-01-01 复测一致），日期从 2021-04-06 到 2026-12-31；标的均长约 104 日，不少于 60 日的 6,048 只、不少于 250 日的 10 只，特征层仍是贴近可用窗口的结果，市场级状态不依赖每只股票都有完整特征。窗口不足的 20 日、60 日指标留空，不补 0。公式在 packages/core/features.py。债券用收益率序列做同一套公式，不是价格回报。横截面等权打分在 dws.stock_factor_score，2026-12-31 口径 239,102 行、截止 2026-12-30，质量探针已覆盖；只描述当日股票之间的相对排序，不进入市场状态标签。2026-12-17 日报曾记录股票日增量只到约半数标的（上市 5,950 只，到 12-17 收盘的 2,739 只，3,202 只末笔停在 2026-12-08），指数链路不受影响；按 2026-12-31 口径，股票日线止于 2026-12-30，明细层 5,894 只不少于 250 日。
- 市场级特征选择与 PCA 于 2026-12-17 按扩池后宽表重跑（run_task2_layer.py）：特征选择只在训练窗（截至 2025-06-30）内做，入选 7 列价格类特征，4 个主成分、累计解释方差 0.934，ads.pca_daily 共 1,389 行；异常检测 robust-mad-v1 在 1,389 天中标 1 天，ads.anomaly_daily 已有结果；协方差谱间隙加风险写 ads.market_structure_daily 共 1,442 行，三表均覆盖到 2026-12-16；该层是按需重算入口，不随日更自动推进。宽表在训练窗内的中位数只来自扩池前的 10 个标的，训练基座与 2026-10-07 那轮（9 列、解释方差 0.948）不同，PC 读数要连同这一点看。
- 无监督 HMM 的离线结果在 ads.regime_hmm，2023-10-10 起按版本分列（2026-12-31 口径，2027-01-01 复测一致）：股票版 hmm-gauss-diag-v2 共 765 行，最新交易日 2026-12-30 为熊市-低波动，后验 1.0，映射为熊市，前两个交易日同为熊市-低波动、后验均为 1.0；参数冻结（训练截止 2025-06-30，八列市场序列名单在 hmm_live_v2.json），入库后只追加新交易日，不重写历史标签。联合版 hmm-cross-diag-v1 共 761 行，截止 2026-12-29（市场日收益、中间价变化、期限利差变化、铜金比变化四因子），参数冻结在 raw/model/cross_hmm_v1.json，跨资产入库后按末日状态条件解码新共同日；标签不含牛熊，配置接口拒绝用该版本生成权益权重，默认看板和默认权重不使用。两版都带 walk-forward 校验字段（wf_state、wf_posterior），当前落库值为 -1，即 walk-forward 尚未计算，不作为校验结论引用。变点分段在 ads.changepoint_segment，pelt-l2-v1 在市场日收益上保留 3 段：2024-09 与 2024-10 两个历史变点段不动，尾段 2024-10-09 起随行情流水线重检测（2027-01-01 实测补到 2026-12-30），惩罚项冻结、只动开放尾段；变点与联合模型同为已落库的历史结果，默认看板和默认权重不使用。在线表 ads.regime_verdict 是规则基线（regime-rule-v1，目录与实际写版本一致，阈值规则，没有后验），2026-12-31 口径 765 行，2026-12-30 结论为熊市，与 HMM 并列，不混成一个标签；一致与否只说明两套定义是否同向，不写成分类准确率。
- 预警接口 POST /api/v1/evaluate/model 读取最新 HMM，映射成牛市、熊市、震荡后再评估。未触发时返回计数 0，页面写明未触发。
- 资产配置接口给出市场方向和权益、防御权重。当前依据是 HMM 标签、后验概率和规则卡 regime-rule-v1，配置只接受股票状态版本。2026-12-31 口径：2026-12-30 HMM 熊市-低波动（后验 1.0）映射为熊市，规则卡给出看空，权益 0.20，防御 0.80，依据原文随权重一起返回。这组权重描述的是防御倾向，不是一次组合优化的解。
- 预警规则写在 services/alert-svc/service/rules.yaml，可热加载，评估后经 WebSocket 推送。
- 特征目录 GET /api/v1/features 读取 MySQL feature_registry。热特征 GET /api/v1/features/hot 未命中时查 ClickHouse 再写入 Redis，TTL 60 秒。
- Flink 作业 regime-daily-feature 按标的滚动计算与批处理相同的单标的列，窗口 1 日，版本 flink-1d-v2，写入 dws.daily_features_flink。2026-12-20 实测双作业（regime-market-bar-ingest 与 regime-daily-feature）可并发 RUNNING（此前的 2 slot 只够单作业，且作业列表曾长期为空）；2026-12-31 复核 dws.daily_features_flink 仍为 0 行，2027-01-01 复测双作业仍 RUNNING（各 6/6）、结果表仍 0 行，研究口径以批处理宽表为准，流式作业按同一公式对齐，恢复落库后用单标的、单日与批处理逐列对照。手动重提交见 [Docker运维手册](docs/03-Docker运维手册.md)（deploy/flink/run_feature_job.sh），回放用 deploy/seed/realdata/replay_dwd_bars.py。横截面和宏观仍在批处理宽表。

当前边界：

- 流式结果不含横截面离散、与市场相关、宏观和陈旧度。Flink 不自动恢复作业；flink-init 只在 compose up 时补交，补交后按标的时间顺序回放即可对齐。
- 没有 savepoint。2026-10-08 00:13 在本机 16GB 内存的 Docker 栈上测过四项：端到端中位 5108 毫秒（目标 100 毫秒），链路约 1.07 万行/秒（目标 10 万行/秒），特征计算 p99 为 2.2 毫秒（流式单行 0.056 毫秒），状态识别 p99 为 110.7 毫秒。前两项未达目标，后两项低于既定上限；测量只对该环境负责，换机器或加大刷写频率前四项都不写成已达标。

### 1.3 服务与工作台

功能与落地记录见 [服务与工作台落地记录](docs/11-任务三设计规划.md) 第 10 节。

已落地：

- 数据服务、特征服务、预警服务独立部署，另有合规服务。开发时由前端开发服务器把 /api、/feat、/alert、/comp 和预警 WebSocket 转到对应服务，没有单独的网关容器。
- REST 提供行情、特征、状态、模型对比、配置权重与质量查询。
- GraphQL 在特征服务，路径 /graphql。查询 dashboard 返回最新 HMM、依据、该日规则基线和披露提示。打开查询页不需要令牌，提交查询需要令牌。
- 预警 WebSocket 为 ws://127.0.0.1:8003/ws/alerts，查询参数 token 携带登录令牌。工作台订阅的是同源代理 /ws/alerts。
- 自研前端为 React，地址 http://127.0.0.1:<WEB_PORT>/（compose 默认 5173，本机 `.env` 常覆盖为 4888 等，生产部署为 80）。登录后默认打开该账号侧栏的第一项，三个内置账号现在都落在市场特征。导航分投研、研究、系统管理三组，菜单由登录后的 GET /feat/api/v1/auth/menus 按角色返回。投研组含市场特征、市场概况、跨资产读数、状态热力图、新闻研报、数据浏览器、国元数据。研究组按宏观研究、汇率研究、债券研究、商品研究、股票研究、模型库、交叉研究分页，读各层状态、特征目录与模型卡片。系统管理组含演示准备、数据接入、运行日志，接口文档在页脚。页面为浅底工作台，顶栏用深蓝。跨资产读数页内可切「完整依据 / 紧凑读数」，同一份库内指标；市场概况是公开与库内关键序列的一屏对照（最新收盘优先库内正式代码，缺日由公开轻量序列补上），新闻研报分财经新闻、公司公告、研究报告三栏，新闻读 ods_news，公告 PDF 在右侧预览，数据浏览器按库浏览时序，国元数据页读 gyzq_* 清洗表上的计算结果。右上角是用户菜单，含关于与技术栈页和退出；侧栏可折叠。
- 登录用 JWT。演示账号是系统管理员 admin、分析师 analyst 与实习生 intern，口令在 .env 的 ADMIN_PASSWORD、ANALYST_PASSWORD 与 INTERN_PASSWORD，不写进代码，页面也不预填。实习生只看到投研组；分析师另可进研究组与演示准备、数据接入、运行日志；角色管理、账号管理、权限管理、LLM 配置、演示视频只对系统管理员开放。菜单可见性可在权限管理里按角色勾选。业务接口没有令牌时返回 401。/health、/ready、/docs 和登录接口不鉴权。
- 系统管理的「LLM 配置」与「演示视频」页配合宿主机 agent（demo-video/agent，仅监听 127.0.0.1:8099）在网页上重建演示视频：填外部 API 的地址、KEY 与模型名，选音色与语速，可选 LLM 改写旁白，产物归档 demo-video/runs/，自动保留最近 3 版。
- 限流默认 100 次 / 60 秒，超过返回 429。登录和健康检查不计入限额。这只说明限流存在，不是并发 100 已经达标。
- 合规导出认登录令牌里的角色。分析师导出内部字段返回 200 并留下复核，实习生返回 403。
- 各服务自带 OpenAPI，路径为 /docs。工作台页脚对分析师列出四个入口和 GraphQL 查询页，另有关于与技术栈入口。
- 热特征走 Redis。特征目录和最新一条 HMM 另有进程内短缓存：Python 服务用进程内 LRU 承担本地缓存职责，不为此引入 Java 组件。

当前边界：

- API 响应时间、WebSocket 推送延迟、前端首屏和并发用户数还没有按目标压测。
- 没有服务注册发现、可拖拽看板和压力测试报告。

---

## 2. 环境要求

三个系统用同一套编排和同一条启动入口。差别只在 Docker 怎么安装，以及 Windows 用哪一个外壳去调用 bash。

| 项目 | macOS | Windows 11 | Ubuntu |
| :--- | :--- | :--- | :--- |
| 已在本仓库核对的启动方式 | 根目录 bash start.sh check（2026-10-10，本机） | PowerShell 执行 start.ps1，或 Git Bash 执行 bash start.sh | 原生 bash start.sh。安装步骤按 Docker Engine 官方文档 |
| Docker | Docker Desktop，引擎状态为 Running | Docker Desktop，引擎选 WSL2，左下角 Engine running | Docker Engine 加 Compose 插件。命令是 docker compose，不是旧的 docker-compose |
| 内存 | 给 Docker Desktop 约 8GB。宿主机 16GB 时，虚拟机给到约 4GB 仍能拉起已构建的栈，但是余量很小 | 同上。机器只有 16GB 时至少给 6GB | 没有单独的虚拟机滑条，宿主机建议 16GB。低于 8GB 时 ClickHouse、Kafka、Flink 容易被杀掉 |
| Shell | 系统自带 bash | Git for Windows，或 WSL2 里的 bash。PowerShell 不能直接跑 start.sh | 系统自带 bash |
| 磁盘 | 预留 30GB 给镜像和构建缓存 | 同左，且仓库所在盘要在 Docker Desktop 的文件共享里 | 同左 |
| 可选 | Node.js 20 用于本机热更新前端。Python 3.10 及以上用于本机测试。容器内是 Python 3.11 | 同左。只有要在 Windows 上重编 Flink 作业时才需要 JDK 17 | 同左。python3 建议安装，健康检查里的内存段落会用到 |

口令由首次启动写入根目录 .env，权限 600。随库分发的凭据仅局域网有效、仅内部共享（2026-11-22 定案）：.env（局域网一次性口令，须与离线包数据卷一致）、configs/mcp_servers.json 与 mcp.json（MCP 网关注册与令牌）、demo-video/agent/config.json（LLM 演示配置）；从内部 Gitea 克隆含 .env 的可运行版无需再生成。GitHub 公开镜像（https://github.com/bigbigblackfish/fintech-regime.git ，默认分支 main）是不含上述四类凭据文件的清洁快照，克隆后须先 `cp .env.example .env` 按模板填写，再 `docker compose up -d`。部署到局域网之外请重新生成全套口令并更换上述文件。任何机器上都不要把口令写进代码。跨架构不要拷贝数据卷，也不要 docker load 另一台机器导出的业务镜像。Windows 的换行、WSL 和更细的迁移注意见 [Windows11使用指南](docs/12-Windows11使用指南.md)。

---

## 3. 多环境一键启动

入口是仓库根目录的 start.sh。它先按当前系统做检查，再调用 bootstrap.sh。编排文件是根目录 docker-compose.yml。docker-compose.full.yml 只是引用它，日常不要加 -f。

无参数时的行为：

| 条件 | 实际执行 |
| :--- | :--- |
| 还没有 .env | 完整首次流程：生成口令、拉取基础镜像、启动、补建表和审计账号、健康检查 |
| 已经有 .env | 只拉起已有栈，再做健康检查。不重新拉镜像，不重写口令 |

其他用法：

```bash
bash start.sh check
bash start.sh all
bash start.sh up
bash start.sh verify
bash start.sh down
```

check 只检查，不拉镜像、不启容器。all 强制走完整首次流程。down 停止容器并保留数据卷。健康检查退出码 0 表示栈健康。

栈健康之后还要过接口与存量审核：规定接口返回可用状态，规定表都在，核心存量表有行。审核脚本：

```bash
bash deploy/audit/check_delivery.sh
```

退出码 0 才算可直接使用。退出码 1 时，用 `deploy/seed/realdata` 里已经落盘的采集文件按脚本提示灌库，再跑一遍。要求、表清单和本机检查记录在 [交付审核-接口与数据表](docs/23-交付审核-接口与数据表.md)。启动时缺表、缺账号导致的 500 与 503 见 [启动必要接口检查与部署注意](docs/22-启动必要接口检查与部署注意.md)。

`minio/minio:latest` 已从 Docker Hub 下架。仓库自带 `deploy/images/minio-minio-amd64.tar`，内容是本机正在使用的镜像，标签 `minio/minio:latest`，约 56MB，linux/amd64。x86_64 上执行 `bash start.sh` 时，若本机还没有这个标签，会先 `docker load` 该文件。仓库克隆到任意目录都可以，不依赖原来的文件夹路径。arm64 不要加载这个包。

空数据卷第一次启动时，MySQL 和 ClickHouse 会执行挂载的建表脚本与种子（2026-12-20 起 MySQL 扩展种子与审计低权账号也随首启自动完成，见 deploy/init/mysql_init.sh）。数据卷里已经有库时，这些脚本不会重跑。Kafka topic、MinIO 桶与 Flink 作业由三个一次性 init 容器（kafka-init / minio-init / flink-init）在每次 docker compose up 时做幂等检查并补齐缺失项。手动重新提交作业见 [Docker运维手册](docs/03-Docker运维手册.md)。

改过某个服务的代码后，只重建该服务，例如：

```bash
docker compose up -d --build data-svc
```

采集进程若没有随栈起来：

```bash
docker compose up -d --no-deps ingestion-worker
```

不要给 up 或 build 追加 --pull never。这份编排会把 never 当成服务名。

业务 API 回归（栈已起来之后）：

```bash
cd deploy/seed/realdata && bash verify_all.sh
```

### 3.1 macOS

1. 安装 Docker Desktop 并打开，等到引擎为 Running。设置里给 Docker 约 8GB 内存、4 核以上 CPU。
2. 打开终端，进入仓库根目录。
3. 先检查，再启动：

```bash
bash start.sh check
bash start.sh
```

检查通过后再执行第二条。首次会生成 .env 并拉取镜像，需要网络，耗时数分钟到十几分钟。以后在同一目录执行 bash start.sh 即可。

系统自带的 bash 版本较旧，但本脚本不使用 bash 4 才有的语法。若提示未找到 docker，说明 Desktop 没开，或终端还没继承它的路径，重启终端再试。

### 3.2 Windows 11

安装顺序：启用 BIOS 虚拟化；管理员 PowerShell 执行 wsl --install，重启后执行 wsl --set-default-version 2；安装 Docker Desktop 并选择 WSL2 引擎；安装 Git for Windows。clone 之前在 Git Bash 设置 git config --global core.autocrlf input，避免脚本被存成 CRLF。更完整的步骤、内存和文件共享见 [Windows11使用指南](docs/12-Windows11使用指南.md)。

Docker Desktop 显示 Engine running 之后，在仓库根目录任选一种：

PowerShell：

```powershell
powershell -ExecutionPolicy Bypass -File .\start.ps1 check
powershell -ExecutionPolicy Bypass -File .\start.ps1
```

start.ps1 会优先调用 Git Bash。找不到 Git Bash 时改用 WSL，并把仓库路径转进 Linux。两条都没有时脚本会停下并说明要安装哪一个。

日常重启另有一条 Windows 快捷入口：`start-windows.ps1`（或双击 `start-windows.bat`）。它不生成新口令、不重建镜像，先用 `deploy\windows\sync-docker-clock.ps1` 把 Docker Desktop 虚拟机时钟对齐宿主机（休眠后容器时间常落后，不校时会误判数据延迟），再拉起栈。第一次在空机器上安装仍走 `bash bootstrap.sh`。

Git Bash（当前目录已经是仓库根）：

```bash
bash start.sh check
bash start.sh
```

不要在普通 PowerShell 里直接执行 bash start.sh，除非 Git Bash 的 bash.exe 已经在 PATH 里。不要在 cmd 里双击 start.sh。

Windows 上没有 macOS 的 vm_stat。健康检查里的宿主机内存段落显示读取失败时，不计入失败项。

### 3.3 Ubuntu

在宿主机或云主机上安装 Docker Engine 和 Compose 插件，不要只装旧的 docker-compose 独立二进制。步骤以 Docker 官方文档 Install Docker Engine on Ubuntu 为准，装完后确认：

```bash
docker version
docker compose version
```

两条都输出版本号再继续。把当前用户加入 docker 组并重新登录，否则引擎在跑也会报 permission denied：

```bash
sudo usermod -aG docker "$USER"
sudo systemctl enable --now docker
```

然后在仓库根目录：

```bash
bash start.sh check
bash start.sh
```

Ubuntu 上 Docker 直接使用宿主机内存，没有 Desktop 的内存滑条。宿主机建议 16GB，并预留 30GB 磁盘。防火墙若挡住本机访问，演示需要放行的端口是 5173、8001、8002、8003、8004、8081、8123、3306、6379、9092、9000、9001。这套栈默认绑在本机端口上，不要对公网裸露。

其他 Debian 系发行版只要 docker compose 插件可用，同一条命令也能启动。检查脚本会标明系统名，不会因此拒绝。

### 3.4 生产部署（对外 HTTP 80）

对外部署形态要求 **Web 对外统一为 80**，浏览器访问 `http://<服务器地址>/`，无需写端口。

| 场景 | `WEB_PORT` | 启动方式 |
| :--- | :--- | :--- |
| 本机 / 内部开发（Windows 等） | `.env` 常用 4888 或 5173（避开系统保留端口） | `start.sh` / `start-windows.ps1` 或 `docker compose up -d` |
| 生产 Linux 部署机 | **必须为 80** | `docker compose -f docker-compose.yml -f docker-compose.deploy.yml up -d --pull never`，或交付包内 `./deploy.sh all` |

部署差异层 `docker-compose.deploy.yml` 会把 **web 映射到 `${WEB_PORT:-80}`**，其余管理口绑 `127.0.0.1`。打包脚本 `deploy/bundle/pack.sh` 交付时会强制 `.env` 里 `WEB_PORT=80`。逐步说明见 [部署操作步骤指南](docs/51-主办方部署操作步骤指南.md)。

### 3.5 启动后的入口

工作台宿主机端口以 `.env` 的 `WEB_PORT` 为准（本机开发多为 4888，生产部署为 80）。

| 入口 | 地址 | 作用 |
| :--- | :--- | :--- |
| Web 工作台 | `http://127.0.0.1:<WEB_PORT>/` | 登录后看投研组（市场特征、市场概况、跨资产读数、状态热力图、新闻研报、数据浏览器、国元数据）；分析师另有研究组与系统管理页 |
| 数据服务 | http://127.0.0.1:8001/docs | 行情、质量、接入、血缘 |
| 特征服务 | http://127.0.0.1:8002/docs | 特征目录、时点、HMM、配置权重；GraphQL 在 /graphql |
| 预警服务 | http://127.0.0.1:8003/docs | 规则与评估；WebSocket 见下文 |
| 合规服务 | http://127.0.0.1:8004/docs | 字段分级、披露闸门、审计 |
| Flink | http://127.0.0.1:8081 | 作业列表。空列表表示当前没有在跑的作业 |
| MinIO 控制台 | http://127.0.0.1:9001 | 对象存储 |
| ClickHouse | http://127.0.0.1:8123 | 时序库 HTTP |
| MySQL | 127.0.0.1:3306 库名 regime | 元数据与队列 |

四个服务的存活探针为 /health，数据服务、特征服务、合规服务另有 /ready（会探测 ClickHouse）。

建议的演示顺序：verify 通过后打开工作台并登录，先看市场特征里的 HMM、依据和规则基线，再看跨资产读数里的库内读数，然后看状态热力图、市场概况与研究页，最后在系统管理的数据接入里看水位、运行日志与合规导出。

---

## 4. API 说明

业务接口需要登录得到的 Bearer 令牌。/health、/ready、/docs、登录接口，以及用浏览器打开 GraphQL 查询页，不需要令牌。查询参数中的日期格式为 YYYY-MM-DD。标识符经过白名单校验，未知数据集会返回 400。四个服务的 /docs 里有完整 OpenAPI 清单，下表只列常用接口。

先登录。口令换成 .env 里的 ANALYST_PASSWORD，不要把口令写进仓库：

```bash
curl -s -X POST http://127.0.0.1:8002/api/v1/auth/login \
  -H 'Content-Type: application/json' \
  -d '{"username":"analyst","password":"换成 ANALYST_PASSWORD"}'
```

返回的 access_token 放到后续请求头 Authorization: Bearer。下面的示例把这个值写成 TOKEN。

### 4.1 数据服务（8001）

| 方法与路径 | 作用 | 主要参数 |
| :--- | :--- | :--- |
| GET /api/v1/bars | 日 K | symbol 必填；start、end、limit 可选 |
| GET /api/v1/features | 日频特征行 | symbol、limit。返回 trade_date、vol_20d、mom_20d、pmi_manufacturing、pmi_staleness_days、feature_version |
| GET /api/v1/quality | 质量探针 | dataset 默认 ods.market_bar；limit |
| GET /api/v1/lineage/{dataset}/{field} | 字段血缘 | 例：dws.daily_features 与 vol_20d。未登记时 chain 为空并给出说明 |
| GET /api/v1/ingestion/watermarks | 数据集水位 | 无 |
| GET /api/v1/ingestion/schedules | 定时计划 | 无 |
| GET /api/v1/ingestion/jobs | 作业队列 | 无 |
| GET /api/v1/ingestion/batches | 批次历史 | 无 |
| POST /api/v1/ingestion/trigger | 手工入队 | JSON 字段 pipeline、operator，可选 schedule_id。返回 QUEUED 后由 ingestion-worker 消费 |
| POST /api/v1/ingestion/cancel | 取消排队或执行中的作业 | job_id |
| GET /api/v1/ingestion/source-chain；POST …/move、/enabled、/probe | 股票日线取数链 | 只读登记、调整顺序、单链启停与单标的对照探测 |
| GET /api/v1/ingestion/timeseries-summary、/ingestion/base-catalog | 运行概览与基础数据清单 | 读标的级汇总，不扫明细 |
| POST /api/v1/ingestion/schedules/preview | 调度错峰预估 | 调整 run_at 前的冲突检查 |
| GET /api/v1/ingestion/crossasset-snapshot；GET/PUT …/crossasset-targets | 跨资产最新读数与代表清单 | 清单写回 configs/crossasset_targets.json |
| GET /api/v1/breadth | 全市场涨跌家数 | start、end 可选 |
| GET /api/v1/browser/catalog、/symbols、/series、/bars | 数据浏览器 | 分类、标的搜索、序列与日 K |
| GET /api/v1/quality/report、/quality/report.md | 质量监控报告 | JSON 与 Markdown，含 MCP 链路健康段 |
| GET /api/v1/quality/mcp-health | MCP 链路健康 | 按 server 聚合成功率与 p90 延迟，附最近探测明细 |
| GET /api/v1/ingestion/unstruct-snapshot、/api/v1/unstruct/items、/unstruct/evidence、/unstruct/items/{source}/{item_id}/file | 非结构化清单、状态页资讯与正文或文件流 | 研报只给标题与时间；文件流不暴露对象存储地址 |
| GET /api/v1/ingestion/update-logs、/api/v1/ops/logs（含 /{trace_id}/events） | 接入与作业运行日志 | 按日汇总与 trace 明细 |
| GET /api/v1/ops/clock | 时钟漂移检测 | 浏览器、MySQL 与 data-svc 的 UTC epoch 对照 |
| GET /api/v1/ingestion/gyzq、/ingestion/gyzq/browse；POST /api/v1/ingestion/gyzq/run | 合作方数据清单、浏览与一致性核对 | 对象数、字节数与 SHA256 |
| GET /api/v1/demo/data；POST /api/v1/demo/data/start | 演示数据补齐进度与启动 | 只补当前缺的指数、跨资产、宏观和资讯 |
| GET /api/v1/mcp/servers、/mcp/schedule-bindings | 已登记 MCP 服务与调度绑定 | 无 |
| GET /api/v1/mcp/tools | 工具目录 | 可选 limit |
| GET /api/v1/mcp/playbook | 场景手册 | 无 |

行情查询示例：

```bash
curl -s "http://127.0.0.1:8001/api/v1/bars?symbol=600519.SH&limit=3" \
  -H "Authorization: Bearer TOKEN"
```

### 4.2 特征服务（8002）

同一路径在两个服务上含义不同。8001 的 /api/v1/features 返回某个标的的特征行；8002 的 /api/v1/features 返回特征目录（名称、类别、是否废弃），用于特征发现。

| 方法与路径 | 作用 | 主要参数 |
| :--- | :--- | :--- |
| GET /api/v1/features | 特征目录 | q 模糊匹配；category 用 distribution、momentum、correlation、risk、macro；include_deprecated |
| GET /api/v1/point-in-time/leakage-check | 宏观拼接是否前瞻 | 无。期望 status 为 PASS |
| GET /api/v1/point-in-time/{trade_date} | 指定日的时点快照 | 路径日期 |
| GET /api/v1/regime/history | 规则基线的历史状态 | frm、to、limit。数据来自 ads.regime_verdict |
| GET /api/v1/regime/{trade_date} | 单日规则基线 | 无记录时返回 NO_VERDICT，不补造状态 |
| GET /api/v1/model/regimes | HMM 状态序列 | 统计模型结果，与上表规则基线分表 |
| GET /api/v1/model/regime/latest | 最新 HMM 状态 | 无 |
| GET /api/v1/model/compare | 规则基线与 HMM 并列 | frm、to |
| GET /api/v1/model/changepoints | 变点分段 | series，默认 vol_20d |
| GET /api/v1/model/factor-scores | 横截面因子得分 | trade_date、limit |
| GET /api/v1/model/metrics | 模型指标 | 可选 group |
| GET /api/v1/model/pca | 市场级 PCA | 可选 frm、to |
| GET /api/v1/model/anomalies | 异常日 | 可选 model_version、limit |
| GET /api/v1/model/allocation | 方向与权益、防御权重 | 可选 model_version。结果附 HMM 依据 |
| GET /api/v1/model/asset-states | 五层资产状态 | 无。宏观、汇率、债券、商品、股票，研究页使用 |
| GET /api/v1/model/invest-board | 投资看板读数 | 无。返回库内可计算的配置指标；缺序列的项在 missing。投资看板与升级板共用 |
| GET /api/v1/features/hot | 热特征 | symbol。第二次命中 Redis |
| GET /api/v1/models/catalog、/models/{model_id} | 模型库目录与模型卡片 | 研究组「模型库」页使用 |
| GET /api/v1/model/lite-board | 一屏看板读数 | 无。读已入库序列组装卡片，公开轻量序列与库内正式序列一屏对照，不触发采集 |
| GET /api/v1/gyzq/conclusions | 合作方数据结论 | 投研组「国元数据」使用 |
| GET /api/v1/demo/model；POST /api/v1/demo/model/start | 演示模型试算进度与启动 | 用已入库行情计算特征、变点、规则基线和隐状态 |
| GET /api/v1/auth/menus | 登录后的可见菜单 | 按角色返回 |
| POST /api/v1/iam/roles、/iam/users；PUT /api/v1/iam/grants/{role_code}、/iam/assignments/{username} | 角色、账号与授权管理 | 系统管理页，仅系统管理员 |
| POST /api/v1/auth/login | 换取令牌 | JSON 字段 username、password。不需要事先带令牌 |
| POST /graphql | 看板聚合查询 | 查询名 dashboard，参数 trade_date。需要令牌 |

状态对比示例：

```bash
curl -s "http://127.0.0.1:8002/api/v1/model/compare?frm=2026-07-01&to=2026-09-30" \
  -H "Authorization: Bearer TOKEN"
```

### 4.3 预警服务（8003）

| 方法与路径 | 作用 |
| :--- | :--- |
| GET /api/v1/rules | 当前规则。内置含熊市确认 regime_bear_confirmed、宏观陈旧 macro_stale_warning |
| POST /api/v1/rules/reload | 重新读取 rules.yaml。文件有误时保留旧规则 |
| POST /api/v1/evaluate | 用一条事实评估规则，命中后推给已连接的 WebSocket |
| POST /api/v1/evaluate/model | 读取最新 HMM 和当日变点后再评估。未触发时 count 为 0 |
| WebSocket /ws/alerts | 连接时带查询参数 token。连接后先收到 type 为 connected 的消息 |

评估示例：

```bash
curl -s -X POST http://127.0.0.1:8003/api/v1/evaluate \
  -H 'Content-Type: application/json' \
  -H "Authorization: Bearer TOKEN" \
  -d '{"regime":"BEAR","confidence":0.8,"changepoint_confirmed":true,"stability_days":3,"pmi_staleness_days":10}'
```

### 4.4 合规服务（8004）

本服务提供字段分级、导出前披露检查和审计，是平台自拟的合规能力。角色来自登录令牌，不读取请求头 X-Role。

| 方法与路径 | 作用 |
| :--- | :--- |
| GET /api/v1/policies | 字段分级、是否允许导出、依据 |
| GET /api/v1/disclosure/notice | 使用边界文案 |
| POST /api/v1/disclosure/check | 导出闸门。分析师可导出内部字段并留下复核；实习生访问该字段返回 403 |
| GET /api/v1/audit | 审计记录 |

---

## 5. 测试

```bash
PYTHONPATH=packages/core python -m pytest tests/ -q --cov=packages --cov=services
```

tests/ 共 40 个测试文件，覆盖接入、时点、披露、特征、守卫、模型库、MCP 链路健康与 ClickHouse 容量守卫，以及合作方数据、权限、日志、调度与浏览目录等模块。

2026-12-31 实测：**290 项全部通过，总覆盖率 55%**。命令必须带 `PYTHONPATH=packages/core`，测试直接 import `packages/core` 下的模块。Windows 本机可用仓库根目录的 `.venv-test\Scripts\python.exe` 执行同一命令。

前端另有一套 Playwright E2E（`services/web/e2e/`）：17 个页面逐个断言「标题出现 + 关键容器渲染 + 无 4xx/5xx 请求 + 无 JS 异常」，
同时产出 1920×1080 截图集，可直接当演示视频分镜。跑法 `cd services/web && npm run e2e`。

---

## 6. 目录

| 路径 | 内容 |
| :--- | :--- |
| docker-compose.yml | 全栈编排。start.sh 使用这一份 |
| docker-compose.full.yml | 兼容旧命令，只引用 docker-compose.yml |
| start.sh | 多环境一键启动入口。macOS、Ubuntu、Git Bash、WSL 都用它，内部调用 bootstrap.sh |
| start.ps1 | Windows PowerShell 入口，转调 start.sh |
| bootstrap.sh | init、pull、up、schema、verify、down |
| services/data-svc | 数据查询与接入观测 |
| services/feature-svc | 特征目录、时点、状态与模型 |
| services/alert-svc | 预警规则与 WebSocket |
| services/compliance-svc | 分级、披露、审计 |
| services/web | React 工作台。投研含市场特征、市场概况、跨资产读数、状态热力图、新闻研报、数据浏览器、国元数据；研究含宏观研究、汇率研究、债券研究、商品研究、股票研究、模型库、交叉研究；系统管理含演示准备、数据接入、运行日志与角色、账号、权限页 |
| deploy/flink | 行情入库作业与日频特征作业。容器重建后由 flink-init 在 compose up 时补交缺失作业，手动重提交见 docs/03-Docker运维手册.md |
| deploy/seed/realdata | 真实数据 ETL、质量探针、模型试算、跨资产采集 |
| deploy/seed/backup | 备用采集链路（公开源）：日历补数、行情补缺、跨资产快照、宏观/新闻/研报/舆情代理采集与影子表提升，见 docs/17-备用数据链路设计方案.md |
| packages/core | 统一数据模型、时点、血缘与调度中的领域定义 |
| docs/00-目录结构.md | 文档与目录索引。进度与缺口以 docs/00-项目总览与TODO-v2.0.md 为准 |
| docs/23-交付审核-接口与数据表.md | 接口与存量审核要求与检查记录。脚本是 deploy/audit/check_delivery.sh |
| deploy/audit/check_delivery.sh | 接口、表、存量行数审核。退出码 0 才算可直接使用 |
| deploy/images/minio-minio-amd64.tar | MinIO 离线镜像，linux/amd64。Docker Hub 已下架，启动时优先加载 |
| delivery/ | 交付与验收文档：技术方案提交稿（md/html）、方案.pdf、演示片与质检脚本、交付清单与数据一致性说明 |
| AGENTS.md | 开发代理规则唯一权威来源：运行栈红线、ClickHouse 容量守卫、数据交付、前端与日志约定。.cursor/rules 与 CLAUDE.md 都是它的薄引用 |
| mcp.json / mcp.json.example | MCP 网关注册与令牌，内部仓随库分发，example 为脱敏示例 |
| demo-video/ | 演示视频制作：分镜、旁白、TTS 与渲染脚本，以及配合系统管理「演示视频」页的宿主机 agent |
| deploy/gitea/ | 内部 Gitea 服务安装与账号管理脚本，含一键重置账号密码 |

---

## 7. 工程能力与边界

| 方向 | 当前 |
| :--- | :--- |
| 字段血缘 | 已有 field_lineage 与血缘接口 |
| 架构决策记录（ADR） | 已有 docs/adr/，11 条决策，含实测依据与被弃替代方案 |
| 时点正确性、合规引擎 | 平台自拟能力，已有接口 |
| 特征平台化 | 特征服务提供目录查询 |
| 质量修复建议 | 未做 |
| 特征重要性可视化、预警回测、CEP | 未作为可运行作业交付 |
| 服务注册发现、可拖拽看板、压测报告 | 未交付 |

---

## 8. 获取代码与部署形态

- **GitHub 公开镜像（外部以此为准）**：`git clone https://github.com/bigbigblackfish/fintech-regime.git`，默认分支 `main`，为单提交清洁快照：不含凭据四件套（`.env`、`mcp.json`、`configs/mcp_servers.json`、`demo-video/agent/config.json`）与演示成片。克隆后先 `cp .env.example .env` 按模板填写，再 `docker compose up -d`。
- **内部 Gitea（局域网）**：含 `.env` 与已灌数据的可运行版，分支 `feature/lite-board-and-offline-bundle`；地址随 DHCP 漂移时以当前 origin 为准。外部不可达。
- **离线包**：镜像 + 已灌好的库 + 带 `.git` 历史的源码检出，面向空机器一键导入，见 [Windows11离线包](docs/25-Windows11离线包.md)。
- **生产部署**：对外 HTTP 80，见第 3.4 节与 [部署操作步骤指南](docs/51-主办方部署操作步骤指南.md)。

镜像与内部仓历史分叉：公开镜像更新需重新快照推送，不直接快进内部仓历史。
