金融市场状态识别 · Windows 11 离线包

把整个文件夹拷到 U 盘，再拷到同学电脑。里面是 linux/amd64 的 Docker 镜像、已经灌好的数据库，以及与这些库匹配的口令文件 machine.env。

详细说明在仓库 docs/25-Windows11离线包.md。下面是导入时要看的步骤。

只能在 Windows 或 Linux 的 x86_64 上使用。Apple Silicon（M 系列）不能跑。

同学电脑需要：

1. Windows 11，Docker Desktop 使用 WSL2 引擎，内存建议 8GB。
2. 在 D 盘创建项目目录 D:\fintech-regime-source（git clone 或从 U 盘拷源码）。数据不在 Git 里。
3. U 盘用 exFAT 或 NTFS。每个文件小于 4GB，FAT32 也可以拷。离线包展开到 D:\fintech-regime-offline。

先确认架构：

  docker info --format "{{.Architecture}}"

输出必须是 x86_64。

第 0 步：在 D 盘创建目录，并共享 D 盘

这一步最容易卡住，先做完。路径固定，不要改名，也不要再套一层。

  D:\fintech-regime-source     项目目录。在 D 盘创建。
                               把 U 盘上的 fintech-regime-source 拷到 D:\，
                               或在这个路径 git clone。
                               拷完后这里直接就是 docker-compose.yml。
  D:\fintech-regime-offline    离线包。把 U 盘上的 fintech-regime-offline
                               整份拷到 D:\。这里直接就是 import.ps1。

Docker Desktop 默认只共享 C 盘。这两个目录在 D 盘，必须勾上 D 盘，
否则容器挂载得到空目录，不报 docker 错，但数据卷还原会失败、
编排里的 ./deploy/... 挂载也会全部落空。

  Docker Desktop -> Settings -> Resources -> File Sharing，
  勾上 D 盘，点 Apply & restart，等 Docker 起来。

注意：不要在 U 盘上直接跑导入脚本。U 盘一般没被共享，而且 USB 读写慢。

第 1 步：导入

在 PowerShell 里执行：

  powershell -ExecutionPolicy Bypass -File D:\fintech-regime-offline\import.ps1 -Repo D:\fintech-regime-source

脚本会：

1. 按 manifest.json 核对每个压缩包的大小和 SHA256。拷贝坏了会直接停。
2. docker load 载入镜像，不访问 Docker Hub。
3. 预检包目录和项目目录能否被 Docker 挂载，不能就明确报错并告诉你怎么开共享盘。
4. 停掉同名项目的容器，把数据卷还原成 fintech-regime_ch-data、fintech-regime_mysql-data 等，再启动。
5. 把 machine.env 写成仓库根目录的 .env。
6. 补上 Git 不跟踪的 Flink 连接器 jar 和 deploy\seed\realdata。
7. 预检工作台端口。Windows 会预留一段端口，落进去的端口谁都绑不上，
   这种情况脚本会换一个可用端口并回写 .env，然后打印实际地址。
8. 执行 docker compose up -d --pull never。
9. 补齐基础设施：建 4 个 Kafka 主题、建 MinIO 的 regime-artifacts 与 regime-raw 桶、
   提交 Flink 作业 regime-market-bar-ingest。这三样都是运行期产物，
   不会随数据卷还原，缺了流式链路就跑不起来。
   这一步全部用 docker exec 完成，不联网、不需要 Maven：
   建桶走 ingestion-worker 镜像里已经装好的 minio SDK，
   Flink 作业 jar 在仓库里且已挂进 flink-jm 的 /opt/flink/jobs。
   都是幂等的，已存在就跳过；失败只告警不中断导入。
   想跳过就在命令末尾加 -SkipSeed。

如果仓库里已经有一份不同的 .env，加上 -Force 才会覆盖。口令必须和数据卷一致。

导入完成之后，在 Git Bash 里于 D:\fintech-regime-source 执行：

  bash bootstrap.sh verify

这一步需要 Git Bash（随 Git 一起安装）。PowerShell 跑不了 .sh 脚本。
Git Bash 会把容器内绝对路径 /opt/... 改写成 Windows 路径，
仓库里的脚本已经处理了这个坑，直接跑就行。

工作台地址以 import.ps1 最后打印的为准（默认 http://localhost:5173）。

不要接着执行 docker compose up --build，也不要对 Kafka 数据目录再做 format。

machine.env 里是数据库口令。不要把这个目录提交到 Git，也不要传到公开网盘。

本机数据更新后，由持有这份数据的人重新打包，同学不要自己重导。在仓库根目录执行：

  powershell -ExecutionPolicy Bypass -File deploy\offline\publish.ps1 -Dest D:\fintech-regime-offline

看到 PUBLISH_OK 之后，再把整个目录拷到 U 盘。导出数据卷时会短暂停一下本机容器，打完会自动拉起。
