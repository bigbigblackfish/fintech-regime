#!/bin/bash
# ============================================================
# 主办方部署环境一键脚本（目标机执行）
#
#   ./deploy.sh check     只做前置检查，不动任何状态
#   ./deploy.sh load      导入离线镜像包（幂等，已存在则跳过）
#   ./deploy.sh up        分层启动：存储层 → init 容器 → 数据导入 → 业务层
#   ./deploy.sh status    查看服务与健康状态、80 端口冒烟
#   ./deploy.sh smoke     只跑 80 端口冒烟
#   ./deploy.sh stop      停止全栈（保留数据卷）
#   ./deploy.sh logs [svc] 跟踪日志
#   ./deploy.sh all       check → load → up → status
#
# 目录约定（与主办方「解压到统一目录」一致）：
#   .env                        WEB_PORT=80 + 口令
#   images.tar(.sha256)         13 个镜像
#   docker-compose.yml          与仓库同版
#   docker-compose.deploy.yml   部署差异层
#   configs/ mcp.json deploy/   运行时树
#   data/{mysql,clickhouse,minio}  业务数据（可选）
# ============================================================
set -uo pipefail
cd "$(dirname "$0")"

CF=(-f docker-compose.yml -f docker-compose.deploy.yml)
BASE_SVCS=(clickhouse mysql redis kafka minio flink-jobmanager flink-taskmanager)
ONESHOT_VOL=(minio-image-init flink-vol-init)
ONESHOT_INIT=(kafka-init minio-init)
DATA_INIT=(mysql-data-init ch-data-init minio-data-init)
APP_SVCS=(data-svc feature-svc alert-svc compliance-svc ingestion-worker web)

G=$'\033[32m'; Y=$'\033[33m'; R=$'\033[31m'; B=$'\033[1m'; N=$'\033[0m'
ok()   { printf '  %sOK%s   %s\n'   "$G" "$N" "$*"; }
warn() { printf '  %sWARN%s %s\n'   "$Y" "$N" "$*"; }
bad()  { printf '  %sFAIL%s %s\n'   "$R" "$N" "$*"; }
sec()  { printf '\n%s== %s ==%s\n'  "$B" "$*" "$N"; }
die()  { bad "$*"; exit 1; }

dc() { docker compose "${CF[@]}" "$@"; }
web_port() { grep -E '^WEB_PORT=' .env 2>/dev/null | head -1 | cut -d= -f2- | tr -d '[:space:]'; }

# ---------- check -----------------------------------------------------------
cmd_check() {
  sec "1. 引擎与编排版本"
  if ! command -v docker >/dev/null 2>&1; then die "未安装 docker"; fi
  local dv cv
  dv="$(docker --version | sed -E 's/.*version ([0-9.]+).*/\1/')"
  cv="$(docker compose version 2>/dev/null | sed -E 's/.*v([0-9.]+).*/\1/')"
  case "$dv" in
    26.1.3) ok "Docker $dv（与主办方一致）" ;;
    *)      warn "Docker $dv（主办方要求 26.1.3）" ;;
  esac
  case "$cv" in
    2.27.*) ok "Compose v$cv（与主办方一致）" ;;
    *)      warn "Compose v${cv:-未安装}（主办方要求 2.27.0）" ;;
  esac
  [ "$(docker info --format '{{.Architecture}}' 2>/dev/null)" = "x86_64" ] \
    && ok "引擎架构 x86_64" || bad "引擎架构非 x86_64"

  sec "2. 资源"
  local mem_g disk_g
  mem_g=$(awk '/MemTotal/{printf "%d", $2/1048576}' /proc/meminfo 2>/dev/null || echo 0)
  [ "${mem_g:-0}" -ge 8 ] && ok "内存 ${mem_g} GB" || bad "内存 ${mem_g} GB（编排限额合计约 7GB，建议 ≥8GB）"
  disk_g=$(df -Pk /var/lib 2>/dev/null | awk 'NR==2{printf "%d", $4/1048576}' || echo 0)
  [ "${disk_g:-0}" -ge 30 ] && ok "/var/lib 可用 ${disk_g} GB" || warn "/var/lib 可用 ${disk_g} GB（13 镜像解压约 10GB，建议 ≥30GB）"

  sec "3. 交付物"
  [ -f .env ] && ok ".env 存在" || die ".env 缺失（复制 .env.example 并填写口令）"
  local wp
  wp="$(web_port)"
  if [ "$wp" = "80" ]; then
    ok "WEB_PORT=80（评委 HTTP 入口）"
  else
    bad "WEB_PORT=${wp:-未设置}（主办方要求统一 80，请在 .env 写 WEB_PORT=80）"
  fi
  [ -f docker-compose.yml ] && ok "docker-compose.yml" || die "docker-compose.yml 缺失"
  [ -f docker-compose.deploy.yml ] && ok "docker-compose.deploy.yml" || die "部署层 compose 缺失"
  [ -d configs ] && ok "configs/" || warn "configs/ 缺失，data-svc 可能起不来"
  [ -f mcp.json ] && ok "mcp.json" || warn "mcp.json 缺失，MCP 采集不可用"

  local need total
  total="$(dc config --images 2>/dev/null | sort -u | wc -l | tr -d ' ')"
  ok "编排引用镜像 $total 个"
  if [ -f images.tar ]; then
    ok "images.tar $(du -h images.tar | cut -f1)"
    if [ -f images.tar.sha256 ]; then
      local sum want
      want="$(awk '{print $1}' images.tar.sha256 | head -1)"
      sum="$(sha256sum images.tar | awk '{print $1}')"
      [ "$want" = "$sum" ] && ok "images.tar 校验和一致" || bad "images.tar 校验和不一致（传输损坏？）"
    else
      warn "缺 images.tar.sha256，无法校验"
    fi
  else
    warn "缺 images.tar —— 若目标机已预装镜像可忽略"
  fi

  [ -d data ] && ok "data/ 存在（$(du -sh data 2>/dev/null | cut -f1)）" || warn "无 data/：纯镜像演练，库表为空"
  sec "检查完成"
}

# ---------- load ------------------------------------------------------------
cmd_load() {
  sec "导入镜像"
  if [ ! -f images.tar ]; then
    warn "没有 images.tar，跳过（假定镜像已存在）"
    return 0
  fi
  local missing=0 img
  while read -r img; do
    [ -z "$img" ] && continue
    docker image inspect "$img" >/dev/null 2>&1 || missing=$((missing+1))
  done < <(dc config --images 2>/dev/null | sort -u)
  if [ "$missing" -eq 0 ]; then
    ok "编排所需镜像均已存在，跳过 load"
    return 0
  fi
  ok "缺 $missing 个镜像，开始 docker load（$(du -h images.tar | cut -f1)）"
  docker load -i images.tar || die "docker load 失败"
  ok "导入完成"
}

# ---------- 健康等待 --------------------------------------------------------
wait_healthy() {  # $1=期望 healthy 数 $2=超时秒 $3=说明
  local want="$1" timeout="$2" what="${3:-服务}" n=0 i=0
  while [ "$i" -lt "$timeout" ]; do
    n=$(dc ps --format '{{.Service}} {{.Health}}' 2>/dev/null | awk '$2=="healthy"' | wc -l | tr -d ' ')
    [ "$n" -ge "$want" ] && { ok "$what：$n 个 healthy"; return 0; }
    sleep 5; i=$((i+5))
    [ $((i % 30)) -eq 0 ] && printf '    … %s 秒，已 healthy %s/%s\n' "$i" "$n" "$want"
  done
  warn "$what 在 ${timeout}s 内只到 $n/$want healthy"
  dc ps --format 'table {{.Service}}\t{{.Status}}' | sed 's/^/    /'
  return 1
}

run_oneshot() {  # $1=服务名  —— 前台执行，容器退出即返回
  local svc="$1"
  local cid
  cid="$(dc ps -q "$svc" 2>/dev/null)"
  if [ -n "$cid" ] && [ "$(docker inspect -f '{{.State.Status}}' "$cid" 2>/dev/null)" = "exited" ] \
     && [ "$(docker inspect -f '{{.State.ExitCode}}' "$cid" 2>/dev/null)" = "0" ]; then
    ok "$svc 已成功执行过，跳过"
    return 0
  fi
  printf '    执行 %s …\n' "$svc"
  if dc up --no-deps --exit-code-from "$svc" "$svc" 2>&1 | tail -12 | sed 's/^/    /'; then
    ok "$svc 完成"
  else
    warn "$svc 未成功（见上方输出）；不阻塞后续步骤"
  fi
}

# ---------- up --------------------------------------------------------------
cmd_up() {
  sec "A. 一次性准备（镜像离线加载 / Flink 卷属主）"
  dc up -d "${ONESHOT_VOL[@]}" >/dev/null 2>&1
  wait_oneshot "${ONESHOT_VOL[@]}"

  sec "B. 存储层（Base）"
  dc up -d "${BASE_SVCS[@]}" || die "存储层启动失败"
  wait_healthy 7 300 "存储层"

  sec "C. 中间件初始化（Kafka topic / MinIO 桶）"
  dc up -d "${ONESHOT_INIT[@]}" >/dev/null 2>&1
  wait_oneshot "${ONESHOT_INIT[@]}"

  sec "D. 业务数据导入（幂等：空库才导）"
  if [ -d data ]; then
    for s in "${DATA_INIT[@]}"; do run_oneshot "$s"; done
  else
    warn "无 data/ 目录，跳过数据导入"
  fi

  sec "E. 业务层（Models）"
  dc up -d --pull never "${APP_SVCS[@]}" flink-init || die "业务层启动失败"
  wait_healthy 8 300 "业务层（含存储层累计 healthy）"

  sec "F. 收尾"
  run_oneshot flink-init || true
  dc ps --format 'table {{.Service}}\t{{.Status}}' | sed 's/^/  /'
  printf '\n  工作台: http://<本机IP>:%s/\n' "$(web_port || echo 80)"
}

wait_oneshot() {  # 等待若干一次性容器退出（最多 300s）
  local svc cid state i=0
  for svc in "$@"; do
    cid="$(dc ps -aq "$svc" 2>/dev/null | head -1)"
    [ -z "$cid" ] && { warn "$svc 未创建"; continue; }
    while [ "$i" -lt 60 ]; do
      state="$(docker inspect -f '{{.State.Status}}' "$cid" 2>/dev/null)"
      [ "$state" = "exited" ] && break
      sleep 5; i=$((i+1))
    done
    if [ "$(docker inspect -f '{{.State.ExitCode}}' "$cid" 2>/dev/null)" = "0" ]; then
      ok "$svc 退出码 0"
    else
      warn "$svc 退出码 $(docker inspect -f '{{.State.ExitCode}}' "$cid" 2>/dev/null)"
    fi
  done
}

# ---------- status / smoke / stop / logs ------------------------------------
cmd_smoke() {
  local port code
  port="$(web_port)"; port="${port:-80}"
  code="$(curl -s -o /dev/null -w '%{http_code}' --max-time 10 "http://127.0.0.1:${port}/" 2>/dev/null || echo 000)"
  case "$code" in
    200|302) ok "工作台 HTTP $code（127.0.0.1:${port}）" ;;
    000)     bad "工作台不可达（127.0.0.1:${port}）" ;;
    *)       warn "工作台返回 HTTP $code（127.0.0.1:${port}）" ;;
  esac
}

cmd_status() {
  sec "服务状态"
  dc ps --format 'table {{.Service}}\t{{.Status}}' | sed 's/^/  /'
  sec "体内接口"
  for hp in "data-svc 8001" "feature-svc 8002" "alert-svc 8003" "compliance-svc 8004"; do
    set -- $hp
    if dc exec -T "$1" python -c "import urllib.request,sys;sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:$2/health',timeout=4).status==200 else 1)" >/dev/null 2>&1; then
      ok "$1 /health"
    else
      bad "$1 /health"
    fi
  done
  sec "80 端口冒烟"
  cmd_smoke
}

cmd_stop() { sec "停止全栈（保留数据卷）"; dc down; ok "已停止"; }
cmd_logs() { dc logs -f --tail 200 "${1:-}"; }

case "${1:-all}" in
  check) cmd_check ;;
  load)  cmd_load ;;
  up)    cmd_up ;;
  status) cmd_status ;;
  smoke) cmd_smoke ;;
  stop)  cmd_stop ;;
  logs)  shift; cmd_logs "$@" ;;
  all)   cmd_check && cmd_load && cmd_up && cmd_status ;;
  *)     echo "用法: $0 {check|load|up|status|smoke|stop|logs|all}"; exit 1 ;;
esac
