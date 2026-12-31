#!/usr/bin/env bash
# 多环境一键启动入口。
# macOS、Ubuntu、WSL、Git Bash 都执行本脚本。Windows PowerShell 请用 start.ps1，它会转调本脚本。
#
# 用法（在仓库根目录）：
#   bash start.sh            没有 .env 时走完整首次启动；已有 .env 时只拉起并做健康检查
#   bash start.sh check      只检查本机是否具备启动条件，不拉镜像、不启容器
#   bash start.sh all        强制完整流程：init、pull、up、schema、verify
#   bash start.sh up         只拉起已有栈
#   bash start.sh verify     只做健康检查
#   bash start.sh down       停止并保留数据卷
#   bash start.sh init|pull|schema
#                            原样转给 bootstrap.sh
set -uo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
cd "$ROOT"

G=$'\033[32m'; Y=$'\033[33m'; R=$'\033[31m'; B=$'\033[1m'; N=$'\033[0m'
ok()   { printf "  ${G}✓${N} %s\n" "$1"; }
warn() { printf "  ${Y}!${N} %s\n" "$1"; }
bad()  { printf "  ${R}✗${N} %s\n" "$1"; }
sec()  { printf "\n${B}== %s${N}\n" "$1"; }

OS="unknown"
OS_LABEL="未知系统"

detect_os() {
  local uname_s id
  uname_s="$(uname -s 2>/dev/null || echo unknown)"
  case "$uname_s" in
    Darwin)
      OS="mac"
      OS_LABEL="macOS"
      ;;
    Linux)
      if grep -qi microsoft /proc/version 2>/dev/null; then
        OS="wsl"
        OS_LABEL="Windows 上的 WSL"
      elif [ -f /etc/os-release ]; then
        id="$(. /etc/os-release && printf '%s' "${ID:-linux}")"
        case "$id" in
          ubuntu)
            OS="ubuntu"
            OS_LABEL="Ubuntu ${VERSION_ID:-}"
            ;;
          *)
            OS="linux"
            OS_LABEL="Linux (${id})"
            ;;
        esac
      else
        OS="linux"
        OS_LABEL="Linux"
      fi
      ;;
    MINGW*|MSYS*|CYGWIN*)
      OS="windows"
      OS_LABEL="Windows（Git Bash）"
      ;;
    *)
      OS="unknown"
      OS_LABEL="$uname_s"
      ;;
  esac
}

mem_gb() {
  case "$OS" in
    mac)
      sysctl -n hw.memsize 2>/dev/null | awk '{printf "%d", $1/1073741824}'
      ;;
    ubuntu|wsl|linux)
      awk '/MemTotal:/ {printf "%d", $2/1024/1024}' /proc/meminfo 2>/dev/null
      ;;
    *)
      printf ""
      ;;
  esac
}

preflight() {
  local fail=0 mem
  detect_os
  sec "环境：${OS_LABEL}"

  if [ -f "$ROOT/bootstrap.sh" ] && grep -q $'\r' "$ROOT/bootstrap.sh" 2>/dev/null; then
    bad "bootstrap.sh 含 Windows 换行，bash 会报 bad interpreter"
    warn "在 Git Bash 或 WSL 执行：git checkout -- bootstrap.sh start.sh"
    fail=1
  else
    ok "启动脚本为 Unix 换行"
  fi

  mem="$(mem_gb || true)"
  if [ -n "${mem:-}" ]; then
    if [ "$mem" -lt 8 ]; then
      warn "本机内存约 ${mem} GB。编排建议给 Docker 约 8GB，低于此值 ClickHouse、Kafka、Flink 容易被杀掉"
    else
      ok "本机内存约 ${mem} GB"
    fi
  fi

  case "$OS" in
    mac)
      ok "macOS：需要已启动的 Docker Desktop"
      ;;
    ubuntu)
      ok "Ubuntu：需要 Docker Engine 与 docker compose 插件，当前用户要在 docker 组"
      ;;
    wsl)
      ok "WSL：使用 Docker Desktop 的 WSL 集成，或在本发行版安装 Docker Engine"
      ;;
    windows)
      ok "Git Bash：Docker Desktop 引擎需处于 Engine running"
      ;;
    linux)
      warn "本脚本在 Ubuntu 上验证过安装说明。其他 Linux 只要 docker compose 插件可用，同样可以启动"
      ;;
    *)
      bad "无法识别的系统：${OS_LABEL}"
      fail=1
      ;;
  esac

  if command -v docker >/dev/null 2>&1; then
    ok "已找到 docker：$({ docker --version 2>/dev/null || true; })"
  else
    bad "未找到 docker"
    case "$OS" in
      mac|windows|wsl) warn "安装 Docker Desktop 并启动引擎。Windows 详见 docs/12-Windows11使用指南.md" ;;
      ubuntu|linux)   warn "按 README 第 3.3 节安装 Docker Engine 与 Compose 插件" ;;
    esac
    fail=1
  fi

  if command -v docker >/dev/null 2>&1; then
    if docker info >/dev/null 2>&1; then
      ok "Docker 引擎正在运行"
    else
      bad "Docker 命令在，但引擎未运行或当前用户无权访问"
      case "$OS" in
        mac) warn "打开 Docker Desktop，等到状态为 Running" ;;
        ubuntu|linux)
          warn "若报 permission denied：sudo usermod -aG docker \"\$USER\" 后重新登录"
          warn "若引擎没起：sudo systemctl enable --now docker"
          ;;
        wsl|windows) warn "打开 Docker Desktop，确认 WSL 集成里勾了当前发行版" ;;
      esac
      fail=1
    fi
    if docker compose version >/dev/null 2>&1; then
      ok "Compose：$(docker compose version 2>/dev/null | head -1)"
    else
      bad "没有 docker compose 插件。不要用旧的 docker-compose 命令"
      fail=1
    fi
  fi

  if command -v python3 >/dev/null 2>&1; then
    ok "python3：$(python3 --version 2>/dev/null)"
  else
    warn "没有 python3。栈仍可启动；bootstrap.sh verify 的宿主机内存段落会显示读取失败"
  fi

  if command -v openssl >/dev/null 2>&1; then
    ok "openssl 可用于生成 .env 口令"
  else
    warn "没有 openssl。首次 init 会改用 /dev/urandom"
  fi

  if [ -f "$ROOT/.env" ]; then
    ok "已有 .env，本次将只拉起并检查，不重新生成口令"
  else
    warn "还没有 .env。首次启动会生成口令并拉取镜像，耗时较长"
  fi

  if [ "$fail" -ne 0 ]; then
    sec "检查未通过"
    bad "按上面的提示处理后再执行 bash start.sh"
    return 1
  fi
  sec "检查通过"
  ok "可以执行 bash start.sh"
  return 0
}

run_bootstrap() {
  bash "$ROOT/bootstrap.sh" "$@"
}

usage() {
  cat <<'EOF'
用法: bash start.sh [check|up|all|verify|down|init|pull|schema]

  （无参数）  没有 .env 时完整首次启动；已有 .env 时拉起并做健康检查
  check       只检查环境
  all         强制 init、pull、up、schema、verify
  up          只拉起
  verify      只做健康检查
  down        停止并保留数据卷
EOF
}

main() {
  local cmd="${1:-up}"
  case "$cmd" in
    -h|--help|help) usage; return 0 ;;
    check) preflight ;;
    all)
      preflight || return 1
      run_bootstrap all
      ;;
    up|"")
      preflight || return 1
      if [ ! -f "$ROOT/.env" ]; then
        run_bootstrap all
      else
        run_bootstrap up && run_bootstrap verify
      fi
      ;;
    init|pull|schema|verify|down)
      preflight || return 1
      run_bootstrap "$cmd"
      ;;
    *)
      usage
      return 1
      ;;
  esac
}

main "$@"
