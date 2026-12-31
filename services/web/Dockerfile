# 构建上下文为项目根目录（见 docker-compose.full.yml）
FROM node:20-alpine

WORKDIR /app

# 依赖层单独缓存
COPY services/web/package.json ./
# npm 源可覆盖。默认走官方源；国内构建慢时用
#   docker compose build --build-arg NPM_REGISTRY=https://registry.npmmirror.com web
ARG NPM_REGISTRY=https://registry.npmjs.org
RUN npm install --no-audit --no-fund --registry=$NPM_REGISTRY

COPY services/web/ ./

# 构建期可选注入 API 基址；**默认留空**。
# 空值 = 前端用同源相对路径，由 vite dev server 代理转发到 data-svc /
# compliance-svc（见 vite.config.js）。这样彻底避开两个坑：
#   1. 跨源——页面与接口不同源会触发 CORS；
#   2. IPv6——macOS 上 localhost 先解析 ::1，容器发布端口常只监听 IPv4，
#      浏览器 fetch 直接抛 TypeError: Failed to fetch。
# 之前这里默认 http://localhost:8001，等于把坑固化进镜像，必须留空。
ARG VITE_API_BASE=
ENV VITE_API_BASE=$VITE_API_BASE

EXPOSE 5173

HEALTHCHECK --interval=15s --timeout=5s --retries=6 \
  CMD wget -qO- --timeout=4 http://127.0.0.1:5173 >/dev/null || exit 1

CMD ["npm", "run", "dev"]
