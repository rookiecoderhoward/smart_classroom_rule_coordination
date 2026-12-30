#!/bin/sh
# 啟動本專案專用的 Node-RED (獨立的 userDir，不會動到你原本 ~/.node-red 的 flow)
. "$(dirname "$0")/env.sh"
command -v node-red >/dev/null 2>&1 || { echo "找不到 node-red，請先安裝：sudo npm install -g --unsafe-perm node-red"; exit 1; }
# 沒有 token 就自動產生並寫入 config/config.json (已經有就沿用)
APP_TOKEN="$($PY -c "import sys; sys.path.insert(0,'ipe'); sys.path.insert(0,'setup'); import setup_cse; print(setup_cse.ensure_token())")"
[ -n "$APP_TOKEN" ] || { echo "無法取得控制 token，請檢查 config/config.json 格式"; exit 1; }
export APP_TOKEN
echo "=============================================="
echo " 控制 Token (網頁與 App 都要填): $APP_TOKEN"
echo " 儀表板: http://127.0.0.1:1880/dashboard"
echo " Node-RED 編輯器: http://127.0.0.1:1880  (帳號 admin，密碼 = 上面的 Token)"
echo "=============================================="
exec node-red -u "$ROOT/.nodered" -s "$ROOT/node-red/settings.js" -p 1880 "$ROOT/node-red/flows.json"
