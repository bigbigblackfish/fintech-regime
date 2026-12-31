#!/usr/bin/env bash
# ============================================================
# 金融科技竞赛 · 一键初始化与验证
#
# 前置：Docker Desktop 已安装并运行
# 用法：bash bootstrap.sh [init|pull|schema|up|verify|all|down]
#
#   init    生成 .env（随机密钥）+ .gitignore + .dockerignore
#   pull    拉取镜像（带重试，绕开限流）
#   schema  应用 MySQL 与 ClickHouse 建表脚本
#   up      启动全栈
#   verify  健康检查 + 内存核对
#   all     init → pull → up → schema → verify
#   down    停止
# ============================================================
set -uo pipefail

# Git Bash 会把以 / 开头的参数改写成 Windows 路径再交给 docker.exe。
# 例如 /opt/kafka/... 会变成 C:/Program Files/Git/opt/kafka/...，容器内命令因此找不到。
case "$(uname -s 2>/dev/null)" in
  MINGW*|MSYS*|CYGWIN*)
    export MSYS_NO_PATHCONV=1
    export MSYS2_ARG_CONV_EXCL='*'
    # Python 在 Windows 上默认按 GBK 输出，与 bash 的 UTF-8 混排会变成乱码。
    export PYTHONIOENCODING=utf-8
    ;;
esac

cd "$(dirname "$0")"
COMPOSE="docker compose"
ENVF=".env"
G=$'\033[32m'; Y=$'\033[33m'; R=$'\033[31m'; D=$'\033[2m'; B=$'\033[1m'; N=$'\033[0m'
ok(){   printf "  ${G}✓${N} %s\n" "$1"; }
warn(){ printf "  ${Y}!${N} %s\n" "$1"; }
bad(){  printf "  ${R}✗${N} %s\n" "$1"; }
inf(){  printf "  ${D}·%s${N} %s\n" "$1" "${2:-}"; }
sec(){  printf "\n${B}== %s${N}\n" "$1"; }
die(){  bad "$1"; exit 1; }

# Windows 编辑器常把 .env 存成 CRLF。空行上的 \r 会被 bash 当成命令，
# 报 $'\r': command not found。读入前去掉回车。
load_dotenv() {
  local f="${1:-$ENVF}"
  [ -f "$f" ] || return 1
  set -a
  # shellcheck disable=SC1090
  . <(tr -d '\r' < "$f")
  set +a
}

# ★ Git Bash 里的 python3 可能指向 WindowsApps 占位程序：不是真的 Python，
#   执行即退、退出码 49、没有任何输出。用它解析 Flink 的 jobs/overview 会
#   永远得到空结果，于是「Flink 作业未在运行」被误报；宿主机内存那段也读不到。
#   逐个探测哪个解释器真能用再用。
pick_python() {
  for c in python3 python; do
    if command -v "$c" >/dev/null 2>&1 && "$c" -c 'pass' >/dev/null 2>&1; then
      echo "$c"; return 0
    fi
  done
  echo python3
}
PY="$(pick_python)"

need_docker() {
  command -v docker >/dev/null 2>&1 || die "未检测到 docker。请安装并启动 Docker Desktop。Windows 11 见 docs/12-Windows11使用指南.md"
  docker info >/dev/null 2>&1 || die "Docker 守护进程未运行，请先启动 Docker Desktop"
  ok "Docker $(docker --version | awk '{print $3}') 运行中"
}

# 随机密钥：优先 openssl，退化到 /dev/urandom
rnd() { openssl rand -hex "${1:-24}" 2>/dev/null || head -c "$(( ${1:-24} * 2 ))" /dev/urandom | xxd -p | tr -d '\n'; }
b64(){ openssl rand -base64 16 2>/dev/null | tr '+/' '-_'; }

# macOS 默认没有 coreutils 的 timeout（gtimeout 也不存在），
# 用纯 bash 轮询实现，避免为了一个函数去 brew install coreutils。
with_timeout() {
  local secs="$1"; shift
  "$@" &
  local pid=$! start=$SECONDS
  while kill -0 "$pid" 2>/dev/null; do
    if [ $(( SECONDS - start )) -ge "$secs" ]; then
      kill -9 "$pid" 2>/dev/null; wait "$pid" 2>/dev/null; return 124
    fi
    sleep 1
  done
  wait "$pid" 2>/dev/null
}

# ============================================================
init() {
  need_docker
  sec "生成环境配置"

  if [ -f "$ENVF" ]; then
    warn "$ENVF 已存在，跳过生成（如需重建：rm $ENVF 后重跑）"
  else
    # 密码用 hex，规避 YAML/Compose 解析中 $ 与引号的转义问题
    cat > "$ENVF" <<EOF
# 由 bootstrap.sh 自动生成于 $(date '+%Y-%m-%d %H:%M:%S')
# ⚠️ 含真实密钥，切勿提交到 Git

MYSQL_ROOT_PASSWORD=$(rnd 20)
MYSQL_USER=regime
MYSQL_PASSWORD=$(rnd 20)
MYSQL_AUDIT_USER=audit_writer
MYSQL_AUDIT_PASSWORD=$(rnd 20)

CH_USER=regime
CH_PASSWORD=$(rnd 20)

MINIO_USER=regimeadmin
MINIO_PASSWORD=$(rnd 16)

JWT_SECRET=$(rnd 32)

# 任务三演示账号。口令只放环境变量，不写进代码和页面。
ANALYST_PASSWORD=$(rnd 16)
INTERN_PASSWORD=$(rnd 16)
ADMIN_PASSWORD=$(rnd 16)

KAFKA_CLUSTER_ID=$(b64)

# 前端 API 基址：留空 = 走 vite dev server 代理的同源相对路径。
# 不要在这里填 http://localhost:800x —— 绝对地址会引入跨源，且 macOS 上
# localhost 先解析 ::1 而容器端口常只监听 IPv4，浏览器 fetch 会直接失败；
# 端口一旦填错还会静默 404。详见 services/web/vite.config.js 顶部说明。
VITE_API_BASE=
EOF
    chmod 600 "$ENVF"
    ok "$ENVF 已生成（权限 600）"
  fi

  # 已有 .env 时只补任务三演示账号，不改动已有密钥。
  for k in ANALYST_PASSWORD INTERN_PASSWORD ADMIN_PASSWORD; do
    if ! grep -qE "^${k}=.+" "$ENVF" 2>/dev/null; then
      echo "${k}=$(rnd 16)" >> "$ENVF"
      ok "已补 ${k}"
    fi
  done

  # 密钥防泄漏：确保 .env 绝不入库、绝不进镜像
  for f in .gitignore .dockerignore; do
    [ -f "$f" ] || touch "$f"
    grep -qxF ".env" "$f" 2>/dev/null || {
      printf '\n# 密钥文件，绝不入库/进镜像\n.env\n.env.*\n!.env.example\n' >> "$f"
      ok "$f 已追加 .env 排除规则"
    }
  done

  # 校验变量齐全
  sec "校验配置完整性"
  local missing=()
  for k in MYSQL_ROOT_PASSWORD MYSQL_PASSWORD MYSQL_AUDIT_PASSWORD \
           CH_PASSWORD MINIO_PASSWORD JWT_SECRET KAFKA_CLUSTER_ID \
           ANALYST_PASSWORD INTERN_PASSWORD ADMIN_PASSWORD; do
    v="$(grep -E "^${k}=." "$ENVF" 2>/dev/null | cut -d= -f2-)"
    [ -z "$v" ] && missing+=("$k")
  done
  if [ ${#missing[@]} -eq 0 ]; then
    ok "必需变量均已填写"
  else
    bad "缺失：${missing[*]}"
    return 1
  fi

  # 仓库内硬编码密钥扫描（一票否决红线的自检）
  sec "代码库密钥泄漏扫描"
  local hits
  hits="$(grep -rInE "(password|passwd|secret|token|api[_-]?key)\s*[:=]\s*['\"][^'\"]{6,}" \
          --include="*.py" --include="*.yml" --include="*.yaml" --include="*.ts" --include="*.tsx" \
          --include="*.sql" --include="*.sh" . 2>/dev/null \
          | grep -v "^./bootstrap.sh" | grep -v "^./.env.example" | grep -v "rnd " || true)"
  if [ -z "$hits" ]; then
    ok "未发现硬编码密钥"
  else
    bad "发现疑似硬编码密钥，请处理："
    echo "$hits" | head -10 | sed 's/^/      /'
  fi
}

# ============================================================
# 拉取单个镜像：按候选引用依次尝试，而不是统一拼前缀。
#
# ★ 为什么不能统一拼 `<mirror>/library/`：
#   Docker Hub 把官方镜像放在 `library/` 命名空间下，厂商镜像放在各自的
#   命名空间下（clickhouse/...、apache/...、minio/...）。镜像站的代理路径
#   与之一一对应，所以给所有镜像都加 library/ 前缀必然拉不到厂商镜像。
#   实测（docker manifest inspect，2026-10）：
#     docker.m.daocloud.io/library/redis:7.2-alpine                   OK
#     docker.m.daocloud.io/library/clickhouse/clickhouse-server:24.3  FAIL
#     docker.m.daocloud.io/clickhouse/clickhouse-server:24.3          OK
#     docker.m.daocloud.io/library/apache/kafka:3.7.0                 FAIL
#     docker.m.daocloud.io/apache/kafka:3.7.0                         OK
#     docker.m.daocloud.io/minio/minio:latest                        FAIL（该站未收录）
#   原实现对 7 个镜像统一拼 library/，其中 3 个在全新机器上必然失败。
#
# minio/minio 已从 Docker Hub 下架，quay.io/minio/minio 匿名拉取返回 401，
# dl.min.io 整站 410 Gone，GitHub release 也只有源码没有二进制。
# 华为云 DDN 仍缓存下架前的 latest，实测为 RELEASE.2024-10-13T13-34-11Z，linux/amd64。
# 这条引用不能靠镜像站前缀拼出来，只给 minio/minio:latest 使用。
#
# ★ 为什么离线包排在所有镜像站之前：
#   华为云 DDN 是第三方缓存，哪天清缓存就没了，届时全新机器将无路可走。
#   仓库内自带 56MB tar（低于 GitHub 单文件 100MB 上限）是唯一不依赖外部的路径，
#   也是赛场断网环境下唯一还能装上 MinIO 的办法。
#
# 尝试顺序：仓库离线包 → MinIO 专用缓存 → 裸路径（厂商镜像）→ library/ 路径（官方镜像）→ Docker Hub 直连兜底。
#
# ★ 声明为全局而非 pull() 内部的 local：pull_one() 依赖它，
#   靠 bash 动态作用域能看见，但那是隐式耦合，改动 pull() 时极易踩空。
MIRRORS=("docker.m.daocloud.io")
MINIO_CACHE="swr.cn-north-4.myhuaweicloud.com/ddn-k8s/docker.io/minio/minio:latest"
# 仓库内离线包，由 `docker save minio/minio:latest` 导出。
# ★ 该 tar 是 linux/amd64 产物（与上游镜像一致）。daemon 不是 x86_64 时必须跳过：
#   `docker load` 在 arm64 上照样返回成功，但启动时才是 "exec format error"，
#   报错点被推迟到容器启动，排查成本远高于在这里拦一次。
MINIO_TARBALL="deploy/images/minio-minio-amd64.tar"

pull_one() {
  local img="$1" mirror ref
  local -a refs=()
  if [ "$img" = "minio/minio:latest" ] && [ -f "$MINIO_TARBALL" ] \
     && [ "$(docker info --format '{{.Architecture}}' 2>/dev/null)" = "x86_64" ]; then
    if with_timeout 300 docker load -i "$MINIO_TARBALL" >/dev/null 2>&1; then
      return 0
    fi
  fi
  [ "$img" = "minio/minio:latest" ] && refs+=("$MINIO_CACHE")
  for mirror in "${MIRRORS[@]}"; do
    refs+=("$mirror/$img" "$mirror/library/$img")
  done
  refs+=("$img")
  for try in 1 2 3; do
    for ref in "${refs[@]}"; do
      if with_timeout 300 docker pull -q "$ref" >/dev/null 2>&1; then
        # 代理路径拉下来的镜像要改回原始名，compose 里引用的是原始名
        [ "$ref" != "$img" ] && docker tag "$ref" "$img" 2>/dev/null
        return 0
      fi
    done
    [ $try -lt 3 ] && sleep $((try * 10))
  done
  return 1
}

pull() {
  need_docker
  sec "拉取镜像（限流自动重试）"
  # 用镜像站代理绕开 Docker Hub 不通的问题，代理站列表见上方 MIRRORS
  local IMAGES=(
    "python:3.11-slim"
    "redis:7.2-alpine"
    "mysql:8.0"
    "clickhouse/clickhouse-server:24.3"
    "apache/kafka:3.7.0"
    "flink:1.18-scala_2.12-java17"
    "minio/minio:latest"
    "docker:27-cli"
    "node:20-alpine"
  )
  local failed=""
  for img in "${IMAGES[@]}"; do
    printf "  %-40s " "$img"
    if docker image inspect "$img" >/dev/null 2>&1; then
      printf "${D}本地已存在${N}\n"; continue
    fi
    if pull_one "$img"; then
      printf "${G}\u2713${N}\n"
    else
      printf "${Y}拉取失败${N}\n"
      failed="$failed $img"
    fi
  done
  # 拉不到就明确告诉用户怎么办，而不是只留一句「限流」，
  # 否则全新机器部署时无从下手
  if [ -n "$failed" ]; then
    warn "以下镜像在离线包、镜像站与 Docker Hub 均拉取失败：$failed"
    if printf '%s' "$failed" | grep -q 'minio/minio'; then
      warn "  minio/minio 已从 Docker Hub 下架（dl.min.io 亦 410），镜像站均未收录。"
      warn "  兜底一：仓库离线包（linux/amd64）"
      warn "    docker load -i $MINIO_TARBALL"
      warn "  兜底二：华为云 DDN 缓存"
      warn "    docker pull $MINIO_CACHE"
      warn "    docker tag $MINIO_CACHE minio/minio:latest"
      warn "  两者皆失败时，请让一台可联网的机器执行 docker save 导出后拷贝回来。"
    fi
  fi
  sec "镜像占用"
  docker images --format "  {{.Repository}}:{{.Tag}}\t{{.Size}}" 2>/dev/null | grep -Ev "^(hello-world|node)" | head -12
  docker system df 2>/dev/null | head -3 | sed 's/^/  /'
}

# 脚本经 docker cp 再在容器内 source。
# Git Bash 把 stdin 管道按系统代码页转一次，中文枚举和登记会被写成双重编码。
mysql_apply() {
  local f="$1" base rc
  base="$(basename "$f")"
  docker cp "$f" "mysql-regime:/tmp/regime-${base}" >/dev/null || return 1
  docker exec mysql-regime mysql -uroot "-p${MYSQL_ROOT_PASSWORD}" \
    --default-character-set=utf8mb4 regime \
    -e "source /tmp/regime-${base}"
  rc=$?
  docker exec mysql-regime rm -f "/tmp/regime-${base}" >/dev/null 2>&1 || true
  return $rc
}

ch_apply() {
  local f="$1" base rc
  base="$(basename "$f")"
  docker cp "$f" "ch-regime:/tmp/regime-${base}" >/dev/null || return 1
  docker exec ch-regime clickhouse-client --multiquery \
    --user "$CH_USER" --password "$CH_PASSWORD" \
    --queries-file "/tmp/regime-${base}"
  rc=$?
  docker exec ch-regime rm -f "/tmp/regime-${base}" >/dev/null 2>&1 || true
  return $rc
}

# ============================================================
# 采集进程一启动就读这两张表。它们不在 01_schema.sql 里，
# MySQL 初始化目录也没有挂载，缺了 ingestion-worker 会反复重启。
apply_ingestion_tables() {
  local f
  # 01_schema.sql 由数据卷初始化或 schema() 执行。这里补齐业务表、目录和登记。
  # 这些脚本都是 IF NOT EXISTS 或 ON DUPLICATE / 先删后插，重复执行安全。
  #
  # 刻意不执行的两个文件（勿加，加了会破坏线上数据）：
  #   06b_ingestion_seed.sql —— 先 DELETE FROM ingestion_schedule 再插 12 行旧快照，
  #     会删掉线上正在用的 sch_unstruct / sch_lite_board_* / sch_daily_report。
  #     其中 sch_market_bar / sch_crossasset 由 ingestion_runner._ensure_market_schedules
  #     启动时用 ON DUPLICATE KEY UPDATE 自愈，不需要靠种子。
  #   06c_watermark_seed.sql —— 同样先 DELETE FROM ingestion_watermark，
  #     会把线上 26 条真实水位换成旧快照，水位回退会导致重拉全量历史。
  #
  # 20_daily_report.sql 必须在此执行：它插入 sch_daily_report 排程行，
  # ingestion_runner.tick_schedules 只读 ingestion_schedule 表，
  # 缺这一行则每天 21:00 的 DAILY_REPORT 任务永远不会被投递。
  for f in deploy/mysql/init/02_realdata_schema.sql \
           deploy/mysql/init/06_ingestion_control.sql \
           deploy/mysql/init/06d_ingestion_jobs.sql \
           deploy/mysql/init/06e_unstruct.sql \
           deploy/mysql/init/03_metadata_seed.sql \
           deploy/mysql/init/04_mcp_tool_catalog.sql \
           deploy/mysql/init/04b_crossasset_playbook.sql \
           deploy/mysql/init/05_availability_and_defects.sql \
           deploy/mysql/init/05b_availability_probe_data.sql \
           deploy/mysql/init/05c_defect_data.sql \
           deploy/mysql/init/07_task2_features.sql \
           deploy/mysql/init/07_asset_code.sql \
           deploy/mysql/init/11_backup_shadow_tables.sql \
           deploy/mysql/init/12_lite_index_valuation.sql \
           deploy/mysql/init/13_lite_board_pipeline_enum.sql \
           deploy/mysql/init/14_gyzq_model.sql \
           deploy/mysql/init/15_app_run_log.sql \
           deploy/mysql/init/16_iam.sql \
           deploy/mysql/init/16_news_body.sql \
           deploy/mysql/init/17_model_catalog.sql \
           deploy/mysql/init/18_fund_flow_schedule.sql \
           deploy/mysql/init/19_macro_pipeline_enum.sql \
           deploy/mysql/init/20_daily_report.sql \
           deploy/mysql/init/21_source_chain.sql \
           deploy/mysql/init/22_mcp_health.sql \
           deploy/mysql/init/23_mx_fallback_source.sql; do
    if ! mysql_apply "$f" 2>/dev/null; then
      warn "未建好 $(basename "$f")"
      return 1
    fi
  done
  local cat="deploy/seed/realdata/stage/mcp_tool_catalog.sql"
  if [ -s "$cat" ]; then
    if mysql_apply "$cat" 2>/dev/null; then
      ok "MCP 工具目录已用本机存量灌入"
    else
      warn "MCP 工具目录存量未灌入，/api/v1/mcp/tools 会是空列表"
    fi
  fi
  ok "采集、目录与登记表已就位"
}

# 投资看板读 ods.macro_indicator，热力图读 ads.regime_hmm，行情查询读 dwd.bar_daily。
# 一键启动原先只执行 01_tables.sql，缺表时接口返回 500。
apply_clickhouse_extensions() {
  local f
  for f in deploy/clickhouse/init/02_realdata_tables.sql \
           deploy/clickhouse/09_dwd.sql \
           deploy/clickhouse/16_bar_symbol_span.sql \
           deploy/clickhouse/07_model_layer.sql \
           deploy/clickhouse/08_task2_features.sql \
           deploy/clickhouse/10_backup_tables.sql; do
    if ! ch_apply "$f" >/dev/null 2>&1; then
      warn "未建好 $(basename "$f")，对应页面会返回 500"
      return 1
    fi
  done
  ok "ClickHouse 扩展表已就位（含明细、宏观、HMM 与影子表）"
}

# CREATE USER IF NOT EXISTS 不会改已有口令。库是旧卷、.env 已换过口令时，
# compliance-svc 用新口令连接会得到 1045，审计接口因此返回 503。
ensure_audit_writer() {
  docker exec mysql-regime mysql -uroot "-p${MYSQL_ROOT_PASSWORD}" --default-character-set=utf8mb4 -e "
    CREATE USER IF NOT EXISTS '${MYSQL_AUDIT_USER}'@'%'
      IDENTIFIED BY '${MYSQL_AUDIT_PASSWORD}';
    ALTER USER '${MYSQL_AUDIT_USER}'@'%'
      IDENTIFIED BY '${MYSQL_AUDIT_PASSWORD}';
    GRANT INSERT, SELECT ON regime.audit_log TO '${MYSQL_AUDIT_USER}'@'%';
    FLUSH PRIVILEGES;" >/dev/null 2>&1 || return 1
  ok "audit_writer 口令已与 .env 对齐（仅 INSERT/SELECT）"
}

schema() {
  need_docker
  [ -f "$ENVF" ] || die "缺少 $ENVF，请先执行：bash bootstrap.sh init"
  load_dotenv "./$ENVF"

  sec "ClickHouse 建表"
  # -i 传 stdin；--multiquery 允许一个脚本里执行多条语句（建库+建表+索引）
  if ch_apply deploy/clickhouse/init/01_tables.sql 2>/dev/null; then
    ok "4 个分层库 + 3 张时序表 + 1 张判定表已就位"
    local ch_tables
    ch_tables=$(docker exec ch-regime clickhouse-client --user "$CH_USER" \
                   --password "$CH_PASSWORD" -q \
                   "SELECT concat(database,'.',name) FROM system.tables
                    WHERE database IN ('ods','dwd','dws','ads') ORDER BY database, name" \
                   2>/dev/null | tr '\n' ' ')
    [ -n "$ch_tables" ] && ok "已建表：$ch_tables"
    apply_clickhouse_extensions || true
  else
    bad "ClickHouse 建表失败（容器未就绪？先等 healthcheck 通过）"
    ch_apply deploy/clickhouse/init/01_tables.sql 2>&1 | tail -5 || true
    return 1
  fi

  sec "MySQL 建表"
  # 文件先拷进容器再 source。Git Bash 的 stdin 管道会把 UTF-8 中文转成系统代码页，
  # category 枚举会变成双重编码，随后中文插入报 Data truncated。
  if mysql_apply deploy/mysql/init/01_schema.sql 2>/dev/null; then
    ok "4 张元数据表 + 分级声明已就位"
  else
    warn "MySQL 建表未成功"
    return 1
  fi

  apply_ingestion_tables || true

  # ★ 审计低权账号：只授 INSERT/SELECT，不授 UPDATE/DELETE/ALTER
  sec "施加审计最小权限（不可篡改保障）"
  ensure_audit_writer || warn "审计账号创建失败"

  # 验证审计账号确实无法篡改
  inf "验证" "尝试用 audit_writer 删除一行（应被拒绝）"
  if docker exec mysql-regime mysql -u"$MYSQL_AUDIT_USER" "-p${MYSQL_AUDIT_PASSWORD}" --default-character-set=utf8mb4 \
       regime -e "DELETE FROM audit_log LIMIT 1;" >/dev/null 2>&1; then
    bad "⚠ 审计账号竟可删除数据——最小权限未生效！"
  else
    ok "删除被拒绝——审计不可篡改保障生效"
  fi
}

# ============================================================
# ============================================================
# 校正 Flink 状态卷的属主。
#
# ★ 为什么必须做：
#   flink 镜像的进程以 uid 9999(flink) 运行，但 Docker 新建的命名卷属主是
#   root。flink-jm 挂上 flink-checkpoints 后，创建 checkpoint 目录时会被拒：
#     IOException: Failed to create directory for shared state:
#     file:/tmp/checkpoints/<jobid>/shared
#     → 作业直接 Could not start the JobMaster。
#   Docker 不会修改已存在卷的属主，所以这不是一次性修复，
#   每次全新机器 up 之前都要校正，否则作业永远起不来。
#
# 用 flink 镜像自己去做 chown：它一定已经在本地（up 的前置条件），
# 不必额外拉 alpine 之类的镜像。
fix_flink_volumes() {
  local img="flink:1.18-scala_2.12-java17" vol fixed=""
  docker image inspect "$img" >/dev/null 2>&1 || return 0   # 镜像都没有就跳过
  for vol in flink-checkpoints flink-savepoints; do
    # compose 会给卷名加项目名前缀，这里按后缀找，不写死项目名
    local full
    full="$(docker volume ls -q --filter "name=_${vol}\$" 2>/dev/null | head -1)"
    [ -n "$full" ] || continue
    if docker run --rm -u 0 -v "${full}:/v" --entrypoint chown "$img" -R 9999:9999 /v >/dev/null 2>&1; then
      fixed="$fixed ${vol}"
    else
      warn "无法校正卷 ${vol} 的属主，Flink 作业可能无法启动"
    fi
  done
  [ -n "$fixed" ] && inf "已校正属主（→ 9999:9999）" "$fixed"
}

# ============================================================
# Windows 保留段端口自适应（2026-11-16 新增）
#
# Hyper-V/WSL2 会动态预留一段 TCP 端口，落在段内的端口没人占用也绑不上，
# docker 直接报 "ports are not available ... forbidden by its access permissions"，
# 容器根本起不来。预留区随重启移动，所以每次 up 之前都要实测。
# 已经在监听着的端口不算冲突——那多半是本项目自己的容器在用。
# ============================================================

# 宿主机要暴露的端口：键名:首选:兜底序列（空格分隔）
HOST_PORT_SPECS=(
  "WEB_PORT:4888:4888 4988 5088 5788 5888 8080 8088 9088 3080 3088 6888"
  "CH_HTTP_PORT:8123:8123 18123 28123"
  "CH_NATIVE_PORT:19000:19000 19010 19020 29000"
  "KAFKA_PORT:19092:19092 19093 19094 29092"
  "MINIO_CONSOLE_PORT:19001:19001 19011 19021 29001"
  "MINIO_API_PORT:19002:19002 19012 19022 29002"
)

# Windows 保留段（Hyper-V/WSL2 动态预留）。非 Windows 返回空。
excluded_tcp_ranges() {
  case "$(uname -s 2>/dev/null)" in
    MINGW*|MSYS*|CYGWIN*) ;;
    *) return 0 ;;
  esac
  netsh interface ipv4 show excludedportrange protocol=tcp 2>/dev/null \
    | awk 'NF==2 && $1 ~ /^[0-9]+$/ && $2 ~ /^[0-9]+$/ {print $1, $2}'
}

port_is_excluded() {
  local port="$1" lo hi
  while read -r lo hi; do
    [ -z "${lo:-}" ] && continue
    if [ "$port" -ge "$lo" ] && [ "$port" -le "$hi" ]; then return 0; fi
  done < <(excluded_tcp_ranges)
  return 1
}

port_is_listening() {
  (exec 3<>"/dev/tcp/127.0.0.1/$1") >/dev/null 2>&1
}

env_get_int() {   # $1=键名 $2=默认值
  local v
  v="$(grep -E "^[[:space:]]*$1[[:space:]]*=" "./$ENVF" 2>/dev/null | head -1 | cut -d= -f2- | tr -d '[:space:]')"
  case "$v" in ''|*[!0-9]*) echo "$2" ;; *) echo "$v" ;; esac
}

# 回写 .env 里的整数型键。纯 bash 实现，不依赖 GNU/BSD sed 的 -i 差异。
env_set_int() {   # $1=键名 $2=值
  local key="$1" val="$2" tmp line pre found=0
  tmp="$(mktemp)"
  while IFS= read -r line || [ -n "$line" ]; do
    if printf '%s' "$line" | grep -qE "^[[:space:]]*${key}[[:space:]]*=[0-9]+[[:space:]]*$"; then
      pre="$(printf '%s' "$line" | sed -n 's/^\([[:space:]]*\).*/\1/p')"
      printf '%s%s=%s\n' "$pre" "$key" "$val" >> "$tmp"
      found=1
    else
      printf '%s\n' "$line" >> "$tmp"
    fi
  done < "./$ENVF"
  [ "$found" -eq 0 ] && printf '%s=%s\n' "$key" "$val" >> "$tmp"
  cat "$tmp" > "./$ENVF"
  rm -f "$tmp"
}

resolve_host_ports() {
  local spec key def cands cur port picked
  for spec in "${HOST_PORT_SPECS[@]}"; do
    key="${spec%%:*}"; spec="${spec#*:}"
    def="${spec%%:*}"; cands="${spec#*:}"
    cur="$(env_get_int "$key" "$def")"
    # 已经在监听 = 本项目自己的容器在用；不在保留段 = 本来就可用
    if port_is_listening "$cur" || ! port_is_excluded "$cur"; then
      continue
    fi
    picked=""
    for port in $cands; do
      if port_is_excluded "$port" || port_is_listening "$port"; then continue; fi
      picked="$port"; break
    done
    [ -z "$picked" ] && { warn "$key 的候选端口全部不可用（当前 $cur）"; continue; }
    env_set_int "$key" "$picked"
    warn "$key：$cur 落在 Windows 保留段内，已改用 $picked"
  done
}

up() {
  need_docker
  [ -f "$ENVF" ] || die "缺少 $ENVF，请先执行：bash bootstrap.sh init"
  sec "启动全栈（12 服务）"
  # ★ 端口先解析、后面再 up。
  #   Windows 保留段内的端口 docker 绑不上，up 会直接失败；
  #   放在构建之前可以早失败早改，不用等镜像建完才发现。
  resolve_host_ports
  inf "预计" "首次 3–5 分钟；需 Docker 内存上限 ≥ 6.5GB"
  # compose 按镜像名 minio/minio:latest 查找。Docker Hub 已下架该仓库。
  # 学生机器优先用仓库里的离线包，不依赖本机目录，也不先去网上拉。
  if ! docker image inspect minio/minio:latest >/dev/null 2>&1; then
    if [ -f "$MINIO_TARBALL" ] \
       && [ "$(docker info --format '{{.Architecture}}' 2>/dev/null)" = "x86_64" ]; then
      inf "MinIO" "从仓库离线包加载 $MINIO_TARBALL"
      if with_timeout 300 docker load -i "$MINIO_TARBALL" >/dev/null 2>&1 \
         && docker image inspect minio/minio:latest >/dev/null 2>&1; then
        ok "已加载 minio/minio:latest"
      fi
    fi
  fi
  if ! docker image inspect minio/minio:latest >/dev/null 2>&1; then
    inf "MinIO" "离线包未能装上，改从华为云 DDN 缓存拉取"
    if docker pull "$MINIO_CACHE"; then
      docker tag "$MINIO_CACHE" minio/minio:latest
      ok "已标记为 minio/minio:latest"
    else
      bad "仓库离线包与华为云缓存都没有装上 minio/minio:latest"
      return 1
    fi
  fi
  fix_flink_volumes
  # 仓库路径含非 ASCII（本机目录名为「量化」）时，一次构建多个服务会把路径写进
  # gRPC 头 x-docker-expose-session-sharedkey，BuildKit 直接拒绝。
  # 单个服务构建不受影响。逐个建完再用 --no-build 拉起，避免 compose 再次合并构建。
  # 业务镜像的 Dockerfile 还会引用 docker:27-cli 与 node:20-alpine。
  # 这两个不在 compose 的 image 字段里，up 不会自己去镜像站拉。
  local base
  for base in docker:27-cli node:20-alpine; do
    if ! docker image inspect "$base" >/dev/null 2>&1; then
      inf "构建基础镜像" "本地没有 $base，按镜像站拉取"
      pull_one "$base" || { bad "拉取失败：$base"; return 1; }
      ok "已准备 $base"
    fi
  done
  if printf '%s' "$PWD" | LC_ALL=C grep -q '[^ -~]'; then
    inf "构建" "路径含非 ASCII，改为逐个构建业务镜像"
    local svc
    for svc in data-svc feature-svc alert-svc compliance-svc ingestion-worker web; do
      $COMPOSE build "$svc" || { bad "构建失败：$svc"; return 1; }
    done
    $COMPOSE up -d --no-build || { bad "启动失败（多半是镜像缺失），先跑 bash bootstrap.sh pull"; return 1; }
  else
    $COMPOSE up -d || { bad "启动失败（多半是镜像缺失），先跑 bash bootstrap.sh pull"; return 1; }
  fi
  inf "等待健康检查" "最多 180 秒"
  local ready
  for i in $(seq 1 36); do
    # 用 awk 而非 grep -c：grep -c 在无匹配时会输出 "0" 并返回退出码 1，
    # 配合 `|| echo 0` 会得到 "0\n0" 这种双行值，导致后续整数比较报错。
    ready=$($COMPOSE ps --format '{{.Service}} {{.Health}}' 2>/dev/null \
            | awk '$2=="healthy"' | wc -l | tr -d ' ')
    [ "${ready:-0}" -ge 8 ] 2>/dev/null && { ok "$ready 个服务已 healthy"; break; }
    [ $((i % 6)) -eq 0 ] && printf "  ${D}… 已就绪 %s 个${N}\n" "${ready:-0}"
    sleep 5
  done
  $COMPOSE ps --format 'table {{.Service}}\t{{.Status}}' 2>/dev/null | head -14
  # 已有 .env 时一键启动不走 schema。采集表若缺，worker 会在容器起来后立刻退出。
  load_dotenv "./$ENVF"
  apply_ingestion_tables || warn "采集表未补齐，ingestion-worker 可能仍在重启"
  apply_clickhouse_extensions || warn "ClickHouse 扩展表未补齐，投资看板可能 500"
  ensure_audit_writer || warn "审计账号未对齐，合规审计接口会返回 503"
}

# ============================================================
verify() {
  need_docker
  load_dotenv "./$ENVF" 2>/dev/null || true
  sec "健康检查"
  local pass=0 fail=0
  chk() { # 名称, 检查命令
    if eval "$2" >/dev/null 2>&1; then ok "$1"; pass=$((pass+1))
    else bad "$1"; fail=$((fail+1)); fi
  }
  chk "ClickHouse  query"    "docker exec ch-regime clickhouse-client --user \"\$CH_USER\" --password \"\$CH_PASSWORD\" --query 'SELECT 1'"
  chk "MySQL       ping"      "docker exec mysql-regime mysqladmin ping -h localhost -uroot -p\"\$MYSQL_ROOT_PASSWORD\""
  chk "Redis       ping"      "docker exec redis-regime redis-cli ping"
  chk "Kafka       broker"    "docker exec kafka-regime /opt/kafka/bin/kafka-broker-api-versions.sh --bootstrap-server localhost:9092"
  chk "MinIO       health"    "docker exec minio-regime curl -fsS http://127.0.0.1:9000/minio/health/live"
  chk "Flink       jobmgr"    "docker exec flink-jm sh -c 'wget -qO- --timeout=5 http://localhost:8081/overview 2>/dev/null || curl -sf --max-time 5 http://localhost:8081/overview'"
  # 用辅助函数而非 eval 字符串：docker exec + python -c 的嵌套引号极易出错
  http_chk() {   # $1=容器 $2=端口
    docker exec "$1" python -c "import urllib.request,sys;\
sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:'+sys.argv[1]+'/health',timeout=4).status==200 else 1)" "$2" 2>/dev/null
  }
  chk "data-svc    health"    "http_chk data-svc 8001"
  chk "feature-svc health"    "http_chk feature-svc 8002"
  chk "alert-svc   health"    "http_chk alert-svc 8003"
  chk "compliance  health"    "http_chk compliance-svc 8004"
  chk "compliance  ready"     "docker exec compliance-svc python -c \"import json,urllib.request,sys; body=json.load(urllib.request.urlopen('http://127.0.0.1:8004/ready',timeout=8)); sys.exit(0 if body.get('status')=='ready' else 1)\""
  chk "data-svc    ready"     "docker exec data-svc python -c \"import urllib.request,sys;sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8001/ready',timeout=8).status==200 else 1)\""
  chk "web         index"     "docker exec web-regime wget -qO- --timeout=5 http://127.0.0.1:5173 | head -c 20"

  # 宿主机端口转发是独立的一层，容器内正常不代表宿主机可达，分开诊断
  sec "宿主机端口转发"
  local pf=0
  # macOS 无 timeout 命令，必须用脚本自带的纯 bash with_timeout（会透传退出码）
  # 端口来自 .env：保留段变化时端口会被自动改写，写死会误报
  for hp in "$(env_get_int CH_HTTP_PORT 8123)" 3306 6379 "$(env_get_int KAFKA_PORT 19092)" 8081; do
    if with_timeout 3 bash -c "exec 3<>/dev/tcp/127.0.0.1/$hp" 2>/dev/null; then
      inf "$hp" "可达"; pf=$((pf+1))
    else
      inf "$hp" "宿主机不可达"
    fi
  done
  if [ "$pf" -eq 0 ]; then
    warn "全部端口宿主机不可达 —— Docker Desktop 端口转发层异常。"
    warn "容器内部通信正常，不影响功能验证；如需浏览器访问请重启 Docker Desktop。"
  else
    ok "$pf/5 个端口宿主机可达"
  fi

  sec "ClickHouse 表核对"
  local tables
  # 表分布在 ods/dwd/dws/ads 四个分层库中（见 deploy/clickhouse/init/01_tables.sql），
  # 不能只查单库，否则建表成功也会误报失败。
  tables=$(docker exec ch-regime clickhouse-client --user "$CH_USER" \
             --password "$CH_PASSWORD" -q \
             "SELECT concat(database, '.', name) FROM system.tables
              WHERE database IN ('ods','dwd','dws','ads') ORDER BY database, name" 2>/dev/null | tr '\n' ' ')
  if [ -n "$tables" ]; then ok "已建表：$tables"
  else bad "未查到任何表（schema 步骤可能未执行）"; fi

  sec "MySQL 表核对"
  local mtabs
  mtabs=$(docker exec mysql-regime mysql -uroot "-p${MYSQL_ROOT_PASSWORD}" --default-character-set=utf8mb4 -N -B -e \
          "SELECT table_name FROM information_schema.tables WHERE table_schema='regime' ORDER BY table_name" 2>/dev/null | tr '\n' ' ')
  if [ -n "$mtabs" ]; then ok "已建表：$mtabs"
  else bad "未查到任何表（schema 步骤可能未执行）"; fi

  sec "流式链路（Kafka → Flink → ClickHouse）"
  # 这三项是「一键启动」承诺的一部分，但它们是运行期产物：
  # 容器重建后 Flink 作业不会自动重提（作业 jar 在仓库里，位点存在 Kafka），
  # 所以这里用 warn 而不是 bad——未提交作业不等于环境有问题。
  local ktopics
  ktopics=$(docker exec kafka-regime /opt/kafka/bin/kafka-topics.sh \
            --bootstrap-server localhost:9092 --list 2>/dev/null | tr '\n' ' ')
  if [ -n "$ktopics" ]; then ok "Kafka 主题：$ktopics"
  else bad "Kafka 无任何主题（执行 deploy/seed/seed_infra.sh）"; fi

  local buckets
  # minio/minio 镜像里没有 mc 客户端（实测 exec 直接报 "executable file not found"），
  # 且报错会漏到 stdout 上——早期版本用 `mc ls local` 取桶名，结果把错误信息里的
  # "$PATH" 当成了桶名。这里直接数数据目录，稳。
  # ★ 只用 `ls /data`，不要写成 `ls -d /data/*/ | sed "s|/$||;s|.*/||"`：
  #   单引号参数里再带一层双引号，经过 Windows 命令行转义会被打乱，
  #   容器里的 shell 收到的是坏脚本，输出为空 —— 于是明明有桶却报「MinIO 无任何桶」。
  #   实测：带内层双引号的写法（A/B/E/F/G）全部输出为空，不带双引号的 C/D 正常。
  #   MinIO 的数据目录顶层就是桶，内建的 .minio.sys 是隐藏目录，ls 默认不列。
  buckets=$(docker exec minio-regime sh -c 'ls /data 2>/dev/null' 2>/dev/null | tr '\n' ' ')
  if [ -n "$buckets" ]; then ok "MinIO 桶：$buckets"
  else bad "MinIO 无任何桶（执行 deploy/seed/seed_infra.sh）"; fi

  local jstate jrun
  jstate=$(curl -sf --max-time 5 http://127.0.0.1:8081/jobs/overview 2>/dev/null \
           | "$PY" -c "
import sys,json
try: jobs=json.load(sys.stdin).get('jobs',[])
except Exception: jobs=[]
live=[j for j in jobs if j.get('name')=='regime-market-bar-ingest' and j.get('state')=='RUNNING']
print(('%s run=%s/%s' % (live[0]['state'], live[0]['tasks']['running'], live[0]['tasks']['total'])) if live else 'NONE')
" 2>/dev/null)
  if [ "${jstate:-NONE}" != "NONE" ]; then
    ok "Flink 作业 regime-market-bar-ingest：$jstate"
  else
    warn "Flink 作业未在运行（容器重建后需重新提交）"
    warn "  bash deploy/flink/build.sh && bash deploy/flink/run_job.sh submit"
  fi

  # 流式落库与死信：证明脏数据确实被拒收，而不是静默丢弃
  local srows srej
  srows=$(docker exec ch-regime clickhouse-client --user "$CH_USER" --password "$CH_PASSWORD" -q \
          "SELECT count() FROM ods.market_bar FINAL WHERE source LIKE 'STREAM%'" 2>/dev/null | tr -d '[:space:]')
  srej=$(docker exec ch-regime clickhouse-client --user "$CH_USER" --password "$CH_PASSWORD" -q \
         "SELECT count() FROM ods.market_bar_reject" 2>/dev/null | tr -d '[:space:]')
  if [ -n "$srows" ] && [ "$srows" -gt 0 ] 2>/dev/null; then
    ok "流式落库 $srows 行（FINAL 去重后），死信 $srej 条"
    if [ "${srej:-0}" -gt 0 ]; then
      docker exec ch-regime clickhouse-client --user "$CH_USER" --password "$CH_PASSWORD" -q \
        "SELECT concat('        ', reject_rule, ' ×', count()) FROM ods.market_bar_reject
         GROUP BY reject_rule ORDER BY reject_rule" 2>/dev/null
    else
      inf "死信表为空：尚未投递过脏数据（bash deploy/seed/seed_stream.sh 可生成）"
    fi
  else
    inf "尚无流式落库数据（作业未提交，或尚未投递消息）"
  fi

  sec "内存核对"
  inf "宿主机"
  # ★ 不要用 `top -l 1` 的 PhysMem 字段：它报的是「已用 + 可回收缓存」，
  #   在 macOS 上会把压缩页和文件缓存算进 used，实测出现过
  #   「已用 15.0GB / 可用 0.1GB」而 memory_pressure 同时报空闲 72% 的自相矛盾输出。
  #   vm_stat 给出的是真实页分布，加上 memory_pressure 的空闲百分比才准。
  "$PY" - <<'PY' 2>/dev/null || inf "宿主机" "（读取失败）"
import os, re, subprocess

def macos():
    o = subprocess.run(["vm_stat"], capture_output=True, text=True).stdout
    d = {}
    for line in o.splitlines()[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            v = v.strip().rstrip(".")
            if v.isdigit():
                d[k.strip()] = int(v)
    page = 4096
    g = lambda k: d.get(k, 0) * page / 1024 ** 3
    free = g("Pages free") + g("Pages speculative")
    active, inactive = g("Pages active"), g("Pages inactive")
    wired, comp = g("Pages wired down"), g("Pages occupied by compressor")
    used = active + inactive + wired + comp
    print(f"       实占 {used:.1f} GB（active {active:.1f} + inactive {inactive:.1f}"
          f" + wired {wired:.1f} + 压缩 {comp:.1f}）/ 空闲页 {free:.1f} GB")
    try:
        p = subprocess.run(["memory_pressure"], capture_output=True, text=True).stdout
        m = re.search(r"System-wide memory free percentage:\s*(\d+)%", p)
        if m:
            print(f"       memory_pressure：系统空闲 {m.group(1)}%  ← macOS 真正看的指标")
    except Exception:
        pass
    return True

def linux():
    d = {}
    with open("/proc/meminfo") as f:
        for line in f:
            k, _, v = line.partition(":")
            v = v.strip().split()
            if v and v[0].isdigit():
                d[k.strip()] = int(v[0]) * 1024 / 1024 ** 3
    total = d.get("MemTotal", 0)
    avail = d.get("MemAvailable", d.get("MemFree", 0))
    print(f"       总 {total:.1f} GB / 可用 {avail:.1f} GB / 已用 {total - avail:.1f} GB")
    return True

def windows():
    # Windows 没有 /proc，宿主机内存用 WMI 读。Git Bash 里 wmic 仍在 PATH 上。
    o = subprocess.run(
        ["powershell", "-NoProfile", "-Command",
         "(Get-CimInstance Win32_OperatingSystem) | "
         "ForEach-Object { '{0} {1}' -f $_.TotalVisibleMemorySize, $_.FreePhysicalMemory }"],
        capture_output=True, text=True).stdout.split()
    if len(o) < 2:
        return False
    total, free = int(o[0]) * 1024 / 1024 ** 3, int(o[1]) * 1024 / 1024 ** 3
    print(f"       总 {total:.1f} GB / 可用 {free:.1f} GB / 已用 {total - free:.1f} GB")
    return True

for fn in (macos, linux, windows):
    try:
        if fn():
            break
    except Exception:
        continue
PY
  inf "容器占用"
  docker stats --no-stream --format 'table {{.Name}}\t{{.MemUsage}}\t{{.MemPerc}}' 2>/dev/null | head -14
  local total
  # 注意 docker stats 的 MemUsage 形如 "42.96MiB / 256MiB"（单位在数值尾部），
  # 且用 --format 只取该字段时不会带限额列，必须自己按尾部单位换算。
  total=$(docker stats --no-stream --format '{{.MemUsage}}' 2>/dev/null \
          | awk '{v=$1; u=substr(v,length(v)-2); n=substr(v,1,length(v)-3)+0;
                 if(u=="GiB"||u=="GB") s+=n; else if(u=="MiB"||u=="MB") s+=n/1024}
                 END {printf "%.2f", s+0}')

  # 限额合计必须动态取自 docker inspect——之前这里写死 5.75GB，
  # 实际是 6.19GB，改了 mem_limit 就会对不上，等于假数据。
  local limsum vmmem
  limsum=$(for c in $($COMPOSE ps -q 2>/dev/null); do
             docker inspect "$c" --format '{{.HostConfig.Memory}}' 2>/dev/null
           done | awk '{s+=$1} END {printf "%.2f", s/1073741824}')
  # VM 实际可用内存：Docker 报 Total Memory 更贴近真实（已扣除 VM 自身开销）
  vmmem=$(docker info --format '{{.MemTotal}}' 2>/dev/null | awk '{printf "%.2f", $1/1073741824}')
  inf "合计" "实际 ${total:-?} GB / 限额 ${limsum:-?} GB / VM 可用 ${vmmem:-?} GB"

  # 限额之和 > VM 可用不是立即故障（限额是上限不是预留），但意味着一旦多个容器
  # 同时冲高，VM 会触发 OOM killer，届时被杀的是当时占用最大的那个——很难复现。
  # 所以这里明确提示，而不是默默放过。
  if [ -n "$limsum" ] && [ -n "$vmmem" ] \
     && awk "BEGIN{exit !($limsum > $vmmem)}" 2>/dev/null; then
    local over
    over=$(awk -v a="$limsum" -v b="$vmmem" 'BEGIN{printf "%.2f", a-b}')
    warn "限额之和 ${limsum} GB 超过 VM 可用 ${vmmem} GB（超出 ${over} GB）。"
    warn "当前实际占用 ${total} GB 尚有余量，但多容器同时冲高时 VM 会 OOM——"
    warn "建议按阶段起停（先停 Flink TM），或下调 ch/flink-tm/mysql 的 mem_limit。"
  fi

  sec "交付审核"
  inf "接口与存量表" "bash deploy/audit/check_delivery.sh"
  inf "说明" "docs/23-交付审核-接口与数据表.md"

  sec "结果"
  if [ "$fail" -eq 0 ]; then
    printf "  ${G}${B}全部 %d 项通过${N}\n" "$pass"
  else
    printf "  ${R}${B}%d 项失败${N}，排查：docker compose logs --tail=50 <服务名>\n" "$fail"
  fi
  return $fail
}

# ============================================================
down() {
  sec "停止全栈"
  $COMPOSE down
  ok "已停止（数据卷保留；彻底重置加 -v）"
}

case "${1:-all}" in
  init)   init ;;
  pull)   pull ;;
  schema) schema ;;
  up)     up ;;
  verify) verify ;;
  down)   down ;;
  all)    init && pull && up && schema && verify ;;
  *)      echo "用法: bash bootstrap.sh [init|pull|schema|up|verify|all|down]"; exit 1 ;;
esac
