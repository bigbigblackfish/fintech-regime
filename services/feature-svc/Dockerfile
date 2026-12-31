# 构建上下文为项目根目录（见 docker-compose.full.yml）
FROM python:3.11-slim

ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1
WORKDIR /app

# 依赖层单独缓存，改代码不触发重装
COPY services/feature-svc/requirements.txt /tmp/requirements.txt
# pip 源可覆盖。默认走官方源；国内构建慢时用
#   docker compose build --build-arg PIP_INDEX_URL=https://mirrors.aliyun.com/pypi/simple/ feature-svc
# 换成镜像。ARG 的值在 RUN 里就是环境变量，pip 会直接读 PIP_INDEX_URL。
ARG PIP_INDEX_URL=https://pypi.org/simple
RUN pip install --no-cache-dir -r /tmp/requirements.txt

# 共享领域层：时点正确性 / 合规引擎 / UDM
COPY packages/core /app/core

COPY services/feature-svc/service /app/service

# 单元测试随镜像一起带进来，便于在评审现场直接执行
# （docker exec feature-svc python -m pytest /app/tests -q）
COPY tests /app/tests

# 非 root 运行（赛题淘汰红线之一）
RUN useradd -r -u 10001 appuser && chown -R appuser /app
USER appuser

EXPOSE 8002
HEALTHCHECK --interval=15s --timeout=5s --retries=6 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8002/health',timeout=4).status==200 else 1)"

CMD ["uvicorn", "service.app:app", "--host", "0.0.0.0", "--port", "8002", "--workers", "1"]
