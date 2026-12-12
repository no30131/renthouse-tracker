# Stage 1: build
FROM node:22-alpine AS builder

# 正式環境由 CI 傳入實際網址；沒傳時燒入 placeholder，啟動時由 docker-entrypoint.d/40-api-url.sh 換成 VITE_API_URL
ARG VITE_API_URL=__API_URL__
ENV VITE_API_URL=$VITE_API_URL

WORKDIR /app

# 先裝依賴（利用 layer cache）
COPY package.json yarn.lock ./
RUN yarn install --frozen-lockfile

# 複製原始碼並 build
COPY . .
RUN yarn build

# Stage 2: serve
# unprivileged 版以 uid 101 執行、聽 8080、pid 與暫存檔都放 /tmp，容器可以設成唯讀
FROM nginxinc/nginx-unprivileged:stable-alpine

COPY nginx.conf /etc/nginx/conf.d/default.conf
COPY --chmod=755 docker-entrypoint.d/40-api-url.sh /docker-entrypoint.d/40-api-url.sh
# 本機以 placeholder 建置時，啟動腳本要能改寫 js，所以檔案交給 nginx 使用者（uid 101）
COPY --from=builder --chown=101:101 /app/dist /usr/share/nginx/html

EXPOSE 8080
