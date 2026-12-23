#!/bin/sh
# 這個容器直接接在家裡網路上，樹莓派的防火牆管不到它，所以在它自己裡面擋：只能回應別人，不能自己連出去。
# 規則沒設成功就不啟動。設好之後丟掉所有權限（換成 nobody），程式就算被攻破也改不回來。
set -e
nft -f - <<'NFT'
table inet lure {
  chain out {
    type filter hook output priority 0; policy drop;
    oif lo accept
    ct state established,related accept
  }
}
NFT
nft list table inet lure | grep -q "policy drop"
exec setpriv --reuid 65534 --regid 65534 --clear-groups --inh-caps=-all --ambient-caps=-all --bounding-set=-all --no-new-privs python -W ignore -u /lure.py
