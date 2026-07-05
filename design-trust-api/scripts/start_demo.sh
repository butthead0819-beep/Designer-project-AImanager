#!/usr/bin/env bash
# 設計誠信 Design Trust — 開機/重開後一鍵把整套公開 demo 拉回來。
#
# 做的事：
#   1. 啟動 Colima + 資料庫(Postgres/Redis)
#   2. 確保四個 launchd 服務載入，並重啟 API + API 通道(取得新公開網址)
#   3. 用新的 API 公開網址重新 build 前台，再重啟前台 + 前台通道
#   4. 印出新的公開網址，以及要貼到 Line console 的 webhook URL
#
# 用法： bash "design-trust-api/scripts/start_demo.sh"
# 注意：臨時通道網址每次都會換新，跑完記得把新的 webhook URL 貼回 Line console。

set -uo pipefail

ROOT="/Users/jackhuang/Code/Interior design framework"
API_DIR="$ROOT/design-trust-api"
WEB_DIR="$ROOT/design-trust-web"
LOGDIR="$HOME/Library/Logs/DesignTrust"
API_URL_FILE="$LOGDIR/tunnel_url.txt"
WEB_URL_FILE="$LOGDIR/web_tunnel_url.txt"
UID_NUM="$(id -u)"
export PATH="/opt/homebrew/bin:/Users/jackhuang/.nvm/versions/node/v22.22.1/bin:/usr/local/bin:/usr/bin:/bin"

say() { printf "\n\033[1m== %s ==\033[0m\n" "$*"; }
mkdir -p "$LOGDIR"

ensure_loaded() {
  launchctl list | grep -q "$1" || launchctl load "$HOME/Library/LaunchAgents/$1.plist"
}
# 重啟服務並等通道 URL 檔變新；$1=service $2=urlfile
restart_tunnel() {
  local svc="$1" file="$2" old new
  old="$(cat "$file" 2>/dev/null || true)"
  ensure_loaded "$svc"
  launchctl kickstart -k "gui/$UID_NUM/$svc" 2>/dev/null || true
  for _ in $(seq 1 40); do
    new="$(cat "$file" 2>/dev/null || true)"
    [ -n "$new" ] && [ "$new" != "$old" ] && { echo "$new"; return 0; }
    sleep 1
  done
  cat "$file" 2>/dev/null || true
}

say "1/5 啟動 Colima"
colima status >/dev/null 2>&1 || colima start --cpu 2 --memory 4 --disk 20
docker context use colima >/dev/null 2>&1 || true

say "2/5 啟動資料庫"
( cd "$ROOT" && docker compose up -d )
for _ in $(seq 1 40); do
  docker exec design-trust-postgres pg_isready -U design_trust >/dev/null 2>&1 && break
  sleep 1
done

say "3/5 啟動後端 + API 通道"
ensure_loaded com.designtrust.api
launchctl kickstart -k "gui/$UID_NUM/com.designtrust.api" 2>/dev/null || true
for _ in $(seq 1 40); do curl -sf http://localhost:8000/health >/dev/null 2>&1 && break; sleep 1; done
API_PUB="$(restart_tunnel com.designtrust.cloudflared "$API_URL_FILE")"
echo "API 公開網址：$API_PUB"

say "4/5 重新 build 前台(指向新 API 網址)"
python3 - "$WEB_DIR/.env.local" "$API_PUB" <<'PY'
import sys, pathlib
path, url = sys.argv[1], sys.argv[2]
p = pathlib.Path(path)
lines = p.read_text().splitlines() if p.exists() else []
out, found = [], False
for l in lines:
    if l.startswith("NEXT_PUBLIC_API_URL="):
        out.append("NEXT_PUBLIC_API_URL=" + url); found = True
    else:
        out.append(l)
if not found:
    out.append("NEXT_PUBLIC_API_URL=" + url)
p.write_text("\n".join(out) + "\n")
print("set NEXT_PUBLIC_API_URL =", url)
PY
( cd "$WEB_DIR" && NEXT_TELEMETRY_DISABLED=1 npm run build )

say "5/5 啟動前台 + 前台通道"
ensure_loaded com.designtrust.web
launchctl kickstart -k "gui/$UID_NUM/com.designtrust.web" 2>/dev/null || true
for _ in $(seq 1 40); do curl -sf http://localhost:3000 >/dev/null 2>&1 && break; sleep 1; done
WEB_PUB="$(restart_tunnel com.designtrust.web-tunnel "$WEB_URL_FILE")"

TOKEN="$(curl -s http://localhost:8000/api/projects | python3 -c 'import sys,json;d=json.load(sys.stdin);print(d[0]["line_track_token"] if d else "")' 2>/dev/null || true)"

cat <<EOF

============================================================
✅ 全部就緒。公開網址(這次的新網址):

  前台首頁:    $WEB_PUB
  業主追蹤頁:  $WEB_PUB/track/$TOKEN
  後台案場:    $WEB_PUB/admin/projects
  後台作品集:  $WEB_PUB/admin/cases

⚠️ 要貼回 Line console(Messaging API 分頁 → Webhook URL)的是:
  $API_PUB/webhook/line
  貼完按 Verify、確認 Use webhook 開著。
============================================================
EOF
