金融市场状态识别 · 离线交付包（U 盘根目录）

这个 U 盘里有两样东西，缺一不可：

  fintech-regime-offline\    离线包。里面是 Docker 镜像、已经灌好的数据库，
                             与库匹配的口令文件，以及导入脚本。
  fintech-regime-source\     项目源码。带完整的 Git 仓库历史，评审能直接看代码。

怎么用（同学）

第 1 步  在 D 盘创建项目目录，并把离线包展开到 D 盘。
         不要在 U 盘上直接跑。U 盘没被 Docker 共享，而且 USB 读写慢。
         不要放到 C 盘。路径固定，不要改名，也不要再套一层：

           D:\fintech-regime-source     项目目录。把本 U 盘的
                                        fintech-regime-source 拷到 D:\。
                                        这里直接就是 docker-compose.yml。
           D:\fintech-regime-offline    离线包。把本 U 盘的
                                        fintech-regime-offline 拷到 D:\。
           D:\import.cmd                把本 U 盘根目录的 import.cmd 一并拷来。
                                        它只认自己旁边的这两个文件夹。

第 2 步  把 D 盘加入 Docker Desktop 的共享盘。
         Settings -> Resources -> File Sharing，
         勾上 D 盘（默认只有 C 盘），点 Apply & restart。
         不做这步，容器挂载会得到空目录，数据卷还原会失败。

第 3 步  确认 Docker 引擎在跑，架构是 x86_64：

             docker info --format "{{.Architecture}}"

         输出必须是 x86_64。Apple Silicon（M 系列）不能跑这个包。

第 4 步  双击 D:\import.cmd。不要双击还留在 U 盘上的那一份。
         等它跑完，它会载入镜像、还原数据库、启动全部服务，
         再补建 4 个 Kafka 主题、MinIO 的 regime-artifacts 与 regime-raw 桶，
         并提交 Flink 作业 regime-market-bar-ingest，
         最后打印工作台地址。

         这三步不联网、不需要 Maven，jar 和 SDK 都在包里。

第 5 步  浏览器打开它打印的地址，用演示账号登录。
         账号 analyst 或 intern，口令在
         D:\fintech-regime-source\.env 的 ANALYST_PASSWORD / INTERN_PASSWORD。

第 6 步  在 Git Bash 里于 D:\fintech-regime-source 执行健康检查：

             bash bootstrap.sh verify

         退出码 0 就算成功。

         注意：这一步需要 Git Bash。Windows 的 PowerShell 不能跑 .sh 脚本。
         Git Bash 随 Git 一起安装，一般都有。

如果 git 报 "detected dubious ownership in repository"

这是因为 U 盘是 exFAT，不记录文件属主，git 拒绝在它上面操作仓库。
拷到 D 盘这种 NTFS 盘上就正常了。若一定要在 U 盘上直接用，执行一次：

  git config --global --add safe.directory D:/fintech-regime-source

不要做这些

  导入前先跑 bash bootstrap.sh      会生成另一套口令，和包里的数据库对不上
  docker compose down -v            删掉刚还原的数据卷
  docker compose up -d --build      按源码重做镜像，应该用包里的镜像
  换一份 .env 再启动                MySQL、ClickHouse 认的是打包时的口令
  对 Kafka 数据目录再执行 format     格式化信息已经在数据卷里

看代码

  fintech-regime-source\ 是完整的 Git 检出，带 12 次提交的历史，
  可以直接 git log / git show 看每一步改动。分支是
  feature/lite-board-and-offline-bundle。

  它的 origin 指向比赛仓库地址。评测机上那个地址未必可达，
  代码本身是随 U 盘一起交付的，不依赖远程。需要换地址时：

    cd /d/fintech-regime-source
    git remote set-url origin <新地址>

  deploy\seed\realdata\ 里是 42 个采集与 ETL 脚本（0.4 MB）。
  这个目录被 .gitignore 整目录排除，所以 git log 里看不到它们，
  但文件就在源码检出里，可以直接读。

包里的口令

machine.env 是数据库口令。这个 U 盘不要传到公开网盘，也不要提交到 Git。

重新分发

本机数据或代码更新后，由持有数据的人重新打包，同学不要自己重导。
在源码目录的仓库根执行：

  powershell -ExecutionPolicy Bypass -File deploy\offline\publish.ps1 -Dest D:\fintech-regime-offline

看到 PUBLISH_OK 之后，把这两个文件夹重新拷到 U 盘。

详细说明在 fintech-regime-source\docs\25-Windows11离线包.md。
