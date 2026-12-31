# 构建上下文为项目根目录（见 docker-compose.full.yml）
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

# 依赖层单独缓存，改代码不触发重装
COPY services/data-svc/requirements.txt /tmp/requirements.txt
# pip 源可覆盖。默认走官方源；国内构建慢时用
#   docker compose build --build-arg PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ data-svc
# 换成镜像。ARG 的值在 RUN 里就是环境变量，pip 会直接读 PIP_INDEX_URL。
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN pip install --no-cache-dir -r /tmp/requirements.txt
# 研报上传用。从已构建的采集容器复制，避免这次构建再访问包索引。
COPY --from=fintech-regime-ingestion-worker /usr/local/lib/python3.11/site-packages/minio /usr/local/lib/python3.11/site-packages/minio
COPY --from=fintech-regime-ingestion-worker /usr/local/lib/python3.11/site-packages/argon2 /usr/local/lib/python3.11/site-packages/argon2
COPY --from=fintech-regime-ingestion-worker /usr/local/lib/python3.11/site-packages/_argon2_cffi_bindings /usr/local/lib/python3.11/site-packages/_argon2_cffi_bindings
COPY --from=fintech-regime-ingestion-worker /usr/local/lib/python3.11/site-packages/Crypto /usr/local/lib/python3.11/site-packages/Crypto

# 共享领域层：时点正确性 / 合规引擎 / UDM
COPY packages/core /app/core
COPY configs/crossasset_targets.json /app/configs/crossasset_targets.json
COPY configs/mcp_servers.json.example /app/configs/mcp_servers.json.example
ENV CROSSASSET_TARGETS_CONFIG=/app/configs/crossasset_targets.json
ENV REGIME_REPO_ROOT=/app

COPY services/data-svc/service /app/service

# 非 root 运行（赛题淘汰红线之一）
RUN useradd -r -u 10001 appuser && chown -R appuser /app
USER appuser

EXPOSE 8001
HEALTHCHECK --interval=15s --timeout=5s --retries=6 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8001/health',timeout=4).status==200 else 1)"

CMD ["uvicorn", "service.app:app", "--host", "0.0.0.0", "--port", "8001", "--workers", "1"]
