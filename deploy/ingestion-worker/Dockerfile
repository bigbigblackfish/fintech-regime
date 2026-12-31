# 基础镜像选型实录：原为 docker:27-cli（Alpine/musl），但 pandas/numpy 在
# Alpine 上无匹配 wheel 会走源码编译，pip 以 exit 2 失败（2026-10-08 实测）。
# 改用 glibc 系的 python:3.11-slim（全部依赖有 manylinux wheel）。
# docker CLI 从本地已有的 docker:27-cli 镜像里 COPY（静态二进制，glibc 可跑）——
# download.docker.com 在构建网络里 TLS 握手失败（2026-10-09 实测），不走外网下载。
FROM docker:27-cli AS dockercli
FROM python:3.11-slim
# apt 源可覆盖（构建网络访问 deb.debian.org 慢/不通时用，与下方 PIP_INDEX_URL 同一模式）。
# 用法：docker compose build --build-arg DEBIAN_MIRROR=https://mirrors.tuna.tsinghua.edu.cn ingestion-worker
# （阿里云 mirrors.aliyun.com 等国内 Debian 镜像同理）。trixie 的 main 与 security
# 套件都挂在 deb.debian.org 域名下（/debian 与 /debian-security），
# 替换域名前缀即全覆盖。留空 = 走默认官方源。
ARG DEBIAN_MIRROR=
RUN if [ -n "$DEBIAN_MIRROR" ]; then \
        sed -i "s|http://deb.debian.org|${DEBIAN_MIRROR}|g" /etc/apt/sources.list.d/debian.sources; \
    fi \
    && apt-get update \
    && apt-get install -y --no-install-recommends bash curl ca-certificates \
    && rm -rf /var/lib/apt/lists/*
COPY --from=dockercli /usr/local/bin/docker /usr/local/bin/docker
RUN docker --version
WORKDIR /workspace
COPY packages/core /workspace/packages/core
COPY deploy/seed/realdata /workspace/deploy/seed/realdata
# 备链路（BACKUP_DAILY pipeline 由 backup_runner 七步编排执行）
COPY deploy/seed/backup /workspace/deploy/seed/backup
COPY configs/crossasset_targets.json /workspace/configs/crossasset_targets.json
COPY configs/macro_targets.json /workspace/configs/macro_targets.json
COPY configs/backup_watchlist.json /workspace/configs/backup_watchlist.json
# 备链影子表 DDL（脚本运行时按仓库相对路径读取，幂等 IF NOT EXISTS）
COPY deploy/mysql/init/11_backup_shadow_tables.sql /workspace/deploy/mysql/init/11_backup_shadow_tables.sql
COPY deploy/clickhouse/10_backup_tables.sql /workspace/deploy/clickhouse/10_backup_tables.sql
COPY deploy/seed/realdata/requirements-mcp.txt /tmp/requirements-mcp.txt
# minio：备链研报步骤（collect_backup_reports）用它上传 PDF 到 MinIO。
# pip 源可覆盖。默认走官方源；国内构建慢时用
#   docker compose build --build-arg PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ ingestion-worker
# 换成镜像。ARG 的值在 RUN 里就是环境变量，pip 会直接读 PIP_INDEX_URL。
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN pip3 install --no-cache-dir pymysql pandas numpy scikit-learn hmmlearn minio ruptures \
    && pip3 install --no-cache-dir -r /tmp/requirements-mcp.txt
ENV PYTHONPATH=/workspace/packages:/workspace/packages/core:/workspace/deploy/seed/realdata
ENV REGIME_REPO_ROOT=/workspace
ENV INGESTION_TZ=Asia/Shanghai
CMD ["python3", "deploy/seed/realdata/ingestion_runner.py", "--daemon", "--interval", "60"]
