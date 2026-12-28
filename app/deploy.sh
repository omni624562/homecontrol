#!/bin/sh
# 更新並重新啟動家庭中控：git pull 之後執行 ./deploy.sh
# 和 docker compose up -d --build 一樣，另外把版本號（git describe）帶進映像，設定頁會顯示
set -e
cd "$(dirname "$0")"
PLUGHUB_VERSION=$(git describe --tags --always --dirty 2>/dev/null || echo dev)
export PLUGHUB_VERSION
echo "版本：$PLUGHUB_VERSION"
# 資安中心放金鑰的資料夾：要先自己建（讓 docker 建會變成 root 的，資安中心寫不進去）
mkdir -p seckey && chmod 700 seckey
# 叫 Jetson 重新開機用的金鑰：沒有就先做一把（沒有檔案的話 docker 會建成資料夾）。Jetson 還不認得它之前，這把金鑰什麼都做不了
[ -f "$HOME/.ssh/homehub_jetson" ] || ssh-keygen -q -t ed25519 -N "" -C homehub-jetson-reboot -f "$HOME/.ssh/homehub_jetson"
docker compose up -d --build "$@"
# 每次建置都會留下舊的映像和建置快取，不清的話幾十次之後硬碟就滿了（2026-11-29 塞滿過 48 GB）
docker image prune -f >/dev/null 2>&1 || true
docker builder prune -f --filter until=48h >/dev/null 2>&1 || true
