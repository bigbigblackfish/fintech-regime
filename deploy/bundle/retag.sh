#!/bin/bash
# ============================================================
# 给 13 个镜像统一打上团队标签（主办方建议：<仓库>:<团队标签>）
#
#   ./retag.sh              默认标签 shanghaitech
#   TAG=guihuagao ./retag.sh  换标签（团队名拼音等）
#
# 行为：
#   · 保留原始 tag（不删），新增 <同一仓库名>:<TAG>
#     —— 同一镜像多 tag 在 docker save 里不增加体积。
#   · 生成 tag-map.tsv 记录「原始 tag → 新 tag」，部署侧可追溯到上游版本。
#   · 幂等：重复执行只会重复打同一个 tag。
#
# 注意：打完后必须让 compose 引用新 tag，否则 load 进来的镜像与编排对不上。
#       docker-compose.deploy.yml 已按同样的命名写好 image: 覆盖。
# ============================================================
set -uo pipefail
cd "$(dirname "$0")"

TAG="${TAG:-guihuagao-v1}"
MAP="$PWD/tag-map.tsv"

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
ok()  { printf '  \033[32mOK\033[0m %s\n' "$*"; }
bad() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; }

docker info >/dev/null 2>&1 || { bad "docker 引擎不可用"; exit 1; }

# 原始 tag 列表（与 docker-compose.yml 引用一致）
ORIGINALS=(
  "fintech-regime-data-svc:latest"
  "fintech-regime-feature-svc:latest"
  "fintech-regime-alert-svc:latest"
  "fintech-regime-compliance-svc:latest"
  "fintech-regime-ingestion-worker:latest"
  "fintech-regime-web:latest"
  "clickhouse/clickhouse-server:24.3"
  "mysql:8.0"
  "flink:1.18-scala_2.12-java17"
  "apache/kafka:3.7.0"
  "docker:27-cli"
  "minio/minio:latest"
  "redis:7.2-alpine"
)

say "统一标签 TAG=$TAG"
: > "$MAP"
printf '# 原始 tag\t新 tag\n' >> "$MAP"
fail=0
for img in "${ORIGINALS[@]}"; do
  if ! docker image inspect "$img" >/dev/null 2>&1; then
    bad "缺失 $img（先构建或 load）"
    fail=$((fail+1))
    continue
  fi
  repo="${img%:*}"                     # 去掉最后一个 :tag
  new="$repo:$TAG"
  if docker tag "$img" "$new" 2>/dev/null; then
    printf '  %-42s -> %s\n' "$img" "$new"
    printf '%s\t%s\n' "$img" "$new" >> "$MAP"
  else
    bad "打标签失败 $img"
    fail=$((fail+1))
  fi
done

say "结果"
[ "$fail" -eq 0 ] && ok "13 个镜像均已带标签 :$TAG" || bad "$fail 个失败"
printf '  映射表: %s\n' "$MAP"
sed 's/^/    /' "$MAP"
printf '\n提示：compose 侧由 docker-compose.deploy.yml 的 image: 覆盖引用新 tag。\n'
