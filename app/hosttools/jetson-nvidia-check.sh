#!/bin/bash
# 每月檢查 Jetson 有沒有新的 NVIDIA（L4T / JetPack）更新，有的話用 LINE 通知。
# 在樹莓派主機上以 nan 執行（用 nan 的 SSH 金鑰連 Jetson），由 jetson-nvidia-check.timer 觸發。
# 同一個版本只通知一次；記錄在 ~/.local/state/jetson-nvidia-check。
set -uo pipefail
HOST=${JETSON_HOST:-jetson}
REPO=https://repo.download.nvidia.com/jetson
STATE=${XDG_STATE_HOME:-$HOME/.local/state}/jetson-nvidia-check
mkdir -p "$(dirname "$STATE")"

notify() {  # 用 plughub 的 LINE 通知（跟儀表板同一組權杖）；DRY_RUN=1 只印不送
  [ -n "${DRY_RUN:-}" ] && { echo "[DRY_RUN] $1｜$2"; return 0; }
  docker exec -i plughub python - "$1" "$2" <<'PY'
import sys
from pathlib import Path
from plughub.notify import Notifier
Notifier(Path("/data/secrets.json")).send_sync(sys.argv[1], sys.argv[2], "default")
PY
}

# 1. Jetson 上目前裝的版本、訂的是哪條線、同一條線有沒有更新（apt 清單每天自動更新）
info=$(timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "$HOST" '
  dpkg-query -W -f="\${Version}\n" nvidia-l4t-core
  grep -hoE "jetson/t234 r[0-9]+\.[0-9]+" /etc/apt/sources.list.d/nvidia-l4t-apt-source.list | head -1 | cut -d" " -f2
  apt list --upgradable 2>/dev/null | grep -cE "^nvidia-l4t-"; true') || info=""
if [ -z "$info" ]; then
  key="unreachable-$(date +%Y%m)"
  [ "$(cat "$STATE" 2>/dev/null)" = "$key" ] || { notify "Jetson 檢查失敗" "每月的 NVIDIA 更新檢查連不上 Jetson（$HOST），請確認它有開機。"; echo "$key" > "$STATE"; }
  exit 1
fi
installed=$(sed -n 1p <<<"$info" | cut -d- -f1)
branch=$(sed -n 2p <<<"$info")
same=$(sed -n 3p <<<"$info")
major=${branch#r}; major=${major%%.*}; minor=${branch#*.}

# 2. NVIDIA 有沒有出新的一條線（例如 r36.4 → r36.5），而且裡面有 Orin（t234）用的 L4T
newer=""
for b in r$major.$((minor+1)) r$major.$((minor+2)) r$major.$((minor+3)) \
         r$((major+1)).{0..5} r$((major+2)).{0..5}; do
  v=$(curl -sf --max-time 20 "$REPO/t234/dists/$b/main/binary-arm64/Packages" |
      awk '/^Package: nvidia-l4t-core$/{f=1} f&&/^Version:/{print $2; exit}')
  [ -n "$v" ] && newer="$b ${v%%-*}"
done

msg=""
[ "$same" -gt 0 ] && msg+="• 目前這條線（$branch）有 $same 個 NVIDIA 套件可以更新：sudo apt update && sudo apt upgrade，裝完重開機。"$'\n'
if [ -n "$newer" ]; then
  nb=${newer% *}; nmajor=${nb#r}; nmajor=${nmajor%%.*}
  if [ "$nmajor" = "$major" ]; then how="同一個大版本，通常改 apt 來源就能升級，不用刷機；先看 NVIDIA 的升級說明。"
  else how="這是新的大版本（JetPack 換代），通常要重新刷機。"; fi
  msg+="• NVIDIA 出了新的版本線 $nb（L4T ${newer#* }），Jetson 還在 $branch。$how"$'\n'
fi
key="$installed|$same|$newer"
if [ -z "$msg" ]; then echo "沒有新版（L4T $installed，$branch）"; exit 0; fi
if [ "$(cat "$STATE" 2>/dev/null)" = "$key" ]; then echo "跟上次一樣，不重複通知：$key"; exit 0; fi
notify "Jetson 有新的 NVIDIA 更新" "目前 L4T $installed（$branch）"$'\n'"$msg" && echo "$key" > "$STATE"
echo "$msg"
