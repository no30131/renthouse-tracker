#!/bin/sh
# 本機 docker-compose 用：image 以 __API_URL__ 佔位建置時，啟動時換成 VITE_API_URL。
# 正式環境的 image 在 CI 就把網址寫進去，找不到佔位字串就什麼都不寫，容器可以維持唯讀。
set -eu

files="$(grep -rl __API_URL__ /usr/share/nginx/html || true)"
[ -z "$files" ] && exit 0

echo "$files" | xargs sed -i "s|__API_URL__|${VITE_API_URL:-http://localhost:8000}|g"
