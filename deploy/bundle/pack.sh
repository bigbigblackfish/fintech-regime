#!/bin/bash
# ============================================================
# 开发机侧：组装交付目录（主办方部署包）
#
#   ./pack.sh                 组装 dist/fintech-regime-deploy/（不含业务数据）
#   ./pack.sh --with-data     把 dist/data/ 或 DATA_DIR 指到的数据一并放入
#   ./pack.sh --with-quartdb  额外带 quartDB（≈4.2GB，GYZQ 备查演示用）
#
# 产物：
#   dist/fintech-regime-deploy/
#     ├── .env                      WEB_PORT 强制改为 80
#     ├── images.tar(+.sha256)      13 个镜像
#     ├── docker-compose.yml        与仓库同版
#     ├── docker-compose.deploy.yml 部署差异层
#     ├── deploy.sh  data-init/    一键启动 + 数据导入
#     ├── configs/ mcp.json
#     └── deploy/                   运行时树（DDL / jar / init 脚本 / MinIO 离线镜像）
#   dist/fintech-regime-deploy.tar + .sha256
#
# 不含（主办方要求的「不传源码/无必要内容」）：
#   services/ packages/ tests/ docs/ delivery/ demo-video/ teaching/ .git/
#   .workbuddy/ deploy/windows|gitea|audit deploy/flink/build(121MB 缓存) quartDB/新闻.csv
# ============================================================
set -uo pipefail
cd "$(dirname "$0")"

ROOT="$(cd ../.. && pwd)"
DIST="${DIST_DIR:-$ROOT/dist}"
OUT="$DIST/fintech-regime-deploy"
DATA_SRC="${DATA_DIR:-$DIST/data}"
WITH_DATA=0; WITH_QUARTDB=0
for a in "$@"; do
  case "$a" in
    --with-data)    WITH_DATA=1 ;;
    --with-quartdb) WITH_QUARTDB=1; WITH_DATA=1 ;;
    *) echo "未知参数 $a"; exit 1 ;;
  esac
done

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
ok()  { printf '  \033[32mOK\033[0m %s\n' "$*"; }
bad() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; }
die() { bad "$*"; exit 1; }
copy() {  # copy <相对路径> [目标子路径]
  local src="$ROOT/$1" dst="${2:-$1}"
  [ -e "$src" ] || { printf '  跳过（不存在）%s\n' "$1"; return 0; }
  mkdir -p "$OUT/$(dirname "$dst")"
  cp -R "$src" "$OUT/$dst"
  printf '  + %-32s %s\n' "$1" "$(du -sh "$src" 2>/dev/null | cut -f1)"
}

say "0. 前置"
[ -f "$DATA_SRC/../images.tar" ] || [ -f "$DIST/images.tar" ] || [ -f "$DIST/fintech-regime-deploy/images.tar" ] || true
IMAGES_TAR="${IMAGES_TAR:-$DIST/images.tar}"
[ -f "$IMAGES_TAR" ] || die "缺镜像包 $IMAGES_TAR（先跑 ./build_image.sh）"
ok "镜像包 $IMAGES_TAR（$(du -h "$IMAGES_TAR" | cut -f1)）"

say "1. 清理并建立 $OUT"
rm -rf "$OUT"
mkdir -p "$OUT"

say "2. 编排与配置"
copy docker-compose.yml
copy docker-compose.deploy.yml
copy mcp.json
copy configs
copy .env
if grep -q '^WEB_PORT=' "$OUT/.env"; then
  sed -i 's/^WEB_PORT=.*/WEB_PORT=80/' "$OUT/.env"
else
  printf '\nWEB_PORT=80\n' >> "$OUT/.env"
fi
ok ".env 的 WEB_PORT 已置为 80"
if grep -q '^TAG=' "$OUT/.env"; then
  sed -i "s/^TAG=.*/TAG=${TAG:-guihuagao-v1}/" "$OUT/.env"
else
  printf '\n# 镜像团队标签（retag.sh 用同名标签，compose 侧 image: 引用）\nTAG=%s\n' "${TAG:-guihuagao-v1}" >> "$OUT/.env"
fi
ok ".env 的 TAG 已置为 ${TAG:-guihuagao-v1}"

say "3. 运行时树"
copy deploy/clickhouse
copy deploy/mysql/init
copy deploy/flink/lib
copy deploy/flink/jobs/target
copy deploy/init
copy deploy/images
copy deploy/seed/realdata
copy deploy/seed/backup
mkdir -p "$OUT/deploy/bundle/data-init"
cp "$ROOT/deploy/bundle/deploy.sh" "$OUT/deploy.sh"
cp "$ROOT/deploy/bundle/data-init/"* "$OUT/deploy/bundle/data-init/"
if [ -f "$ROOT/deploy/bundle/tag-map.tsv" ]; then
  cp "$ROOT/deploy/bundle/tag-map.tsv" "$OUT/tag-map.tsv"
  ok "tag-map.tsv（镜像标签映射）"
fi
chmod +x "$OUT/deploy.sh" "$OUT/deploy/bundle/data-init/"*.sh
ok "deploy.sh / data-init 就位"

say "4. 镜像包"
cp "$IMAGES_TAR" "$OUT/images.tar"
[ -f "$IMAGES_TAR.sha256" ] && cp "$IMAGES_TAR.sha256" "$OUT/images.tar.sha256"
ok "images.tar $(du -h "$OUT/images.tar" | cut -f1)"

say "5. 业务数据"
if [ "$WITH_DATA" -eq 1 ] && [ -d "$DATA_SRC" ]; then
  mkdir -p "$OUT/data"
  for sub in mysql clickhouse minio; do
    [ -d "$DATA_SRC/$sub" ] && cp -R "$DATA_SRC/$sub" "$OUT/data/" && printf '  + data/%-12s %s\n' "$sub" "$(du -sh "$DATA_SRC/$sub" | cut -f1)"
  done
  [ "$WITH_QUARTDB" -eq 1 ] && [ -d "$ROOT/quartDB" ] && {
    mkdir -p "$OUT/data/quartDB"
    cp -R "$ROOT/quartDB/." "$OUT/data/quartDB/"
    rm -f "$OUT/data/quartDB/新闻.csv"   # 1.8GB，已入 gyzq_ods.news_corpus
    ok "data/quartDB（已剔除 新闻.csv）"
  }
else
  printf '  未带业务数据（可用 --with-data 加入）\n'
fi

say "6. 部署指南与校验清单"
cp "$ROOT/docs/51-主办方部署操作步骤指南.md" "$OUT/README-DEPLOY.md" 2>/dev/null && ok "README-DEPLOY.md" || warn "未找到 docs/51，跳过指南"
( cd "$OUT" && find . -type f ! -name 'bundle.sha256' -print0 | sort -z | xargs -0 sha256sum > bundle.sha256 )
ok "bundle.sha256（$(wc -l < "$OUT/bundle.sha256") 个文件）"

say "7. 汇总"
printf '  目录: %s\n  体积: %s\n' "$OUT" "$(du -sh "$OUT" | cut -f1)"
printf '  顶层:\n'; ls -1 "$OUT" | sed 's/^/    /'
printf '\n打包成单文件：tar -C %s -cf %s/fintech-regime-deploy.tar fintech-regime-deploy\n' "$DIST" "$DIST"
printf '（层已压缩，tar 再 gzip 只省 <1%%，不必压）\n'
