#!/usr/bin/env bash
# ============================================================
# 编译 Flink Java 作业 → deploy/flink/jobs/target/market-bar-job.jar
#
# 为什么不用 Maven：本机没有 Maven，而 Maven 能做的事这里只需要三步
#   javac --release 17  →  jar --create
# 编译期 classpath 直接取自 Flink 镜像自带的 flink-dist-1.18.1.jar
# （它是 shaded uber jar，含全部 DataStream API 与 org.apache.flink.shaded.jackson2.*），
# Kafka 连接器及其依赖 jar 随仓库放在 deploy/flink/lib/。
# 好处是整套构建零外部下载，评审现场断网也能重新构建。
#
# 幂等：可重复执行。flink-dist.jar 已在本地缓存则不再从容器里拷。
# ============================================================
set -euo pipefail

HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
SRC_DIR="$HERE/jobs/src"
LIB_DIR="$HERE/lib"
BUILD_DIR="$HERE/build"
OUT_DIR="$HERE/jobs/target/classes"
JAR_PATH="$HERE/jobs/target/market-bar-job.jar"

DIST_JAR="$BUILD_DIR/flink-dist-1.18.1.jar"
MAIN_CLASS="com.fintech.regime.flink.MarketBarJob"
FLINK_CONTAINER="${FLINK_CONTAINER:-flink-jm}"

say() { printf '\033[1;34m[build]\033[0m %s\n' "$*"; }
die() { printf '\033[1;31m[build] 失败:\033[0m %s\n' "$*" >&2; exit 1; }

# ---- 1. 前置检查 -------------------------------------------------------------
command -v javac >/dev/null 2>&1 || die "宿主机没有 javac（需要 JDK 17+，如 brew install openjdk）"
command -v jar  >/dev/null 2>&1 || die "宿主机没有 jar（需要 JDK 17+）"

JAVAC_MAJOR="$(javac -version 2>&1 | sed -E 's/javac ([0-9]+).*/\1/')"
[ "${JAVAC_MAJOR:-0}" -ge 17 ] || die "javac 版本过低（$JAVAC_MAJOR），需要 17 及以上"
say "javac 主版本 ${JAVAC_MAJOR}，以 --release 17 产出字节码（可被 Flink 镜像内 JRE 17 加载）"

[ -d "$SRC_DIR" ] || die "找不到源码目录 $SRC_DIR"
[ -d "$LIB_DIR" ] || die "找不到依赖 jar 目录 $LIB_DIR"

# ---- 2. 准备编译期依赖 --------------------------------------------------------
mkdir -p "$BUILD_DIR" "$OUT_DIR"
if [ ! -f "$DIST_JAR" ]; then
    say "本地没有 flink-dist，从容器 ${FLINK_CONTAINER} 拷贝（一次性，约 120MB）"
    docker inspect "$FLINK_CONTAINER" >/dev/null 2>&1 \
        || die "容器 ${FLINK_CONTAINER} 不存在，请先 docker compose -f docker-compose.full.yml up -d flink-jobmanager"
    docker cp "${FLINK_CONTAINER}:/opt/flink/lib/flink-dist-1.18.1.jar" "$DIST_JAR" >/dev/null \
        || die "从容器拷贝 flink-dist-1.18.1.jar 失败"
    say "拷贝完成：$DIST_JAR"
else
    say "复用已缓存的 flink-dist-1.18.1.jar"
fi

CP="$DIST_JAR"
for j in "$LIB_DIR"/*.jar; do
    [ -e "$j" ] || die "$LIB_DIR 下没有 jar —— Kafka 连接器缺失，请先下载"
    CP="$CP:$j"
done
say "编译期 classpath: flink-dist + $(ls -1 "$LIB_DIR"/*.jar | wc -l | tr -d ' ') 个连接器 jar"

# ---- 3. 编译 -----------------------------------------------------------------
rm -rf "$OUT_DIR"
mkdir -p "$OUT_DIR"
say "javac 编译中…"
# deprecation 警告保留输出：addSink 在 1.18 已标记废弃，但仍是当前唯一能接
# ProcessFunction 的终结方式，看到警告是正常的，不代表有 bug
javac --release 17 -encoding UTF-8 -nowarn -cp "$CP" -d "$OUT_DIR" \
    $(find "$SRC_DIR" -name '*.java') 2>&1 | sed 's/^/        /' || die "编译失败"

CLASS_COUNT="$(find "$OUT_DIR" -name '*.class' | wc -l | tr -d ' ')"
[ "$CLASS_COUNT" -gt 0 ] || die "编译产物为空"
say "编译完成，生成 ${CLASS_COUNT} 个 class"

# ---- 4. 打包 -----------------------------------------------------------------
mkdir -p "$(dirname "$JAR_PATH")"
rm -f "$JAR_PATH"
jar --create --file "$JAR_PATH" --main-class "$MAIN_CLASS" -C "$OUT_DIR" . \
    || die "打包失败"
say "打包完成：$JAR_PATH ($(du -h "$JAR_PATH" | cut -f1))"
say "下一步：./run_job.sh   或   docker exec $FLINK_CONTAINER flink run -d -c $MAIN_CLASS ..."
