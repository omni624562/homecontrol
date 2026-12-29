"""網路監測：家裡網路和主機的健康、設定有沒有被改回去、外網品質、AdGuard 每台裝置的查詢量。

三層：
1. 健康：外網、VPN、AdGuard、防火牆、SSH、磁碟和溫度、憑證、有沒有失敗的服務（樹莓派和 Jetson）
2. 設定被改回去：安全設定有固定的「應該長這樣」（UPnP 關、WPS 關、只能用金鑰登入…）；
   其他設定（連接埠轉送、VPN 伺服器、DHCP 給的 DNS、防火牆規則…）第一次看到時記下來當基準，之後不一樣就提醒，
   使用者按「這是我改的」就換成新的基準
3. 品質：每分鐘量一次外網和路由器的連線時間、每週在路由器上測一次速度、AdGuard 每台裝置每天查了幾次

全部只讀：不改路由器、不改主機設定。資料只留在樹莓派上（/data/netwatch.json）。
樹莓派和 Jetson 的資料來自主機上的 hosttools/hoststatus.py（root 跑，每 5 分鐘寫 /data/hoststatus.json）。

判斷用的函式都是純函式（好測試）；NetWatch 只負責排程、存檔、通知。
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import os
import random
import logging
import re
import socket
import statistics
import struct
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .hub import Hub

_LOGGER = logging.getLogger(__name__)

GATEWAY = ("10.0.2.1", 53)
WAN_TARGETS = (("168.95.1.1", 53), ("1.1.1.1", 443), ("8.8.8.8", 443))
ADGUARD = ("10.0.2.77", 53)
CHECK_EVERY = 300  # 秒：健康和設定檢查
ROUTER_EVERY = 600  # 秒：讀路由器設定
LAT_BUCKET = 300  # 秒：連線時間每 5 分鐘存一筆
LAT_KEEP = 30 * 86400
SPEED_WEEKDAY = 2  # 每週三
SPEED_HOUR = 4  # 凌晨 4 點多測速（大家都在睡，不影響使用）
SPEED_KEEP = 52
AG_KEEP_DAYS = 21
HOST_STALE = 20 * 60  # 主機檢查超過這麼久沒更新就算沒在跑
NOTIFY_AFTER = 2  # 連續幾次都不對才通知（避免一閃而過的誤報）
PROBE_GW = ("10.0.2.1", 53)  # 每分鐘送幾個 DNS 小封包（UDP，掉了不會重送，才量得出掉包）
PROBE_WAN = (("168.95.1.1", 53), ("1.1.1.1", 53))
PROBE_N = 5
PROBE_GAP = 0.2  # 秒
PROBE_TIMEOUT = 1.0  # 秒：超過就算掉了
QUALITY_WINDOW = 900  # 秒：看最近 15 分鐘
LOSS_WARN, LOSS_BAD = 0.02, 0.05  # 掉包比例
DELAY_WARN, DELAY_BAD = 60.0, 150.0  # ms（平常 5 ms 上下）
JIT_WARN, JIT_BAD = 20.0, 50.0  # ms（平常 1～3 ms）
EXPOSE_URL = "https://internetdb.shodan.io/{ip}"  # Shodan 免費查詢：這個 IP 從網路上看得到哪些埠、已知漏洞（Shodan 本來就會掃每個 IP）
EXPOSE_EVERY = 7 * 86400
DHCP_WINDOW = 1800  # 秒：看最近半小時裝置跟路由器要位址幾次
DHCP_LOOP_MIN = 20  # 半小時要 20 次以上算一直重複要（正常連上一次就夠；2026-12-19 筆電的虛擬機是每 10 秒一次）

# 在路由器上讀的設定（BusyBox sh，只讀）
ROUTER_CMD = r"""
for k in upnp_enable wps_enable misc_http_x sshd_enable sshd_pass fw_enable_x vpn_serverx_start dhcp_dns1_x dhcp_dns2_x dnsfilter_enable_x dnsfilter_mode buildno extendno productid; do echo "$k=$(nvram get $k)"; done
echo "hapd_wps=$(grep -l '^wps_state=' /tmp/*hapd.conf 2>/dev/null | wc -l)"
echo "vpnrun=$(ps | grep '[/]etc/openvpn/vpnserver' | grep -oE 'vpnserver[0-9]+' | sed 's/vpnserver//' | sort -u | tr '\n' ',')"
echo "fwd=$(nvram get vts_enable_x) $(nvram get vts_rulelist)"
echo "wan_ip=$(nvram get wan0_ipaddr)"
echo "leases=$(awk '{printf "%s/%s,", $3, $2}' /var/lib/misc/dnsmasq.leases 2>/dev/null)"
echo "dhcp_disc=$(cat /tmp/syslog.log-1 /tmp/syslog.log 2>/dev/null | grep 'DHCPDISCOVER' | tail -n 600 | awk '{c[$1"_"$2"_"substr($3,1,5)"/"$NF]++} END{for(k in c) printf "%s/%d,", k, c[k]}')"
"""
SPEED_CMD = "cd /tmp && ookla -c http://www.speedtest.net/api/embed/vz0azjarf5enop8a/config -p no -f json 2>/dev/null"

GROUPS = {"wan": "外網與路由器", "pi": "樹莓派", "jetson": "Jetson", "quality": "網路品質"}


# ---------- 讀資料 ----------

def parse_kv(txt: str) -> dict[str, str]:
    out: dict[str, str] = {}
    for line in txt.splitlines():
        k, sep, v = line.partition("=")
        if sep and k.strip():
            out[k.strip()] = v.strip()
    return out


def parse_speed(txt: str) -> dict[str, Any] | None:
    """ookla -f json 的輸出 → {down, up（Mbps）, ping（ms）, loss, server}；沒有結果就 None。"""
    for line in reversed(txt.splitlines()):
        try:
            d = json.loads(line)
        except ValueError:
            continue
        if d.get("type") != "result":
            continue
        try:
            return {
                "down": round(d["download"]["bandwidth"] * 8 / 1e6),
                "up": round(d["upload"]["bandwidth"] * 8 / 1e6),
                "ping": round(float(d["ping"]["latency"]), 1),
                "loss": d.get("packetLoss"),
                "server": f"{d['server'].get('name', '')} {d['server'].get('location', '')}".strip(),
            }
        except (KeyError, TypeError, ValueError):
            return None
    return None


MAC_RE = re.compile(r"^[0-9a-f]{2}(:[0-9a-f]{2}){5}$")


def dhcp_loops(v: str | None, now: float) -> dict[str, int]:
    """路由器紀錄裡每台裝置最近半小時要了幾次位址（DHCPDISCOVER），只回一直重複要的。
    v：「Dec_19_08:56/b0:3c:dc:d9:c2:4a/6,」一分鐘一台一筆（ROUTER_CMD 的 dhcp_disc）。紀錄沒有年份：用今年，比現在晚一天以上就是去年。"""
    year = datetime.fromtimestamp(now).year
    counts: dict[str, int] = {}
    for item in (v or "").split(","):
        ts, _, rest = item.partition("/")
        mac, _, n = rest.partition("/")
        mac = mac.lower()
        if not MAC_RE.match(mac) or not n.isdigit():
            continue
        try:
            t = datetime.strptime(f"{year} {ts.replace('_', ' ')}", "%Y %b %d %H:%M").timestamp()
        except ValueError:
            continue
        if t > now + 86400:
            t = datetime.strptime(f"{year - 1} {ts.replace('_', ' ')}", "%Y %b %d %H:%M").timestamp()
        if 0 <= now - t <= DHCP_WINDOW:
            counts[mac] = counts.get(mac, 0) + int(n)
    return {m: n for m, n in counts.items() if n >= DHCP_LOOP_MIN}


def parse_exposure(data: dict[str, Any] | None) -> dict[str, Any]:
    """InternetDB 的回答 → {ports, vulns, hostnames}（查不到 = Shodan 沒看到任何開著的埠）。"""
    d = data or {}
    return {"ports": sorted(int(p) for p in d.get("ports") or []), "vulns": sorted(d.get("vulns") or [])[:20],
            "hostnames": sorted(d.get("hostnames") or [])[:5]}


def fetch_exposure(ip: str) -> dict[str, Any]:
    req = urllib.request.Request(EXPOSE_URL.format(ip=ip), headers={"User-Agent": "homehub-netwatch", "Accept": "application/json"})
    try:
        return parse_exposure(json.loads(urllib.request.urlopen(req, timeout=20).read()))
    except urllib.error.HTTPError as err:
        if err.code == 404:
            return parse_exposure(None)
        raise


def csv_set(v: str | None) -> list[str]:
    return sorted(x for x in (v or "").replace(" ", ",").split(",") if x)


# ---------- 判斷 ----------

def _md(day: str) -> str:
    """'2026-12-24' →「12/24」（畫面上不用寫年份）。"""
    try:
        d = date.fromisoformat(day)
    except ValueError:
        return day
    return f"{d.month}/{d.day}"


# 在提醒旁邊直接幫 Jetson 重新開機：樹莓派有一把只能做這一件事的金鑰（Jetson 的 authorized_keys 用 command= 綁死，見 hosttools/jetson-reboot-setup.sh）
JETSON_KEY = os.environ.get("PLUGHUB_JETSON_KEY", "/keys/jetson")
JETSON = os.environ.get("PLUGHUB_JETSON", "nan@10.0.2.99")
REBOOT_QUIET = 600  # 按了重新開機之後這麼久：Jetson 連不上是正常的，不通知
SETUP = "還沒設定好：在樹莓派上跑一次 ~/homecontrol/app/hosttools/jetson-reboot-setup.sh（會問一次 Jetson 的密碼），之後就能直接按。"


def _c(cid: str, group: str, label: str, status: str, detail: str, kind: str = "health", value: Any = None) -> dict[str, Any]:
    """一項檢查。status：ok／warn（注意）／bad（有問題）／drift（跟基準不一樣）／unknown（讀不到）。"""
    return {"id": cid, "group": group, "label": label, "status": status, "detail": detail, "kind": kind, "value": value}


def _level(v: float | None, warn: float, bad: float) -> str:
    if v is None:
        return "unknown"
    return "bad" if v >= bad else "warn" if v >= warn else "ok"


def evaluate(*, router: dict[str, str] | None, node: dict[str, str] | None, host: dict[str, Any] | None, now: float,
             wan_down: bool, adguard_dns: bool | None, certs: dict[str, float], speed: dict[str, Any] | None,
             baseline: dict[str, Any], ag_flags: list[dict[str, Any]], dhcp: list[dict[str, Any]] | None = None,
             quality: dict[str, Any] | None = None, exposure: dict[str, Any] | None = None) -> list[dict[str, Any]]:
    """把讀到的資料變成一項一項的檢查結果。baseline：設定的基準（第一次看到的值；沒有的會在 NetWatch 補上）。"""
    out: list[dict[str, Any]] = []
    add = out.append

    # ---- 外網與路由器 ----
    add(_c("wan", "wan", "外網", "bad" if wan_down else "ok", "連不到外面" if wan_down else "正常"))
    if router is None:
        add(_c("router", "wan", "讀路由器設定", "unknown", "連不上路由器，下次再試"))
    else:
        want = csv_set(router.get("vpn_serverx_start"))
        run = csv_set(router.get("vpnrun"))
        miss = [x for x in want if x not in run]
        add(_c("vpn", "wan", "VPN（在外面連回家）", "bad" if miss else "ok" if want else "warn",
               f"VPN 伺服器 {'、'.join(miss)} 沒在跑（看門狗會自動重啟）" if miss else "正常" if want else "沒有開 VPN 伺服器"))
        add(_c("upnp", "wan", "UPnP（裝置自己開門）", "ok" if router.get("upnp_enable") == "0" else "bad",
               "關著" if router.get("upnp_enable") == "0" else "被打開了：家裡的裝置可以自己在路由器上開連接埠"))
        wps = [n for n, r in (("主路由器", router), ("節點", node)) if r and (r.get("wps_enable") not in ("0", None) or (r.get("hapd_wps") or "0") != "0")]
        add(_c("wps", "wan", "WPS（按鈕配對）", "bad" if wps else "ok",
               f"{'、'.join(wps)}的 WPS 被打開了" if wps else "兩台都關著" if node else "關著"))
        add(_c("wan_admin", "wan", "路由器管理頁", "ok" if router.get("misc_http_x") in ("0", "") else "bad",
               "只有家裡連得到" if router.get("misc_http_x") in ("0", "") else "外面也連得到路由器管理頁"))
        ssh_bad = router.get("sshd_enable") == "1" or router.get("sshd_pass") not in ("0", "")
        add(_c("router_ssh", "wan", "路由器 SSH", "bad" if ssh_bad else "ok",
               "外面也能連，或允許用密碼登入" if ssh_bad else "只有家裡、只能用金鑰"))
        add(_c("router_fw", "wan", "路由器防火牆", "ok" if router.get("fw_enable_x") == "1" else "bad",
               "開著" if router.get("fw_enable_x") == "1" else "被關掉了"))
        fw = f"{router.get('buildno', '')}.{router.get('extendno', '')}".strip(".")
        snaps = {
            "fwd": ("連接埠轉送", router.get("fwd", ""), lambda v: describe_forwards(v)),
            "vpn_conf": ("VPN 伺服器設定", ",".join(want), lambda v: f"伺服器 {v or '（沒有）'}"),
            "dhcp_dns": ("DHCP 發給裝置的 DNS", f"{router.get('dhcp_dns1_x', '')} {router.get('dhcp_dns2_x', '')}".strip(), lambda v: v or "（自動）"),
            "dns_director": ("DNS 導向", f"{router.get('dnsfilter_enable_x', '')}/{router.get('dnsfilter_mode', '')}",
                             lambda v: "關" if v.startswith("0") else "開，只導向指定的裝置" if v.endswith("/0") else f"開，全家都導向（模式 {v.split('/')[-1]}）"),
            "firmware": ("路由器韌體", fw, lambda v: v),
        }
        for k, (label, v, fmt) in snaps.items():
            out.append(_drift(k, "wan", label, v, baseline, fmt, info=k == "firmware"))
        if node is not None:
            nfw = f"{node.get('buildno', '')}.{node.get('extendno', '')}".strip(".")
            out.append(_drift("node_firmware", "wan", "節點韌體", nfw, baseline, lambda v: v, info=True))

    # ---- 從外面看得到什麼（Shodan，每週）----
    if exposure:
        when = f"（{datetime.fromtimestamp(exposure['t']):%m/%d} 查）"
        ports = ",".join(str(p) for p in exposure["ports"]) or "-"
        out.append(_drift("exposed_ports", "wan", "外面看得到的連接埠", ports, baseline,
                          lambda v: f"Shodan 看到 {v.replace(',', '、')} 開著" if v != "-" else "Shodan 沒看到任何開著的埠"))
        v = exposure["vulns"]
        add(_c("exposed_vulns", "wan", "外面看得到的已知漏洞", "bad" if v else "ok",
               (f"Shodan 從外面看到 {'、'.join(v[:5])}{' 等' if len(v) > 5 else ''}：照漏洞編號查是哪個服務，更新或關掉那個埠" if v else "沒有") + when))

    # ---- 主機 ----
    stale = host is None or now - float(host.get("at") or 0) > HOST_STALE
    if stale:
        add(_c("hoststatus", "pi", "主機檢查", "bad", "樹莓派上的 hoststatus 沒在更新（sudo systemctl status hoststatus.timer）"))
    else:
        pi = host.get("pi") or {}
        add(_c("pi_ssh", "pi", "SSH 登入", "ok" if pi.get("ssh_password") == "no" and pi.get("ssh_root") == "no" else "bad",
               "只能用金鑰、root 不能登入" if pi.get("ssh_password") == "no" and pi.get("ssh_root") == "no"
               else f"密碼登入 {pi.get('ssh_password')}、root 登入 {pi.get('ssh_root')}"))
        fw_ok = pi.get("homefw") == "active" and pi.get("homefw_drop")
        add(_c("pi_fw", "pi", "防火牆", "ok" if fw_ok else "bad", "開著" if fw_ok else f"沒在擋（{pi.get('homefw')}）"))
        out.append(_drift("pi_fw_rules", "pi", "防火牆規則", pi.get("homefw_hash") or "", baseline, lambda v: f"版本 {v[:6]}" if v else "讀不到"))
        ag_ok = pi.get("adguard") == "active" and adguard_dns is not False
        add(_c("adguard", "pi", "AdGuard（擋廣告、DNS）", "ok" if ag_ok else "bad",
               "正常" if ag_ok else "服務沒在跑" if pi.get("adguard") != "active" else "查不到網址"))
        add(_c("pi_wg", "pi", "樹莓派 WireGuard", "ok" if pi.get("wireguard") in ("disabled", "masked", "not-found", "") else "warn",
               "關著（用路由器的 VPN）" if pi.get("wireguard") in ("disabled", "masked", "not-found", "") else "被打開了"))
        out.extend(_host_common("pi", pi, baseline))
        j = host.get("jetson") or {}
        if not j.get("ok"):
            add(_c("jetson", "jetson", "連線", "bad", f"連不上 Jetson：{j.get('error') or ''}".rstrip("：")))
        else:
            add(_c("jetson_ssh", "jetson", "SSH 登入", "ok" if j.get("ssh_password") == "no" and j.get("ssh_root") == "no" else "bad",
                   "只能用金鑰、root 不能登入" if j.get("ssh_password") == "no" and j.get("ssh_root") == "no"
                   else f"密碼登入 {j.get('ssh_password')}、root 登入 {j.get('ssh_root')}"))
            out.extend(_host_common("jetson", j, baseline))

    # ---- 憑證 ----
    for name, exp in certs.items():
        days = (exp - now) / 86400
        add(_c(f"cert_{name}", "pi", f"憑證（{name}）", "bad" if days < 7 else "warn" if days < 30 else "ok",
               f"{'已經過期' if days < 0 else f'還有 {int(days)} 天到期'}（{datetime.fromtimestamp(exp):%Y-%m-%d}）"))

    # ---- 品質 ----
    if quality and not wan_down:  # 整個連不到外面時「外網」那項就會通知，這裡不重複
        add(quality)
    if speed:
        d = speed.get("down") or 0
        add(_c("speed", "quality", "上次測速", "warn" if d < 300 else "ok",
               f"下載 {d}、上傳 {speed.get('up')} Mbps（{datetime.fromtimestamp(speed['t']):%m/%d}）" + ("，比平常慢很多" if d < 300 else "")))
    for f in ag_flags:
        add(_c(f"ag_{f['ip']}", "quality", f"DNS 查詢暴增：{f['name']}", "warn",
               f"{_md(f['day'])} 查了 {f['q']:,} 次網址，" + (f"平常一天大約 {f['usual']:,} 次" if f["usual"] is not None else "還沒有它平常的紀錄，但比家裡任何一台平常都多很多"), kind="adguard"))
    for d in dhcp or []:
        add(_c(f"dhcploop_{d['mac']}", "quality", f"一直重複要位址：{d['name']}", "warn",
               f"最近半小時跟路由器要了 {d['n']} 次位址，正常連上一次就夠。常見原因是這台電腦上的虛擬機（例如 Hyper-V）"
               "掛在 Wi-Fi 上，會跟電腦搶同一個位址、讓網路卡卡的：把虛擬機的網路改成「Default Switch」或先關掉虛擬機", kind="dhcp"))
    return out


def describe_forwards(v: str) -> str:
    on, _, rules = v.partition(" ")
    if on != "1" or not rules.strip("<"):
        return "沒有"
    parts = []
    for r in rules.split("<"):
        f = r.split(">")
        if len(f) >= 4 and f[1]:
            parts.append(f"外面 {f[1]} → {f[2]}:{f[3] or f[1]}")
    return "、".join(parts) or "沒有"


def _drift(cid: str, group: str, label: str, value: str, baseline: dict[str, Any], fmt, info: bool = False) -> dict[str, Any]:
    base = baseline.get(cid)
    if base is None or base == value:
        return _c(cid, group, label, "ok", fmt(value), "drift", value)
    return _c(cid, group, label, "info" if info else "drift", f"原本 {fmt(base)}，現在 {fmt(value)}", "drift", value)


def _host_common(who: str, h: dict[str, Any], baseline: dict[str, Any]) -> list[dict[str, Any]]:
    out = []
    failed = sorted(h.get("failed") or [])
    # 第一次看到時，現在失敗的都當作已知（之後才有「新失敗」）
    known = set(baseline[f"{who}_failed"]) if f"{who}_failed" in baseline else set(failed)
    new = [u for u in failed if u not in known]
    out.append(_c(f"{who}_failed", who, "失敗的服務", "bad" if new else "ok",
                  f"新失敗：{'、'.join(new)}" if new else ("沒有" if not failed else f"沒有新的（已知：{'、'.join(failed)}）"),
                  "failed", failed))
    disk = h.get("disk")
    out.append(_c(f"{who}_disk", who, "硬碟", _level(disk, 85, 95), f"用了 {disk:.0f}%" if disk is not None else "讀不到"))
    temp = h.get("temp")
    out.append(_c(f"{who}_temp", who, "溫度", _level(temp, 75, 85), f"{temp}°C" if temp is not None else "讀不到"))
    if h.get("reboot"):
        out.append(_c(f"{who}_reboot", who, "重新開機", "warn", "裝了更新，要重新開機才會生效"))
    return out


AG_OWN = 3  # 這台自己要有這麼多天的紀錄，才知道它平常查多少
AG_NEW_MIN = 20000  # 還不知道平常多少的裝置：一天查超過這麼多次（而且比家裡任何一台平常的 4 倍還多）還是要講
VPN = "10.16."  # 從外面用 VPN 連回家的裝置拿到的位址


def ag_flags(days: dict[str, dict[str, list[int]]], names: dict[str, str], today: date,
             macs: dict[str, str] | None = None) -> list[dict[str, Any]]:
    """昨天（完整的一天）查詢量是「這台自己」平常的 4 倍以上、而且超過 2000 次的裝置。
    - 平常＝這台自己最近 7 個「有查詢」的日子的中位數，在留著的 21 天裡找（一星期只在家兩天的電腦，也看得到它平常多少）
    - 這台自己有查詢的日子不到 3 天：不拿自己比（沒有紀錄不等於「平常 0 次」，新裝置一出現就會像暴增）。
      但量大到超過 AG_NEW_MIN、而且比家裡任何一台平常的 4 倍還多，還是要講（usual 是 None）：
      不然從第一天就很誇張的裝置永遠不會被講，三天後它自己的「平常」就是那個誇張的數字
    - 照裝置算：同一台的好幾個 IP（macs：IP → 裝置）加起來，不然換 IP 的電腦「平常」會算得太低
    - 從外面用 VPN 連回家的裝置：那天查幾次看的是「連了多久」（只連一下是幾百次，連一整天就是幾千次），
      不是它在做什麼。所以要超過 AG_NEW_MIN 才講，不是 2000（一直連著的那台還是照它自己平常的量比）
    - 被 AdGuard 擋掉的不算：被封鎖上網的插座一直重試雲端，是我們自己擋的，不是暴增
    - 連 3 天都這麼高就當成新的正常，不再講"""
    macs = macs or {}

    def per_dev(d: str) -> dict[str, int]:
        out: dict[str, int] = {}
        for ip, (q, b) in (days.get(d) or {}).items():
            k = macs.get(ip) or ip
            out[k] = out.get(k, 0) + max(q - b, 0)
        return out

    def day(i: int) -> str:
        return (today - timedelta(days=i)).isoformat()

    y = day(1)
    have = sorted(d for d in days if d < y)
    if len(have) < AG_OWN or y not in days:
        return []
    dev = {d: per_dev(d) for d in [y, *have]}
    first_ip = {}
    for ip in sorted(days[y], key=lambda ip: -days[y][ip][0]):
        first_ip.setdefault(macs.get(ip) or ip, ip)

    def usual_of(k: str) -> float | None:
        own = [dev[d][k] for d in have if k in dev[d]][-7:]
        return statistics.median(own) if len(own) >= AG_OWN else None

    top = max((u for u in (usual_of(k) for d in have[-7:] for k in dev[d]) if u is not None), default=0)
    out = []
    for k, q in dev[y].items():
        usual = usual_of(k)
        floor = AG_NEW_MIN if k.startswith(VPN) else 2000
        if usual is None:
            high = lambda v: v >= AG_NEW_MIN and v > 4 * max(top, 100)  # noqa: E731
        else:
            high = lambda v, u=usual, f=floor: v >= f and v > 4 * max(u, 100)  # noqa: E731
        if not high(q):
            continue
        if all(d in dev and high(dev[d].get(k, 0)) for d in (day(2), day(3))):
            continue  # 連 3 天了：新的正常
        ip = first_ip[k]
        name = names.get(ip) or (f"VPN 連進來的裝置（{ip}）" if ip.startswith(VPN) else ip)
        out.append({"ip": k, "name": name, "day": y, "q": q, "usual": int(usual) if usual is not None else None})
    return sorted(out, key=lambda x: -x["q"])[:5]


def dns_query_packet(name: str = "example.com", qid: int = 0x5048) -> bytes:
    hdr = struct.pack(">HHHHHH", qid, 0x0100, 1, 0, 0, 0)
    q = b"".join(bytes([len(p)]) + p.encode() for p in name.split(".")) + b"\0"
    return hdr + q + struct.pack(">HH", 1, 1)


async def dns_ok(server: tuple[str, int] = ADGUARD, timeout: float = 3) -> bool:
    """AdGuard 查得到網址嗎（送一個 example.com 的 A 查詢，有回答、沒錯誤就算可以）。"""
    loop = asyncio.get_running_loop()

    def q() -> bool:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.settimeout(timeout)
            s.sendto(dns_query_packet(), server)
            data, _ = s.recvfrom(512)
            return len(data) >= 12 and data[:2] == b"\x50\x48" and (data[3] & 0x0F) == 0
    try:
        return await loop.run_in_executor(None, q)
    except Exception:  # noqa: BLE001
        return False


async def tcp_ms(host: str, port: int, timeout: float = 3) -> float | None:
    t = time.perf_counter()
    try:
        _, w = await asyncio.wait_for(asyncio.open_connection(host, port), timeout)
    except Exception:  # noqa: BLE001
        return None
    ms = (time.perf_counter() - t) * 1000
    w.close()
    try:
        await w.wait_closed()
    except Exception:  # noqa: BLE001
        pass
    return ms


def udp_rtts(server: tuple[str, int], n: int = PROBE_N, gap: float = PROBE_GAP, timeout: float = PROBE_TIMEOUT) -> list[float | None]:
    """送 n 個 DNS 查詢，一個一個等回答：每個的來回 ms，沒回來的是 None（掉包）。"""
    out: list[float | None] = []
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        for i in range(n):
            qid = random.randrange(1, 0xFFFF)
            t = time.perf_counter()
            got = None
            try:
                s.sendto(dns_query_packet(qid=qid), server)
                while (left := t + timeout - time.perf_counter()) > 0:
                    s.settimeout(left)
                    data, _ = s.recvfrom(512)
                    if data[:2] == struct.pack(">H", qid):  # 前一個晚到的回答不算
                        got = (time.perf_counter() - t) * 1000
                        break
            except OSError:
                pass
            out.append(got)
            if i < n - 1:
                time.sleep(gap)
    return out


async def udp_probe(server: tuple[str, int]) -> list[float | None]:
    try:
        return await asyncio.get_running_loop().run_in_executor(None, udp_rtts, server)
    except Exception:  # noqa: BLE001
        return [None] * PROBE_N


def _jitter(rtts: list[float]) -> float | None:
    """相鄰兩次來回時間差多少（平均），最大的一成不算（偶爾一次查詢要往上問，不是線路在抖）。"""
    d = sorted(abs(b - a) for a, b in zip(rtts, rtts[1:]))
    if not d:
        return None
    d = d[:max(1, len(d) - len(d) // 10)]
    return sum(d) / len(d)


def qbucket(samples: list[tuple[list[float | None], list[list[float | None]]]]) -> dict[str, Any]:
    """一段時間的 UDP 量測 → {ploss: 外網掉包比例（取最好的那條）, jit: 抖動 ms, rtt: 外網延遲 ms（中位數）, gloss: 到路由器的掉包比例}"""
    if not samples:
        return {}
    gws = [x for g, _ in samples for x in g]
    per = [[x for _, w in samples for x in w[i]] for i in range(len(samples[0][1]))]
    if not gws or not per or not per[0]:
        return {}

    def loss(xs: list[float | None]) -> float:
        return sum(1 for x in xs if x is None) / len(xs)
    ok = [xs for xs in per if any(x is not None for x in xs)]
    best = min(ok, key=lambda xs: (loss(xs), statistics.median([x for x in xs if x is not None]))) if ok else None
    got = [x for x in best if x is not None] if best else []
    jit = _jitter(got)
    return {"ploss": round(min(loss(xs) for xs in per), 3), "gloss": round(loss(gws), 3),
            "jit": round(jit, 1) if jit is not None else None,
            "rtt": round(statistics.median(got), 1) if got else None}


def quality(lat: list[dict[str, Any]], now: float) -> dict[str, Any] | None:
    """最近 15 分鐘的延遲、抖動、掉包 → 一項檢查（資料不夠就不出）。"""
    xs = [x for x in lat if x["t"] >= now - QUALITY_WINDOW - 60 and x.get("ploss") is not None]
    if len(xs) < 2:
        return None
    loss = sum(x["ploss"] for x in xs) / len(xs)
    gloss = sum(x.get("gloss") or 0 for x in xs) / len(xs)
    rtts = [x["rtt"] for x in xs if x.get("rtt") is not None]
    jits = [x["jit"] for x in xs if x.get("jit") is not None]
    delay = statistics.median(rtts) if rtts else None
    jit = statistics.median(jits) if jits else None
    order = ["ok", "warn", "bad"]
    levels = [_level(loss, LOSS_WARN, LOSS_BAD), _level(delay, DELAY_WARN, DELAY_BAD), _level(jit, JIT_WARN, JIT_BAD)]
    st = max((x for x in levels if x in order), key=order.index, default="ok")
    pct = loss * 100
    detail = (f"最近 15 分鐘：延遲 {round(delay) if delay is not None else '—'} ms、抖動 {round(jit) if jit is not None else '—'} ms、"
              f"掉包 {pct:.1f}%".replace(".0%", "%"))
    if st != "ok":
        if gloss >= LOSS_WARN:
            detail += "。在家裡到路由器這段就掉包了：路由器可能卡住或太忙，持續的話重開路由器"
        elif loss >= LOSS_WARN:
            detail += "。家裡到路由器正常，是外面的線路（網路業者那端）不穩；一直這樣可以打給網路業者報修"
        else:
            detail += "。沒有掉包但反應變慢：常見是有裝置在大量上傳、下載（備份、更新、雲端同步），或外面線路塞車"
    return _c("net_quality", "quality", "連線品質（延遲、抖動、掉包）", st, detail,
              value={"loss": round(loss, 3), "gloss": round(gloss, 3), "delay": delay, "jit": jit})


def bucket(samples: list[tuple[float | None, list[float | None]]], t: int) -> dict[str, Any]:
    """一段時間的量測 → {t, gw: 路由器 ms（中位數）, wan: 外網 ms（中位數，每次取最快的那個）, loss: 外網連不上的比例}"""
    gw = [g for g, _ in samples if g is not None]
    wan = [min(x for x in w if x is not None) for _, w in samples if any(x is not None for x in w)]
    tries = sum(len(w) for _, w in samples)
    fails = sum(1 for _, w in samples for x in w if x is None)
    return {"t": t, "gw": round(statistics.median(gw), 1) if gw else None,
            "wan": round(statistics.median(wan), 1) if wan else None,
            "loss": round(fails / tries, 3) if tries else None}


# ---------- 狀態、排程、通知 ----------

IP_HIST_S = 8 * 86400  # 記住 IP 是哪台裝置的多久（裝置足跡看 7 天）

class NetWatch:
    def __init__(self, hub: "Hub", data_dir: Path) -> None:
        self.hub = hub
        self.path = data_dir / "netwatch.json"
        self.host_path = data_dir / "hoststatus.json"
        self.tls_dir = data_dir / "tls"
        self.s: dict[str, Any] = {"baseline": {}, "lat": [], "speed": [], "ag_days": {}, "notified": {}, "streak": {}}
        try:
            self.s.update(json.loads(self.path.read_text("utf-8")))
        except FileNotFoundError:
            pass
        except Exception:  # noqa: BLE001
            _LOGGER.exception("讀 netwatch.json 失敗，重新開始")
        self.checks: list[dict[str, Any]] = self.s.get("checks") or []
        self.checked_at: float = self.s.get("checked_at") or 0.0
        self.router_raw: dict[str, str] | None = self.s.get("router_raw")
        self.node_raw: dict[str, str] | None = self.s.get("node_raw")
        self._router_at = 0.0
        self._samples: list[tuple[float | None, list[float | None]]] = []
        self._udp: list[tuple[list[float | None], list[list[float | None]]]] = []
        self._bucket_start = int(time.time() // LAT_BUCKET * LAT_BUCKET)
        self.speed_busy = False
        self.speed_err: str | None = None  # 上一次按「現在測速」沒成功的原因
        self._check_lock = asyncio.Lock()
        self.check_err: str | None = None  # 上一次按「重新檢查」沒成功的原因
        self.recheck = False  # 使用者按了「重新檢查」、還沒好

    def save(self) -> None:
        self.s["checks"], self.s["checked_at"] = self.checks, self.checked_at
        self.s["router_raw"], self.s["node_raw"] = self.router_raw, self.node_raw
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, ensure_ascii=False), "utf-8")
        tmp.replace(self.path)

    # ---- 每分鐘：連線時間 ----
    async def tick(self) -> None:
        gw, *wan = await asyncio.gather(tcp_ms(*GATEWAY), *(tcp_ms(h, p) for h, p in WAN_TARGETS))
        self._samples.append((gw, list(wan)))
        ugw, *uwan = await asyncio.gather(udp_probe(PROBE_GW), *(udp_probe(x) for x in PROBE_WAN))
        self._udp.append((ugw, list(uwan)))
        now = time.time()
        if now - self._bucket_start >= LAT_BUCKET:
            if self._samples:
                self.s["lat"].append({**bucket(self._samples, self._bucket_start), **qbucket(self._udp)})
                cut = now - LAT_KEEP
                self.s["lat"] = [x for x in self.s["lat"] if x["t"] >= cut]
            self._samples, self._udp = [], []
            self._bucket_start = int(now // LAT_BUCKET * LAT_BUCKET)
        if now - self.checked_at >= CHECK_EVERY:
            await self.check()
        if self._speed_due(datetime.now()):
            self.s["speed_try"] = time.time()
            self.save()
            self.hub._spawn(self.speedtest())

    def _speed_due(self, now: datetime) -> bool:
        if self.speed_busy or now.weekday() != SPEED_WEEKDAY or now.hour != SPEED_HOUR:
            return False
        last = (self.s["speed"] or [{}])[-1].get("t") or 0
        return time.time() - max(last, self.s.get("speed_try") or 0) > 20 * 3600  # 沒量成功也算試過：測一次要用掉約 2 GB

    # ---- 每 5 分鐘：檢查 ----
    async def _router_read(self) -> None:
        r = self.hub.router
        if not r.configured:
            self.router_raw = None
            return
        try:
            self.router_raw = parse_kv(await r.run_cmd(ROUTER_CMD))
        except Exception as err:  # noqa: BLE001
            _LOGGER.info("讀路由器設定失敗：%s", err)
            self.router_raw = None
            return
        node_ip = next((n.get("ip") for n in r.nodes if not n.get("main") and n.get("ip")), None)
        if node_ip:
            try:
                self.node_raw = parse_kv(await r.run_cmd(ROUTER_CMD, host=node_ip))
            except Exception as err:  # noqa: BLE001
                _LOGGER.info("讀節點設定失敗：%s", err)
                self.node_raw = None
        self._router_at = time.time()

    def _host(self) -> dict[str, Any] | None:
        try:
            return json.loads(self.host_path.read_text("utf-8"))
        except Exception:  # noqa: BLE001
            return None

    def _certs(self) -> dict[str, float]:
        out = {}
        try:
            from cryptography import x509
        except ImportError:
            return out
        for f, name in (("server.crt", "家裡"), ("public.crt", "外面")):
            p = self.tls_dir / f
            try:
                c = x509.load_pem_x509_certificate(p.read_bytes())
                out[name] = c.not_valid_after_utc.timestamp()
            except Exception:  # noqa: BLE001
                continue
        return out

    def _remember_ips(self, now: float) -> None:
        """記住最近 8 天每個 IP 是哪台裝置的（裝置換了 IP，舊 IP 的查詢紀錄還對得到名字）。"""
        hist: dict[str, list[Any]] = self.s.setdefault("ip_hist", {})
        # 每週掃描也記了當時每個 IP 的 MAC（比這份紀錄早開始的也補得到）
        ports = ((getattr(self.hub, "secwatch", None) and self.hub.secwatch.s.get("ports")) or {})
        for h in (ports.get("hosts") or {}).values():
            if h.get("ip") and h.get("mac") and h["ip"] not in hist and ports.get("at"):
                hist[h["ip"]] = [self.hub.router.canon(h["mac"]), round(ports["at"])]
        for ip, mac in self._current_macs().items():
            hist[ip] = [mac, round(now)]
        for ip in [k for k, v in hist.items() if now - v[1] > IP_HIST_S]:
            del hist[ip]

    def _current_macs(self) -> dict[str, str]:
        r = self.hub.router
        out: dict[str, str] = {}
        # DHCP 租約：同一台裝置可能有好幾個 IP（例如電腦的虛擬網卡），路由器的裝置清單只記一個
        for pair in csv_set((self.router_raw or {}).get("leases")):
            ip, _, mac = pair.partition("/")
            if ip and mac:
                out[ip] = r.canon(mac)
        for mac, c in r.clients.items():
            if c.get("ip"):
                out[c["ip"]] = mac
        return out

    def ip_macs(self, history: bool = False) -> dict[str, str]:
        """IP → 裝置的主 MAC。有線、無線是同一台（網路頁「跟哪台是同一台」，same_as）的，都對到主 MAC。
        history：也算最近 8 天用過、現在沒在用的 IP（看過去的紀錄用；掃描之類只要現在的）。"""
        labels = self.hub.store.data.get("net_devices") or {}
        out = {ip: v[0] for ip, v in (self.s.get("ip_hist") or {}).items()} if history else {}
        out.update(self._current_macs())
        return {ip: (labels.get(m) or {}).get("same_as") or m for ip, m in out.items()}

    def ip_names(self, history: bool = False) -> dict[str, str]:
        r = self.hub.router
        labels = self.hub.store.data.get("net_devices") or {}
        names = {ip: (labels.get(mac) or {}).get("label") or r.name_of(mac) for ip, mac in self.ip_macs(history).items()}
        names.update({"127.0.0.1": "樹莓派自己", "10.0.2.77": "樹莓派自己", "10.0.2.1": "路由器"})
        return names

    async def check(self) -> list[dict[str, Any]]:
        async with self._check_lock:
            now = time.time()
            if now - self._router_at >= ROUTER_EVERY or self.router_raw is None:
                await self._router_read()
            host = self._host()
            if host and isinstance(host.get("adguard"), dict) and host["adguard"].get("days"):
                for d, v in host["adguard"]["days"].items():
                    self.s["ag_days"][d] = v
                keep = sorted(self.s["ag_days"])[-AG_KEEP_DAYS:]
                self.s["ag_days"] = {d: self.s["ag_days"][d] for d in keep}
            ag = await dns_ok()
            flags = ag_flags(self.s["ag_days"], self.ip_names(True), date.today(), self.ip_macs(True))
            dhcp = self._dhcp_loops()
            await self._exposure(now)
            base = self.s["baseline"]
            checks = evaluate(router=self.router_raw, node=self.node_raw, host=host, now=now,
                              wan_down=bool(self.hub._wan.get("down")), adguard_dns=ag, certs=self._certs(),
                              speed=(self.s["speed"] or [None])[-1], baseline=base, ag_flags=flags, dhcp=dhcp,
                              quality=quality(self.s["lat"], now), exposure=self.s.get("exposure"))
            # 第一次看到的設定記成基準
            for c in checks:
                if c["kind"] == "drift" and c["id"] not in base and c["value"] not in (None, ""):
                    base[c["id"]] = c["value"]
                if c["kind"] == "failed" and c["id"] not in base:
                    base[c["id"]] = c["value"]
            self.checks, self.checked_at = checks, now
            self._notify(checks)
            self._remember_ips(now)
            self.save()
            return checks

    async def _exposure(self, now: float) -> None:
        """每週（或家裡的對外 IP 換了）問 Shodan 一次：從外面看得到哪些埠、已知漏洞。"""
        ip = (self.router_raw or {}).get("wan_ip") or ""
        try:
            if not ipaddress.IPv4Address(ip).is_global:
                return
        except ValueError:
            return
        e = self.s.get("exposure") or {}
        if e.get("ip") == ip and now - e.get("t", 0) < EXPOSE_EVERY:
            return
        if now - self.s.get("exposure_try", 0) < 3600:
            return  # 失敗了一小時後再試
        self.s["exposure_try"] = now
        try:
            got = await asyncio.get_running_loop().run_in_executor(None, fetch_exposure, ip)
        except Exception as err:  # noqa: BLE001
            _LOGGER.info("查 Shodan InternetDB 失敗：%s", err)
            return
        self.s["exposure"] = {**got, "ip": ip, "t": now}

    def _dhcp_loops(self) -> list[dict[str, Any]]:
        """路由器紀錄裡一直重複要位址的裝置（算到上次讀路由器的時間）。"""
        if not self.router_raw or not self._router_at:
            return []
        r = self.hub.router
        labels = self.hub.store.data.get("net_devices") or {}
        out = []
        for mac, n in dhcp_loops(self.router_raw.get("dhcp_disc"), self._router_at).items():
            m = r.canon(mac)
            out.append({"mac": m, "n": n, "name": (labels.get(m) or {}).get("label") or r.name_of(m)})
        return sorted(out, key=lambda x: -x["n"])[:5]

    def shown_checks(self) -> list[dict[str, Any]]:
        """畫面上的檢查項目：能直接處理的標出來（can）。剛按了重新開機的那一列改說「重新開機中」、按鈕收起來。"""
        return [{**c, "detail": "重新開機中，大約 3 分鐘後回來", "busy": True} if c["id"] == "jetson_reboot" and self.rebooting() else
                {**c, "can": "reboot"} if c["id"] == "jetson_reboot" else c for c in self.checks]

    def rebooting(self, now: float | None = None) -> bool:
        return 0 <= (now or time.time()) - (self.s.get("reboot_at") or 0) < REBOOT_QUIET

    async def reboot(self, who: str) -> None:
        """提醒說「要重新開機才會生效」的時候，直接在這裡做。只有 Jetson（樹莓派重開的話，這個 App 自己也會停）。"""
        if who != "jetson":
            raise ValueError("這裡只能幫 Jetson 重新開機")
        if not any(c["id"] == "jetson_reboot" for c in self.checks):
            raise ValueError("Jetson 現在不需要重新開機")
        if self.rebooting():
            raise ValueError("已經在重新開機了，等幾分鐘")
        if not os.path.isfile(JETSON_KEY):
            raise ValueError(SETUP)
        proc = await asyncio.create_subprocess_exec(
            "ssh", "-T", "-i", JETSON_KEY, "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=8",
            "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={self.path.with_name('jetson_known_hosts')}", JETSON,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), 20)
        except asyncio.TimeoutError:
            proc.kill()
            raise ValueError("Jetson 沒有回應") from None
        text = out.decode(errors="replace")
        if "Permission denied" in text or "password is required" in text or "not allowed" in text:
            raise ValueError(SETUP)
        if proc.returncode == 255 and "closed" not in text.lower():  # 重開機時連線被 Jetson 切斷是正常的
            raise ValueError(f"連不上 Jetson：{(text.strip().splitlines() or ['沒有回應'])[-1][:120]}")
        if proc.returncode not in (0, 255):
            raise ValueError(f"Jetson 沒有重新開機：{(text.strip().splitlines() or [''])[-1][:120]}")
        self.s["reboot_at"] = time.time()
        self.save()

    def accept(self, cid: str) -> None:
        """「這是我改的」：用現在的值當新的基準（失敗的服務：現在失敗的都當作已知）。"""
        c = next((x for x in self.checks if x["id"] == cid), None)
        if not c or c["kind"] not in ("drift", "failed"):
            raise ValueError("這一項不能接受")
        self.s["baseline"][cid] = c["value"]
        c["status"] = "ok"
        self.s["notified"].pop(cid, None)
        self.s["streak"].pop(cid, None)
        self.save()

    def _notify(self, checks: list[dict[str, Any]]) -> None:
        """有問題（bad、drift）連續 2 次才通知一次，恢復時再通知一次。
        韌體更新（info）通知一次就把新版本當基準。注意（warn）只顯示、不通知（巡家會提到）。"""
        notified, streak, base = self.s["notified"], self.s["streak"], self.s["baseline"]
        seen = set()
        quiet = self.rebooting()
        for c in checks:
            cid, st = c["id"], c["status"]
            seen.add(cid)
            if quiet and c["group"] == "jetson" and st in ("bad", "drift"):  # 剛按了重新開機：這幾分鐘連不上是正常的
                continue
            g = GROUPS.get(c["group"], "")
            if st == "info":
                self.hub.notifier.sec(f"{c['label']}更新了", f"{c['detail']}。其他設定都重新檢查過了，有被改掉的會另外通知。", tab="net")
                base[cid] = c["value"]
                continue
            if st in ("bad", "drift"):
                streak[cid] = streak.get(cid, 0) + 1
                if cid not in notified and streak[cid] >= NOTIFY_AFTER:
                    notified[cid] = time.time()
                    if st == "drift":
                        self.hub.notifier.sec(f"設定被改了：{c['label']}", f"{g}：{c['detail']}。如果是你改的，到資安中心「網路監測」按「這是我改的」。", "high", "net")
                    else:
                        self.hub.notifier.sec(f"網路監測：{c['label']}", f"{g}：{c['detail']}", "high", "net")
                continue
            streak.pop(cid, None)
            if st == "ok" and notified.pop(cid, None):
                self.hub.notifier.sec(f"恢復正常：{c['label']}", f"{g}：{c['detail']}", tab="net")
        # 已經不在清單上的項目（例如 DNS 查詢暴增的那天過了）：不用通知恢復，直接忘掉
        for cid in [x for x in notified if x not in seen]:
            notified.pop(cid)
            streak.pop(cid, None)

    # ---- 每週：測速 ----
    async def speedtest(self) -> dict[str, Any]:
        if self.speed_busy:
            raise RuntimeError("正在測速")
        self.speed_busy = True
        try:
            out = await self.hub.router.run_cmd(SPEED_CMD, timeout=150)
            res = parse_speed(out)
            if not res:
                raise RuntimeError("路由器測速沒有結果")
            res["t"] = time.time()
            self.speed_err = None
            self.s["speed"] = (self.s["speed"] + [res])[-SPEED_KEEP:]
            self.save()
            return res
        finally:
            self.speed_busy = False

    # ---- 給畫面、給巡家 ----
    def status(self) -> dict[str, Any]:
        names = self.ip_names()
        today = date.today().isoformat()
        days = self.s["ag_days"]
        ag_today = sorted(((ip, q, b) for ip, (q, b) in (days.get(today) or {}).items()), key=lambda x: -x[1])
        host = self._host() or {}
        return {
            "checked_at": self.checked_at,
            # 剛按了重新開機：那一列改說「重新開機中」，按鈕收起來（下一次檢查 Jetson 回來就會消失）
            "checks": self.shown_checks(),
            "groups": GROUPS,
            "lat": self.s["lat"][-(7 * 86400 // LAT_BUCKET):],
            "speed": self.s["speed"][-12:],
            "speed_busy": self.speed_busy,
            "speed_err": self.speed_err,
            "check_busy": self.recheck,
            "check_err": self.check_err,
            "adguard": {
                "today": [{"ip": ip, "name": names.get(ip) or ("VPN 連進來的裝置" if ip.startswith(VPN) else ip), "q": q, "blocked": b} for ip, q, b in ag_today[:20]],
                "daily": [{"day": d, "q": sum(v[0] for v in days[d].values()), "blocked": sum(v[1] for v in days[d].values())} for d in sorted(days)[-14:]],
                "top_blocked": (host.get("adguard") or {}).get("top_blocked_today") or [],
                "since": (host.get("adguard") or {}).get("since"),
            },
        }

    def summary(self) -> dict[str, Any]:
        """給 Claude 巡家看的：有問題的項目、今天外網的連線時間和斷線、上次測速。"""
        bad = [{"what": f"{GROUPS.get(c['group'], '')}・{c['label']}", "status": c["status"], "detail": c["detail"]}
               for c in self.checks if c["status"] not in ("ok", "unknown")]
        day = time.time() - 86400
        lat = [x for x in self.s["lat"] if x["t"] >= day]
        wan = [x["wan"] for x in lat if x.get("wan") is not None]
        loss = [x["loss"] for x in lat if x.get("loss") is not None]
        ploss = [x["ploss"] for x in lat if x.get("ploss") is not None]
        jit = [x["jit"] for x in lat if x.get("jit") is not None]
        return {
            "packet_loss_24h_pct": round(100 * sum(ploss) / len(ploss), 2) if ploss else None,
            "jitter_ms_24h": {"median": statistics.median(jit), "max": max(jit)} if jit else None,
            "problems": bad or "沒有",
            "wan_ms_24h": {"median": round(statistics.median(wan), 1), "max": max(wan)} if wan else None,
            "wan_loss_24h_pct": round(100 * sum(loss) / len(loss), 2) if loss else None,
            "last_speedtest": (self.s["speed"] or [None])[-1],
        }
