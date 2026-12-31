# Gitea 代码服务器 · 部署与运维脚本

本目录是代码服务器（Gitea）的部署与运维脚本，入库目的是让**评审从 Git 克隆后能看到这套东西怎么装、怎么维护**，而不是只在这台开发机上存在。

## 文件清单

| 文件 | 作用 | 需要管理员 |
| :--- | :--- | :--- |
| `set-static-ip.cmd` | **双击入口**，自动申请提权后执行 `set-static-ip.ps1` | 否（自身提权） |
| `set-static-ip.ps1` | 把网卡从 DHCP 改成静态 IP（**先做冲突检测**），改完自动调用地址同步 | **是** |
| `sync-gitea-address.ps1` | 只同步地址：`app.ini`、本目录与仓库两份文档、交付文档、两个仓库的 `origin`，重启 Gitea，复验 `ls-remote` | 否 |
| `install-scripts.ps1` | 把本目录（仓库副本）部署到安装目录，逐文件报告漂移并复验一致性 | 否 |
| `known-addresses.txt` | 本服务器历来用过的地址清单，地址同步时只改这些地址 | — |
| `grant-student-access.ps1` | 给已注册的学生开通仓库推送权限（`-User 用户名`），`-List` 可查当前协作者 | 否（需管理员令牌） |
| `reset-student-password.ps1` | 重置学生密码（学生没绑邮箱时唯一路径），不传 `-Password` 自动生成临时密码 | 否（需管理员账号） |
| `open-gitea-firewall.cmd` / `open-gitea-firewall.ps1` | **保险用**：给 3000 端口添加防火墙放行规则并把网络类别改为专用。当前本机 Windows 防火墙整体关闭（360 接管），平时无需运行；只有系统更新或换安全软件后防火墙被重新启用时才需要双击一次 | 是（自身提权） |
| `start-gitea.cmd` | 启动 Gitea（双击） | 否 |
| `stop-gitea.cmd` | 停止 Gitea（双击） | 否 |
| `env.ps1` | 命令行环境变量（`GITEA_WORK_DIR`、配置路径、可执行文件路径） | 否 |
| `Gitea学生使用说明.md` | 给学生看的使用说明（地址、注册、推送权限、克隆与拉取步骤） | — |
| `常用命令速查.md` | 运维速查（启停、备份、克隆、排障表） | — |
| `admin-credentials.example.txt` | 管理员凭据文件的**格式示例**（不含真实口令与令牌） | — |

## 仓库访问模型（当前状态）

| 身份 | 能做什么 |
| :--- | :--- |
| 任何人（无需账号） | 浏览网页、克隆仓库、拉取最新版本、查看历史提交 |
| 已注册但未被授权的账号 | 同上，仍然不能推送 |
| 被老师加入协作者的账号 | 额外可以 `push` 提交代码 |

- 仓库 `al/ShangQuant` 已在局域网内**转为公开**，所以学生 `git clone` 不需要账号。
- `app.ini` 的 `DISABLE_REGISTRATION = false`，学生可以在 `/user/sign_up` **自助注册**。
- 推送权限仍由老师逐个授权：`grant-student-access.ps1 -User 用户名`。
- 服务器只在教室局域网内可访问，`OFFLINE_MODE = true`，不对外网暴露。

> 这三项曾经互相矛盾：仓库是私有的、注册又被关掉，导致学生既不能匿名克隆、也不能自助注册，而学生说明里却写着「任何人无需账号即可克隆」「点右上角 Register 注册」。已按学生说明写明的权限设计对齐。

## 安装位置与目录结构

脚本用 `$PSScriptRoot` 定位自身路径，**同一份文件在安装目录和仓库里都能跑**。实际安装：

```
C:\ShTech\gitea\
├── gitea.exe                      # 可执行文件（不入库，119 MB）
├── custom\conf\app.ini            # 配置文件（DOMAIN / ROOT_URL 在这里）
├── data\                          # GITEA_WORK_DIR：gitea.db、gitea-repositories、logs
├── admin-credentials.txt          # 真实凭据，**不入库**
└── *.cmd / *.ps1 / *.md           # 本目录这些文件的副本
```

仓库里 `deploy\gitea\` 是同一批脚本的版本化副本（不含 `gitea.exe`、`data\`、`admin-credentials.txt`）。

## 为什么要做静态 IP

网卡走 DHCP，地址会漂移。地址一变，写死在 `app.ini` 的 `ROOT_URL`、文档里的克隆地址、两个仓库的 `origin` 就全部指向错误的地方：

- `git ls-remote` 连接失败（连到别的设备或连不上）
- 仓库网页给出的 clone URL 指向别的机器
- 换到新地址后，`set-static-ip.ps1` 会在改网卡前先查冲突

**冲突检测为什么必要**：本机原来的 `.101` 曾经被 DHCP 回收并分配给了同网段另一台设备（MAC `e2-43-2d-6c-2e-31`）。若照旧把静态地址设成那个地址，两台机器抢同一个 IP，网络直接冲突。

`set-static-ip.ps1` 会在改网卡前逐个探测候选地址，输出 `CONFLICT` / `SAME` / `NO CONFLICT` 三种判定并拒绝冲突地址。某一轮的实测记录见 `docs/33-应用更新与Gitea一致性检查报告.md`（报告是历史快照，地址一律保留当时的值，不随本机漂移改写）。

## 常用操作

### 固定地址（换机器 / DHCP 漂移后）

以管理员双击 `set-static-ip.cmd`，或：

```powershell
# 提权
powershell -NoProfile -Command "Start-Process -FilePath 'C:\ShTech\gitea\set-static-ip.cmd' -Verb RunAs"
```

脚本会：锁当前地址 → 改 DNS → 调 `sync-gitea-address.ps1` → 重启 Gitea → 复验 `ls-remote`。

### 只同步地址（不碰网卡，**不需要管理员**）

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File C:\ShTech\gitea\sync-gitea-address.ps1
```

地址**自动探测**：脚本按默认路由所在网卡取本机当前地址（不能取「第一个非回环 IPv4」，那会选中 WSL2 的虚拟网卡）。也可以显式指定：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File C:\ShTech\gitea\sync-gitea-address.ps1 -Address 192.168.0.104
```

地址清扫只改 `known-addresses.txt` 里列出的地址（外加 `app.ini` 当前的 `DOMAIN`），所以路由器网关 `192.168.0.1` 永远不会被误改。

### 部署脚本到安装目录（保持两份一致）

仓库里的 `deploy\gitea\` 和安装目录 `C:\ShTech\gitea\` 是同一批文件，必须始终一致：

```powershell
# 只看漂移，不写文件；有漂移时退出码为 1
powershell -NoProfile -ExecutionPolicy Bypass -File C:\ShTech\量化\deploy\gitea\install-scripts.ps1 -Check

# 实际部署并复验
powershell -NoProfile -ExecutionPolicy Bypass -File C:\ShTech\量化\deploy\gitea\install-scripts.ps1
```

脚本只写 `*.ps1` / `*.cmd` / `*.md` / `*.txt` 这些副本文件，`gitea.exe`、`data\`、`custom\conf\app.ini`、`admin-credentials.txt` 一律不碰。

### 只改网卡、不动 Gitea

```powershell
# 先干跑，确认不会撞地址
powershell -NoProfile -ExecutionPolicy Bypass -File C:\ShTech\gitea\set-static-ip.ps1 -DryRun
```

`-DryRun` 会跑完冲突检测就停下，不改网卡。

### 备份

```powershell
. C:\ShTech\gitea\env.ps1
& $g --config $cfg dump -f 'C:\ShTech\backup\gitea-dump.zip'
```

## 脚本里的两条硬规矩

1. **纯 ASCII**：Windows PowerShell 5.1 读无 BOM 的 `.ps1` 按 GBK 解，中文字面量会被读坏成乱码、引号失配。所有中文内容都放在 `.md` 里，或通过参数传入。
2. **不写死中文路径**：网卡名是中文的，所以按 MAC 地址定位；项目根目录（含中文名）按 `bootstrap.sh` 标记文件动态定位。

## 排障速查

| 现象 | 原因 | 处置 |
| :--- | :--- | :--- |
| 学生连不上，报告里出现 `192.168.1.x` / `192.168.71.x` 等网段 | **学生不在教室网络里**，私有地址被其网关 NAT 出公网后丢弃 | 让学生按说明「一之零」节自检，先连 `TP-LINK_BG` |
| 本机 `curl 127.0.0.1:3000` 通但别的机器不通 | 防火墙拦截或监听在 127.0.0.1 | 查 `netstat -ano -p tcp` 应为 `0.0.0.0:3000`；防火墙问题跑 `open-gitea-firewall.cmd` |
| 网页 404 | 该仓库是私有的，匿名访问一律回 404 | 用账号登录，不是仓库坏了 |
| `ls-remote` 连不上 | `origin` 写的是已漂移的旧地址 | 跑 `sync-gitea-address.ps1` |
| clone URL 指向别的机器 | `app.ini` 的 `ROOT_URL` 没跟着改 | 跑 `sync-gitea-address.ps1` |
| 改完静态 IP 后网络不通 | 地址已被别的设备占用 | 脚本会提前拦下；换 `-StaticIp` |
| `WORK_PATH` 没设 | 会以 `gitea.exe` 所在目录新建实例 | 设 `GITEA_WORK_DIR`（见 `env.ps1`） |

更详细的排障与备份见 `常用命令速查.md`；本机实际发生过的问题与证据见 `docs/33-应用更新与Gitea一致性检查报告.md`。
