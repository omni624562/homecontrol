#!/bin/sh
# 預告等一下樹莓派上會有的變動，安全巡查到時候會標「預告過」、不當成可疑（紀錄照留）。
#   hosttools/expect.sh port 4173 "Claude 開預覽看畫面" [幾分鐘，預設 15]
#   hosttools/expect.sh self "" "PR #286 改了 hoststatus.py"
# 只能預告：只開在本機的埠、檢查程式 hoststatus.py 更新。其他的（金鑰、帳號、sudo、排程、服務、對外的埠）不能預告。
[ $# -ge 3 ] || { sed -n 2,5p "$0"; exit 2; }
exec curl -sk -X POST -H 'content-type: application/json' https://127.0.0.1:8443/api/secwatch/expect \
  --data "$(python3 -c 'import json,sys; print(json.dumps({"what": sys.argv[1], "value": sys.argv[2], "why": sys.argv[3], "minutes": int(sys.argv[4]) if len(sys.argv) > 4 else 15}))' "$@")"
