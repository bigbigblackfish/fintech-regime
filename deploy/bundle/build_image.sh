#!/bin/bash
# ============================================================
# 开发机侧：构建并导出离线镜像包（主办方要求 linux/amd64）
#
#   ./build_image.sh              用 docker compose build 构建 6 个自研镜像
#   ./build_image.sh --no-build   只导出（镜像已在本地）
#   IMAGES_TAR=/path/images.tar ./build_image.sh
#
# 产出：images.tar + images.tar.sha256
#
# 说明：
#   · 主办方要求「镜像版本写具体 Tag」，本脚本导出的是 compose 引用的原始 tag；
#     若要额外打供应商 Tag，用 TAG_SUFFIX=-$(date +%Y%m%d) 生成并保留两份。
#   · 实测 13 镜像 save 后约 1.94GB（共享基础层只存一份），远小于体积之和 8.4GB。
#   · 层本身已是压缩态，再 gzip 只省 <1%，故不压缩。
# ============================================================
set -uo pipefail
cd "$(dirname "$0")"

ROOT="$(cd ../.. && pwd)"     # 仓库根
OUT="${IMAGES_TAR:-$ROOT/dist/images.tar}"
BUILD=1
[ "${1:-}" = "--no-build" ] && BUILD=0

CF=(-f "$ROOT/docker-compose.yml" -f "$ROOT/docker-compose.deploy.yml")
SELF_SVCS=(data-svc feature-svc alert-svc compliance-svc ingestion-worker web)

say() { printf '\n\033[1;36m==> %s\033[0m\n' "$*"; }
ok()  { printf '  \033[32mOK\033[0m %s\n' "$*"; }
bad() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; }
die() { bad "$*"; exit 1; }

say "0. 环境"
docker info >/dev/null 2>&1 || die "docker 引擎不可用"
ARCH="$(docker info --format '{{.Architecture}}')"
ok "引擎架构 $ARCH"
case "$ARCH" in
  x86_64) ;;
  *) die "宿主不是 amd64。请在 amd64 机器构建，或用 buildx --platform linux/amd64（见 docs/50 §5）" ;;
esac

if [ "$BUILD" -eq 1 ]; then
  say "1. 构建 6 个自研镜像（linux/amd64）"
  for svc in "${SELF_SVCS[@]}"; do
    printf '  build %s\n' "$svc"
    docker compose "${CF[@]}" build "$svc" || die "构建失败：$svc"
  done
  ok "构建完成"
else
  say "1. 跳过构建（--no-build）"
fi

say "1b. 统一团队标签（主办方要求不带 latest）"
if [ -f "$PWD/retag.sh" ]; then
  TAG="${TAG:-guihuagao-v1}" bash "$PWD/retag.sh" | sed 's/^/  /'
else
  warn "未找到 retag.sh，跳过重打标签"
fi
say "2. 核对 compose 引用的全部镜像"
mapfile -t IMAGES < <(docker compose "${CF[@]}" config --images 2>/dev/null | sort -u)
[ "${#IMAGES[@]}" -gt 0 ] || die "取不到镜像清单"
MISSING=0
for img in "${IMAGES[@]}"; do
  if docker image inspect "$img" >/dev/null 2>&1; then
    printf '  OK   %s\n' "$img"
  else
    printf '  %s缺失%s %s\n' $'\033[31m' $'\033[0m' "$img"; MISSING=$((MISSING+1))
  fi
done
[ "$MISSING" -eq 0 ] || die "有 $MISSING 个镜像缺失（先构建，或从离线包 load 后再导出）"
ok "共 ${#IMAGES[@]} 个镜像齐备"

say "3. docker save → $OUT"
mkdir -p "$(dirname "$OUT")"
rm -f "$OUT"
T0=$(date +%s)
docker save -o "$OUT" "${IMAGES[@]}" || die "docker save 失败"
SIZE="$(du -h "$OUT" | cut -f1)"
ok "$(basename "$OUT") $SIZE（$(( $(date +%s) - T0 )) 秒）"

say "4. 校验和"
( cd "$(dirname "$OUT")" && sha256sum "$(basename "$OUT")" > "$(basename "$OUT").sha256" )
cat "$OUT.sha256" | sed 's/^/  /'

say "5. 内容自检"
N="$(tar -xOf "$OUT" manifest.json 2>/dev/null | grep -o '"RepoTags"' | wc -l | tr -d ' ')"
[ "${N:-0}" -eq "${#IMAGES[@]}" ] && ok "manifest 内 $N 条，与清单一致" || bad "manifest 内 $N 条，与清单 ${#IMAGES[@]} 不符"

say "完成"
printf '  镜像包: %s\n  校验和: %s.sha256\n' "$OUT" "$OUT"
