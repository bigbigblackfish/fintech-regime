# 主办方部署要求与 Linux 演练环境构建指南

> 更新：2026-12-26
> 依据：主办方部署培训（2026-12-26）要求原文 + 本机实测（Windows 11 家庭版 / i9-14900HX / 31.6GB）
> 关联：[docs/49-云端镜像包部署与数据自动加载方案.md](49-云端镜像包部署与数据自动加载方案.md)（要求逐条落点）、[docs/48-首启空卷演练与一键拉起验收报告.md](48-首启空卷演练与一键拉起验收报告.md)（空卷一键拉起实测）
> 本文只谈**演练环境**怎么造，交付脚本与数据包的实现仍在 docs/49 范畴。

## 1. 核心部署要求（8 条硬约束）

| # | 要求 | 验收口径 |
| :-- | :-- | :-- |
| 1 | 平台 `linux/amd64` | 用 `docker buildx build --platform linux/amd64 --tag <svc>:<tag>`；在 amd64 机器上构建天然满足 |
| 2 | Docker **26.1.3**、Compose **2.27.0** | 版本必须对得上，不能「差不多」 |
| 3 | 每服务一个镜像，标准 Dockerfile | 基础镜像、时区、WORKDIR、COPY jar、EXPOSE、CMD 六件套 |
| 4 | `build_image` 脚本批量构建 + `docker save` 打成一个包 | 主办方预期压缩包约 1–2GB |
| 5 | `deploy.sh`：预检查镜像与挂载路径 → `docker load` | 失败要提前报错，不能导到一半才发现路径不对 |
| 6 | 分层启动：Base（中间件）→ Models（业务），或一键拉起 | 需状态查看与停止子命令 |
| 7 | 上传路径：JumpServer Web 终端 → 文件上传到 `/tmp` → 解压到统一目录 | 解压后目录即部署根 |
| 8 | HTTP 统一走 **80** 端口，配代理转发对外访问；**业务数据不随包**，写 SQL 脚本在容器启动时自动加载 | 镜像包内无业务数据；起容器即见数据 |

答疑补充两条：**基础镜像平台不提供**（MySQL/Redis 等谁用谁自己构建上传，赛后统一销毁）；**数据库/中间件版本各队自选**（如 PG 17 替代 MySQL 也须自行打包）。

### 1.1 与我方现状的对照

| 要求 | 现状 | 结论 |
| :-- | :-- | :-- |
| 1 linux/amd64 | 自研镜像均为 amd64；Flink jar 以 `javac --release 17` 产出 | ✅ 满足 |
| 2 固定版本 | 本机 Docker **29.9.3** / Compose **5.7.0**，比要求新 | ⚠️ 演练必须在固定版本的 VM 里做 |
| 3 标准 Dockerfile | 6 个自研 Dockerfile 齐备（web 为 vite dev server，非 nginx） | ✅ 满足 |
| 4 批量构建 + 打包 | 无 `build_image.sh`；`deploy/offline/export.ps1` 是 Windows 侧导出脚本 | ❌ 待建 |
| 5 `deploy.sh` | 无；`start.sh` 只面向源码树 | ❌ 待建 |
| 6 Base/Models 分层 | docs/49 §8 设计了 `start.sh`，未实现 | ❌ 待建 |
| 7 堡垒机上传/解压 | 无（本地直接构建） | ❌ 只能演练，不能复刻 |
| 8 80 端口 + 数据自动加载 | `.env` 现为 `WEB_PORT=4888`，compose 已参数化 `${WEB_PORT:-5173}:5173`；DDL+种子已随 initdb 自动；**业务数据**（CH ≈550MB / MySQL 61MB / MinIO 156MB）尚未做成 data-init | ⚠️ 端口改 `.env` 即可；业务数据导入待实现 |

### 1.2 两个必须先跟主办方对齐的风险

1. **包体积（2026-12-26 实测已解除）**：`docker images` 的**体积之和**是 8.4GB（自研 3.49 + 基础 4.92），但那会把共享层重复计入。实际 `docker save` 13 个镜像产出**仅 1.94GB**（195 个 tar 条目、`manifest.json` 13 条），因为 6 个自研镜像共享 `python:3.11-slim` 等基础层，层在 tar 里只存一份——正好落在主办方「约 1–2GB」区间内。另外 gzip 实测只再省 0.8%（98.7%），层本身已是压缩态，**压缩几乎没有意义**，直接交付 `images.tar` 即可。
2. **业务数据口径**：严格读「数据不随包」= 起容器后在线采集，但 WIND 网关积分、gangtise 配额撑不住全史重采（docs/49 §1 已记）。现采用「镜像包零数据 + 部署目录内 `data/` 由 data-init 自动导入」，需主办方认可。

## 2. 虚拟机软件选型

本机实测约束：**Windows 11 家庭版**（无 Hyper-V）、`HypervisorPresent=True`（Docker Desktop 的 WSL2 已占用 hypervisor）、31.6GB 内存、i9-14900HX 24 核、D 盘余 477.9GB / F 盘余 4.7TB。

| 方案 | 可用性 | 优点 | 代价 | 定位 |
| :-- | :-- | :-- | :-- | :-- |
| **WSL2 + Ubuntu 24.04** | ✅ 现成（hypervisor 已在跑） | 0 安装、原生速度、`systemd` 可开、Docker 版本可精确锁 | 不是独立服务器，堡垒机上传体验不同 | **先跑通链路** |
| **VirtualBox 7.1** | ✅ 家庭版可用 | 免费、可导出 **OVA** 给同学、快照回滚 | 宿主机已开 hypervisor 时需「Windows 虚拟机监控程序平台」，否则报 `VERR_VMX_NO_VMX`；性能打折 | **建 VM + 分发** |
| VMware Workstation Pro 17 | ✅ 个人免费 | 对 Hyper-V 共存支持更好、性能优于 VB 共存模式 | 安装包大、许可仅个人 | **VirtualBox 起不来时的替代** |
| Hyper-V | ❌ 家庭版无此功能 | — | — | 排除 |

**推荐组合**：先用 WSL2 把「构建 → 导出 → 导入 → 分层启动 → 80 端口访问」跑通；再装 VirtualBox 建一台等价 VM，导出 OVA 分发给同学。VirtualBox 若因 VT-x 冲突起不来，改装 VMware Workstation Pro。

## 3. 环境构建指南

### 3.1 前置：先腾内存

VM 要 10GB，而**退出 Docker Desktop 并不等于释放内存**——2026-12-26 实测：容器已全停、点了 Quit 之后，`vmmemWSL` 仍占 4.6GB，物理可用只有 1.2GB。要么补一条 `wsl --shutdown`，要么直接重启（重启后实测可用 22.5GB）。

```powershell
cd C:\ShTech\量化
docker compose down           # 停栈，保留数据卷
wsl --shutdown               # 关掉 WSL VM，释放 vmmemWSL 的 4~5GB
# 确认：Get-Counter '\Memory\Available MBytes' 应 > 12GB
```

口径提醒：判断够不够用要看 **Available MBytes**（含待机缓存可回收），不是「空闲内存」；两者在本机实测几乎一致（1.2GB / 1.2GB），都说明内存真的紧张。

栈的内存限额合计约 6.19GB，VM 分配 **10GB** 较稳（最低 8GB）。

### 3.2 路线 A：WSL2（当天可用）

```powershell
wsl --install -d Ubuntu-24.04
wsl -d Ubuntu-24.04
```

进 WSL 后确认是 amd64 且能跑 systemd：

```bash
uname -m                      # 期望 x86_64
# /etc/wsl.conf 加 [boot] systemd=true 后 wsl --shutdown 生效
```

WSL 内默认没有 dockerd 时，按 §3.4 装固定版本；WSL2 里 `localhost:80` 会被 Windows 侧自动转发。

### 3.3 路线 B：VirtualBox（建 VM、可分发给同学）

1. 装 VirtualBox 7.1.x（官网 `.exe`，需管理员）。
2. 判定能否跑 64 位客户机：新建 VM 启动若报 `VT-x is not available (VERR_VMX_NO_VMX)` / `VERR_NEM_NOT_AVAILABLE`，说明缺「Windows 虚拟机监控程序平台」；家庭版可能无此项 → **改装 VMware Workstation Pro**，不要在 Docker Desktop 已用 hypervisor 的机器上关 Hyper-V（会连带打断 WSL2）。
3. 下载 **Ubuntu Server 24.04 LTS amd64** ISO（最小安装，勾选 OpenSSH server）。
4. VM 规格：**8 vCPU / 10240MB / 60GB VDI 动态分配**，网络按需：

| 网络模式 | 适用 | 端口 |
| :-- | :-- | :-- |
| NAT + 端口转发 | 只本机演练 | 主机 8080→客户机 80、2222→22 |
| 桥接 | 同学互访、模拟服务器 IP | 直接用 LAN IP |

5. 装完系统后按 §3.4 锁版本，再按 §3.6 演练。

### 3.4 固定版本 Docker 26.1.3 / Compose 2.27.0

在线（版本号以 `apt-cache madison docker-ce` 实际输出为准，别照抄）：

```bash
sudo apt-get update
sudo apt-get install -y ca-certificates curl gnupg
sudo install -m 0755 -d /etc/apt/keyrings
curl -fsSL https://download.docker.com/linux/ubuntu/gpg | sudo gpg --dearmor -o /etc/apt/keyrings/docker.gpg
echo "deb [arch=amd64 signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu noble stable" \
  | sudo tee /etc/apt/sources.list.d/docker.list
sudo apt-get update
apt-cache madison docker-ce | head            # 找 26.1.3 的完整版本串
sudo apt-get install -y docker-ce=5:26.1.3-1~ubuntu.24.04~noble \
  docker-ce-cli=5:26.1.3-1~ubuntu.24.04~noble containerd.io \
  docker-buildx-plugin docker-compose-plugin=2.27.0-1~ubuntu.24.04~noble
sudo apt-mark hold docker-ce docker-ce-cli docker-compose-plugin   # 锁住，防被升级
```

离线（堡垒机/断网环境更稳）：在 Windows 侧下载对应 `.deb` 与 `docker-compose-linux-x86_64`（v2.27.0），拷进 VM 后：

```bash
sudo dpkg -i containerd.io_*.deb docker-ce-cli_*.deb docker-ce_*.deb docker-buildx-plugin_*.deb docker-compose-plugin_*.deb
sudo install -m 0755 docker-compose-linux-x86_64 /usr/libexec/docker/cli-plugins/docker-compose
```

验收：

```bash
docker --version          # 期望 26.1.3
docker compose version    # 期望 v2.27.0
docker buildx version
docker info --format '{{.Architecture}}'   # 期望 x86_64
```

#### 3.4.1 两个必踩的坑（2026-12-26 实测）

**坑一：索引里已经没有 26.1.3，但 pool 里还有。**

Docker 官方 apt 索引只保留近期版本，`apt-cache madison docker-ce` 对 26.1.3 返回空，按「索引选版本」的写法必然失败（报「仓库里没有 26.1.3」）。**解决办法是按文件 URL 直接从 pool 目录下载 .deb**，实测这些文件仍然存在：

| 包 | 文件名 | 体积 |
| :-- | :-- | :-- |
| containerd | `containerd.io_1.7.27-1_amd64.deb` | 29.1 MB |
| CLI | `docker-ce-cli_26.1.3-1~ubuntu.24.04~noble_amd64.deb` | 13.9 MB |
| 引擎 | `docker-ce_26.1.3-1~ubuntu.24.04~noble_amd64.deb` | 24.1 MB |
| buildx | `docker-buildx-plugin_0.17.1-1~ubuntu.24.04~noble_amd64.deb` | 28.9 MB |
| compose | `docker-compose-plugin_2.27.0-1~ubuntu.24.04~noble_amd64.deb` | 11.9 MB |

脚本：`deploy/vm/docker-pool.sh`（清华镜像优先、官方回退、`dpkg -i` 后 `apt-get install -f` 补依赖，装完 hold 并验收）。

**坑二：keyring 文件「存在」≠「可用」。**

首次 `curl | gpg --dearmor` 失败会留下 **0 字节的 `/etc/apt/keyrings/docker.gpg`**；若脚本用「文件存在则跳过下载」，之后每次 `apt-get update` 都报：

```
NO_PUBKEY 7EA0A9C3F273FCD8 / The repository ... is not signed
```

正确做法：每次都 `rm -f` 后重取，并用 `gpg --show-keys --with-colons` 校验到 `^pub:` 才算成功（`provision-docker.sh` 已按此修正）。

#### 3.4.2 国内 Docker 镜像源实测（2026-12-26，本机网络）

`registry-1.docker.io` 在本机 **超时不可达**，`download.docker.com` 正常。对国内常用镜像源做了两步验证：先探 `/v2/`，再走完整 token 流程拉一次真实 manifest。

| 镜像源 | `/v2/` | 拉取我们栈要用的镜像 | 结论 |
| :-- | :-- | :-- | :-- |
| `docker.m.daocloud.io` | 401（0.06s） | redis / clickhouse / kafka / flink / mysql 全部 200 | **首选** |
| `docker.1panel.live` | 200（0.9s） | redis / clickhouse / kafka 200；flink / mysql / minio **403** | 备选 |
| `hub.rat.dev` | 302 | — | 不可用 |
| `dockerproxy.net` | 502 | — | 不可用 |
| `docker.mirrors.ustc.edu.cn` / `sjtug` / `mirror.ccs.tencentyun.com` | 000 | — | 已关闭或仅内网可达 |
| `minio/minio:latest` | — | 所有源都拉不到 | 上游下架，只能用仓库离线包 |

配置脚本：`deploy/vm/docker-mirror.sh`（写 `/etc/docker/daemon.json` 的 `registry-mirrors` 并重启 docker，用 hello-world 冒烟验证）。

⚠️ 这只是**本机演练**的便利配置。交付给主办方的镜像包走 `docker save` / `docker load`，不依赖任何外网与镜像源。

### 3.5 演练物料准备

| 物料 | 生成方式 | 体积参考 |
| :-- | :-- | :-- |
| 镜像包 | `docker save -o images.tar <13 个镜像>` | **实测 1.94GB**（去重后；gzip 仅省 0.8%，无需压缩） |
| 部署目录 | `docker-compose.yml` + `.env`(`WEB_PORT=80`) + `configs/` + `deploy/`（DDL、jar、init 脚本） | <20MB |
| 业务数据（可选层） | `data/`：mysqldump、CH native 导出、MinIO tar、quartDB | 必选 ~0.7GB，quartDB 另 4.2GB |

传进 VM：VirtualBox 共享文件夹，或 `scp images.tar.zst user@<vm-ip>:/tmp/`（对应主办方「上传到 `/tmp` 再解压」的流程）。

### 3.6 演练脚本（同学按序执行 + 验收点）

```bash
# 1 解压到统一目录
sudo mkdir -p /opt/fintech-regime && cd /opt/fintech-regime
sudo tar -xf /tmp/fintech-regime-deploy.tar.gz

# 2 预检查（主办方 deploy.sh 的职责，演练时手工确认）
df -h /opt;  docker images | wc -l

# 3 导入镜像
docker load -i images.tar.zst      # 或先 zstd -d 再 load

# 4 分层启动：Base 先行
docker compose up -d mysql clickhouse redis kafka minio
docker compose ps                  # 等 healthy

# 5 再起业务层
docker compose up -d data-svc feature-svc alert-svc compliance-svc web ingestion-worker
docker compose up -d               # 五个 init 容器补齐 topic/桶/作业

# 6 验收
curl -sI http://localhost/ | head -1          # 期望 200
docker compose ps --format '{{.Service}} {{.Status}}'
docker exec ch-regime clickhouse-client -q 'SELECT count() FROM ods.market_bar'
```

验收点：① `docker --version`=26.1.3、`docker compose version`=2.27.0；② 18 个服务无 restart 循环；③ 80 端口返回 200；④ 库里能查到业务数据；⑤ 全程无 `pip/npm/apt` 联网安装。

### 3.7 分发给同学

VirtualBox：关机后「导出虚拟电脑」为 **OVA**（建议先在 VM 内装好 Docker 固定版本、清空镜像，OVA 约 4–6GB），镜像包与数据包另行分发并附 SHA256。同学导入后从 §3.6 第 3 步开始。

## 4. 存储规划与 VirtualBox 落地命令（D 盘）

### 4.1 空间预算（本机实测：D 剩 477.9GB / F 剩 4.79TB）

| 项目 | 预估 | 放置位置 |
| :-- | :-- | :-- |
| Ubuntu Server ISO | 3GB | `D:\ISO` |
| 演练 VM 虚拟磁盘 | 60GB 动态（实占约 25–35GB） | `D:\VBoxVMs\regime-ubuntu24` |
| 镜像包 `images.tar.zst` | 4–5GB | `D:\deploy-bundle` |
| 业务数据 `data/`（必选层） | ~0.7GB | 同上 |
| OVA 分发副本（含 Docker 已装、镜像已清空） | 6–8GB | 建议放 F: 便于多版本留存 |
| **合计** | **约 50–70GB** | D 盘余量充裕 |

### 4.2 把 VirtualBox 默认机器目录挪到 D 盘

VirtualBox 默认把 VM 建在 `C:\Users\<用户>\VirtualBox VMs`，直接写 C 盘。先改默认目录（一次性）：

```powershell
$vb = "$env:ProgramFiles\Oracle\VirtualBox\VBoxManage.exe"
& $vb setproperty machinefolder "D:\VBoxVMs"
& $vb list systemproperties | Select-String machinefolder
```

### 4.3 建机命令序列

```powershell
$vb = "$env:ProgramFiles\Oracle\VirtualBox\VBoxManage.exe"

# 0 确认 ostype 名称（不同小版本后缀不同，勿照抄）
& $vb list ostypes | Select-String -Pattern 'Ubuntu.*64'

# 1 建机（8 vCPU / 10GB / 60GB 动态盘，NAT + 端口转发）
& $vb createvm --name regime-ubuntu24 --ostype Ubuntu24_LTS_64 --register --basefolder "D:\VBoxVMs"
& $vb modifyvm regime-ubuntu24 --cpus 8 --memory 10240 --vram 16 --graphicscontroller vmsvga `
     --nic1 nat --natpf1 "http,tcp,,8080,,80" --natpf1 "ssh,tcp,,2222,,22" --audio none
& $vb createmedium disk --filename "D:\VBoxVMs\regime-ubuntu24\disk.vdi" --size 61440 --variant Standard
& $vb storagectl regime-ubuntu24 --name SATA --add sata --controller IntelAhci --portcount 4 --bootable on
& $vb storageattach regime-ubuntu24 --storagectl SATA --port 0 --device 0 --type hdd `
     --medium "D:\VBoxVMs\regime-ubuntu24\disk.vdi"
& $vb storagectl regime-ubuntu24 --name IDE --add ide
& $vb storageattach regime-ubuntu24 --storagectl IDE --port 0 --device 0 --type dvddrive `
     --medium "D:\ISO\ubuntu-24.04-live-server-amd64.iso"

# 2 起机装系统（最小安装 + OpenSSH server）
& $vb startvm regime-ubuntu24
```

装完系统后按 §3.4 锁 Docker 版本；访问 `http://localhost:8080/` 即 VM 内 80 端口。

### 4.4 与 Docker Desktop 共存的注意点

- 本机 `HypervisorPresent=True`（Docker Desktop 的 WSL2 已占用 hypervisor）。VirtualBox 7.x 在此状态下走 NEM/WHP 后端，**若报 `VERR_VMX_NO_VMX` 或 `VERR_NEM_NOT_AVAILABLE`**，说明缺「Windows 虚拟机监控程序平台」，家庭版可能无此项 → 改装 VMware Workstation Pro（个人免费，共存支持更好）。**不要为了 VirtualBox 关闭 Hyper-V**，那会连带打断 WSL2 与 Docker Desktop。
- 建机前先按 §3.1 腾内存（`docker compose down` + `wsl --shutdown`）：只退出 Docker Desktop 不够，实测 `vmmemWSL` 仍占 4.6GB，10GB 的 VM 起不来。

### 4.5 首次启动踩过的两个坑（2026-12-26 实测）

| 现象 | 根因 | 处理 |
| :-- | :-- | :-- |
| 装完系统按回车重启，屏幕全黑、控制台截图一片黑 | 引导早期正常现象，`VBox.log` 里能看到 `BIOS: Booting from Hard Disk...` | 等 30–60 秒再 `VBoxManage controlvm <vm> screenshotpng <png>` 复查 |
| 卡在 `systemd-networkd-wait-online.service`，`Job .../start running (1min+ / no limit)`，取不到 DHCP | 网卡链路被断开：`cableconnected1="off"` | `VBoxManage controlvm <vm> setlinkstate1 on` 恢复；建机时显式加 `--cableconnected1 on` |
| 冷启动等待超时，但 `VBox.log` 停在 initramfs 附近不再增长，截图也不变 | **假阴性**：一是本机实测冷启动到 SSH 可用需 **126 秒**（首次 cloud-init + 动态 VDI 扩展 + 外置 USB SSD），等待阈值给 120 秒会误判；二是 headless 模式下 `screenshotpng` 可能抓到过期帧 | 等待阈值设 **≥180 秒**；判定就绪用 SSH banner（`SSH-2.0-OpenSSH_9.6p1 Ubuntu`）而不是截图 |

⚠️ **`setlinkstate1` 不是光驱开关**，它是 NIC 1 的网线。想弹出安装 ISO 应改用：

```powershell
& $vb storageattach <vm> --storagectl IDE --port 1 --device 0 --type dvddrive --medium emptydrive
```

装完系统的「Please remove the installation medium, then press ENTER」界面里 `[FAILED] Failed unmounting cdrom.mount` 是无害报错，不影响系统；只要先把 ISO 弹出成 `emptydrive`，回车后就会从硬盘引导。

### 4.6 磁盘扩容到 100GB（两段式，缺一段等于没扩）

**第一段：宿主机改虚拟盘容量**（必须 VM 关机，且 VM 窗口要关掉否则有写锁）

```powershell
$vb = "$env:ProgramFiles\Oracle\VirtualBox\VBoxManage.exe"
& $vb modifymedium disk "D:\VBoxVMs\regime-ubuntu24\disk.vdi" --resize 102400   # 单位 MB
& $vb showmediuminfo disk "D:\VBoxVMs\regime-ubuntu24\disk.vdi" | Select-String Capacity
```

动态盘只改逻辑容量，实占不变（实测 60GB→100GB 后物理占用仍 5.1GB），不预占 D 盘空间。

**第二段：guest 内撑满分区与文件系统**（Ubuntu 装完默认只用约 29G，即使虚拟盘更大也不会自动扩）

```bash
sudo bash /media/sf_share/grow-disk.sh
```

脚本依次做 `growpart /dev/sda 3` → `pvresize` → `lvextend -l +100%FREE` → `resize2fs`，幂等可重跑。缺 `growpart` 时先 `sudo apt-get install -y cloud-guest-utils`。

验证：`df -h /` 应显示约 97G；`vgs` 的 `VFree` 应为 0。

⚠️ **两段都在宿主机做不了**。`/media/sf_share/...` 是 **guest 内**的路径，在 Windows PowerShell 里执行会去调 Windows 自带的 `sudo`（Win11 有该命令但默认关闭，报「已在此计算机上禁用 Sudo」）。宿主机与客户机的命令不要混。

## 5. Mac Studio 能否承担这个 VM

**结论：能当「构建机」，不能当「amd64 演练靶机」。**

Mac Studio 全部为 Apple Silicon（M1/M2 Max·Ultra、M3 Ultra、M4 Max），没有 Intel 机型。这决定了三件事：

| 用途 | 可行性 | 原因 |
| :-- | :-- | :-- |
| 交叉构建 amd64 镜像并导出镜像包 | ✅ 可行 | `docker buildx build --platform linux/amd64` 走 QEMU 模拟；`docker save` 产物与平台无关，可直接 `docker load` 到 amd64 目标机 |
| 建 arm64 Ubuntu VM 做开发验证 | ✅ 可行且原生快 | Apple Silicon 上 arm64 虚拟化是硬件加速的（UTM / Parallels / VMware Fusion / Virtualization.framework） |
| 建 **amd64 Ubuntu VM 供同学演练** | ❌ 不可用 | Apple Silicon 无法原生启动 x86_64 内核，只能 QEMU TCG **全模拟**；18 容器 / 8.4GB 镜像的栈在 TCG 下基本跑不动。Apple 的 Rosetta for Linux 只翻译 arm64 VM 内的 x86_64 **用户态程序**，不能启动 amd64 内核 |

**分工建议**

| 角色 | 机器 | 理由 |
| :-- | :-- | :-- |
| 构建机（产出 amd64 镜像包） | **Windows 本机优先**（原生 amd64，最快）；Mac Studio 作备机/并行 | 本机是 amd64，无需 QEMU；Mac 走 QEMU 会慢 2–5 倍（`ingestion-worker` 那层 pip 装 pandas/sklearn 最重，约 10–20 分钟） |
| 演练靶机（验收 26.1.3/2.27.0、分层启动、80 端口） | **Windows + VirtualBox amd64 VM** | 必须与主办方平台一致 |
| 分发物 | OVA + `images.tar.zst` + `data/` + `.sha256` | OVA 由 Windows 侧 VM 导出 |

若确实要把构建负载挪到 Mac Studio：

```bash
# Mac Studio（Apple Silicon）上准备 amd64 构建器
docker buildx create --name amd64 --driver docker-container --platform linux/amd64
docker buildx use amd64
docker buildx inspect --bootstrap

# 逐个构建并打上 amd64 标记（镜像名与 compose 一致）
docker buildx build --platform linux/amd64 -t fintech-regime-data-svc:latest -f services/data-svc/Dockerfile . --load
# …其余 5 个自研镜像同理

# 导出（产物可直接在 amd64 机器 docker load）
docker save fintech-regime-data-svc:latest … | zstd -19 -T0 > images.tar.zst
```

注意：`--load` 只能加载与宿主架构一致的镜像清单，交叉构建时若报错，改用 `--output type=docker` 或先 `--output type=oci` 再 `skopeo copy` 转换；也可以在 Mac 上建一台 **arm64** VM，里面用 `docker buildx` 交叉产出 amd64 包，隔离更彻底（但仍慢）。

## 6. 虚拟机与宿主机互通：剪贴板、图形界面、共享文件夹

三者都依赖 guest 内的 **Guest Additions（GA）**。宿主机侧配置已按下表落地（2026-12-26），guest 侧需要一次安装（要 sudo，由使用者在 VM 里执行）。

### 6.1 宿主机侧配置（已生效）

| 项 | 当前值 | 设置命令 |
| :-- | :-- | :-- |
| 共享剪贴板 | **Bidirectional** | `VBoxManage modifyvm <vm> --clipboard-mode bidirectional` |
| 拖放 | **Bidirectional** | `VBoxManage modifyvm <vm> --draganddrop bidirectional` |
| 显存 | **128MB**（原 16MB，不够跑桌面） | `VBoxManage modifyvm <vm> --vram 128` |
| 3D 加速 | 已开启 | `VBoxManage modifyvm <vm> --accelerate3d on` |
| 共享文件夹 | `share` → `D:\vm-share`，可写、自动挂载 | `VBoxManage sharedfolder add <vm> --name share --hostpath D:\vm-share --automount` |
| GA 安装盘 | 已挂到 IDE(1,0) | `VBoxManage storageattach <vm> --storagectl IDE --port 1 --device 0 --type dvddrive --medium additions` |

⚠️ 这些参数除 GA 光盘外都要求 **VM 关机**；且 VM 窗口还开着时会被写锁挡住，报 `machine '<vm>' is already locked for a session`。关机后关掉 VirtualBox VM 窗口（或 `Stop-Process -Name VirtualBoxVM`）再执行。

### 6.2 guest 侧：安装 Guest Additions（一次性）

在 VM 控制台或 SSH 里执行：

```bash
# 1 依赖（GA 要编译内核模块）
sudo apt-get update
sudo apt-get install -y build-essential dkms linux-headers-$(uname -r)

# 2 挂载 GA 光盘并安装（/dev/cdrom 不存在时用 /dev/sr0）
sudo mount -o ro /dev/sr0 /mnt
ls /mnt            # 应看到 VBoxLinuxAdditions.run
sudo /mnt/VBoxLinuxAdditions.run

# 3 重启使模块生效
sudo reboot
```

验证：

```bash
lsmod | grep -E 'vboxguest|vboxsf'    # 应有 vboxguest 与 vboxsf
ls /media/sf_share                    # 能看到宿主机 D:\vm-share 的内容
id | grep vboxsf                      # 未在组内则：sudo usermod -aG vboxsf $USER 后重新登录
```

### 6.3 共享剪贴板

**前提：guest 必须有图形会话（X11/Wayland）。** 剪贴板同步由 `VBoxClient --clipboard` 实现，它是图形会话里的客户端；Ubuntu **Server 的文本控制台（tty）根本没有剪贴板概念**，鼠标也不能选中文本——所以「装好 GA 但在黑底控制台里复制不了」是预期行为，不是配置错误。

三条可行路径，按推荐度排序：

1. **用 SSH 从宿主机操作（推荐）**：宿主机终端自身的选中/复制/粘贴直接可用，与 VM 无关。
   ```powershell
   ssh -p 2222 sim@localhost
   ```
2. **装桌面再启用剪贴板**（见 §6.4）：装完 XFCE 后 GA 的剪贴板客户端随会话启动，宿主机与 guest 双向复制立即生效。
3. **靠共享文件夹传文本/文件**（见 §6.5）：把要用的内容放进 `D:\vm-share`，guest 侧读 `/media/sf_share`。

GA 装好后即可用；若要改模式，宿主机菜单 *设备 → 共享剪贴板* 或：

```powershell
& $vb controlvm <vm> clipboard-mode bidirectional   # 7.x 支持热切换
```

**判断 GA 用户态服务是否真在跑**（宿主机侧即可查，凭据都不用）：

```powershell
& $vb guestproperty get <vm> '/VirtualBox/GuestAdd/Version'       # 应回 7.2.24
& $vb guestproperty get <vm> '/VirtualBox/GuestInfo/OS/LoggedInUsersList'
```

只要这两条有值，说明 `VBoxService` 正常；此时若仍不能复制，基本就是「没有图形会话」而非 GA 故障。

### 6.4 图形界面

Ubuntu **Server 默认无桌面**，能在窗口里看到的是文本控制台。要图形桌面需另装（约 1.5GB，演练本身不需要）：

```bash
sudo apt-get install -y --no-install-recommends xfce4 lightdm   # 轻量
sudo systemctl set-default graphical.target
sudo reboot
```

装完桌面后，指针集成与剪贴板才会真正工作；若仍被捕获鼠标，可把指针设备换成 USB 平板（关机执行）：

```powershell
& $vb modifyvm <vm> --mouse usbtablet
```

窗口体验相关（GA 生效后可用）：

| 操作 | 快捷键 | 说明 |
| :-- | :-- | :-- |
| 自动调整分辨率 | 菜单 *视图 → 自动调整显示尺寸* | 窗口拉伸时 guest 分辨率跟随 |
| 缩放模式 | `Host+C`（Host 键默认右 Ctrl） | 窗口小也能看全屏内容 |
| 全屏 / 无缝 | `Host+F` / `Host+L` | 无缝模式把 guest 窗口贴到宿主桌面 |
| 释放/捕获鼠标 | `Host`（右 Ctrl） | 文本控制台下必须靠它把鼠标交还宿主机 |

若装完桌面出现花屏/黑屏，先关 3D：`VBoxManage modifyvm <vm> --accelerate3d off`（需关机）。

### 6.5 共享文件夹

宿主机 `D:\vm-share` 已映射为 guest 的 `/media/sf_share`（GA 生效后出现，属 `vboxsf` 组）。两个前提别漏：

1. **宿主机路径先存在**，否则挂载点为空。
2. **guest 用户必须加入 `vboxsf` 组**，否则报 `ls: cannot open directory '/media/sf_share': Permission denied`：

```bash
sudo usermod -aG vboxsf "$USER"
# 组变更只对新会话生效，重新登录（或重启）后再验；不想重登可临时 newgrp vboxsf
ls /media/sf_share
```

> 本机演练 VM 的实际用户名是 **`sim`**（不是 `ubuntu`），SSH 与加组命令都要按实际用户名写：`ssh -p 2222 sim@localhost`。

### 6.6 远程访问与文件上传（演练用）

#### 网络现状：不用改也能"远程"

VM 用 NAT，端口转发写在**所有宿主接口**上（`netstat` 实测 `0.0.0.0:2222` / `0.0.0.0:8080`），宿主防火墙三个 profile 均为 `False`。所以：

| 目标 | 同学在自己电脑上连 |
| :-- | :-- |
| SSH（guest 22 → host 2222） | `ssh -p 2222 sim@192.168.0.104` |
| HTTP（guest 80 → host 8080） | `http://192.168.0.104:8080/` |

**要"虚拟机有独立 IP"（更像服务器）**，加一张桥接网卡（关机执行）：

```powershell
$vb = "$env:ProgramFiles\Oracle\VirtualBox\VBoxManage.exe"
& $vb modifyvm regime-ubuntu24 --nic2 bridged --bridgeadapter2 "以太网" --cableconnected2 on
& $vb startvm regime-ubuntu24
```

guest 内 `ip -4 addr` 拿到 `192.168.0.x` 后，直接用 `ssh sim@<guest-ip>`、`http://<guest-ip>/`（80 由 dockerd 绑定）。拿不到地址就 `sudo netplan apply`。

#### 上传工具推荐

| 工具 | 安装成本 | 断点续传 | 适用 |
| :-- | :-- | :-- | :-- |
| **`sftp` 的 `reput`**（Windows 自带） | 零 | ✅ | **大文件首选，零安装** |
| `scp`（Windows 自带） | 零 | ❌ | 小文件一把过 |
| **WinSCP** | 免费安装 | ✅ | GUI 拖拽、目录同步，最像「Web 上传」 |
| FileZilla | 免费安装 | ✅ | 跨平台、同学间一致 |
| `rsync` | 需装（WSL 或包管理器；Git Bash 里没有） | ✅✅ | 增量同步，最省流量 |
| VirtualBox 共享文件夹 | 已配 | — | 本机最快，但不像「远程」 |

#### 具体操作（以 2.27GB 交付包为例）

```powershell
# 1 打成单文件（在 dist 目录）
tar -C D:\deploy-bundle\dist -cf D:\deploy-bundle\dist\fintech-regime-deploy.tar fintech-regime-deploy

# 2 一次性上传
scp -P 2222 "D:\deploy-bundle\dist\fintech-regime-deploy.tar" sim@192.168.0.104:/tmp/

# 3 断点续传（零安装；reput 会从断点继续）
sftp -P 2222 sim@192.168.0.104
sftp> reput "D:/deploy-bundle/dist/fintech-regime-deploy.tar" /tmp/
```

guest 内对齐主办方流程（上传 → /tmp → 解压 → 统一目录 → 一键部署）：

```bash
cd /tmp && sha256sum fintech-regime-deploy.tar        # 与宿主 Get-FileHash 对比
sudo mkdir -p /opt && sudo tar -C /opt -xf /tmp/fintech-regime-deploy.tar
cd /opt/fintech-regime-deploy
chmod +x deploy.sh && ./deploy.sh check && ./deploy.sh all
```

#### 可选：模拟 JumpServer 的「Web 上传」界面

装了 filebrowser 就能在浏览器里拖文件上传到 `/tmp`，体验接近主办方的堡垒机面板：

```bash
cd /tmp
curl -fsSL https://github.com/filebrowser/filebrowser/releases/latest/download/linux-amd64-filebrowser.tar.gz | tar xz
sudo ./filebrowser -r /tmp -p 8081 -a 0.0.0.0 -d /tmp/fb.db &
```

浏览器开 `http://192.168.0.104:8081`（或桥接后的 guest IP:8081）。GitHub 不可达时跳过——WinSCP 已经能覆盖这一步。
## 7. 演练 VM 与主办方环境的逐条核对（2026-12-26 实测）

在 guest 内跑只读采集脚本（`D:\vm-share\envreport.sh`，输出写到共享目录再由宿主机读回），实测值如下：

| 主办方要求 | 实测值 | 判定 |
| :-- | :-- | :-- |
| 平台 linux/**amd64** | `x86_64`，`systemd-detect-virt=oracle` | ✅ |
| Docker **26.1.3** | `docker: NOT INSTALLED` | ❌ 待装 |
| Compose **2.27.0** | 未安装 | ❌ 待装 |
| HTTP 统一 80 | 仅 `0.0.0.0:22` 在听（栈未起，属正常） | ⏸ 装了栈再验 |
| 基础系统 | Ubuntu **24.04.5 LTS (noble)**，kernel 6.8.0-163 | ✅ |
| 计算资源 | 8 vCPU / 9943 MB | ✅（栈限额合计 6.19GB） |
| 磁盘 | `/` 仅 **29G**（LVM 未占满 60G 虚拟盘），可用 20G | ⚠️ 需扩容 |
| cgroup | `cgroup2fs`（v2） | ✅ |
| 时区 / 时钟 | `Etc/UTC`，`System clock synchronized: no` | ⚠️ 需改 Asia/Shanghai + NTP |
| Guest Additions | `vboxguest`、`vboxsf` 已加载，`/media/sf_share` 已挂 | ✅ |

**三处必须修**（一条命令，需在 VM 里输密码）：

```bash
sudo bash /media/sf_share/fix-vm-env.sh     # 扩 LVM 到整盘 + 时区/NTP + 屏蔽 26.04 升级
sudo bash /media/sf_share/provision-docker.sh
sudo bash /media/sf_share/selfcheck.sh      # 复核，退出码 0 即可承接验收
```

**一处结构性差异（无法通过配置消除，需在真实服务器复验）**：`systemd-detect-virt=oracle` 说明这是 VirtualBox 虚拟机，而主办方目标是云上 Linux（通常 KVM）。两者内核相同但虚拟化层不同，可能影响：netfilter 后端（nftables vs iptables-legacy）、块设备队列深度与 I/O 调度、时钟源（kvm-clock 缺失会走 tsc/hpet）。**VM 通过不代表服务器通过**，尤其 8.4GB 镜像 `docker load` 的耗时与磁盘空间需在目标机重测。

## 8. 尚未落地的交付物

| 交付物 | 主办方对应条目 | 状态 |
| :-- | :-- | :-- |
| `build_image.sh`（服务列表批量构建） | 二.2 | 待建 |
| `docker-compose.deploy.yml`（80 端口收敛、去源码挂载、data-init） | 三.2 | 待建（docs/49 §4 已设计） |
| `data-init` 三个一次性容器（CH/MySQL/MinIO 业务数据导入） | 四.2 | 待建（docs/49 §5 已设计） |
| `deploy.sh`（预检查 → load → 分层启动/状态/停止） | 三.1 | 待建（docs/49 §8 已设计） |
| 镜像包与 `.sha256`、分卷 | 二.2 | 待产出 |
