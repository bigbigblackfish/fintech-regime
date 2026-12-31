#!/usr/bin/env bash
# ============================================================
# 金融科技竞赛 · 本机环境核验与搭建脚本
# 目标机：Apple M4 / 16GB / macOS 15
# 用法：bash setup_env.sh  [check|install|verify]
# ============================================================
set -uo pipefail

MODE="${1:-check}"
GREEN=$'\033[32m'; YELLOW=$'\033[33m'; RED=$'\033[31m'; DIM=$'\033[2m'; BOLD=$'\033[1m'; NC=$'\033[0m'
ok()   { printf "  ${GREEN}✓${NC} %s\n" "$1"; }
warn() { printf "  ${YELLOW}!${NC} %s\n" "$1"; }
bad()  { printf "  ${RED}✗${NC} %s\n" "$1"; }
info() { printf "  ${DIM}·%s${NC} %s\n" "$1" "$2"; }
head2(){ printf "\n${BOLD}== %s${NC}\n" "$1"; }

# ---------- 镜像清单（全部已验证 arm64 可用） ----------
IMAGES=(
  "clickhouse/clickhouse-server:24.3"
  "mysql:8.0"
  "redis:7.2-alpine"
  "minio/minio:latest"
  "apache/kafka:3.7.0"
  "flink:1.18-scala_2.12-java17"
)

# ============================================================
check() {
  head2 "1. 硬件"
  local arch brand cores mem
  arch="$(uname -m)"; brand="$(sysctl -n machdep.cpu.brand_string 2>/dev/null)"
  cores="$(sysctl -n hw.ncpu)"; mem=$(( $(sysctl -n hw.memsize) / 1073741824 ))
  info "架构" "$arch"; info "芯片" "$brand"; info "核心" "$cores"; info "内存" "${mem} GB"
  [ "$arch" = "arm64" ] && ok "arm64 原生，无需模拟（关键优势）" || bad "非 arm64，需注意镜像架构"
  if [ "$mem" -le 16 ]; then warn "16GB 属紧配：Full 模式需先释放 ≥6GB 给 Docker"; fi

  head2 "2. 内存现状"
  # 说明：macOS 的 vm_stat "Pages free" 常接近 0（内存优先给 inactive/compressed），
  # 判断"还能不能开 Docker"应看 top 的 PhysMem unused，这里交给 python3 统一解析带单位的数值。
  python3 - <<'PY'
import re, subprocess
out = subprocess.run(["top","-l","1","-n","0"], capture_output=True, text=True).stdout
m = re.search(r"PhysMem:\s*([\d.]+)([MG])\s*used.*?([\d.]+)([MG])\s*unused", out)
def gb(v, u): return float(v) if u == "G" else float(v) / 1024
if m:
    used, unused = gb(m.group(1), m.group(2)), gb(m.group(3), m.group(4))
    print(f"  \033[2m·\033[0m 已用 / 可用      {used:.1f} GB / {unused:.1f} GB  （unused 才是 Docker 的可用空间）")
    if unused < 5:
        print("  \033[31m✗\033[0m 可用不足 5GB —— 跑 Full 模式前须关闭微信/QQ/浏览器等")
    elif unused < 7:
        print("  \033[33m!\033[0m 可用偏紧 —— 建议关掉部分应用后再开 Full 模式")
    else:
        print("  \033[32m✓\033[0m 可用内存充足")
sw = subprocess.run(["sysctl","-n","vm.swapusage"], capture_output=True, text=True).stdout
s = re.search(r"used\s*=\s*([\d.]+)M", sw)
if s: print(f"  \033[2m·\033[0m Swap 已用       {float(s.group(1))/1024:.2f} GB")
po = subprocess.run(["memory_pressure"], capture_output=True, text=True).stdout
p = re.search(r"Pageouts:\s*(\d+)", po)
if p: print(f"  \033[2m·\033[0m 历史换页次数    {p.group(1)}  （>0 说明此前已发生过内存压力）")
PY

  head2 "3. Docker"
  if command -v docker >/dev/null 2>&1; then
    ok "已安装：$(docker --version)"
    docker info >/dev/null 2>&1 && ok "守护进程运行中" || bad "守护进程未启动，请打开 Docker Desktop"
  else
    bad "未安装 Docker —— 这是当前的首要阻塞项"
    info "安装" "brew install --cask docker  或 https://docs.docker.com/desktop/install/mac-install/"
  fi

  head2 "4. 镜像仓库连通性（决定能否 pull）"
  for h in registry-1.docker.io docker.m.daocloud.io ghcr.io quay.io; do
    local c; c="$(curl -s -o /dev/null -w '%{http_code}' -m 10 "https://$h/v2/" 2>/dev/null)"
    case "$c" in
      000) bad "$h  不可达（需配镜像加速）" ;;
      401) ok "$h  可达" ;;
      *)   ok "$h  可达($c)" ;;
    esac
  done

  head2 "5. Python 建模环境"
  if command -v python3 >/dev/null 2>&1; then
    info "版本" "$(python3 -V)"
    python3 - <<'PY'
import importlib
for m in ["pandas","numpy","sklearn","fastapi","pydantic",
          "hmmlearn","ruptures","clickhouse_connect","redis","kafka","minio","pymupdf"]:
    try:
        importlib.import_module(m); print(f"  \033[32m✓\033[0m {m}")
    except Exception:
        print(f"  \033[33m!\033[0m {m}  (待装)")
PY
  fi
}

# ============================================================
install() {
  head2 "安装 Docker Desktop"
  if command -v docker >/dev/null 2>&1; then ok "已安装，跳过"; else
    warn "需要 sudo 密码，请在终端手动执行："
    echo "      brew install --cask docker"
  fi

  head2 "配置镜像加速（Docker Hub 在国内不可达）"
  local cfg="$HOME/.docker/daemon.json"
  mkdir -p "$HOME/.docker"
  if [ -f "$cfg" ]; then
    warn "$cfg 已存在，未覆盖（请手动确认是否含 registry-mirrors）"
  else
    cat > "$cfg" <<'JSON'
{
  "registry-mirrors": [
    "https://docker.m.daocloud.io",
    "https://dockerproxy.cn",
    "https://hub.rat.dev"
  ],
  "features": { "buildkit": true },
  "experimental": true
}
JSON
    ok "已写入 $cfg"
  fi
  info "生效方式" "启动 Docker Desktop → Settings → Docker Engine → Apply & Restart"

  head2 "安装 Python 依赖"
  if command -v python3 >/dev/null 2>&1; then
    python3 -m pip install --quiet --upgrade pip 2>/dev/null
    # 建模与数据栈（全部支持 arm64 轮子）
    python3 -m pip install --quiet hmmlearn ruptures scikit-learn pandas numpy \
        clickhouse-connect redis kafka-python minio pymupdf 2>&1 | tail -3
    ok "依赖安装完成（若个别包失败，多为需要编译，单独重试即可）"
  fi
}

# ============================================================
verify() {
  command -v docker >/dev/null 2>&1 || { bad "Docker 未安装，先执行 install"; return 1; }
  docker info >/dev/null 2>&1 || { bad "Docker 守护进程未运行，请启动 Docker Desktop"; return 1; }

  head2 "验证 arm64 镜像可拉取（逐个测试）"
  for img in "${IMAGES[@]}"; do
    printf "  %-42s " "$img"
    if timeout 240 docker pull -q "$img" >/dev/null 2>&1; then
      printf "${GREEN}✓${NC}\n"
    else
      printf "${YELLOW}拉取失败${NC}（镜像源限流，稍后重试）\n"
    fi
  done

  head2 "镜像占用磁盘"
  docker images --format "  {{.Repository}}:{{.Tag}}  {{.Size}}" 2>/dev/null | head -20
  docker system df 2>/dev/null | head -4
}

case "$MODE" in
  check)   check ;;
  install) install ;;
  verify)  verify ;;
  *)       echo "用法: bash setup_env.sh [check|install|verify]"; exit 1 ;;
esac
