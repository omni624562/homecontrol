#!/bin/bash
# 每 10 分鐘檢查路由器（RT-BE92U）的 OpenVPN 伺服器有沒有在跑；沒在跑就重新啟動，並用 LINE 通知。
# 起因：外網（PPPoE）重新撥號時，路由器偶爾會略過啟動 VPN（syslog：「skip the event: start_vpnserverN」），
# 人在外面就連不回家。要啟動哪幾個伺服器照路由器自己的設定（nvram vpn_serverx_start）。
# 在樹莓派主機上以 nan 執行，用 plughub 讀路由器的同一把金鑰，由 router-vpn-watchdog.timer 觸發。
# DRY_RUN=1 只檢查、印出結果，不重啟也不送通知。
set -uo pipefail
HOST=${ROUTER_HOST:-10.0.2.1}
PORT=${ROUTER_PORT:-2222}
KEY=${ROUTER_KEY:-$HOME/.ssh/homehub_router}
STATE=${XDG_STATE_HOME:-$HOME/.local/state}/router-vpn-watchdog
mkdir -p "$(dirname "$STATE")"

r() {
  timeout 90 ssh -T -i "$KEY" -p "$PORT" -o BatchMode=yes -o IdentitiesOnly=yes -o ConnectTimeout=10 \
    -o StrictHostKeyChecking=accept-new "nan@$HOST" "$1"
}

notify() {  # 用 plughub 的 LINE 通知（跟儀表板同一組權杖）
  [ -n "${DRY_RUN:-}" ] && { echo "[DRY_RUN] $1｜$2"; return 0; }
  docker exec -i plughub python - "$1" "$2" <<'PY'
import sys
from pathlib import Path
from plughub.notify import Notifier
Notifier(Path("/data/secrets.json")).send_sync(sys.argv[1], sys.argv[2], "default")
PY
}

# 路由器設定要開的伺服器編號裡，哪些現在沒在跑（連不上路由器就安靜結束，下次再試）
down() {
  r 'for u in $(nvram get vpn_serverx_start | tr "," " "); do
       ps | grep -q "[/]etc/openvpn/vpnserver$u " || echo $u
     done'
}

missing=$(down) || { echo "連不上路由器，下次再試"; exit 0; }
missing=$(echo $missing)
if [ -z "$missing" ]; then
  echo "VPN 伺服器都在跑"
  [ -f "$STATE" ] && { notify "路由器 VPN 已恢復" "VPN 伺服器又正常在跑了。"; rm -f "$STATE"; }
  exit 0
fi

# 剛重新撥號時路由器可能正在自己啟動，等一分鐘再確認一次，避免跟它搶
sleep "${GRACE:-60}"
missing=$(down) || exit 0
missing=$(echo $missing)
[ -z "$missing" ] && { echo "路由器自己啟動好了"; exit 0; }

if [ -n "${DRY_RUN:-}" ]; then echo "[DRY_RUN] 沒在跑：$missing（不重啟）"; exit 0; fi

for u in $missing; do r "service start_vpnserver$u >/dev/null 2>&1"; sleep 15; done
still=$(down) || still="$missing"
still=$(echo $still)

if [ -z "$still" ]; then
  notify "路由器 VPN 自動重啟" "VPN 伺服器 $missing 沒在跑（可能是外網重新撥號後沒啟動），已經自動重新啟動，現在正常。"
  rm -f "$STATE"
  echo "已重啟：$missing"
else
  # 重啟失敗只通知一次，恢復後會再通知
  [ -f "$STATE" ] || notify "路由器 VPN 啟動失敗" "VPN 伺服器 $still 沒在跑，自動重新啟動也沒成功，人在外面會連不回家。請到路由器管理頁 → VPN 檢查。"
  echo "$still" > "$STATE"
  echo "重啟失敗：$still"
  exit 1
fi
