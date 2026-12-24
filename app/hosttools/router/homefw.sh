#!/bin/sh
# 家裡的路由器防火牆（App 管理，裝在 /jffs/scripts/homefw.sh，firewall-start 會叫它；App 更新清單後也會叫它）
#   1. App 的埠（轉送到樹莓派）只讓台灣的 IP 連：hc_tw（APNIC 登記在台灣的位址，App 每週更新）
#   2. 封鎖清單：hc_block（Spamhaus DROP、blocklist.de、IPsum、掉進陷阱帶著攻擊的 IP）：進來、出去都擋
#      家裡的裝置想連出去被擋：記一行「HC_OUT」到系統紀錄（每分鐘最多 6 行），App 讀了馬上通知是哪一台
#   3. Jetson 只能往外連 80/443/22（挖礦、後門常用的其他埠都不行）；DNS 由 DNS Director 導到樹莓派
#      被擋的記一行「HC_JET」
#   4. 敲門紀錄：外面每個新連線記進記憶體的 hc_knock（來源 IP、協定和埠、封包數；24 小時沒再來就消失），App 每 30 分鐘讀
#      不寫系統紀錄（快閃記憶體），只在記憶體裡
#   5. 誘餌（樹莓派的 DECOY 埠，外面的 22／23／8080 轉過去）不套封鎖清單：要讓已知的攻擊者也進得去，才收集得到
#   6. 在家裡打開「家裡的網址:SECPORT」（資安中心）：轉到樹莓派。只限從家裡和 VPN 進來的；外面照樣連不到
#      外網重連時路由器會重建轉送規則，所以 nat-start 也會叫這支（homefw.sh nat，只做這一項）
# 設定在 /jffs/homefw/conf；清單在 /jffs/homefw/tw.txt、block.txt。清單是空的那一項就不開（避免把家人擋在外面）。
# 關掉：touch /jffs/homefw/off 再跑一次這支（或 rm /jffs/scripts/homefw.sh 後 service restart_firewall）
D=/jffs/homefw
[ -f $D/conf ] && . $D/conf
WAN=${WAN:-$(nvram get wan0_pppoe_ifname)}
[ -n "$WAN" ] || WAN=$(nvram get wan0_ifname)

NATIF="br0 tun2+"  # 家裡、連進家裡 VPN 伺服器的（tun21、tun22）；外面是 $WAN，永遠不在這裡
nat() {
  for i in $NATIF; do iptables -t nat -D PREROUTING -i "$i" -j HC_NAT 2>/dev/null; done
  iptables -t nat -F HC_NAT 2>/dev/null; iptables -t nat -X HC_NAT 2>/dev/null
  [ -f $D/off ] && return
  ip=$(nvram get wan0_ipaddr)
  case "$ip" in ""|0.0.0.0) return;; esac
  [ -n "$PI" ] && [ -n "$SECPORT" ] || return
  iptables -t nat -N HC_NAT
  iptables -t nat -A HC_NAT -d "$ip" -p tcp --dport "$SECPORT" -j DNAT --to-destination "$PI:$SECPORT"
  for i in $NATIF; do iptables -t nat -I PREROUTING 1 -i "$i" -j HC_NAT; done
}
nat
[ "$1" = nat ] && exit 0

load() {  # load 集合名稱 檔案：換成新的內容（先建好再對調，中間不會空掉）
  ipset -! create "$1" hash:net maxelem 65536 2>/dev/null
  ipset -! create "$1.new" hash:net maxelem 65536 2>/dev/null
  ipset flush "$1.new"
  [ -f "$2" ] && sed -n "s/^\([0-9][0-9.\/]*\)$/add $1.new \1/p" "$2" | ipset -! restore
  ipset swap "$1.new" "$1"
  ipset destroy "$1.new"
}

iptables -D FORWARD -j HC_FWD 2>/dev/null
iptables -D INPUT -j HC_IN 2>/dev/null
iptables -F HC_FWD 2>/dev/null; iptables -X HC_FWD 2>/dev/null
iptables -F HC_IN 2>/dev/null; iptables -X HC_IN 2>/dev/null
iptables -F HC_JET 2>/dev/null; iptables -X HC_JET 2>/dev/null
iptables -F HC_OUT 2>/dev/null; iptables -X HC_OUT 2>/dev/null
[ -f $D/off ] && { logger -t homefw "off"; exit 0; }

ipset -! create hc_knock hash:ip,port timeout 86400 counters maxelem 65536 2>/dev/null
load hc_tw $D/tw.txt
load hc_block $D/block.txt
ntw=$(grep -c "^[0-9]" $D/tw.txt 2>/dev/null || echo 0)
nbl=$(grep -c "^[0-9]" $D/block.txt 2>/dev/null || echo 0)

iptables -N HC_FWD
iptables -A HC_FWD -m state --state RELATED,ESTABLISHED -j RETURN
iptables -A HC_FWD -i "$WAN" -m set --match-set hc_knock src,dst
iptables -A HC_FWD -i "$WAN" -j SET --add-set hc_knock src,dst --exist
if [ -n "$PI" ] && [ -n "$DECOY" ]; then
  iptables -A HC_FWD -i "$WAN" -d "$PI" -p tcp -m multiport --dports "$DECOY" -j RETURN
fi
if [ "$nbl" -gt 0 ]; then
  iptables -N HC_OUT
  iptables -A HC_OUT -m limit --limit 6/min --limit-burst 6 -j LOG --log-prefix "HC_OUT " --log-level 4
  iptables -A HC_OUT -j DROP
  iptables -A HC_FWD -i "$WAN" -m set --match-set hc_block src -j DROP
  iptables -A HC_FWD -o "$WAN" -m set --match-set hc_block dst -j HC_OUT
fi
if [ "$ntw" -ge 300 ] && [ -n "$PI" ] && [ -n "$PIPORT" ]; then
  iptables -A HC_FWD -i "$WAN" -d "$PI" -p tcp --dport "$PIPORT" -m set ! --match-set hc_tw src -j DROP
fi
if [ -n "$JET_MACS" ]; then
  iptables -N HC_JET
  iptables -A HC_JET -p tcp -m multiport --dports 80,443,22 -j RETURN
  iptables -A HC_JET -m limit --limit 6/min --limit-burst 6 -j LOG --log-prefix "HC_JET " --log-level 4
  iptables -A HC_JET -j DROP
  for m in $JET_MACS; do iptables -A HC_FWD -i br0 -o "$WAN" -m mac --mac-source "$m" -j HC_JET; done
fi
iptables -I FORWARD 1 -j HC_FWD

iptables -N HC_IN
iptables -A HC_IN -m state --state RELATED,ESTABLISHED -j RETURN
iptables -A HC_IN -i "$WAN" -m set --match-set hc_knock src,dst
iptables -A HC_IN -i "$WAN" -j SET --add-set hc_knock src,dst --exist
[ "$nbl" -gt 0 ] && iptables -A HC_IN -i "$WAN" -m set --match-set hc_block src -j DROP
iptables -I INPUT 1 -j HC_IN
logger -t homefw "on: tw=$ntw block=$nbl jetson=$(echo $JET_MACS | wc -w) wan=$WAN"
