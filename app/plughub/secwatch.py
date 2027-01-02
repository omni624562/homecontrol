"""安全巡查（試用中）：網路掃描和更深入的攝影機追蹤，六項各自記下發現，先不通知，每一項都可以在畫面上打開通知。

網路
- ports：每週日凌晨 3 點多，樹莓派慢慢掃家裡每台裝置常見的 200 個埠（插座不掃，大量掃描會讓 Kasa 插座卡住）。
  第一次的結果當基準，之後多開了埠才記；第一次就開著高風險的埠（Telnet、VNC、SMB…）也記一筆。
- cve：每月一次，列出路由器、節點、插座的韌體版本，路由器自己查到新韌體就記；
  再拿型號問美國 NVD 漏洞資料庫最近新公布的漏洞（只送型號名稱，不送任何家裡的資料），7 分以上的記下來。
- callout：每小時讀路由器「家長控制」擋掉的封包數（攝影機、插座被擋上網），某台今天比平常多 5 倍以上就記。

攝影機
- night_in：凌晨 0～5 點有人從大門進來，前 30 分鐘沒人出去、前後 15 分鐘沒有家人的手機回家、前後 3 分鐘門口也沒認出家人。
- loiter：晚上 10 點到早上 6 點，大門口有不認得的人待超過 90 秒，這段時間也沒有人開門進出。
- nights：7 天內同一個不認得的人（用穿著、身形比）在 2 個以上不同的晚上出現。
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
import statistics
import time
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from datetime import date, datetime, timedelta, timezone
from pathlib import Path
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .hub import Hub

_LOGGER = logging.getLogger(__name__)

KINDS = {
    "ports": "家裡裝置開的埠",
    "cve": "韌體和已知漏洞",
    "callout": "被擋的裝置一直想上網",
    "night_in": "半夜有人進門沒認出來",
    "loiter": "晚上門口有人徘徊",
    "nights": "同一個陌生人好幾個晚上出現",
    "trap": "App 的誘餌抓到的（假密碼被用、病毒位址）",
    "tripwire": "有人碰了絆線",
    "recon": "有人在慢慢偵察",
    "host": "樹莓派上有變動（可能被闖進來）",
    "campaign": "攻擊行動對準家裡的裝置",
    "rule": "符合 Claude 學到的規則",
    "router": "路由器（擋下的攻擊、有人登入）",
    "daily": "每天總結：Claude 覺得不尋常",
}
DAILY_HOUR = 8  # 每天幾點以後做一次總結
RECON_FIND = ("trip", "app", "relay", "return", "grow")  # 「知道網址的陌生人」太多，只在畫面上列，不記成一筆
OSV = "https://api.osv.dev/v1"
FIND_KEEP = 300
LAN = "10.0.2."
SCAN_WEEKDAY, SCAN_HOUR = 6, 3  # 週日凌晨 3 點多
NMAP = ["nmap", "-sS", "-Pn", "-n", "-T3", "--max-rate", "40", "--top-ports", "200", "--host-timeout", "180s", "-oX", "-"]
RISKY = {21: "FTP", 23: "Telnet", 2323: "Telnet", 139: "NetBIOS", 445: "SMB（網路芳鄰）", 3389: "遠端桌面", 5900: "VNC 遠端畫面", 5901: "VNC 遠端畫面", 1883: "MQTT（沒加密）"}
CVE_EVERY = 30 * 86400
CVE_MIN = 7.0
AI_BACK = 7 * 86400  # 打開「請 Claude 看」時，最近幾天還沒看過的也補看
NVD = "https://services.nvd.nist.gov/rest/json/cves/2.0"
DSM = "DiskStation Manager"
DSM_OLD = 7  # DSM 6 在 2024-10-01 停止支援
EXTRA_MODELS = ["Jetson Linux", "GS1200", DSM]  # 型號從設定讀不到的：Jetson、Zyxel 交換器、Synology NAS
PC_CMD = "iptables -L PControls -v -x -n"
PC_EVERY = 3600
PC_KEEP_DAYS = 21
# 路由器（華碩 AiProtection，趨勢科技）自己擋下的事件：危險網站、雙向 IPS、受感染裝置。只讀它的紀錄資料庫
AIP_DB = "/jffs/.sys/AiProtectionMonitor/AiProtectionMonitor.db"
# 2026-12 起 RT-BE92U 的韌體（Merlin 3006.102.10）換成 Ark 引擎：另一個資料庫、欄位和類別編號都不一樣
ARK_DB = "/jffs/.sys/ARKMON/ArkMon.db"
AIP_EVERY = 900
AIP_FIRST = 30 * 86400  # 第一次：最近 30 天只拿來算統計，不記成紀錄（以前的已經看過了）
AIP_TYPES = {"1": "受感染裝置的連線", "2": "危險網站", "3": "外面的攻擊（雙向 IPS）"}
AIP_MINER = re.compile(r"xmrig|monero|\bxmr|nicehash|minexmr|nanopool|2miners|c3pool|hashvault|moneroocean|supportxmr|coinhive|cryptonight|minergate", re.I)
PC_TIMES, PC_MIN = 5, 200  # 今天比平常（前 7 天中位數）多 5 倍以上、而且超過 200 個封包
PC_OWN = 3  # 這台自己要有這麼多天的紀錄，才知道它平常多少
PC_NEW_MIN = 20000  # 還不知道平常多少的裝置：一天被擋超過這麼多次（而且比家裡任何一台平常的 5 倍還多）還是要講
PC_GAP = 3 * 3600  # 兩次讀數隔超過這麼久：中間多出來的照時間分到各天
PC_RECHECK = 3 * 86400  # 這幾天內記的「一直想上網」，數字合併以後回頭再看一次
PC_FALSE = ("更正：這台每天被擋的次數跟平常一樣，沒有變多。路由器重開後，同一台從「用 IP 記」換成「用 MAC 記」，"
            "計數器把它當成一台新的裝置，才以為平常是 0 次。已經改成兩種寫法合起來算。不用處理")
PC_FALSE_NEW = ("更正：路由器重開後，同一台從「用 IP 記」換成「用 MAC 記」，計數器把它當成一台新的裝置，才以為平常是 0 次。"
                "兩種寫法合起來算以後，這台自己的紀錄還不到 3 天，還不知道它平常多少，所以不能說它變多了。不用處理")
PC_FALSE_DAILY = "（更正：裡面說的「家裡的裝置被擋很多次」是計數器的誤報。總結會重做一次。）"
SITE_OK = re.compile(r"^[a-z0-9][a-z0-9.-]{2,40}$")  # 寫進紀錄的網址：只收正常的樣子（網址是裝置查的，有可能被人塞字進來）
NIGHT_IN = (0, 5)
NIGHT = (22, 6)
OUT_GAP, PHONE_GAP, FACE_GAP = 1800, 900, 180
LOITER_S = 90
NIGHTS_MIN = 2


def in_window(t: float, win: tuple[int, int]) -> bool:
    h = datetime.fromtimestamp(t).hour
    a, b = win
    return a <= h < b if a < b else (h >= a or h < b)


def night_of(t: float) -> str:
    """晚上 10 點到隔天早上 6 點算同一個晚上（用開始那天當名字）。"""
    d = datetime.fromtimestamp(t)
    return (d.date() - timedelta(days=1) if d.hour < 12 else d.date()).isoformat()


# ---------- 網路：掃描 ----------

def parse_nmap(xml: str) -> dict[str, dict[str, Any]]:
    """nmap -oX 的輸出 → {ip: {mac, vendor, ports: [[port, proto, service]]}}（只留開著的）。"""
    out: dict[str, dict[str, Any]] = {}
    root = ET.fromstring(xml)
    for h in root.findall("host"):
        ip = mac = vendor = None
        for a in h.findall("address"):
            if a.get("addrtype") == "ipv4":
                ip = a.get("addr")
            elif a.get("addrtype") == "mac":
                mac, vendor = (a.get("addr") or "").lower(), a.get("vendor")
        if not ip:
            continue
        ports = []
        for p in h.findall("ports/port"):
            st = p.find("state")
            if st is None or st.get("state") != "open":
                continue
            svc = p.find("service")
            ports.append([int(p.get("portid") or 0), p.get("protocol") or "tcp", (svc.get("name") if svc is not None else "") or ""])
        out[ip] = {"mac": mac, "vendor": vendor, "ports": sorted(ports)}
    return out


def port_diff(base: dict[str, list[str]], hosts: dict[str, dict[str, Any]]) -> tuple[list[tuple[str, list[list[Any]]]], list[tuple[str, list[list[Any]]]]]:
    """跟基準比：(多開的埠, 第一次看到就開著的高風險埠)，每項是 (裝置的 key, 埠清單)。"""
    new, risky = [], []
    for key, h in hosts.items():
        if key not in base:
            r = [x for x in h["ports"] if x[0] in RISKY]
            if r:
                risky.append((key, r))
            continue
        added = [x for x in h["ports"] if f"{x[0]}/{x[1]}" not in base[key]]
        if added:
            new.append((key, added))
    return new, risky


def cve_text(model: str, cves: list[dict[str, Any]], first: bool) -> tuple[str, str]:
    """一個產品的幾個漏洞 → (標題, 內容)。只知道產品名稱、不知道家裡那台的版本，所以寫明「不一定中」。"""
    top = max(c.get("score") or 0 for c in cves)
    ids = "、".join(c["id"] for c in sorted(cves, key=lambda c: -(c.get("score") or 0))[:6]) + (f" 等 {len(cves)} 個" if len(cves) > 6 else "")
    title = f"{model}：{'近 4 個月公布' if first else '新公布'} {len(cves)} 個漏洞（最高 {top} 分）"
    return title, f"{ids}。只比對產品名稱，不知道家裡這台的版本有沒有補好；更新到最新版就不用管"


_OLD_CVE = re.compile(r"^(.+) 有新公布的漏洞（([\d.]+) 分）$")


def tidy(findings: list[dict[str, Any]]) -> bool:
    """整理以前記的（改了就回 True）：一個漏洞一筆的 → 一個產品一筆；第一次掃到就開著的埠、誤報 → 收到「原本就這樣」。"""
    changed = False
    groups: dict[str, list[dict[str, Any]]] = {}
    for f in findings:
        m = _OLD_CVE.match(f["title"]) if f["kind"] == "cve" else None
        if m and f["detail"].startswith("CVE-"):
            groups.setdefault(m[1], []).append(f)
        elif not f.get("bg") and (f["title"].startswith("誤報：") or (f["kind"] == "ports" and f["title"].endswith("開著要注意的埠"))):
            f["bg"] = True
            changed = True
        own = _OLD_OWN.match(f.get("detail") or "") if f["kind"] == "router" else None
        if own:  # 2027-01-02 以前把「裝置自己連出去被標記」寫成「外面攻擊它」
            f.update(title=f"{own[3]} {OWN_TITLE}", detail=own_text(own[3], own[2], int(own[4]), own[5]), sev="low")
            for k in ("src", "ai"):
                f.pop(k, None)
            changed = True
        if f["title"].startswith("誤報：") and not f.get("mark"):
            f["mark"] = {"v": "false", "by": "auto", "t": f["t"]}
            changed = True
    for model, fs in groups.items():
        cves = [{"id": f["detail"].split("：")[0], "score": float(_OLD_CVE.match(f["title"])[2])} for f in fs]
        title, detail = cve_text(model, cves, True)
        fs[0].update(title=title, detail=detail, bg=True)
        for f in fs[1:]:
            findings.remove(f)
        changed = True
    return changed


EXPECT_LAG = 600  # 樹莓派每 5 分鐘才看一次：預告過期後 10 分鐘內看到的還算
_LOCAL_PORT = re.compile(r"^tcp (\d+) 本機$")


def expected(expects: list[dict[str, Any]], title: str, new_ports: list[str], at: float) -> str | None:
    """這一筆樹莓派的變動是不是預告過的 → 預告時寫的原因，不是就 None。
    埠：這次多開的每一個都要是只開在本機、而且預告過的（有一個不是就整筆照常記）。"""
    live = [e for e in expects if e["at"] - 60 <= at <= e["until"] + EXPECT_LAG]
    if title == "樹莓派多開了埠":
        want = {e["value"]: e["why"] for e in live if e["what"] == "port"}
        nums = [m[1] if (m := _LOCAL_PORT.match(p)) else None for p in new_ports]
        if nums and all(n in want for n in nums):
            return "；".join(dict.fromkeys(want[n] for n in nums))
        return None
    if title == "檢查樹莓派的那支程式被改了":
        return next((e["why"] for e in live if e["what"] == "self"), None)
    return None


NOT_NEWS = ("false", "drill", "mine")  # 看過了、不是壞事：誤報、演習、是我做的（自己登入路由器、改設定）


def folded(f: dict[str, Any]) -> bool:
    """收在「原本就這樣、或確認是誤報的」：原本就這樣的，或標成誤報、演習、是我做的。"""
    return bool(f.get("bg")) or (f.get("mark") or {}).get("v") in NOT_NEWS


def only_note(f: dict[str, Any]) -> bool:
    """記錄用、不用家人判斷的：輕微的、每天總結（它講的事本來就各有一筆）。"""
    return f["kind"] == "daily" or (f.get("sev") or ("low" if f["kind"] in ("rule", "callout", "ports") else "mid")) == "low"


MARK_TEXT = {"real": "真的", "false": "誤報", "drill": "演習", "mine": "是家人自己做的"}
_OUT_IP = re.compile(r"\b(?!10\.|127\.|192\.168\.|172\.(?:1[6-9]|2\d|3[01])\.)(?:\d{1,3}\.){3}\d{1,3}\b")
MARK_MIN = 5  # 一類要標滿幾筆才給「準不準」的建議


def accuracy(findings: list[dict[str, Any]], kind: str) -> dict[str, Any]:
    """這一類被標過幾筆、其中幾筆誤報，和要不要開通知的建議（ok 夠準／bad 誤報多／wait 還在觀察）。"""
    marks = [f["mark"]["v"] for f in findings if f["kind"] == kind and (f.get("mark") or {}).get("v") in ("real", "false")]  # 演習不算
    n, bad = len(marks), marks.count("false")
    advice = "bad" if n >= 2 and bad / n > 0.5 else "ok" if n >= MARK_MIN and bad / n <= 0.2 else "wait"
    return {"marked": n, "false": bad, "advice": advice}


def port_text(ports: list[list[Any]]) -> str:
    return "、".join(f"{p}（{RISKY.get(p) or svc or proto}）" for p, proto, svc in ports)


# ---------- 網路：被擋的裝置 ----------

# 路由器的登入：管理頁（httpd）和 SSH（dropbear）寫在系統紀錄裡。樹莓派自己（App、VPN 看門狗）用 SSH 登入是正常的，不算
RLOG_CMD = ("cat /tmp/syslog.log-1 /tmp/syslog.log 2>/dev/null | grep -E "
            "'\\[LOGIN\\]|dropbear\\[[0-9]+\\]: (Pubkey auth succeeded|Password auth succeeded|Bad password attempt|Login attempt for nonexistent)'")
_RLOG_T = re.compile(r"^([A-Z][a-z]{2}) +(\d{1,2}) (\d\d):(\d\d):(\d\d) ")
_RLOG_WEB = re.compile(r"\[LOGIN\]\[[^\]]*\]\[[^\]]*\] (successful|failed|captcha error) \(([^)]+)\)")
_RLOG_SSH = re.compile(r"dropbear\[\d+\]: (Pubkey auth succeeded|Password auth succeeded|Bad password attempt|Login attempt for nonexistent user)\b.*? from ([0-9a-fA-F.:]+?)(?::\d+)?(?:,|$)")
_MON = {m: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1)}


def parse_router_logins(text: str, now: float) -> list[dict[str, Any]]:
    """路由器系統紀錄 → [{t, what: web_ok/web_fail/ssh_ok/ssh_fail, ip}]。紀錄沒有年份：比現在晚一天以上的算去年。"""
    year = time.localtime(now).tm_year
    out = []
    for ln in text.splitlines():
        m = _RLOG_T.match(ln)
        if not m or m.group(1) not in _MON:
            continue
        mon, day, hh, mm, ss = _MON[m.group(1)], int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5))
        t = time.mktime((year, mon, day, hh, mm, ss, 0, 0, -1))
        if t > now + 86400:
            t = time.mktime((year - 1, mon, day, hh, mm, ss, 0, 0, -1))
        w = _RLOG_WEB.search(ln)
        if w:
            out.append({"t": int(t), "what": "web_ok" if w.group(1) == "successful" else "web_fail", "ip": w.group(2)})
            continue
        s = _RLOG_SSH.search(ln)
        if s:
            out.append({"t": int(t), "what": "ssh_ok" if "succeeded" in s.group(1) else "ssh_fail", "ip": s.group(2)})
    return out


def typos(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """同一台打錯 1～3 次、10 分鐘內就從同一種方式登入成功：多半是自己打錯，併進那一筆登入（typo＝打錯幾次），不另外說有人在試密碼。"""
    out = []
    for x in rows:
        if x["what"].endswith("_ok"):
            bad = [y for y in out if y["what"] == x["what"][:-2] + "fail" and y["ip"] == x["ip"]]
            if 0 < len(bad) <= 3 and all(0 <= x["t"] - y["t"] <= 600 for y in bad):
                out = [y for y in out if y not in bad]
                x = {**x, "typo": len(bad)}
        out.append(x)
    return out


def aip_cmd(since: int) -> str:
    """哪個資料庫在就讀哪個；新的那種每行前面加 ark|。"""
    tail = f"from monitor where timestamp > {since} order by timestamp limit 20000"
    return (f'if [ -f {ARK_DB} ]; then sqlite3 -readonly {ARK_DB} "select \'ark\',timestamp,type,mac,src,ct_type,domain {tail}"; '
            f'else sqlite3 -readonly {AIP_DB} "select timestamp,type,mac,src,dst,id,dir,cat_id,severity {tail}"; fi')


def _parse_ark(f: list[str]) -> dict[str, Any] | None:
    """新引擎的一筆（ark|timestamp|type|mac|src|ct_type|domain）→ 跟以前一樣的欄位。
    類別 1 是危險網站（從舊資料轉過去的對得出來）；2、3 是擋廣告、擋追蹤，不記；其他當成擋下的攻擊。"""
    if len(f) < 7 or not f[1].isdigit() or f[2] in ("2", "3"):
        return None
    base = {"t": int(f[1]), "mac": f[3].lower(), "id": f[5], "sev": ""}
    if f[2] == "1":
        return {**base, "type": "2", "src": f[4], "dst": f[6]}
    ends = [x for x in (f[4], f[6]) if x]
    out = next((x for x in ends if _OUT_IP.fullmatch(x)), None)
    if not out and f[4].startswith(LAN):  # 來源是家裡的裝置：它自己連出去時被標記，不是外面打進來
        return {**base, "type": "own", "src": f[4], "dst": f[6].strip("-")}
    return {**base, "type": "3", "src": out or (ends[0] if ends else "看不出來源"), "dst": next((x for x in ends if x != out and x.startswith(LAN)), "")}


OWN_MANY = 10  # 一天這麼多次才要看一下
OWN_TITLE = "連出去時被路由器標記"


def own_text(dev: str, when: str, n: int, ids: str, to: str = "") -> str:
    return (f"{dev} 自己連出去的連線，{when} 被路由器的入侵偵測標記 {n} 次（特徵編號 {ids}）" + (f"，連的是 {to}" if to else "，路由器沒有寫連到哪裡")
            + "。不是外面打進來，跟連接埠轉送無關。偶爾幾次多半是 App 裡的廣告或追蹤；每天都很多次的話，再查它裝了什麼")


_OLD_OWN = re.compile(r"外面的 (10\.0\.2\.\d+) 在 (.+?) 對(.+?)（\1）發動 (\d+) 次攻擊，.*?特徵編號 ([^）]+)）")


def parse_aip(text: str) -> list[dict[str, Any]]:
    """sqlite3 輸出（timestamp|type|mac|src|dst|id|dir|cat_id|severity，或新引擎的）→ 一筆一筆。"""
    out = []
    for ln in text.splitlines():
        f = ln.split("|")
        if f[0] == "ark":
            if x := _parse_ark(f):
                out.append(x)
            continue
        if len(f) < 9 or not f[0].isdigit():
            continue
        out.append({"t": int(f[0]), "type": f[1], "mac": f[2].lower(), "src": f[3], "dst": f[4], "id": f[5], "sev": f[8]})
    return out


def aip_groups(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """同一天、同一台（或同一個外面來源）、同一種 → 一組；挖礦位址另外一組（最嚴重）。"""
    groups: dict[tuple[str, ...], dict[str, Any]] = {}
    for r in rows:
        day = time.strftime("%Y-%m-%d", time.localtime(r["t"]))
        if r["type"] == "3":
            key = ("ips", r["src"], r["dst"], day)
        elif r["type"] == "own":
            key = ("own", r["mac"], day)
        elif AIP_MINER.search(r["dst"]):
            key = ("miner", r["mac"], day)
        else:
            key = ("site" if r["type"] == "2" else "cc", r["mac"], day)
        g = groups.setdefault(key, {"what": key[0], "mac": r["mac"], "src": r["src"], "dst": r["dst"], "day": day, "n": 0, "dsts": {}, "ids": set(),
                                    "first": r["t"], "last": r["t"], "sev": r["sev"]})
        g["n"] += 1
        g["dsts"][r["dst"]] = g["dsts"].get(r["dst"], 0) + 1
        g["ids"].add(r["id"])
        g["first"], g["last"] = min(g["first"], r["t"]), max(g["last"], r["t"])
    return list(groups.values())


def parse_pcontrols(txt: str) -> dict[str, int]:
    """iptables -L PControls -v -x -n → {來源 IP 或 MAC: 擋掉的封包數}（只看 DROP）。"""
    out: dict[str, int] = {}
    for line in txt.splitlines():
        f = line.split()
        if len(f) < 9 or f[2] != "DROP" or not f[0].isdigit():
            continue
        key = f[f.index("MAC") + 1].lower() if "MAC" in f else f[7]
        if key == "0.0.0.0/0":
            continue
        out[key] = out.get(key, 0) + int(f[0])
    return out


def _spread(inc: int, t0: float, t1: float) -> dict[str, int]:
    """t0～t1 之間多出來的量，照每一天佔的時間分（餘數算在最後一天）。"""
    parts: list[tuple[str, float]] = []
    t = t0
    while t < t1:
        d = date.fromtimestamp(t)
        end = min(t1, time.mktime((d + timedelta(days=1)).timetuple()))
        parts.append((d.isoformat(), end - t))
        t = end
    out: dict[str, int] = {}
    left = inc
    for i, (d, sec) in enumerate(parts):
        n = left if i == len(parts) - 1 else int(inc * sec / (t1 - t0))
        out[d] = out.get(d, 0) + n
        left -= n
    return out


def pc_add(s: dict[str, Any], counts: dict[str, int], today: str, ident: Any = None, now: float | None = None) -> None:
    """把這次讀到的累計數，加成今天的增加量。
    - 路由器重開防火牆時，整張表的累計一起歸零。看得出重開過的兩種跡象：有一條規則的數字變小了；
      或認得的裝置換了一種寫法（IP ↔ MAC，見下面）。重開過的那一次，每一條都從 0 算起
      （只看自己有沒有變小的話，重開後馬上衝過舊數字的那一台會被少算，真的暴增反而看不到）
    - 路由器每次重開防火牆，同一台有時寫成 IP 的規則、有時寫成 MAC 的規則（看當時它認不認得那台）。
      last 照規則記（每條規則自己一個累計數），每天的數字照 ident(規則) 記在同一台底下，不然換個寫法就像多了一台「平常 0 次」的新裝置
    - now：這次是什麼時候讀的。跟上次隔超過 PC_GAP（中控停過、路由器沒回），中間多出來的照時間分到各天，不全部算在今天"""
    days = s.setdefault("days", {})
    if not counts:  # 沒讀到東西：不要當成規則全部不見了
        return
    ident = ident or (lambda k: k)
    last = s.setdefault("last", {})
    known = {ident(k) for k in last}
    gone = [k for k in last if k not in counts]
    flip = {ident(k) for k in gone} & {ident(k) for k in counts if k not in last}  # 同一台的舊寫法不見、新寫法出現
    reset = bool(flip) or any(v < last[k] for k, v in counts.items() if k in last)
    for k in gone:  # 規則不見了：它的累計數也沒了，下次再出現是從 0 開始
        del last[k]
    at = s.get("at")
    for k, v in counts.items():
        prev, who = last.get(k), ident(k)
        if prev is None:
            inc = v if who in known else 0  # 認得的裝置換了寫法：新規則從 0 數起；真的第一次看到的只記起點
        else:
            inc = v if reset else v - prev
        last[k] = v
        share = _spread(inc, at, now) if now and at and now - at > PC_GAP else {today: inc}
        for d, n in share.items():
            day = days.setdefault(d, {})
            day[who] = day.get(who, 0) + n
    days.setdefault(today, {})
    if now:
        s["at"] = round(now)
    keep = sorted(days)[-PC_KEEP_DAYS:]
    s["days"] = {d: days[d] for d in keep}


def pc_rekey(s: dict[str, Any], ident: Any) -> set[str]:
    """以前照規則（IP 或 MAC）分開記的每天數字，合到同一台底下。回傳這次被合併的那幾台（沒有就是空的）。"""
    merged: set[str] = set()
    for d, day in (s.get("days") or {}).items():
        new: dict[str, int] = {}
        for k, n in day.items():
            who = ident(k)
            new[who] = new.get(who, 0) + n
            if who != k:
                merged.add(who)
        s["days"][d] = new
    return merged


def pc_usual(days: dict[str, dict[str, int]], today: str, k: str) -> float | None:
    """這台平常一天被擋幾次。還不知道就回 None（沒有紀錄不等於「平常 0 次」）。
    - 看它自己「有在動」（不是 0）的最近 7 天，在留著的 21 天裡找：關機、不在家的日子不算進平常，
      不然關了幾天再打開，就會被說成「平常 0 次、今天暴增」
    - 有在動的日子不到 3 天：有 3 天以上的紀錄就照紀錄算（一直是 0 的，平常就是 0）；紀錄也不到 3 天就是還不知道"""
    own = [days[d][k] for d in sorted(days) if d < today and k in days[d]]
    active = [n for n in own if n > 0][-7:]
    if len(active) >= PC_OWN:
        return statistics.median(active)
    return statistics.median(own[-7:]) if len(own) >= PC_OWN else None


def pc_spikes(days: dict[str, dict[str, int]], today: str) -> list[tuple[str, int, float | None]]:
    """今天比「這台自己」平常（pc_usual）多 PC_TIMES 倍（而且超過 PC_MIN）的：(key, 今天, 平常)。
    還不知道平常多少的（剛加進封鎖名單的、路由器換了寫法的，第一天都會像突然暴增）不拿自己比；
    但量大到比家裡任何一台平常的 PC_TIMES 倍還多、而且超過 PC_NEW_MIN，還是要講：(key, 今天, None)。
    不然一台從第一天就很誇張的裝置永遠不會被講（三天後它自己的「平常」就是那個誇張的數字）。"""
    now = days.get(today) or {}
    usual = {k: pc_usual(days, today, k) for k in now}
    top = max((u for u in usual.values() if u is not None), default=0)
    out: list[tuple[str, int, float | None]] = []
    for k, n in now.items():
        u = usual[k]
        if u is None:
            if n >= max(PC_NEW_MIN, PC_TIMES * top):
                out.append((k, n, None))
        elif n >= PC_MIN and n >= PC_TIMES * max(u, 1):
            out.append((k, n, u))
    return out


# ---------- 攝影機 ----------

def night_entries(log: list[dict[str, Any]], faces: list[dict[str, Any]], now: float, done: set[float]) -> list[dict[str, Any]]:
    """凌晨進門、又找不到家人的線索的那幾筆（進門後等 PHONE_GAP 秒，手機有時間連上 Wi-Fi 才判斷）。"""
    out = []
    for e in log:
        t = e.get("t") or 0
        if e.get("door") != "in" or t in done or not in_window(t, NIGHT_IN) or now - t < PHONE_GAP or now - t > 6 * 3600:
            continue
        went_out = any(x.get("door") == "out" and t - OUT_GAP <= (x.get("t") or 0) <= t for x in log)
        phone = any(x.get("home") is True and x.get("name") and abs((x.get("t") or 0) - t) <= PHONE_GAP for x in log)
        face = any(f.get("kind") == "family" and abs((f.get("t") or 0) - t) <= FACE_GAP for f in faces)
        if not (went_out or phone or face):
            out.append(e)
    return out


def night_groups(visits: list[dict[str, Any]], same: float, now: float) -> list[list[dict[str, Any]]]:
    """7 天內晚上來的不認得的人，外觀像的分一群；出現在 NIGHTS_MIN 個以上不同晚上的群才回傳。"""
    import numpy as np

    from .reid import _unit

    groups: list[dict[str, Any]] = []
    for v in sorted(visits, key=lambda x: x["t"]):
        if now - v["t"] > 7 * 86400 or not in_window(v["t"], NIGHT) or v.get("emb") is None:
            continue
        e = _unit(v["emb"])
        best = max(groups, key=lambda g: float(e @ g["emb"]), default=None)
        if best is not None and float(e @ best["emb"]) >= same:
            best["visits"].append(v)
            best["emb"] = _unit(np.mean([_unit(x["emb"]) for x in best["visits"]], axis=0))
        else:
            groups.append({"emb": e, "visits": [v]})
    return [g["visits"] for g in groups if len({night_of(v["t"]) for v in g["visits"]}) >= NIGHTS_MIN]


class SecWatch:
    def __init__(self, hub: "Hub", data_dir: Path) -> None:
        self.hub = hub
        self.path = data_dir / "secwatch.json"
        self.s: dict[str, Any] = {"since": time.time(), "notify": {}, "findings": [], "keys": [], "ports": {}, "port_base": {},
                                  "versions": {}, "cve": {}, "pc": {}, "night_done": [], "loiter_done": [], "nights_done": [],
                                  "host_base": None, "host_ports": [], "host_at": 0, "deps": {}, "ai": {"on": False}, "nas": [], "expect": [],
                                  "aip": {"last": 0, "days": {}}, "rlog": {"last": 0}, "daily": {}}
        try:
            self.s.update(json.loads(self.path.read_text("utf-8")))
        except FileNotFoundError:
            pass
        except Exception:  # noqa: BLE001
            _LOGGER.exception("讀 secwatch.json 失敗，重新開始")
        if tidy(self.s["findings"]):
            self.save()
        self.s["notify"].setdefault("daily", True)  # 一天最多一則、有異常才有：預設就通知
        self.on_real: Any = None  # 主程式接上：Claude 判定是真的 → 在路由器封鎖來源（回傳 {"ip","t","days"} 或 None）
        self.on_unblock: Any = None  # 主程式接上：家人把封鎖過的那一筆標成誤報 → 解除
        self.daily_fn: Any = None  # 主程式接上：每天一次的總結
        self.daily_busy = False
        self.scan_busy = False
        self.cve_busy = False
        self.scan_error: str | None = None
        self._pc_at = 0.0
        self._aip_at = 0.0
        self.aip_error: str | None = None
        self._started = time.time()
        self.ai_home: Any = None  # 主程式接上：家裡的對外 IP、網址（送給 Claude 前遮掉）
        self.ai_error: str | None = None
        self._ai_busy = False
        self.recon_fn: Any = None  # 主程式接上：現在看得到的慢慢偵察樣子
        self.notes: Any = None  # 主程式接上：攻擊者筆記（attacknotes.py）
        self.notes_fn: Any = None  # 主程式接上：更新攻擊者筆記（每週一次）
        self.ai_context: Any = None  # 主程式接上：紀錄裡外面的 IP 以前做過什麼（證據、慢慢偵察、網路業者）
        self.tor_fn: Any = None  # 主程式接上（Recon）：每天更新一次 Tor 出口清單
        self._tor_busy = False

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, ensure_ascii=False), "utf-8")
        tmp.replace(self.path)

    # ---- 記一筆 ----
    def add(self, kind: str, key: str, title: str, detail: str, link: str | None = None, priority: str = "high", where: str | None = None, bg: bool = False, sev: str | None = None,
            src: str | None = None) -> bool:
        """記一筆。sev：同一類裡有輕重之分時，這一筆的嚴重程度（high/mid/low，畫面上的標籤），沒給就照類別。bg：不是「發生了事」，是原本就這樣的狀況（第一次掃到就開著的埠、第一次查到的舊漏洞）→ 收在「原本就這樣」，不通知。"""
        if key in self.s["keys"]:
            return False
        self.s["keys"] = (self.s["keys"] + [key])[-2000:]
        f = {"t": round(time.time()), "kind": kind, "title": title, "detail": detail}
        if bg:
            f["bg"] = True
        if link:
            f["link"] = link
        if where:
            f["where"] = where
        if sev:
            f["sev"] = sev
        if src:  # 外面的來源 IP（App 自己記的，不是從文字裡抓的：文字有一部分是攻擊者寫的）
            f["src"] = src
        self.s["findings"] = (self.s["findings"] + [f])[-FIND_KEEP:]
        _LOGGER.info("安全巡查：%s・%s", title, detail)
        if self.s["notify"].get(kind) and not bg:
            self.hub.notifier.mark(*(("door", link) if link else ("sec", "inside" if kind in ("cve", "ports") else "story")))  # 攝影機看到的算門口
            self.hub.notifier.send(title, f"{detail}・位置：{where}" if where else detail, priority)
        self.save()
        return True

    def mark_false(self, kind: str, words: list[str], reword) -> int:
        """把已經記下的某幾筆標成誤報（紀錄留著，標題前面加「誤報：」），內容用 reword(原文) 改寫成實際發生的事。
        以前標過、內容還是舊說法的也一起改寫。reword 回 None 就不動。"""
        n = 0
        for f in self.s["findings"]:
            if f["kind"] != kind:
                continue
            was = f["title"].startswith("誤報：")
            if not was and not any(w in f["detail"] for w in words):
                continue
            text = reword(f["detail"])
            if not was:
                f["title"] = "誤報：" + f["title"]
            elif not text:
                continue
            if text:
                f["detail"] = text
            f["bg"] = True
            f.setdefault("mark", {"v": "false", "by": "auto", "t": round(time.time())})
            n += 1
        if n:
            self.save()
        return n

    # ---- NAS：登入讀 DSM 版本（nasver.py）。密碼只在 secrets.json ----
    def _secret_file(self) -> Path:
        return self.path.parent / "secrets.json"

    def _nas_pw(self) -> dict[str, str]:
        try:
            return json.loads(self._secret_file().read_text("utf-8")).get("nas_pw") or {}
        except Exception:  # noqa: BLE001
            return {}

    def _nas_pw_set(self, url: str, pw: str | None) -> None:
        path = self._secret_file()
        try:
            data = json.loads(path.read_text("utf-8"))
        except Exception:  # noqa: BLE001
            data = {}
        pws = data.setdefault("nas_pw", {})
        if pw is None:
            pws.pop(url, None)
        else:
            pws[url] = pw
        tmp = path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), "utf-8")
        tmp.chmod(0o600)
        tmp.replace(path)

    async def nas_set(self, url: str, user: str, password: str) -> None:
        """加一台 NAS（或換帳號密碼）：先登入試一次，成功才存。"""
        from . import nasver  # noqa: PLC0415

        url, user = nasver.clean_url(url), user.strip()
        if not user or not password:
            raise ValueError("帳號和密碼都要填")
        info = await asyncio.to_thread(nasver.dsm_info, url, user, password)
        self._nas_pw_set(url, password)
        self.s["nas"] = [n for n in self.s["nas"] if n["url"] != url] + [{"url": url, "user": user, **info, "at": time.time(), "error": None}]
        self._nas_judge()
        self.save()

    def nas_del(self, url: str) -> None:
        self._nas_pw_set(url, None)
        self.s["nas"] = [n for n in self.s["nas"] if n["url"] != url]
        self._nas_judge()
        self.save()

    def nas_known(self, rows: list[dict[str, Any]]) -> None:
        """資安中心知道的 NAS 版本（不用登入問到的、家人填的）：[{"mac", "ip", "name", "model", "v"}]。"""
        from . import nasver  # noqa: PLC0415

        out = []
        for r in rows[:10]:
            v = r.get("v")
            ok = isinstance(v, list) and len(v) == 5 and all(isinstance(x, int) for x in v)
            out.append({"url": f"seen:{str(r.get('mac'))[:20]}", "ip": str(r.get("ip") or "")[:40], "model": str(r.get("name") or r.get("model") or "NAS")[:40],
                        "ver": v if ok else None, "version": nasver.ver_text(tuple(v)) if ok else None, "at": time.time()})
        self.s["nas_seen"] = out
        self._nas_judge()
        self.save()

    def _all_nas(self) -> list[dict[str, Any]]:
        """登入讀的，加上資安中心知道的（同一台只算一次）。"""
        return [*self.s["nas"], *(n for n in self.s.get("nas_seen") or [] if not any(f"//{n['ip']}:" in x["url"] + ":" for x in self.s["nas"]))]

    async def _nas_read(self) -> None:
        from . import nasver  # noqa: PLC0415

        pws = self._nas_pw()
        for n in self.s["nas"]:
            try:
                n.update(await asyncio.to_thread(nasver.dsm_info, n["url"], n["user"], pws.get(n["url"]) or ""), at=time.time(), error=None)
            except Exception as err:  # noqa: BLE001
                n["error"] = str(err)[:200]
                _LOGGER.info("讀 NAS（%s）版本失敗：%s", n["url"], err)

    def _nas_judge(self) -> None:
        """有 NAS 的版本了：DSM 的每個漏洞標上哪幾台會中（mine）；還沒補的記一筆（一台、一個版本一筆）。"""
        from . import nasver  # noqa: PLC0415

        nas = [n for n in self._all_nas() if n.get("ver")]
        for c in (self.s["cve"] or {}).get("items") or []:
            if c.get("model") != DSM:
                continue
            c.pop("mine", None)
            if nas:
                got = {n["url"]: nasver.affected(c.get("desc") or "", tuple(n["ver"])) for n in nas}
                c["mine"] = "hit" if any(v is True for v in got.values()) else "unknown" if any(v is None for v in got.values()) else "fixed"
                c["hit"] = [u for u, v in got.items() if v is True]
        for n in nas:
            hit = [c for c in (self.s["cve"] or {}).get("items") or [] if n["url"] in (c.get("hit") or []) and (c.get("score") or 0) >= CVE_MIN]
            n["hits"] = len(hit)
            if hit:
                top = max(c.get("score") or 0 for c in hit)
                ids = "、".join(c["id"] for c in sorted(hit, key=lambda c: -(c.get("score") or 0))[:6]) + (f" 等 {len(hit)} 個" if len(hit) > 6 else "")
                self.add("cve", f"nas-{n['url']}-{n['version']}-{len(hit)}", f"NAS {n['model']} 有 {len(hit)} 個還沒補的漏洞（最高 {top} 分）",
                         f"現在是 DSM {n['version']}。{ids}。到 NAS 的 控制台 → 更新和還原 更新 DSM 就會補好", priority="default")

    def expect(self, what: str, value: str, why: str, minutes: int = 15) -> dict[str, Any]:
        """預告一件等一下會在樹莓派上發生的事（Claude 開預覽埠、更新檢查程式）：到時候那一筆會標「預告過」、收起來。
        只收兩種：只開在本機的埠（port，value 是埠號）、檢查程式 hoststatus.py 被改（self）。金鑰、帳號、sudo、排程、服務、容器、對外的埠都不能預告。"""
        if what not in ("port", "self"):
            raise ValueError("只能預告本機的埠（port）或檢查程式更新（self）")
        if what == "port" and not (value.isdigit() and 1024 <= int(value) <= 65535):
            raise ValueError("埠號要是 1024～65535")
        why = " ".join(why.split())[:120]
        if not why:
            raise ValueError("要寫為什麼")
        now = time.time()
        e = {"what": what, "value": value if what == "port" else "", "why": why, "at": now, "until": now + 60 * max(1, min(60, int(minutes)))}
        self.s["expect"] = ([x for x in self.s["expect"] if x["until"] + EXPECT_LAG > now] + [e])[-20:]
        _LOGGER.info("安全巡查：預告 %s %s（%s）到 %s", what, e["value"], why, time.strftime("%H:%M", time.localtime(e["until"])))
        self.save()
        return e

    def mark(self, t: int, title: str, v: str | None) -> None:
        """家人標一筆是「真的」、「誤報」「演習」（故意測試偵測器的）還是「是我做的」（mine：事情是真的，但是自己人，不扣分）；None＝取消。標成誤報的收到下面，紀錄留著。"""
        if v is not None and v not in MARK_TEXT:
            raise ValueError("只能標真的、誤報、演習或是我做的")
        f = next((f for f in self.s["findings"] if f["t"] == t and f["title"] == title), None)
        if f is None:
            raise ValueError("找不到這一筆")
        if v is None:
            f.pop("mark", None)
        else:
            f["mark"] = {"v": v, "by": "user", "t": round(time.time())}
        if v == "real" and f.get("was"):  # 程式自己更正成誤報的，家人說是真的：還原成原本記的
            f["title"], f["detail"] = f["was"]["title"], f["was"]["detail"]
            f.pop("bg", None)
            f.pop("was", None)
        if v == "false" and f.get("block") and self.on_unblock:
            self.on_unblock(f["block"]["ip"])
            f["block"]["off"] = round(time.time())
        self.save()

    def _examples(self, kind: str, home: set[str], names: set[str], skip: dict[str, Any]) -> list[dict[str, str]]:
        """家人以前標過的同一類紀錄（最新 6 筆），給 Claude 參考。"""
        from . import secai  # noqa: PLC0415

        got = [f for f in self.s["findings"] if f["kind"] == kind and f.get("mark") and f is not skip][-6:]
        return [{"title": secai.redact(f["title"].removeprefix("誤報："), home, names)[:120], "detail": secai.redact(f["detail"], home, names)[:300],
                 "family_says": MARK_TEXT[f["mark"]["v"]]} for f in got]

    def _context(self, f: dict[str, Any], home: set[str] = frozenset()) -> dict[str, Any]:
        """給 Claude 的前後文：同一個來源以前的紀錄和 Claude、家人的判斷；樹莓派變動前後自己做的事；外面的 IP 以前做過什麼。"""
        ctx: dict[str, Any] = {}
        ips = set(_OUT_IP.findall(f["title"] + " " + f["detail"])) - set(home)  # 家裡自己的對外 IP 不算來源
        same = [x for x in self.s["findings"] if x is not f and x["t"] < f["t"] and (x["title"].removeprefix("預告過：").removeprefix("自己的改動：") == f["title"]
                                                                                   or any(ip in x["detail"] for ip in ips))][-4:]
        if same:
            ctx["earlier_records"] = [{"when": time.strftime("%m/%d %H:%M", time.localtime(x["t"])), "title": x["title"][:80], "detail": x["detail"][:160],
                                       **({"claude_said": x["ai"]["v"]} if x.get("ai") else {}),
                                       **({"family_says": MARK_TEXT[x["mark"]["v"]]} if x.get("mark") else {})} for x in same]
        if f["kind"] == "host":
            near = [x for x in self.s["findings"] if x["kind"] == "host" and x is not f and abs(x["t"] - f["t"]) <= 7200
                    and (x.get("bg") or (x.get("mark") or {}).get("v") == "drill")]
            if near:
                ctx["own_changes_nearby"] = [{"when": time.strftime("%H:%M", time.localtime(x["t"])), "title": x["title"][:80],
                                              **({"drill": True} if (x.get("mark") or {}).get("v") == "drill" else {})} for x in near[-6:]]
            live = [e for e in self.s["expect"] if e["at"] - 3600 <= f["t"] <= e["until"] + 3600]
            if live:
                ctx["announced_nearby"] = [{"what": e["what"], "value": e["value"], "why": e["why"][:80]} for e in live[-4:]]
            ctx["app_restarted"] = time.strftime("%m/%d %H:%M", time.localtime(self._started))
        if ips and self.ai_context:
            try:
                ctx["outside_sources"] = self.ai_context(sorted(ips)[:3])
            except Exception:  # noqa: BLE001
                _LOGGER.exception("整理外面 IP 的前後文失敗")
        return ctx

    # ---- 請 Claude 看每一筆新紀錄（secai.py）：只給意見 ----
    def set_ai(self, on: bool) -> None:
        if on and not self.hub.assistant.configured:
            raise ValueError("還沒設定 Anthropic API 金鑰（設定 → 問家裡）")
        self.s["ai"] = {"on": bool(on), "since": time.time() - AI_BACK if on else None}
        self.ai_error = None
        self.save()

    def _ai_score(self) -> dict[str, int]:
        """Claude 的判斷跟家人標的一樣幾次（Claude 說不確定的不算）。"""
        both = [(f["ai"]["v"], f["mark"]["v"]) for f in self.s["findings"] if f.get("ai") and f.get("mark") and f["ai"]["v"] != "unsure"]
        return {"compared": len(both), "agree": sum(1 for a, m in both if a == m)}

    def _ai_names(self) -> set[str]:
        names = set(self.hub.netwatch.ip_names().values()) | {self.hub.name(p) for p in self.hub.plugs.values()}
        for key, h in ((self.s["ports"] or {}).get("hosts") or {}).items():
            names |= {self._name(key, h), h.get("name") or ""}
        days = self.s["pc"].get("days") or {}
        names |= {self._dev_name(k) for d in sorted(days)[-2:] for k in days[d]}  # 被擋的裝置（紀錄裡會寫它的名字）
        return {n for n in names if n and not n.replace(".", "").isdigit()}

    async def _ai(self) -> None:
        """一次看一筆還沒看過的新紀錄（「原本就這樣」的不看）；失敗 3 次就不再試。"""
        from . import secai  # noqa: PLC0415

        ai = self.s.get("ai") or {}
        if not ai.get("on") or self._ai_busy or not self.hub.assistant.configured:
            return
        f = next((f for f in self.s["findings"] if not f.get("bg") and "ai" not in f and f["t"] >= (ai.get("since") or 0) and f.get("ai_try", 0) < 3), None)
        if f is None:
            return
        self._ai_busy = True
        try:
            home, names = set(self.ai_home() if self.ai_home else ()), self._ai_names()
            ctx = secai.redact(json.dumps(self._context(f, home), ensure_ascii=False), home, names)
            got, usd = await secai.judge(self.hub.assistant, KINDS.get(f["kind"], f["kind"]), secai.redact(f["title"], home, names), secai.redact(f["detail"], home, names),
                                         self._examples(f["kind"], home, names, f), ctx if ctx != "{}" else None)
            f["ai"] = {**got, "t": round(time.time()), "usd": round(usd, 4)}
            f.pop("ai_try", None)
            if got["v"] == "real" and f.get("src") and self.on_real and not (f.get("mark") or {}).get("v") in NOT_NEWS:
                try:
                    blk = await self.on_real(f)
                    if blk:
                        f["block"] = blk
                except Exception:  # noqa: BLE001
                    _LOGGER.exception("封鎖 Claude 判定的來源失敗")
            self.ai_error = None
            self.hub.store.save()
        except Exception as err:  # noqa: BLE001
            f["ai_try"] = f.get("ai_try", 0) + 1
            self.ai_error = str(err)[:200]
            _LOGGER.info("請 Claude 看安全巡查紀錄失敗：%s", err)
        finally:
            self._ai_busy = False
            self.save()

    def daily_records(self, now: float) -> list[dict[str, Any]]:
        """給每天總結用：過去 24 小時的紀錄。家人已經標成誤報或演練的不送（已經處理完，不該再被當成今天的事）。"""
        out = []
        for f in self.s["findings"]:
            mark = (f.get("mark") or {}).get("v")
            if f["t"] < now - 86400 or f.get("bg") or f["kind"] == "daily" or mark in NOT_NEWS:
                continue
            out.append({"when": time.strftime("%m/%d %H:%M", time.localtime(f["t"])), "kind": KINDS.get(f["kind"], f["kind"]), "title": f["title"][:80], "detail": f["detail"][:200],
                        **({"claude_said": f["ai"]["v"]} if f.get("ai") else {}), **({"family_says": mark} if mark else {})})
        return out[-25:]

    async def _daily(self) -> None:
        """每天一次：Claude 把過去 24 小時合起來看。不尋常才記一筆（會通知）；平常只留一句話在畫面上。失敗就明天再試。"""
        today = date.today().isoformat()
        redo = (self.s.get("daily") or {}).get("redo") or [None, 0]
        redo = redo if redo[0] == today else None  # 今天的總結重做過（它根據的紀錄被更正了）：重做的那一次有不尋常，要另外記一筆、照樣通知
        try:
            got = await self.daily_fn()
            self.s["daily"] = {"day": today, "at": round(time.time()), "unusual": bool(got["unusual"]), "text": got["text"], **({"redo": redo} if redo else {})}
            if got["unusual"]:
                self.add("daily", f"daily-{today}" + (f"-r{redo[1]}" if redo else ""), "每天總結：有不尋常的地方", got["text"], priority="default", sev="mid")
        except Exception as err:  # noqa: BLE001
            self.s["daily"] = {**(self.s.get("daily") or {}), "day": today, "error": str(err)[:200]}
            _LOGGER.info("每天總結失敗：%s", err)
        finally:
            self.daily_busy = False
            self.save()

    def set_notify(self, kind: str, on: bool) -> None:
        if kind not in KINDS:
            raise ValueError("沒有這一項")
        self.s["notify"][kind] = bool(on)
        self.save()

    # ---- 每分鐘 ----
    async def tick(self) -> None:
        now = time.time()
        self._night_in(now)
        self._loiter(now)
        await self._ai()
        if int(now) // 60 % 30 == 0:
            self._nights(now)
        if now - self._pc_at >= PC_EVERY:
            self._pc_at = now
            await self._pcontrols()
        if now - self._aip_at >= AIP_EVERY:
            self._aip_at = now
            await self._aiprot()
            await self._router_logins()
        up = now - self._started
        if (self.daily_fn and not self.daily_busy and up > 600 and (self.s.get("ai") or {}).get("on") and self.hub.assistant.configured
                and datetime.now().hour >= DAILY_HOUR and (self.s.get("daily") or {}).get("day") != date.today().isoformat()):
            self.daily_busy = True
            self.hub._spawn(self._daily())
        if up > 120 and not self.hub.geo.busy and not self.hub.geo.path.exists():
            self.hub._spawn(self.hub.geo.refresh())  # 安全頁地圖用的 IP 位置資料庫：第一次開機就下載
        last_scan = (self.s["ports"] or {}).get("at") or 0
        dt = datetime.now()
        if not self.scan_busy and up > 300 and (not last_scan or (dt.weekday() == SCAN_WEEKDAY and dt.hour == SCAN_HOUR and now - last_scan > 6 * 86400)):
            self.hub._spawn(self.scan())
        if not self.cve_busy and up > 600 and now - ((self.s["cve"] or {}).get("at") or 0) > CVE_EVERY:
            self.hub._spawn(self.check_versions())
        self._host()
        if self.tor_fn and not self._tor_busy and up > 600 and self.tor_fn.tor_due():
            self._tor_busy = True
            self.hub._spawn(self._tor())
        if self.recon_fn and int(now) // 60 % 60 == 7:
            self._recon()
        if self.notes:
            self.notes.flush()
        if (self.notes_fn and self.notes and int(now) // 60 % 60 == 17 and up > 600 and (self.s.get("ai") or {}).get("on")
                and self.hub.assistant.configured and self.notes.due()):
            self.hub._spawn(self.notes_fn())

    # ---- 樹莓派上的痕跡（hoststatus.timer 用 root 每 5 分鐘讀一次） ----
    def _host(self) -> None:
        try:
            d = json.loads((self.hub.store.dir / "hoststatus.json").read_text("utf-8"))
        except (OSError, ValueError):
            return
        cur, at = d.get("tripwire"), d.get("at") or 0
        if not isinstance(cur, dict) or "error" in cur or at <= self.s["host_at"]:
            return
        self.s["host_at"] = at
        base = self.s["host_base"]
        known = set(self.s["host_ports"]) | DECOY_PORTS
        changes = host_diff(base, cur, known) if base else []
        self.s["host_base"] = cur
        self.s["host_ports"] = sorted(known | set(cur.get("ports") or []))
        new_ports = [p for p in cur.get("ports") or [] if p not in known and p not in ((base or {}).get("ports") or [])]
        why = cur.get("why") or {}
        for i, (title, detail, items, level) in enumerate(changes):
            key = f"host-{round(at)}-{i}"
            own = [why.get(x) for x in items]
            exp = expected(self.s["expect"], title, new_ports, at)
            if items and all(own):  # 看得出是誰改的（系統更新、App 更新、Claude 開的）：紀錄照留，收到「原本就這樣」，不通知
                self.add("host", key, f"自己的改動：{title}", f"{detail}。看得出是{'；'.join(dict.fromkeys(own))}", bg=True)
            elif exp:  # 預告過的：同上
                self.add("host", key, f"預告過：{title}", f"{detail}。事先預告過：{exp}", bg=True)
            else:
                self.add("host", key, title, detail + (HOST_SERIOUS if level == "high" else HOST_CHECK),
                         priority="high" if level == "high" else "default", sev=level)
        self.save()

    async def _tor(self) -> None:
        try:
            await asyncio.to_thread(self.tor_fn.refresh_tor)
        finally:
            self._tor_busy = False

    def _recon(self) -> None:
        from .recon import SIGNAL_TEXT

        try:
            groups = self.recon_fn()
        except Exception:  # noqa: BLE001
            _LOGGER.exception("看慢慢偵察失敗")
            return
        for g in groups:
            who = g["org"] or g["key"]
            for sig in g["signals"]:
                if sig not in RECON_FIND:
                    continue
                detail = f"{who}：{g['nips']} 個 IP、{g['weeks']} 週裡來過 {g['days']} 天、試過 {g['npaths']} 種網址（例如 {'、'.join(g['paths'][:3])}）"
                if sig == "relay":
                    nets = "、".join(f"{n['name']}（{n['n']}）" for n in g["nets"][:5])
                    detail = f"同一支工具（{g['tool'][:60]}）{g['span']} 秒內從 {len(g['nets'])} 個不同的網路來：{nets}。是代理池在換出口，真的人在後面看不到"
                self.add("recon", f"recon-{sig}-{g['key']}", f"有人在慢慢偵察：{SIGNAL_TEXT[sig]}", detail, priority="default")

    # ---- 家裡的位置：在地圖上的房間，或連在哪台基地台 ----
    def where(self, key: str) -> str | None:
        """裝置（MAC 或 IP）在家裡哪裡：地圖上放了就說房間；不然說連哪台基地台（基地台在哪個房間）、有線還是哪個 Wi-Fi。"""
        from .zones import inside

        r = self.hub.router
        mac = r.canon(key) if ":" in key else next((m for m, c in r.clients.items() if c.get("ip") == key), None)
        if mac is None:
            return None
        fp = self.hub.store.data.get("floorplan") or {}
        rooms = fp.get("rooms") or []
        items = fp.get("items") or {}

        def room_at(it: dict[str, Any] | None) -> str | None:
            if not it or it.get("x") is None:
                return None
            pt = (it["x"], it["y"])
            return next((rm.get("name") for rm in rooms if rm.get("pts") and inside(pt, rm["pts"])), None)

        placed = room_at(items.get(mac))
        if placed:
            return f"地圖上放在{placed}"
        c = r.clients.get(mac) or {}
        node = next((n for n in r.nodes if n["mac"] == c.get("node")), None)
        if not node:
            return None
        ap = next((a for a in fp.get("aps") or [] if a.get("node") == node["mac"]), None)
        ap_name = (ap or {}).get("name") or node.get("model") or node["mac"]
        ap_room = room_at(items.get(f"ap:{ap['id']}")) if ap else None
        link = "有線" if c.get("wired") else f"{c.get('band') or ''} Wi-Fi".strip() + (f" 訊號 {c['rssi']}" if c.get("rssi") else "")
        return f"連{ap_name}{f'（{ap_room}）' if ap_room else ''}・{link}"

    def _name(self, key: str, h: dict[str, Any]) -> str:
        """掃描結果的裝置名稱：路由器只給 MAC 的，改用網路頁猜的名字（例如「Foscam 攝影機」）或網卡廠商。"""
        name = h.get("name") or h.get("ip") or key
        if ":" not in name:
            return name
        probe = (self.hub.store.data.get("net_probe") or {}).get(self.hub.router.canon(key)) or {}
        return probe.get("guess") or h.get("vendor") or name

    def _dev_name(self, key: str) -> str:
        """被擋的裝置（IP 或 MAC）的名字：插座用 App 裡取的名字，其他用網路頁的名字或猜的。"""
        mac = key.lower() if ":" in key else None
        plugs = [self.hub.name(p) for p in self.hub.plugs.values()
                 if getattr(p, "host", None) == key or (mac and (getattr(p, "device_key", None) or "").lower() == mac)]
        if plugs:
            return "、".join(dict.fromkeys(plugs))
        if ":" in key:
            label = ((self.hub.store.data.get("net_devices") or {}).get(self.hub.router.canon(key)) or {}).get("label")  # 家人在網路頁取的名字
            return label or self._name(key, {"name": self.hub.router.name_of(self.hub.router.canon(key))})
        return self.hub.netwatch.ip_names().get(key) or key

    # ---- 網路：掃描 ----
    def _targets(self) -> dict[str, str]:
        plugs = {p.host for p in self.hub.plugs.values() if getattr(p, "host", None)}
        names = self.hub.netwatch.ip_names()
        return {ip: n for ip, n in names.items() if ip.startswith(LAN) and ip not in plugs}

    async def scan(self) -> dict[str, Any]:
        if self.scan_busy:
            raise RuntimeError("正在掃")
        self.scan_busy = True
        try:
            targets = self._targets()
            if not targets:
                raise RuntimeError("還不知道家裡有哪些裝置（路由器沒連上）")
            proc = await asyncio.create_subprocess_exec(*NMAP, *sorted(targets), stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
            out, err = await asyncio.wait_for(proc.communicate(), 3600)
            if proc.returncode != 0:
                raise RuntimeError((err.decode(errors="replace").strip().splitlines() or ["nmap 失敗"])[-1])
            found = parse_nmap(out.decode(errors="replace"))
            hosts: dict[str, dict[str, Any]] = {}
            for ip, h in found.items():
                key = h["mac"] or ip
                hosts[key] = {**h, "ip": ip, "name": targets.get(ip) or h.get("vendor") or ip}
                hosts[key]["name"] = self._name(key, hosts[key])
            base = self.s["port_base"]
            new, risky = port_diff(base, hosts)
            day = date.today().isoformat()
            for key, ports in risky:
                h = hosts[key]
                self.add("ports", f"ports-risky-{key}-{'-'.join(str(p[0]) for p in ports)}", f"{h['name']} 開著要注意的埠",
                         f"{h['ip']}：{port_text(ports)}。第一次掃到就開著（不是新開的）；用不到的話最好關掉或只讓特定電腦連", where=self.where(key), bg=True)
            for key, ports in new:
                h = hosts[key]
                self.add("ports", f"ports-new-{key}-{day}", f"{h['name']} 多開了埠", f"{h['ip']}：{port_text(ports)}。是你裝了新東西就沒關係", where=self.where(key))
            for key, h in hosts.items():
                base[key] = [f"{p}/{proto}" for p, proto, _ in h["ports"]]
            self.s["ports"] = {"at": time.time(), "count": len(targets), "hosts": hosts}
            self.scan_error = None
            self.save()
            return self.s["ports"]
        except Exception as err:
            self.scan_error = str(err) or type(err).__name__
            raise
        finally:
            self.scan_busy = False

    # ---- 網路：韌體和漏洞 ----
    async def check_versions(self) -> dict[str, Any]:
        if self.cve_busy:
            raise RuntimeError("正在查")
        self.cve_busy = True
        try:
            items: list[dict[str, Any]] = []
            models: list[str] = []
            r = self.hub.router
            nw = self.hub.netwatch
            for raw, what, host in ((nw.router_raw, "路由器", None),
                                    (nw.node_raw, "節點", next((n.get("ip") for n in r.nodes if not n.get("main") and n.get("ip")), None))):
                if not raw or (what == "節點" and not host):
                    continue
                model = raw.get("productid") or what
                ver = f"{raw.get('buildno', '')}.{raw.get('extendno', '')}".strip(".")
                newer = None
                try:
                    flag = (await r.run_cmd("nvram get webs_state_flag; nvram get webs_state_info", host=host)).split()
                    if flag and flag[0] not in ("0", ""):
                        newer = flag[1] if len(flag) > 1 else "有"
                except Exception as err:  # noqa: BLE001
                    _LOGGER.info("讀%s新韌體失敗：%s", what, err)
                items.append({"what": f"{what} {model}", "ver": ver, "newer": newer})
                models.append(model)
                if newer:
                    self.add("cve", f"fw-{model}-{newer}", f"{what}有新韌體", f"{model} 現在 {ver}，可以更新到 {newer}（到路由器管理頁更新）", priority="default")
            plug_fw: dict[str, set[str]] = {}
            for info in self.hub.dev_info.values():
                if info.get("model"):
                    plug_fw.setdefault(info["model"], set()).add(info.get("fw") or "?")
            for m, vs in sorted(plug_fw.items()):
                items.append({"what": f"插座 {m}", "ver": "、".join(sorted(vs)), "newer": None})
                models.append(m)
            await self._nas_read()
            for n in self.s["nas"]:
                items.append({"what": f"NAS {n.get('model') or ''}".strip(), "ver": f"DSM {n['version']}" if n.get("version") else "讀不到", "newer": None})
            l4t = ((self.hub.netwatch._host() or {}).get("jetson") or {}).get("l4t")
            if l4t:
                items.append({"what": "Jetson（NVIDIA L4T）", "ver": l4t, "newer": None})
            models += EXTRA_MODELS
            cve = self.s["cve"]
            seen = set(cve.get("seen") or [])
            since = cve.get("at") or time.time() - 119 * 86400
            hits: list[dict[str, Any]] = list(cve.get("items") or [])
            first = not cve.get("at")  # 第一次查：查到的是過去 4 個月的，不是「新」的
            day = date.today().isoformat()
            for i, m in enumerate(dict.fromkeys(models)):
                if i:
                    await asyncio.sleep(7)  # NVD 沒有金鑰時每 30 秒最多 5 次
                try:
                    got = await asyncio.to_thread(nvd_search, m, since)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.info("查 NVD（%s）失敗：%s", m, err)
                    continue
                fresh = []
                for c in got:
                    if c["id"] in seen:
                        continue
                    seen.add(c["id"])
                    c["model"] = m
                    hits.append(c)
                    if (c.get("score") or 0) >= CVE_MIN:
                        fresh.append(c)
                if fresh:  # 一個產品一筆，不是一個漏洞一筆
                    title, detail = cve_text(m, fresh, first)
                    self.add("cve", f"cve-{m}-{day}", title, detail, priority="default", bg=first)
            try:
                self.s["deps"] = await asyncio.to_thread(audit_deps, self.hub.store.dir)
                for v in self.s["deps"].get("items") or []:
                    if v.get("sev") in ("HIGH", "CRITICAL"):
                        fix = f"，升到 {v['fixed']} 就好" if v.get("fixed") else ""
                        self.add("cve", f"dep-{v['id']}-{v['name']}", f"App 用的套件 {v['name']} 有漏洞（{SEV_TEXT.get(v['sev'], v['sev'])}）",
                                 f"{v['eco']} {v['name']} {v['ver']}・{v['id']}：{v['summary'][:140]}{fix}（請 Claude 升級）", priority="default")
            except Exception as err:  # noqa: BLE001
                _LOGGER.info("檢查 App 套件漏洞失敗：%s", err)
                self.s["deps"] = {**(self.s.get("deps") or {}), "error": str(err)[:200]}
            hits = sorted(hits, key=lambda c: c.get("published") or "", reverse=True)[:60]
            self.s["versions"] = {"at": time.time(), "items": items}
            self.s["cve"] = {"at": time.time(), "seen": sorted(seen)[-3000:], "items": hits, "models": list(dict.fromkeys(models))}
            self._nas_judge()
            self.save()
            return {"versions": self.s["versions"], "cve": hits}
        finally:
            self.cve_busy = False

    # ---- 網路：被擋的裝置 ----
    async def _pcontrols(self) -> None:
        r = self.hub.router
        if not r.configured:
            return
        try:
            counts = parse_pcontrols(await r.run_cmd(PC_CMD))
        except Exception as err:  # noqa: BLE001
            _LOGGER.info("讀路由器擋掉的封包失敗：%s", err)
            return
        today = date.today().isoformat()
        pc = self.s["pc"]
        merged = pc_rekey(pc, self._pc_ident)
        pc_add(pc, counts, today, self._pc_ident, time.time())
        if merged:
            self._pc_recheck(merged)
        for k, n, usual in pc_spikes(pc.get("days") or {}, today):
            name = self._dev_name(k)
            said = f"平常一天大約 {round(usual)} 次" if usual is not None else "還沒有它平常的紀錄，但比家裡任何一台平常都多很多"
            if self.add("callout", f"callout-{k}-{today}", f"{name} 今天一直想上網",
                        f"被路由器擋掉 {n} 次，{said}。可能是韌體在找雲端，也可能是被入侵在往外連。{self._pc_sites(k)}", where=self.where(k)):
                self.s["findings"][-1]["dev"] = k
        self.save()

    def _pc_ident(self, key: str) -> str:
        """路由器的一條規則（IP 或 MAC）是哪一台：認得出來就用 MAC，同一台的兩種寫法才會算在一起。"""
        if ":" in key:
            return key.lower()
        mac = next((p.device_key for p in self.hub.plugs.values() if getattr(p, "host", None) == key and getattr(p, "device_key", None)), None)
        if not mac:
            try:
                mac = self.hub.netwatch.ip_macs(True).get(key)
            except Exception:  # noqa: BLE001
                mac = None
        return mac.lower() if mac else key

    def _pc_sites(self, key: str) -> str:
        """插座最近最常查的網址（樹莓派的 DNS 紀錄），寫進紀錄裡，不用再另外查它想連去哪。沒有資料就空字串。
        - 只寫插座的：手機、電腦查了什麼不放進紀錄。DNS 紀錄是照 IP 記的，所以要路由器現在也說這個 IP 是這個插座才寫
          （插座換過 IP、舊的 IP 被手機拿去用的話，會寫到手機查的網址）
        - 網址是裝置自己查的，有可能被塞進奇怪的字：只收正常樣子的、每個最多 40 個字"""
        from . import dnsflow  # noqa: PLC0415

        plugs = [(p.host, (getattr(p, "device_key", None) or "").lower()) for p in self.hub.plugs.values()
                 if getattr(p, "host", None) and key in (p.host, (getattr(p, "device_key", None) or "").lower())]
        if not plugs:
            return ""
        try:
            now_macs = {ip: m.lower() for ip, m in self.hub.netwatch.ip_macs().items()}
        except Exception:  # noqa: BLE001
            return ""
        ips = sorted({ip for ip, mac in plugs if mac and now_macs.get(ip) == mac})
        devs = dnsflow.load(self.hub.store.dir).get("devices") or {}
        top = next((devs[ip]["top"] for ip in ips if (devs.get(ip) or {}).get("top")), [])
        sites = [x for x in (str(t[0]).lower() for t in top[:6] if t and t[0]) if SITE_OK.match(x)][:3]
        return f"它最近最常找的網址：{'、'.join(sites)}。" if sites else ""

    def _pc_recheck(self, merged: set[str]) -> None:
        """同一台的兩種寫法剛合起來算（merged：這次被合併的那幾台）→ 回頭看最近幾天記的「一直想上網」：
        合起來以後那一天其實沒有變多的，改成誤報、寫明原因。原本記的內容留著（f["was"]），家人標成「真的」會還原。
        - 只在真的有合併的時候做，而且只看被合併的那幾台：別的原因（紀錄不夠、跨過半夜）不會把一筆真的警告收掉
        - 用到它的每天總結（那一筆之後 24 小時內做的）加一句更正；今天的總結如果用到了，重做一次。家人標過的不動"""
        days = self.s["pc"].get("days") or {}
        now, fixed = time.time(), []
        for f in self.s["findings"]:
            if f["kind"] != "callout" or f.get("mark") or f["t"] < now - PC_RECHECK or f["title"].startswith("誤報："):
                continue
            day = date.fromtimestamp(f["t"]).isoformat()
            dev = f.get("dev")
            still = pc_spikes(days, day)
            if day not in days or (dev and (self._pc_ident(dev) not in merged or any(k == self._pc_ident(dev) for k, _n, _u in still))) or (not dev and still):
                continue
            who = self._pc_ident(dev) if dev else None
            usual, n = (pc_usual(days, day, who), days[day].get(who, 0)) if who else (None, 0)
            text = (PC_FALSE if not who else PC_FALSE_NEW if usual is None
                    else f"更正：同一台的兩種寫法（用 IP 記、用 MAC 記）合起來算以後，那天被擋 {n} 次，平常一天大約 {round(usual)} 次，沒有變多。不用處理")
            f["was"] = {"title": f["title"], "detail": f["detail"]}
            f["title"], f["detail"], f["bg"] = "誤報：" + f["title"], f"{text}\n原本記的：{f['was']['detail']}", True
            f["mark"] = {"v": "false", "by": "auto", "t": round(now)}
            fixed.append(f["t"])
        if not fixed:
            return
        _LOGGER.info("安全巡查：%d 筆「一直想上網」是計數器誤報，已更正", len(fixed))
        used = lambda t: any(a <= t <= a + 86400 for a in fixed)  # noqa: E731  每天總結看的是它之前 24 小時
        for f in self.s["findings"]:
            if f["kind"] == "daily" and used(f["t"]) and PC_FALSE_DAILY not in f["detail"]:
                f["detail"] += PC_FALSE_DAILY
        daily = self.s.get("daily") or {}
        if daily.get("day") == date.today().isoformat() and used(daily.get("at") or 0):
            was = daily.get("redo") or [None, 0]
            self.s["daily"] = {**daily, "day": None, "redo": [daily["day"], (was[1] if was[0] == daily["day"] else 0) + 1],
                               "unusual": False, "text": "今天的總結根據的是一筆計數器誤報，已經更正，會重做一次。"}

    async def _aiprot(self) -> None:
        """讀路由器 AiProtection 新擋下的事件 → 記到安全巡查（同一台同一天一筆；挖礦另外一筆、最嚴重）。"""
        r = self.hub.router
        if not r.configured:
            return
        st = self.s["aip"]
        first = not st.get("last")
        since = int(time.time() - AIP_FIRST) if first else int(st["last"])
        try:
            rows = parse_aip(await r.run_cmd(aip_cmd(since), timeout=60))
            bare = [x for x in rows if x["type"] == "3" and not x["dst"]]  # 新引擎只給網卡：查它現在的 IP
            where = {m.lower(): ip for ip, m in self.hub.netwatch.ip_macs().items()} if bare else {}
            for x in bare:
                x["dst"] = where.get(x["mac"]) or x["mac"]
            self.aip_error = None
        except Exception as err:  # noqa: BLE001
            self.aip_error = str(err)[:200]
            _LOGGER.info("讀路由器 AiProtection 紀錄失敗：%s", err)
            return
        st["last"] = max([since] + [x["t"] for x in rows]) if rows or not first else int(time.time())
        for x in rows:  # 每天每台幾次（給狀態看）
            d = st["days"].setdefault(time.strftime("%Y-%m-%d", time.localtime(x["t"])), {})
            k = x["mac"] if x["type"] != "3" else x["src"]
            d[k] = d.get(k, 0) + 1
        for day in sorted(st["days"])[:-31]:
            del st["days"][day]
        if not first:
            for g in aip_groups(rows):
                self._aip_record(g)
        self.save()

    async def _router_logins(self) -> None:
        """路由器有人登入（管理頁、SSH）、或有人試密碼 → 記到安全巡查。第一次只記下讀到哪裡（以前的不補記）。"""
        r = self.hub.router
        if not r.configured:
            return
        await self._logins_of(self.s.setdefault("rlog", {"last": 0}), None, "路由器")
        for n in r.nodes:
            if not n.get("main") and n.get("ip") and n.get("mac"):
                await self._logins_of(self.s.setdefault("rlog_nodes", {}).setdefault(n["mac"], {"last": 0}), n["ip"], f"節點 {n.get('model') or n['ip']} ")
        self.save()

    async def _logins_of(self, st: dict[str, Any], host: str | None, box: str) -> None:
        """其中一台（host 不給就是主路由器）的登入紀錄。box 是寫在提醒裡的名字。"""
        try:
            rows = parse_router_logins(await self.hub.router.run_cmd(RLOG_CMD, host=host, timeout=30), time.time())
        except Exception as err:  # noqa: BLE001
            _LOGGER.info("讀%s登入紀錄失敗：%s", box, err)
            return
        first = not st.get("last")
        new = [x for x in rows if x["t"] > (st.get("last") or 0)]
        st["last"] = max([st.get("last") or 0, int(time.time()) if first else 0] + [x["t"] for x in rows])
        if not first:
            pi = set(self.hub_ips())
            for x in typos(new):
                self._router_login_record(x, pi, box, f"{host}-" if host else "")

    def hub_ips(self) -> list[str]:
        """樹莓派自己的 IP（它用 SSH 讀路由器是正常的）。"""
        try:
            from . import tls as tlsmod
            return list(tlsmod.local_ips())
        except Exception:  # noqa: BLE001
            return []

    def _router_login_record(self, x: dict[str, Any], pi: set[str], box: str = "路由器", tag: str = "") -> None:
        ip, t = x["ip"], x["t"]
        if x["what"] == "ssh_ok" and ip in pi:
            return
        when = time.strftime("%m/%d %H:%M", time.localtime(t))
        day = time.strftime("%Y-%m-%d", time.localtime(t))
        dev = self._dev_name(ip) if ip.startswith(LAN) else ("VPN 連進來的裝置" if ip.startswith("10.16.") else ip)
        who = dev if dev == ip else f"{dev}（{ip}）"
        wrong = f"（先打錯 {x['typo']} 次密碼）" if x.get("typo") else ""
        if x["what"] == "web_ok":
            self.add("router", f"rlog-web-{tag}{t}-{ip}", f"有人登入{box}的管理頁",
                     f"{when} 從 {who} 登入{wrong}。是你就不用理；不是你的話，馬上改路由器的密碼，再找 Claude 一起查",
                     where=self.where(ip) if ip.startswith(LAN) else None, priority="default", sev="mid")
        elif x["what"] == "ssh_ok":
            self.add("router", f"rlog-ssh-{tag}{t}-{ip}", f"有人用 SSH 登入{box.strip()}",
                     f"{when} 從 {who} 用 SSH 登入{box.strip()}{wrong}（不是樹莓派自己）。是你就不用理；不是你的話，要當成路由器被闖進來：馬上找 Claude 一起查",
                     where=self.where(ip) if ip.startswith(LAN) else None, sev="high")
        else:
            how = "管理頁" if x["what"] == "web_fail" else "SSH"
            self.add("router", f"rlog-fail-{tag}{how}-{ip}-{day}", f"有人在試{box}{how}的密碼",
                     f"{when} 起 {who} 登入{box}{how}失敗。不是你打錯的話，表示家裡有裝置（或連進 VPN 的人）在猜密碼：查是哪一台",
                     where=self.where(ip) if ip.startswith(LAN) else None, sev="high")

    def _aip_record(self, g: dict[str, Any]) -> None:
        when = f"{time.strftime('%m/%d %H:%M', time.localtime(g['first']))}" + (f"～{time.strftime('%H:%M', time.localtime(g['last']))}" if g["last"] - g["first"] > 60 else "")
        top = "、".join(d for d, _ in sorted(g["dsts"].items(), key=lambda kv: -kv[1])[:4])
        if g["what"] == "ips":
            pi = g["dst"] in self.hub_ips()
            dev = "樹莓派" if pi else self._dev_name(g["dst"])
            head = (f"外面的 {g['src']} 在 {when} 對{dev}（{g['dst']}）發動 {g['n']} 次攻擊，路由器的雙向 IPS 全部擋下了"
                    f"（特徵編號 {'、'.join(sorted(g['ids']))[:40]}）。")
            if pi:  # 樹莓派本來就開給外面（App 的 9443、誘餌的 22／23／8080）：被打是預期的，路由器擋下就好，不是設定錯
                self.add("router", f"aip-ips-{g['src']}-{g['dst']}-{g['day']}", f"路由器擋下外面對{dev}的攻擊",
                         head + "樹莓派本來就對外開著 App（9443 埠，只給台灣）和誘餌（22、23、8080 埠），被掃描是正常的，不需要改連接埠轉送；"
                         "如果同一個來源一直回來，可以請 Claude 在路由器封鎖它",
                         where=self.where(g["dst"]), priority="default", sev="mid")
                return
            self.add("router", f"aip-ips-{g['src']}-{g['dst']}-{g['day']}", f"路由器擋下外面對{dev}的攻擊",
                     head + "這台裝置不應該從外面連得到，請檢查路由器的連接埠轉送", where=self.where(g["dst"]), src=g["src"])
            return
        dev = self._dev_name(g["mac"])
        if g["what"] == "own":
            to = "、".join(d for d in sorted(g["dsts"]) if d)[:80]
            self.add("router", f"aip-own-{g['mac']}-{g['day']}", f"{dev} {OWN_TITLE}", own_text(dev, when, g["n"], "、".join(sorted(g["ids"]))[:40], to),
                     where=self.where(g["mac"]), priority="default", sev="low" if g["n"] < OWN_MANY else "mid")
            return
        if g["what"] == "miner":
            self.add("router", f"aip-miner-{g['mac']}-{g['day']}", f"{dev} 上可能有挖礦程式",
                     f"{dev} 連挖礦程式內建的位址 {top} {g['n']} 次（{when}），路由器都擋下了。這表示那台裝置上很可能有挖礦程式在跑："
                     "先拔掉它的網路，再找 Claude 一起查是怎麼裝上去的", where=self.where(g["mac"]), sev="high")
            return
        label = AIP_TYPES.get(g["what"] == "cc" and "1" or "2")
        self.add("router", f"aip-{g['what']}-{g['mac']}-{g['day']}", f"{dev} 連到{label}，被路由器擋下",
                 f"{dev} 連 {top} {g['n']} 次（{when}），路由器都擋下了。多半是網頁廣告、追蹤或惡意網頁；"
                 "同一台常常出現的話，檢查它的瀏覽器擴充功能和最近裝的程式", where=self.where(g["mac"]), priority="default", sev="mid")

    # ---- 攝影機：半夜進門 ----
    def _night_in(self, now: float) -> None:
        log = self.hub.store.data.get("presence_log") or []
        for e in night_entries(log, self.hub.face_log.items, now, set(self.s["night_done"])):
            t = e["t"]
            self.s["night_done"] = (self.s["night_done"] + [t])[-200:]
            cam = e.get("cam")
            self.add("night_in", f"night-{t}", "半夜有人進門，沒認出是家人",
                     f"{datetime.fromtimestamp(t).strftime('%m/%d %H:%M')} {e.get('why') or '大門'}有人進來，前後沒有家人的手機回家、也沒認出臉",
                     self.hub.clip_link(cam, t - 5) if cam else None, "urgent")

    # ---- 攝影機：晚上門口徘徊 ----
    def _loiter(self, now: float) -> None:
        if not in_window(now, NIGHT):
            return
        log = self.hub.store.data.get("presence_log") or []
        for cid, v in list(self.hub._visits.items()):
            cam = self.hub.cameras.get(cid) or {}
            start = v.get("start") or now
            if cam.get("role") != "entry" or v.get("known") or v.get("maybe") or now - start < LOITER_S or start in self.s["loiter_done"]:
                continue
            if any(x.get("door") and start - 30 <= (x.get("t") or 0) <= now for x in log):
                continue
            self.s["loiter_done"] = (self.s["loiter_done"] + [start])[-200:]
            self.add("loiter", f"loiter-{cid}-{round(start)}", f"{cam.get('name') or cid}：有不認得的人待了 {round((now - start) / 60, 1)} 分鐘",
                     f"{datetime.fromtimestamp(start).strftime('%H:%M')} 開始，沒有開門進出", self.hub.clip_link(cid, start))

    # ---- 攝影機：好幾個晚上 ----
    def _nights(self, now: float) -> None:
        from .reid import SAME

        try:
            groups = night_groups(self.hub.visitors.visits, SAME, now)
        except Exception as err:  # noqa: BLE001
            _LOGGER.info("比對晚上來的人失敗：%s", err)
            return
        for vs in groups:
            gid = vs[0]["id"]
            nights = sorted({night_of(v["t"]) for v in vs})
            key = f"nights-{gid}-{len(nights)}"
            times = "、".join(datetime.fromtimestamp(v["t"]).strftime("%m/%d %H:%M") for v in vs[-4:])
            self.add("nights", key, f"同一個不認得的人 {len(nights)} 個晚上都出現在門口",
                     f"{times}；是用穿著、身形比的，可能是鄰居或送貨的人", self.hub.clip_link(vs[-1].get("cam"), vs[-1]["t"]))

    # ---- 給畫面、給巡家 ----
    def status(self) -> dict[str, Any]:
        ports = self.s["ports"] or {}
        hosts = sorted((ports.get("hosts") or {}).items(), key=lambda kv: [int(x) for x in kv[1]["ip"].split(".")])
        pc = self.s["pc"].get("days") or {}
        today = date.today().isoformat()
        blocked = sorted(((k, n) for k, n in (pc.get(today) or {}).items()), key=lambda x: -x[1])
        return {
            "since": self.s["since"],
            "score": self.score(),
            "ai": {"on": bool((self.s.get("ai") or {}).get("on")), "configured": self.hub.assistant.configured, "error": self.ai_error, **self._ai_score()},
            "kinds": [{"id": k, "label": v, "notify": bool(self.s["notify"].get(k)), "n": sum(1 for f in self.s["findings"] if f["kind"] == k and not folded(f)),
                       **accuracy(self.s["findings"], k)} for k, v in KINDS.items()],
            "findings": list(reversed([f for f in self.s["findings"] if not folded(f)][-60:])),
            "background": list(reversed([f for f in self.s["findings"] if folded(f)][-60:])),
            "ports": {"at": ports.get("at"), "count": ports.get("count"), "busy": self.scan_busy, "error": self.scan_error,
                      "hosts": [{"ip": h["ip"], "name": self._name(key, h), "where": self.where(key), "ports": [[p, RISKY.get(p) or svc or proto, p in RISKY] for p, proto, svc in h["ports"]]} for key, h in hosts if h["ports"]]},
            "versions": {**(self.s["versions"] or {}), "busy": self.cve_busy},
            "cve": (self.s["cve"] or {}).get("items") or [],
            "deps": self.s.get("deps") or {},
            "nas_seen": [{k: n.get(k) for k in ("model", "version", "hits")} for n in self.s.get("nas_seen") or []],
            "nas": [{k: n.get(k) for k in ("url", "user", "model", "version", "at", "error", "hits")} for n in self.s["nas"]],
            "host": {"at": self.s["host_at"] or None, "watching": bool(self.s["host_base"])},
            "blocked": [{"name": self._dev_name(k), "n": n, "where": self.where(k), "usual": pc_usual(pc, today, k)} for k, n in blocked[:15]],  # usual 是 None：還在認識它平常多少
            "router_blocks": self._aip_stats(),
            "daily": {k: (self.s.get("daily") or {}).get(k) for k in ("at", "unusual", "text", "error")},
        }

    def _aip_stats(self) -> dict[str, Any]:
        """路由器 AiProtection 最近 30 天擋下的：哪幾台（或外面來源）幾次。"""
        tot: dict[str, int] = {}
        for d in (self.s["aip"].get("days") or {}).values():
            for k, n in d.items():
                tot[k] = tot.get(k, 0) + n
        top = sorted(tot.items(), key=lambda kv: -kv[1])[:10]
        return {"last": self.s["aip"].get("last") or None, "error": self.aip_error, "total": sum(tot.values()),
                "top": [{"name": self._dev_name(k) if ":" in k else k, "n": n} for k, n in top]}

    def score(self) -> dict[str, Any]:
        """安全分數（自己算的參考分數，不是業界標準）：100 分往下扣，每一項寫明扣幾分、為什麼、去哪裡處理。
        只扣「現在做得到事」的：還沒補的漏洞、還沒看的紀錄、確認是真的事、網路監測有問題、家裡開著的高風險埠。"""
        items: list[dict[str, Any]] = []

        def cut(pts: int, text: str, go: str, do: str) -> None:
            if pts > 0:
                items.append({"pts": pts, "text": text, "go": go, "do": do})

        week = time.time() - 7 * 86400
        fresh = [f for f in self.s["findings"] if f["t"] >= week and not f.get("bg")]
        real = [f for f in fresh if (f.get("mark") or {}).get("v") == "real"]
        todo = [f for f in fresh if not f.get("mark") and not only_note(f)]
        cut(min(15, 5 * len(real)), f"7 天內有 {len(real)} 筆紀錄你標成「真的」", "events", "看事件")
        cut(min(12, 3 * len(todo)), f"{len(todo)} 筆新紀錄還沒標「真的」或「誤報」", "events", "去標")
        nas = self._all_nas()
        for n in nas:
            if n.get("ver") and n["ver"][0] < DSM_OLD:
                cut(4, f"{n['model']} 的 DSM {n['version']} 已經停止支援，新的漏洞不一定會修", "home", "查看")
            if n.get("hits"):
                cut(10, f"NAS {n.get('model') or ''} 有 {n['hits']} 個還沒補的漏洞（DSM {n.get('version')}）", "home", "更新 DSM")
            elif n.get("error"):
                cut(2, f"NAS {n.get('model') or n['url']} 的版本讀不到", "home", "查看")
        dsm = sum(1 for c in (self.s["cve"] or {}).get("items") or [] if c.get("model") == DSM and (c.get("score") or 0) >= CVE_MIN)
        blind = [n["model"] for n in nas if not n.get("ver") and not n.get("error")]
        if dsm and (blind or not nas):
            cut(4, f"不知道{'、'.join(blind) or ' NAS '}的版本，{dsm} 個 DSM 漏洞沒辦法確認會不會中", "home", "填版本")
        newer = [x["what"] for x in (self.s["versions"] or {}).get("items") or [] if x.get("newer")]
        cut(4 * len(newer), f"{'、'.join(newer)} 有新韌體還沒更新", "home", "更新")
        deps = [v for v in (self.s.get("deps") or {}).get("items") or [] if v.get("sev") in ("HIGH", "CRITICAL")]
        cut(8 if deps else 0, f"App 用的套件有 {len(deps)} 個嚴重漏洞", "home", "請 Claude 升級")
        risky = [h for h in ((self.s["ports"] or {}).get("hosts") or {}).values() if any(p[0] in RISKY for p in h["ports"])]
        cut(min(8, 2 * len(risky)), f"{len(risky)} 台裝置開著要注意的埠（網路芳鄰、遠端桌面、VNC）", "home", "查看")
        net = [c for c in self.hub.netwatch.checks if c["status"] in ("bad", "warn")]
        cut(min(15, sum(6 if c["status"] == "bad" else 3 for c in net)), f"網路監測有 {len(net)} 項要注意：{'、'.join(c['label'] for c in net[:3])}", "net", "看網路監測")
        items.sort(key=lambda x: -x["pts"])
        n = max(0, 100 - sum(x["pts"] for x in items))
        return {"n": n, "label": "狀態良好" if n >= 85 else "有幾項可以加強" if n >= 65 else "需要處理", "items": items}

    def summary(self) -> dict[str, Any]:
        day = time.time() - 86400
        recent = [f"{KINDS[f['kind']]}：{f['title']}（{f['detail']}）" for f in self.s["findings"] if f["t"] >= day and not folded(f)]
        return {"last_24h": recent or "沒有", "trial": "試用中，只記錄，通知要家人打開"}


SEV_TEXT = {"CRITICAL": "非常嚴重", "HIGH": "嚴重", "MODERATE": "中等", "MEDIUM": "中等", "LOW": "輕微"}


OWN_MOUNTS = {"/bridge", "/secdata"}  # docker-compose 掛進 App 容器的資料夾（只有資料夾本身；裡面多了檔案照樣報）
# 自己故意開的埠。8444、8101：資安中心（sechub/）；udp 9999：資安中心每 6 小時問 NAS 版本時開幾秒（sechub/versions.py 的 find_nas）
DECOY_PORTS = {"tcp 12222", "tcp 12323", "tcp 18080", "tcp 8444", "tcp 8101 本機", "udp 9999"}  # 誘餌容器（docker-compose 的 decoy）：路由器把外面的 22／23／8080 轉過來，是故意開的
HOST_SERIOUS = "。沒有人預告過這個改動：如果不是你剛做的，要當成有人闖進來，先拔掉樹莓派的網路線，再找 Claude 一起查"
HOST_CHECK = "。沒有人預告過：不是你裝的話，要查是誰加的"


def host_diff(base: dict[str, Any], cur: dict[str, Any], known_ports: set[str]) -> list[tuple[str, str, list[str], str]]:
    """前後兩次樹莓派痕跡的差別 → [(標題, 內容, 變動的項目, 嚴重程度 high/mid)]。埠只報以前從沒開過的（重新部署時短暫關掉再開不算）。
    項目是檔案路徑、埠或 "self"，用來對 hoststatus.py 寫的 why（看得出是誰改的）；SSH 金鑰、帳號、容器沒有項目＝一律不當成自己的改動。"""
    out: list[tuple[str, str, list[str], str]] = []
    for f, lines in (cur.get("keys") or {}).items():
        new = set(lines) - set((base.get("keys") or {}).get(f) or [])
        for ln in sorted(new):
            out.append(("樹莓派多了一把 SSH 金鑰", f"{f} 多了「{ln}」：有它就能不用密碼登入樹莓派", [], "high"))
    users = set(cur.get("users") or []) - set(base.get("users") or [])
    if users:
        out.append(("樹莓派多了能登入的帳號", "、".join(sorted(users)), [], "high"))
    for what, title, level in (("sudo", "sudo 權限設定", "high"), ("cron", "排程", "mid"), ("units", "系統服務", "mid")):
        b, c = base.get(what) or {}, cur.get(what) or {}
        added = [k for k in c if k not in b]
        changed = [k for k in c if k in b and c[k] != b[k]]
        if added:
            out.append((f"樹莓派多了{title}", "、".join(added[:6]), added, level))
        if changed:
            out.append((f"樹莓派的{title}被改了", "、".join(changed[:6]), changed, level))
    ports = [p for p in cur.get("ports") or [] if p not in known_ports and p not in (base.get("ports") or [])]
    if ports:
        out.append(("樹莓派多開了埠", "、".join(ports[:8]) + "（以前沒開過）", ports, "mid" if all(p.endswith(" 本機") for p in ports) else "high"))
    cont = [x for x in cur.get("container") or [] if x not in (base.get("container") or []) and x[2:] not in OWN_MOUNTS]
    if cont:
        out.append(("App 的容器裡有檔案被改了", "、".join(cont[:5]) + "：正常運作不會改容器裡的程式，可能有人從 App 闖進來", [], "high"))
    if base.get("self") and cur.get("self") and base["self"] != cur["self"]:
        out.append(("檢查樹莓派的那支程式被改了", "hoststatus.py 是用 root 跑的；不是更新程式造成的話，表示有人拿到很高的權限", ["self"], "high"))
    return out


def deps_list(data_dir: Path) -> list[tuple[str, str, str]]:
    """App 自己用的套件：容器裡裝的 Python 套件、畫面用的 npm 套件（編譯時寫在 plughub/web-deps.json）。"""
    from importlib import metadata

    out = sorted({("PyPI", (d.metadata["Name"] or "").lower(), d.version) for d in metadata.distributions() if d.metadata["Name"]})
    try:
        npm = json.loads((Path(__file__).parent / "web-deps.json").read_text("utf-8"))
        out += sorted({("npm", str(n), str(v)) for n, v in npm})
    except (OSError, ValueError):
        pass
    return out


def audit_deps(data_dir: Path) -> dict[str, Any]:
    """拿套件名稱和版本問 OSV（Google 維護的公開漏洞資料庫；只送套件名稱和版本）。"""
    pkgs = deps_list(data_dir)
    ids: dict[str, list[tuple[str, str, str]]] = {}
    for i in range(0, len(pkgs), 500):
        chunk = pkgs[i:i + 500]
        body = json.dumps({"queries": [{"package": {"name": n, "ecosystem": e}, "version": v} for e, n, v in chunk]}).encode()
        req = urllib.request.Request(f"{OSV}/querybatch", data=body, headers={"Content-Type": "application/json", "User-Agent": "home-hub"})
        with urllib.request.urlopen(req, timeout=60) as resp:
            res = json.loads(resp.read()).get("results") or []
        for pkg, r in zip(chunk, res):
            for v in r.get("vulns") or []:
                ids.setdefault(v["id"], []).append(pkg)
    items = []
    for vid, ps in list(ids.items())[:60]:
        try:
            with urllib.request.urlopen(urllib.request.Request(f"{OSV}/vulns/{vid}", headers={"User-Agent": "home-hub"}), timeout=30) as resp:
                v = json.loads(resp.read())
        except Exception:  # noqa: BLE001
            v = {}
        if v.get("withdrawn"):
            continue
        sev = str((v.get("database_specific") or {}).get("severity") or "").upper() or None
        for e, n, ver in ps:
            fixed = None
            for a in v.get("affected") or []:
                if (a.get("package") or {}).get("name", "").lower() == n.lower():
                    for rg in a.get("ranges") or []:
                        fixed = next((ev["fixed"] for ev in rg.get("events") or [] if "fixed" in ev), fixed)
            items.append({"eco": e, "name": n, "ver": ver, "id": vid, "sev": sev, "summary": (v.get("summary") or v.get("details") or "")[:300], "fixed": fixed})
    rank = {"CRITICAL": 0, "HIGH": 1, "MODERATE": 2, "MEDIUM": 2, "LOW": 3}
    items.sort(key=lambda x: (rank.get(x["sev"] or "", 4), x["name"]))
    return {"at": time.time(), "n": len(pkgs), "items": items}


def nvd_search(keyword: str, since: float) -> list[dict[str, Any]]:
    """NVD 最近公布、描述裡有這個型號的漏洞 → [{id, score, desc, published}]。只送型號名稱。"""
    fmt = "%Y-%m-%dT%H:%M:%S.000"
    start = datetime.fromtimestamp(max(since, time.time() - 119 * 86400), timezone.utc).strftime(fmt)
    end = datetime.now(timezone.utc).strftime(fmt)
    q = urllib.parse.urlencode({"keywordSearch": keyword, "pubStartDate": start, "pubEndDate": end, "resultsPerPage": 50})
    req = urllib.request.Request(f"{NVD}?{q}", headers={"User-Agent": "home-hub"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        d = json.loads(resp.read())
    out = []
    for v in d.get("vulnerabilities") or []:
        c = v.get("cve") or {}
        score = None
        for k in ("cvssMetricV40", "cvssMetricV31", "cvssMetricV30"):
            m = (c.get("metrics") or {}).get(k)
            if m:
                score = m[0].get("cvssData", {}).get("baseScore")
                break
        desc = next((x["value"] for x in c.get("descriptions") or [] if x.get("lang") == "en"), "")
        out.append({"id": c.get("id"), "score": score, "desc": desc, "published": (c.get("published") or "")[:10]})
    return out
