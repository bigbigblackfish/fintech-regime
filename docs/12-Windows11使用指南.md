# Windows 11 使用指南

本文只讲把本仓库迁到 Windows 11，并按赛题红线一键启动。Mac 上的日常运维仍看 docs/03-Docker运维手册.md。不要把 Mac 路径、arm64 镜像包和本机 .env 直接拷过去当生产口令。

最近一次对照编排：2026-10-08。根目录编排文件是 docker-compose.yml，共 13 个服务。

## 1. 先分清什么能迁

代码用 Git 迁。Mac 上的 arm64 镜像和数据卷不要拷到 Windows。

Mac 上已经构建的业务镜像是 arm64。Windows 11 普通电脑是 x86。这两种镜像不能互跑。到 Windows 之后要重新构建，不要 docker load 从 Mac 导出的镜像。

ClickHouse 和 MySQL 的数据在 Docker 数据卷里，不在仓库目录里。跨架构拷数据目录容易起不来。从 Mac 换到 Windows 时，按第 4 节重新初始化，演示行情按仓库里的灌数脚本重做。

两台 Windows（都是 x86_64）之间不要重灌。用第 8 节的离线包，把镜像和数据卷一起拷走。

.env 里是本机口令。可以拷给自己的 Windows 机器继续用同一套口令，但不要提交到 Git，也不要写进文档。

## 2. 安装

需要 Windows 11 64 位。打开 BIOS 里的虚拟化。安装顺序：

1. 安装 WSL2。管理员 PowerShell 执行 wsl --install，重启后再执行 wsl --set-default-version 2。
2. 安装 Docker Desktop，引擎选 WSL2，不要选旧的 Hyper-V 独享方式。启动后等到左下角是 Engine running。
3. 安装 Git for Windows。后面的 bash bootstrap.sh 在 Git Bash 里执行，不要在 PowerShell 里直接跑这个脚本。
4. 可选：JDK 17，只有要在 Windows 上重新编译 Flink 作业时才需要。Python 3，bootstrap.sh 的校验步骤会调用 python3。

Docker Desktop 设置：

| 项 | 建议 |
| :--- | :--- |
| 内存 | 8GB。机器只有 16GB 时至少给 6GB。低于 4GB 时 ClickHouse、Kafka、Flink 容易被杀掉 |
| 磁盘 | 预留 30GB 以上。镜像和构建缓存会占十几个 GB |
| CPU | 4 核以上 |
| 文件共享 | 仓库所在盘要在 Resources、File sharing 里 |

资源不够时先关占用内存的其他软件，再启动这套栈。

## 3. 取出代码

在 Git Bash 里：

```bash
git config --global core.autocrlf input
git clone <仓库地址> regime
cd regime
```

core.autocrlf 要在 clone 之前设置。若脚本已经变成 Windows 换行，bootstrap.sh 会报 bad interpreter。处理办法是在 Git Bash 执行：

```bash
git checkout -- bootstrap.sh deploy/flink/build.sh deploy/flink/run_feature_job.sh
```

仓库里的 .gitattributes 已要求 shell 和 yaml 使用 LF。

确认引擎：

```bash
docker version
docker compose version
```

两条都能输出版本号再继续。Compose 需要 2.20 以上，因为 docker-compose.full.yml 用 include 引用 docker-compose.yml。Docker Desktop 当前稳定版满足。

## 4. 一键启动

在仓库根目录的 Git Bash 中，第一次执行：

```bash
bash bootstrap.sh
```

它依次做五件事：没有 .env 就生成口令、拉取基础镜像、docker compose up -d、在已有库上补建表并创建审计账号、健康检查。

已经有镜像和数据卷、只是停过容器时，双击仓库根目录的 `start-windows.bat`。它会先停掉本项目容器（数据卷保留），再用已有镜像拉起，结束时窗口停住，方便看结果。命令行等价于：

```bat
start-windows.bat
```

```powershell
powershell -ExecutionPolicy Bypass -File .\start-windows.ps1
```

拉栈前脚本会跑 `deploy/windows/sync-docker-clock.ps1`，按 UTC epoch 对齐 Docker Desktop 虚拟机时钟（休眠后常见落后）。手工校时、UTF-8 BOM 与质量探针的关系见 **docs/28-Windows编码与时钟校准确证.md**。

只拉起、不先停止时，仍可在 Git Bash 里执行：

```bash
docker compose up -d
bash bootstrap.sh verify
```

不要写成 docker compose -f docker-compose.full.yml，除非你在看旧笔记。两个文件指向同一套服务，日常用不带 -f 的命令。

不要给 up 或 build 追加 --pull never。这份说明对应的 Compose 把多余的 never 当成服务名，启动会失败。

空数据卷第一次启动时，MySQL 和 ClickHouse 会执行挂进去的建表脚本。数据卷里已经有数据时，这些脚本不会重跑。审计账号只授予插入和查询，由 bootstrap.sh schema 创建。

verify 退出码 0 表示健康检查通过。Windows 上没有 Mac 的 vm_stat，内存核对那一段会显示读取失败，这一段不计入失败项。

## 5. 启动之后还要知道的事

打开工作台（宿主机端口见 `.env` 的 `WEB_PORT`，默认 5173）。登录后能看到的子菜单由系统管理员在「系统管理 / 权限管理」中勾选。角色和账号分别在同组的「角色管理」「账号管理」里维护。首次启动会按当时的演示范围写入一版授权：管理员看全部，并进入这三页；分析师看投研、研究和系统管理里除这三页以外的项；实习生看投研。口令在 .env 的 ADMIN_PASSWORD、ANALYST_PASSWORD 和 INTERN_PASSWORD，只在对应账号还不存在时写入。

| 入口 | 地址 |
| :--- | :--- |
| 工作台 | http://127.0.0.1:5173/ |
| 数据服务文档 | http://127.0.0.1:8001/docs |
| 特征服务文档 | http://127.0.0.1:8002/docs |
| 预警服务文档 | http://127.0.0.1:8003/docs |
| 合规服务文档 | http://127.0.0.1:8004/docs |
| Flink | http://127.0.0.1:8081 |

容器起来不等于 Flink 作业在跑。作业列表为空时，在 Git Bash 里重新编译并提交日频特征作业：

```bash
bash deploy/flink/build.sh
bash deploy/flink/run_feature_job.sh
```

需要把已入库行情送进流式计算时，再执行：

```bash
python deploy/seed/realdata/replay_dwd_bars.py
```

采集进程会随 docker compose up -d 创建。它消费任务一的队列。第一次构建要拉取基础镜像，需要网络。

停止并保留数据：

```bash
bash bootstrap.sh down
```

这条命令不删除数据卷。加上删除卷的参数会清空行情和账号数据，不要在有演示数据时使用。

## 6. 常见问题

作业末段报 `Unexpected UTF-8 BOM`。多半是种子清单 `universe_manifest.json` 被 PowerShell 写成带 BOM 的 UTF-8，质量探针 `json.loads` 失败；不是日线行情损坏。处理规则与验收见 docs/28-Windows编码与时钟校准确证.md。

作业报 `Code: 241` / `Memory limit (total) exceeded`（约 953MiB）。是 ClickHouse 进程硬顶被大查询（常见 `ods.market_bar FINAL`）顶穿，不是磁盘满。处理优先级见 docs/28 §5：禁大表 FINAL、按月刷新、无入库跳过重刷；默认先改查询再考虑加内存。

休眠后水位或作业时间明显不对。先跑 `deploy/windows/sync-docker-clock.ps1`，或重新执行 `start-windows.ps1`。比较时间用 UTC epoch，不要把东八区显示和 UTC 存库直接相减。

端口被占用。8123、3306、6379、9092、8081、8001 到 8004、5173、9001、9002 都要空着。先查是哪个 Windows 程序占用，再启动。不要改编排去绕开，除非整组一起改，否则服务之间的内部地址会断。

端口报 `ports are not available ... forbidden by its access permissions`。这不是被谁占用，是 Windows 的 Hyper-V / WSL2 预留段，段内的端口谁也绑不上，而且预留范围会随重启移动。`netsh interface ipv4 show excludedportrange protocol=tcp` 能看到本机范围。工作台宿主机端口由 `.env` 的 `WEB_PORT` 定，容器内始终是 5173。用 `start-windows.ps1` 启动时脚本会先实测这个端口，绑不上就自动换成可用端口并回写 `.env`，结束时打印实际地址。

引擎未启动。docker info 失败时，先打开 Docker Desktop，等到 Engine running。WSL2 没装好时，Docker Desktop 会停在 starting。

脚本换行。错误信息里出现 $'\r' 或 bad interpreter，就是 CRLF。按第 3 节把 shell 脚本还原成 LF。

构建很慢或失败。Windows 要重新拉 amd64 基础镜像。公司网络要给 Docker Desktop 配代理。不要把 Mac 的镜像包 load 进来代替构建。

内存不足。容器反复重启时看 docker stats。先把 Docker Desktop 内存调到 8GB。仍然不够就先不要同时开别的虚拟机。

localhost 打不开页面。用 http://127.0.0.1:5173/ 。个别环境下 localhost 会先走 IPv6。

采集进程起不来。看 docker logs ingestion-worker。基础镜像没拉下来时，先确认网络，再执行 docker compose up -d --no-deps ingestion-worker。

作业提交失败。先确认 flink-jm 健康，并且 deploy/flink/jobs/target 里有编译好的 jar。Windows 上要先装 JDK 17 再跑 deploy/flink/build.sh。

## 7. 哪些脚本只属于 Mac

一键启动用的 bootstrap.sh 可以在 Git Bash 里执行。它不调用 brew。内存核对里的 vm_stat 和 memory_pressure 是 macOS 命令，Windows 上这段会失败并被跳过，不计入 verify 的失败项。

下面这些不要在 Windows 上跑：

| 脚本 | 原因 |
| :--- | :--- |
| setup_env.sh | 用 sysctl、vm_stat、memory_pressure、top -l 1 和 brew 检查 Mac 硬件。文件头已写明目标机是 Apple Silicon |
| docs/03-Docker运维手册.md 第 5.4 节的内存命令 | 同样是 macOS 命令 |

下面这些原先写死了 Mac 用户目录，已经改成按脚本位置找仓库根目录。Windows 上用 Git Bash 执行。本机虚拟环境 .venv-test 不会跟着 Git 走，脚本找不到它时改用 python3。灌数脚本需要的第三方包，要在 Windows 上另建虚拟环境再装。

| 脚本 | 作用 |
| :--- | :--- |
| deploy/seed/realdata/verify_all.sh | 栈起来之后的接口回归 |
| deploy/seed/realdata/dbq.sh | 只读查询 |
| deploy/seed/realdata/dedupe_clickhouse.sh | 合并重复行 |
| deploy/seed/realdata/load_quality_probes.sh | 灌入质量探针 |
| deploy/seed/realdata/load_seed_features.sh | 灌入演示特征 |
| deploy/seed/realdata/load_real_data.sh | 灌入行情与宏观 |
| deploy/cron/run_ingestion.sh | 消费一次采集队列 |
| deploy/flink/build.sh 与 run_feature_job.sh | 编译并提交日频作业。需要 JDK 17，错误提示里的 brew 只是 Mac 安装例子 |

编排文件和容器内服务不区分 Mac 与 Windows。差异在宿主机：镜像要按 Windows 的 x86 重新构建，脚本要用 LF，bootstrap.sh 用 Git Bash。

## 8. 离线包（Windows 拷给 Windows）

给 Windows 11 同学用 U 盘带走镜像和已经灌好的数据库时，按 docs/25-Windows11离线包.md。不要用 Mac 上导出的 arm64 镜像。

本机数据更新后，在仓库根目录执行：

```powershell
powershell -ExecutionPolicy Bypass -File deploy\offline\publish.ps1 -Dest D:\fintech-regime-offline
```

看到 `PUBLISH_OK` 再把整个目录拷到 U 盘。同学执行包里的 `import.ps1`，不要先跑 `bootstrap.sh`，也不要 `docker compose down -v`。

## 9. 和赛题红线的对应

| 要求 | Windows 上怎么做 |
| :--- | :--- |
| 仓库里有 docker-compose.yml | 根目录已有。不要另存一份改过的副本 |
| docker compose 一键启动 | 空机器第一次用 bash bootstrap.sh。已有离线包时用第 8 节 import.ps1，再 docker compose up -d --pull never |
| 核心服务能访问 | verify 退出码 0，工作台能打开登录页 |
| 不把口令写进代码 | 口令只在 .env。文档和页面都不写出口令 |
