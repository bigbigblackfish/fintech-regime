# 本应用开发到 Docker 发布流程说明

> 最后更新：2026-10-08  
> 编排细节、内存与故障速查：docs/03-Docker运维手册.md  
> Windows 11 路径差异：docs/12-Windows11使用指南.md  

本文说明：在仓库根目录改代码或改配置后，如何让 **fintech-regime**  compose 栈里的容器体现变更。  
赛题一键栈为 **12 个常驻服务**；任务一采集另含 **ingestion-worker**（第 13 个容器，消费入队作业，需单独 up）。  

---

## 0. 前置约定

| 项 | 要求 |
| :--- | :--- |
| 工作目录 | 含 docker-compose.yml 的仓库根（勿在用户主目录或其它路径执行 compose） |
| 环境变量 | 复制 .env.example → .env，setup_env.sh 或 bootstrap 校验；缺 CH_PASSWORD 等 compose 会拒绝启动 |
| 一键启停 | bootstrap.sh up / down（内部指向 docker-compose.full.yml） |
| 发布本质 | 区分三类生效方式（见 §1）；多数 **自建 Python/Node 服务** 改代码后需 **build + up**，不能只 restart |

---

## 1. 三类「变更如何进容器」

理解这三类，后面 12+1 分项表才看得懂。

| 类型 | 含义 | 典型场景 | 发布后动作 |
| :--- | :--- | :--- | :--- |
| A. 镜像 COPY | 构建时把源码打进镜像，运行时无源码卷 | web、data-svc、feature-svc、alert-svc、compliance-svc、ingestion-worker 镜像内 COPY 部分 | docker compose build \<服务\> && docker compose up -d \<服务\> |
| B. 运行时 bind mount | 宿主机目录/文件挂进容器，改磁盘即生效（或重启进程即可） | ingestion-worker 整仓 .:/workspace；data-svc 的 crossasset_targets.json；Flink jobs/target、lib jar；ClickHouse/MySQL init SQL **仅首启** | 改挂载路径下文件；必要时 restart 该服务；**不必** rebuild（除非改 Dockerfile 内 COPY 部分） |
| C. 命名数据卷 | 数据在 Docker volume，不随 rebuild 丢失 | ch-data、mysql-data、kafka-data、minio-data-v2、flink-checkpoints | 改 deploy/clickhouse/init 等 **不会** 自动改已有库表；需迁移脚本或删卷重建（删卷=丢数据） |

**无效习惯**：docker compose restart web（或任一 A 类服务）**不会** 载入新 Python/JS 源码。

---

## 2. 示范：前端编码 → Docker 发布（建议先掌握）

本应用前端是 **容器内 Vite 开发服**（npm run dev），不是 Nginx 静态 dist。  
源码在 **build 时 COPY**，**无** services/web 运行时挂载 → 改 JSX/CSS 后必须重建 web 镜像。

### 2.1 结论口诀

```bash
docker compose up -d --build web
```

浏览器打开 http://127.0.0.1:5173 并 **硬刷新**。VITE_API_BASE 在 .env 中 **建议留空**（走 Vite 同源反代，见运维手册 §3.12）。

**作用域（只改 web 时）**：该命令 **不是** 全栈重建。只会 **build web 镜像** 并 **重建/替换 web-regime 这一个容器**。ClickHouse、MySQL、四个 API、ingestion-worker 等 **不会** 因此重新 build，已运行的容器一般 **保持不动**。compose 可能因 depends_on 去 **启动** 尚未运行的 data-svc 等（用已有镜像），但 **不会** 给它们做 build。若栈已全部 Up，且希望 compose 连依赖都不碰，可用：

```bash
docker compose build web && docker compose up -d --no-deps web
```

### 2.2 分步（与 §1 类型 A 一致）

1. 编辑 services/web/src/、theme.css、vite.config.js 等。  
2. 可选自检（不更新 Docker）：

```bash
cd services/web && npm install && npm run build
```

3. 仓库根目录构建并启动：

```bash
docker compose build web
docker compose up -d web
```

4. 验证：

```bash
docker compose ps web
curl -s -o /dev/null -w '%{http_code}\n' http://127.0.0.1:5173
docker exec web-regime sh -c 'wget -qO- --timeout=4 http://data-svc:8001/health'
```

### 2.3 前端相关「何时必须 rebuild web」

| 变更 | rebuild web |
| :--- | :---: |
| services/web 源码、样式、vite.config.js | 是 |
| package.json / 锁文件 | 是 |
| .env 中 VITE_API_BASE | 是 |
| 仅改 data-svc API | 否（改 data-svc） |
| 仅改 configs/crossasset_targets.json（data-svc 已挂载） | 否 |

### 2.4 前端数据流（示范图）

```mermaid
flowchart LR
  A[编辑 services/web] --> B[build web]
  B --> C[镜像 COPY 源码]
  C --> D[up web-regime]
  D --> E[Vite :5173]
  E --> F[浏览器]
  E --> G[反代 data / feat / comp / alert]
```

### 2.5 与宿主机 npm run dev 对比

| 方式 | 特点 |
| :--- | :--- |
| Docker web | 与答辩环境一致；改代码必须 rebuild |
| 宿主机 Vite | 热更新快；代理需指向 127.0.0.1:8001 等已映射端口 |

---

## 3. 全应用发布总览

```mermaid
flowchart TB
  subgraph dev [本地开发]
    CODE[services/* packages/core deploy/seed configs]
  end
  subgraph publish [发布动作]
    BUILD[docker compose build]
    UP[docker compose up -d]
    MOUNT[改挂载文件 / 卷内数据]
  end
  subgraph stack [容器栈 12+1]
    INFRA[CH MySQL MinIO Kafka Redis]
    FLINK[Flink JM TM]
    API[data feature alert compliance]
    WEB[web]
    WORK[ingestion-worker]
  end
  CODE --> BUILD --> UP --> stack
  CODE --> MOUNT --> stack
```

**常用组合发布**（仓库根）：

| 场景 | 命令 | 实际更新范围 |
| :--- | :--- | :--- |
| 只改前端 | docker compose up -d --build web | **仅** web 镜像 + **web-regime** 容器 |
| 只改 data-svc 或 packages/core（被 data 引用） | docker compose up -d --build data-svc | 仅 data-svc 容器 |
| 改 feature + core + tests | docker compose up -d --build feature-svc | 仅 feature-svc 容器 |
| 改 ETL / pipeline（worker 挂载仓） | 保存文件后 docker compose restart ingestion-worker（或 up -d ingestion-worker） | worker 进程重载挂载仓，通常无需 build |
| 改 Flink Java 作业 | 宿主机编译 deploy/flink/jobs → target；再提交作业（见 deploy/flink 说明），JM/TM 通常 **不需** rebuild 镜像 | 挂载 jar，非全栈 rebuild |
| 全量自建服务 | docker compose up -d --build data-svc feature-svc alert-svc compliance-svc web ingestion-worker | 列出的 6 个自建服务各自 build |
| 赛题一键 | bootstrap.sh up 或 docker compose -f docker-compose.full.yml up -d | 按编排 **启动** 全栈；不等于每次 rebuild 全部镜像 |

---

## 4. 分项：12 个服务 + ingestion-worker

下表：**compose 服务名**、**容器名**、**改什么**、**生效方式**、**发布怎么做**、**怎么验**。

### 4.1 任务一底座（存储与消息）

#### clickhouse → ch-regime

| 项 | 说明 |
| :--- | :--- |
| 镜像 | clickhouse/clickhouse-server:24.3（官方，不 rebuild） |
| 改什么 | deploy/clickhouse/lowmem.xml；init 下 SQL（01_tables、09_dwd 等） |
| 生效 | 配置与 init 为 **只读挂载**；**已有 ch-data 卷时 init 不会重跑** |
| 发布 | 改 lowmem.xml → docker compose up -d clickhouse（或 restart）；**改表结构** → 手写迁移 SQL 在 CH 执行，或开发环境删 ch-data 卷后重建（丢数） |
| 验证 | curl http://127.0.0.1:8123/ping；docker compose ps clickhouse |

#### mysql → mysql-regime

| 项 | 说明 |
| :--- | :--- |
| 镜像 | mysql:8.0 |
| 改什么 | deploy/mysql/init/01_schema.sql |
| 生效 | 仅 **空 mysql-data 卷** 首次启动执行 init |
| 发布 |  schema 变更 → 迁移脚本或删卷重建；改 .env 账号 → up -d mysql |
| 验证 | docker exec mysql-regime mysqladmin ping；compliance / ingestion 依赖 MySQL |

#### minio → minio-regime

| 项 | 说明 |
| :--- | :--- |
| 镜像 | minio/minio:latest（compose 直拉） |
| 改什么 | 桶内对象由应用写入；卷 minio-data-v2 |
| 发布 | 一般 **无需 rebuild**；启停 docker compose up -d minio |
| 验证 | Console http://127.0.0.1:9001 |

#### kafka → kafka-regime

| 项 | 说明 |
| :--- | :--- |
| 镜像 | apache/kafka:3.7.0 |
| 改什么 | 主题与数据在 kafka-data 卷 |
| 发布 | 配置变更 → up -d kafka；删卷会丢 topic 数据 |
| 验证 | docker compose ps kafka；Flink/流式联调 |

#### redis → redis-regime

| 项 | 说明 |
| :--- | :--- |
| 镜像 | redis:7.2-alpine |
| 改什么 | 无持久卷（缓存/限流） |
| 发布 | restart 即可；改 feature 逻辑后常随 feature-svc 一起验证 |
| 验证 | docker exec redis-regime redis-cli ping |

### 4.2 任务二流计算

#### flink-jobmanager → flink-jm

| 项 | 说明 |
| :--- | :--- |
| 镜像 | flink:1.18-scala_2.12-java17 |
| 改什么 | deploy/flink/lib/*.jar（只读挂载）；deploy/flink/jobs/target/*.jar（编译产物）；checkpoint 卷 |
| 生效 | 改 jar **挂载即见**；JM 需能读 target 目录 |
| 发布 | Java 源码变更 → 在 deploy/flink/jobs 执行 build.sh（或文档约定编译）→ **提交作业**到 8081；容器 docker compose up -d flink-jobmanager flink-taskmanager |
| 验证 | http://127.0.0.1:8081；overview 健康 |

#### flink-taskmanager → flink-tm

| 项 | 说明 |
| :--- | :--- |
| 依赖 | JM healthy 后启动 |
| 改什么 | 同 JM 的 lib 挂载；无 jobs/target 挂载（提交在 JM） |
| 发布 | 与 JM 一致；扩缩或重启 TM：docker compose restart flink-taskmanager |
| 验证 | Flink Web UI Slot 可用；无 compose 级 health |

### 4.3 任务三 API 四服务（Python 自建镜像）

四者共性：Dockerfile 在 services/\<名\>/Dockerfile，context 为 **项目根**；COPY packages/core、对应 service 目录；改 core 可能影响多个服务。

#### data-svc → data-svc（8001）

| 项 | 说明 |
| :--- | :--- |
| 改什么 | services/data-svc/service；packages/core；configs/crossasset_targets.json（**镜像内一份 + 运行时 rw 挂载覆盖**） |
| 发布 | 改 Python/core → docker compose up -d --build data-svc；**仅改挂载的 crossasset JSON**（或前端 PUT 写同一文件）→ **不必 rebuild**，restart 可选 |
| 验证 | curl http://127.0.0.1:8001/health；/ready；OpenAPI /docs |

#### feature-svc → feature-svc（8002）

| 项 | 说明 |
| :--- | :--- |
| 改什么 | services/feature-svc/service；packages/core；tests（镜像内可 pytest） |
| 发布 | docker compose up -d --build feature-svc |
| 验证 | curl http://127.0.0.1:8002/health；登录/JWT、看板 API |

#### alert-svc → alert-svc（8003）

| 项 | 说明 |
| :--- | :--- |
| 改什么 | services/alert-svc/service；packages/core |
| 发布 | docker compose up -d --build alert-svc |
| 验证 | curl http://127.0.0.1:8003/health；WebSocket 预警 |

#### compliance-svc → compliance-svc（8004）

| 项 | 说明 |
| :--- | :--- |
| 改什么 | services/compliance-svc/service；packages/core；依赖 MySQL 审计表 |
| 发布 | docker compose up -d --build compliance-svc |
| 验证 | curl http://127.0.0.1:8004/health；/api/v1/policies、disclosure/check |

### 4.4 应用层

#### web → web-regime（5173）

见 **§2 全文示范**。依赖 data、feature、alert、compliance **已启动**（depends_on 短语法）。

#### ingestion-worker → ingestion-worker（无端口）

| 项 | 说明 |
| :--- | :--- |
| 改什么 | deploy/seed/realdata（pipeline、ETL、ingestion_runner）；packages/core；configs/mcp_servers.json；**整仓 .:/workspace** |
| 生效 | 挂载仓：**改 Python/脚本后 restart worker 即可**，不必 rebuild；改 Dockerfile 内 COPY 或 requirements-mcp → build worker |
| 发布 | docker compose up -d ingestion-worker；日常 docker compose restart ingestion-worker |
| 验证 | docker logs -f ingestion-worker；Web 数据接入手工入队后看作业状态 |

---

## 5. packages/core 与多服务联动

packages/core 被 data-svc、feature-svc、alert-svc、compliance-svc 及 ingestion-worker（挂载）共用。

| 改动范围 | 建议发布 |
| :--- | :--- |
| 仅 ingestion / ETL / pipeline | restart ingestion-worker（挂载生效） |
| ingestion.py 等也被 API 使用 |  additionally build 相关 API 服务 |
| 时点/合规 core 逻辑 | build feature-svc + data-svc（按调用链）；合规规则 build compliance-svc |

---

## 6. 从零到可演示（发布顺序建议）

1. 配置 .env，仓库根 bootstrap.sh up 或 compose 全起。  
2. 确认 12 服务 healthy（TM 无 health 属正常）。  
3. 需要 MCP/ETL 队列时：docker compose up -d ingestion-worker。  
4. 改前端 → §2；改 API → §4.3；改采集 → worker restart/build。  
5. 浏览器 5173；分析师账号进数据接入/看板验收。

---

## 7. 常见故障（跨服务）

| 现象 | 原因 | 处理 |
| :--- | :--- | :--- |
| 前端不变 | 未 build web | docker compose up -d --build web |
| UI 新、接口旧 | 只发布了 web | build 对应 API 服务 |
| 入队无执行 | worker 未起 | up -d ingestion-worker |
| 保存跨资产清单 403/写失败 | 挂载权限或 data-svc 未挂载 rw | 查 compose volumes、data-svc 日志 |
| Failed to fetch | VITE_API_BASE 绝对 URL 或后端未起 | .env 留空 rebuild web；检查 8001–8004 |
| compliance 503 | MySQL 未就绪 | 等 mysql healthy 再 up compliance-svc |
| 改了 init SQL 表没变 | 卷已存在 | 迁移或删卷（仅开发） |

详表见 docs/03-Docker运维手册.md 故障速查。

---

## 8. 文档索引

| 文档 | 内容 |
| :--- | :--- |
| docs/03-Docker运维手册.md | 12 容器内存、depends_on、分阶段 up、故障 |
| docs/06-系统使用说明.md | Web 功能与 API 列表 |
| docs/01-MCP工具获取数据清单.md | 采集工具与调度 |
| docs/12-Windows11使用指南.md | 非 Mac 环境 compose |

---

## 9. 速查：单服务 rebuild 命令

均在 **仓库根** 执行：

```bash
docker compose up -d --build web
docker compose up -d --build data-svc
docker compose up -d --build feature-svc
docker compose up -d --build alert-svc
docker compose up -d --build compliance-svc
docker compose up -d --build ingestion-worker
```

基础设施与 Flink（官方镜像）：

```bash
docker compose up -d clickhouse mysql redis kafka minio
docker compose up -d flink-jobmanager flink-taskmanager
```
