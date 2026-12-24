"""攻擊分析：對方做到哪一步、用了什麼手法、想做什麼、誰跟誰是同一套工具。

方法（照紀錄和固定的規則判斷，不是 AI；每一條都對得到誘餌或入口記下來的東西）：
- 六步：找門 → 試門 → 看環境 → 動手 → 留後門 → 拿來用。是業界講攻擊階段的方式（kill chain、MITRE ATT&CK）講成白話
- 手法：指令、網址對得上哪一條規則。規則是看這個家的誘餌真的收到的東西寫的，沒對上的不硬猜
- 目的：手法背後想做的事（挖礦、拉進殭屍網路、當跳板、偷資料、找 AI 工具）
- 同一套工具：不同的 IP 打一樣的長指令、連同一個跳板目標（同一份工具或同一批人；不代表是同一個人）
"""
from __future__ import annotations

import re
from collections import Counter
from typing import Any, Iterable

from plughub.attacker import _norm

STAGES = ["找門", "試門", "看環境", "動手", "留後門", "拿來用"]
STAGE_HINT = ["掃描、敲門，看有什麼開著", "猜密碼、試漏洞", "進到系統後，先看是什麼機器", "下載、執行程式，拿更高的權限", "加自己的鑰匙和排程，趕走別人", "挖礦、當跳板、偷資料"]
FIND, TRY, LOOK, RUN, STAY, USE = range(6)
INTENT = {"mine": "想挖礦", "botnet": "想拉進殭屍網路", "relay": "想當跳板", "steal": "想偷帳號或資料", "ai": "在找 AI 工具", "own": "想控制這台機器"}
PLAIN = ["到處掃描", "到處試密碼和漏洞", "猜密碼的程式", "想控制這台機器", "想控制這台機器", "想利用這台機器"]  # 看不出目的時，照做到哪一步講

# 在（假的）系統裡打的指令：(代號, 哪一步, 白話, 目的, 樣子)
CMDS: list[tuple[str, int, str, str | None, re.Pattern[str]]] = [
    ("hw", LOOK, "看 CPU 和顯示卡，挑值得挖礦的機器", "mine", re.compile(r"\bnproc\b|lscpu|/proc/cpuinfo|nvidia-smi|lspci|Radeon", re.I)),
    ("sys", LOOK, "看系統版本、開機多久、網路設定", None, re.compile(r"\buname\b|\buptime\b|/proc/(loadavg|uptime|version)|\bifconfig\b|\bip a(ddr)?\b|\bwhoami\b|\bid\b|/etc/(os-release|issue)|\bhostname\b")),
    ("where", LOOK, "查這台對外的 IP 和網路業者", None, re.compile(r"ipinfo\.io|ifconfig\.(me|co)|icanhazip|api\.ipify|checkip|whatismyip|eth0\.me|myip", re.I)),
    ("arch", LOOK, "讀系統程式的開頭，看是哪一種 CPU（殭屍網路安裝程式的習慣）", "botnet", re.compile(r"(cat|dd|hexdump)\b.{0,40}/bin/(ls|busybox|echo)|bs=52|busybox echo -ne")),
    ("cli", LOOK, "把這台當成路由器，想跳出選單拿到系統指令", "botnet", re.compile(r"^\s*(enable|system|shell|sh|linuxshell|start|su|config terminal)\s*$|^/ip \w+ print")),
    ("trap", LOOK, "測試這是不是誘餌", None, re.compile(r"echo Hi \| cat -n|echo \w+ > /tmp/\w+\.log")),
    ("rival", LOOK, "看有沒有別人的挖礦程式在跑", "mine", re.compile(r"grep.{0,6}\[?[Mm]\]?iner|xmrig|kdevtmpfsi|kinsing")),
    ("write", RUN, "找可以寫檔案的資料夾，準備放程式", "botnet", re.compile(r">\s*/(var/run|mnt|usr|dev|dev/shm|tmp|var)/\.\w+\s*&&\s*cd")),
    ("get", RUN, "下載並執行程式", "own", re.compile(r"\b(wget|curl|tftp|ftpget)\b[^|;&]*((https?|ftp)://|\d+\.\d+\.\d+\.\d+)|chmod \+?[0-7x]+ |\bsh \S+\.sh\b|\./\.?\w+\s*;?\s*rm ", re.I)),
    ("sudo", RUN, "用猜的密碼試 sudo，想拿最高權限", "own", re.compile(r"\|\s*sudo -S|\bsudo -S\b")),
    ("clean", STAY, "刪掉排程和暫存檔、砍掉很吃 CPU 的程式（把別的挖礦程式趕走）", "mine", re.compile(r"crontab -r|\$3 > \d+|\bpkill\b|\bkillall\b|rm -rf /(var/)?tmp/\.|\.diicot", re.I)),
    ("key", STAY, "改 SSH 金鑰的檔案，想留一把自己的鑰匙", "own", re.compile(r"authorized_keys|chattr\b")),
    ("boot", STAY, "改登入或開機時會自動執行的檔案", "own", re.compile(r"\.bashrc|\.profile|/etc/rc\.local|/etc/cron|crontab -(e|l)?\s*<|crontab \S+$|systemctl enable|/etc/init\.d/")),
    ("tg", USE, "找 Telegram 的登入資料和收簡訊的數據機（偷帳號、收驗證碼）", "steal", re.compile(r"TelegramDesktop|tdata|ttyGSM|ttyUSB-mod|/var/spool/sms|smsd|D877F783D5D3EF8C")),
    ("secret", USE, "找密碼和金鑰檔", "steal", re.compile(r"/etc/shadow|\.aws/|id_rsa|\.env\b|wallet\.dat|\.bash_history|\.git-credentials")),
    ("mine", USE, "啟動挖礦程式", "mine", re.compile(r"stratum\+|--donate-level|\bminerd\b|cpuminer|xmrig\b.*(-o|--url)", re.I)),
    ("panel", LOOK, "用伺服器管理工具收主機資料（把它當成自己的機器來管）", None, re.compile(r"__SSHB_\d+__|check_[0-9a-f]{16,}_begin")),
]

# 要的網址：(代號, 哪一步, 白話, 目的, 家裡有沒有這種設備（core 的 own）, 樣子)。照順序比，第一個對到的就用
PATHS: list[tuple[str, int, str, str | None, str | None, re.Pattern[str]]] = [
    ("proxy", USE, "測試能不能把你家當成代理（跳板）", "relay", None, re.compile(r"^(https?://|[\w.-]+:\d+$)", re.I)),
    ("mcp", TRY, "找 AI 工具的連接口（MCP）", "ai", None, re.compile(r"/mcp\b|/sse\b", re.I)),
    ("llm", TRY, "找沒上鎖的 AI 模型服務", "ai", None, re.compile(r"/v1/(models|chat)|ollama|/api/(tags|generate)", re.I)),
    ("read", TRY, "想偷讀系統檔案", "steal", None, re.compile(r"\.\./|%2e%2e|etc/passwd|win\.ini|boot\.ini", re.I)),
    ("conf", TRY, "找設定檔和原始碼裡的密碼", "steal", None, re.compile(r"\.env\b|\.git/|\.aws|config\.(php|json|ya?ml)|phpinfo|credentials|backup\.(zip|tar|sql)", re.I)),
    ("asus", TRY, "找 ASUS 路由器的管理頁", None, "asus-router", re.compile(r"Main_Login\.asp|appGet\.cgi|^/login\.cgi|asuswrt|/QIS_", re.I)),
    ("syno", TRY, "找 Synology NAS 的管理頁", None, "synology-nas", re.compile(r"/webman/|/webapi/|synology|SYNO\.|/photo/webapi", re.I)),
    ("foscam", TRY, "找 Foscam 攝影機的介面", None, "foscam-camera", re.compile(r"CGIProxy\.fcgi|foscam", re.I)),
    ("gpon", TRY, "打光纖數據機（GPON）的漏洞", "botnet", None, re.compile(r"GponForm|boaform", re.I)),
    ("luci", TRY, "打路由器（OpenWrt 類）的漏洞", "botnet", None, re.compile(r"cgi-bin/luci|;stok=", re.I)),
    ("dlink", TRY, "打 D-Link 路由器的漏洞", "botnet", None, re.compile(r"HNAP1|hedwig\.cgi|/soap\.cgi", re.I)),
    ("tplink", TRY, "找 TP-Link 路由器的登入頁", None, None, re.compile(r"/webpages/login\.html", re.I)),
    ("vpn", TRY, "找公司用的 VPN 設備（Fortinet、Cisco…）", None, None, re.compile(r"/remote/login|\+CSCOE\+|global-protect|dana-na", re.I)),
    ("cam", TRY, "找攝影機和錄影主機的介面", None, None, re.compile(r"/doc/index\.html|/ISAPI/|/SDK/|/onvif", re.I)),
    ("cms", TRY, "找網站程式（WordPress、PHP）的漏洞", None, None, re.compile(r"wp-(login|admin|content)|xmlrpc\.php|phpmyadmin|/pma/|\.php\b", re.I)),
    ("srv", TRY, "找伺服器軟體的管理頁", None, None, re.compile(r"geoserver|/admin/v2/clusters|/manage/account/login|zabbix|/actuator|/manager/html|/solr|jenkins|player_api", re.I)),
    ("login", FIND, "找登入頁", None, None, re.compile(r"login|/admin|logon|signin", re.I)),
    ("page", FIND, "看有沒有網站", None, None, re.compile(r"^/?$|favicon|robots\.txt|index\.html?$|^\*$|/web/?$|/version|/ws$", re.I)),
]
PROBES = {"asus", "syno", "foscam", "gpon", "luci", "dlink", "tplink", "vpn", "cam", "cms", "srv", "conf", "read", "llm", "mcp", "exploit"}  # 找某一種設備、軟體或漏洞的
EXPLOIT = re.compile(r"cmd=|exec\(|eval\(|base64_decode|\$\{jndi|wget\s|curl\s|chmod|/tmp/|<\?php|/bin/(ba)?sh", re.I)
COMMON_RELAY = re.compile(r"^(1\.1\.1\.1|8\.8\.8\.8|8\.8\.4\.4|9\.9\.9\.9):")  # 很多工具都拿這些來測，不能當成同一夥


# 說法裡有數字的手法：統計時用的固定名稱
NAMES = {"knock": "敲路由器的埠", "guess": "猜密碼", "in": "進到假系統", "relay": "想經過這台連到別的主機（跳板）", "aitool": "用了假的 AI 工具", "fakelogin": "在你家 App 的假登入頁試帳密",
         "touch": "碰了一下就走"}


def empty() -> dict[str, Any]:
    return {"cmds": Counter(), "paths": Counter(), "relays": Counter(), "calls": 0, "tools": 0, "logins": 0, "shells": 0, "knocks": 0, "door": Counter(), "door_paths": []}


def analyze(a: dict[str, Any]) -> dict[str, Any]:
    """一個來源做過的事（empty() 的樣子）→ {"stage", "reached", "tech", "intent", "own", "real", "real_try"}。
    real：碰過你家真的入口（不是誘餌）；real_try：在真的入口試過東西（不只是看一眼）。"""
    tech: dict[str, dict[str, Any]] = {}
    real_try = False

    def hit(i: str, stage: int, text: str, intent: str | None, n: int, eg: str = "", own: str | None = None) -> None:
        t = tech.setdefault(i, {"id": i, "stage": stage, "text": text, "name": NAMES.get(i, text), "intent": intent, "n": 0, "eg": eg[:120], "own": own})
        t["n"] += n

    if a["knocks"]:
        hit("knock", FIND, f"敲了路由器 {a['knocks']} 個埠", None, a["knocks"])
    if a["logins"]:
        hit("guess", TRY, f"猜了 {a['logins']:,} 次密碼", None, a["logins"])
    if a["shells"]:
        hit("in", LOOK, f"進到假系統 {a['shells']} 次", None, a["shells"])
    for cmd, n in a["cmds"].items():
        for i, stage, text, intent, rx in CMDS:
            if rx.search(cmd):
                hit(i, stage, text, intent, n, cmd)
    for (method, path), n, door in [*((k, n, False) for k, n in a["paths"].items()), *((("", p), 1, True) for p in a["door_paths"])]:
        p = path or ""
        if method == "CONNECT" or PATHS[0][5].search(p):
            hit("proxy", USE, PATHS[0][2], "relay", n, f"{method} {p}".strip())
            real_try = real_try or door
            continue
        for i, stage, text, intent, own, rx in PATHS[1:]:
            if rx.search(p):
                hit(i, stage, text, intent, n, p, own)
                real_try = real_try or (door and stage >= TRY)
                break
        if EXPLOIT.search(p):
            hit("exploit", TRY, "網址裡直接帶著攻擊指令", None, n, p)
            real_try = real_try or door
    if a["relays"]:
        hit("relay", USE, f"想經過這台連到別的主機（{'、'.join(list(a['relays'])[:2])}），被拒絕了", "relay", sum(a["relays"].values()))
    if a["tools"]:
        hit("aitool", USE, f"用了假的 AI 工具 {a['tools']} 次", "ai", a["tools"])
    elif a["calls"]:
        hit("ailist", TRY, "問這台有哪些 AI 工具可以用", "ai", a["calls"])
    d = a["door"]
    if d.get("cred"):
        hit("fakelogin", TRY, f"在你家 App 的假登入頁試了 {d['cred']} 次帳密", None, d["cred"])
    if d.get("canary"):
        hit("canary", TRY, "拿陷阱裡的假密碼回來用：有人在看結果、不是亂掃", "steal", d["canary"])
    if d.get("trip") or d.get("peek"):
        hit("trip", TRY, "碰了正常使用不會碰的網址（絆線）", None, d.get("trip", 0) + d.get("peek", 0))
    if not tech:
        hit("touch", FIND, "碰了一下就走", None, 1)
    rows = sorted(tech.values(), key=lambda t: (-t["stage"], -t["n"]))
    reached = [any(t["stage"] == s for t in rows) for s in range(6)]
    weight: Counter[str] = Counter()
    for t in rows:
        if t["intent"]:
            weight[t["intent"]] += 1 + t["stage"]  # 走得越後面的手法越能說明目的
    intent = [k for k, _n in weight.most_common()]
    other = {t["id"] for t in rows if t["id"] in PROBES and not t["own"]}
    own = sorted({t["own"] for t in rows if t["own"]}) if not other else []  # 別的牌子、別的漏洞也一起試的是亂槍打鳥，不算專門找你家的設備
    return {"stage": max((t["stage"] for t in rows), default=0), "reached": reached, "tech": rows, "intent": intent,
            "own": own, "spray": len(other) >= 2, "real": bool(sum(d.values())), "real_try": real_try or any(d.get(k) for k in ("cred", "canary", "trip", "peek", "ban"))}


def merge(parts: Iterable[dict[str, Any]]) -> dict[str, Any]:
    """同一件事裡好幾個 IP 的分析合在一起。"""
    tech: dict[str, dict[str, Any]] = {}
    weight: Counter[str] = Counter()
    own: set[str] = set()
    real = real_try = spray = False
    for p in parts:
        for i, k in enumerate(p["intent"]):
            weight[k] += len(p["intent"]) - i
        own |= set(p["own"])
        spray = spray or p.get("spray", False)
        real, real_try = real or p["real"], real_try or p["real_try"]
        for t in p["tech"]:
            if t["id"] in tech:
                tech[t["id"]]["n"] += t["n"]
                tech[t["id"]]["ips"] += 1
            else:
                tech[t["id"]] = {**t, "ips": 1}
    rows = sorted(tech.values(), key=lambda t: (-t["stage"], -t["n"]))
    return {"stage": max((t["stage"] for t in rows), default=0), "reached": [any(t["stage"] == s for t in rows) for s in range(6)], "tech": rows,
            "intent": [k for k, _n in weight.most_common()], "own": sorted(own), "spray": spray, "real": real, "real_try": real_try}


def kit(a: dict[str, Any]) -> set[str]:
    """拿來比「是不是同一套工具」的特徵：夠長的指令（把會變的數字拿掉）、跳板的目標。"""
    cmds = {_norm(c) for c in a["cmds"]}
    return {f"c:{c}" for c in cmds if len(c) >= 20} | {f"r:{r}" for r in a["relays"] if not COMMON_RELAY.match(r)}


def campaigns(acts: dict[str, dict[str, Any]], pick: Iterable[str], same_net: Any) -> list[list[str]]:
    """把來源分成一夥一夥：同一個網段的，或共用 2 個以上特徵的（指令很長的 1 個就算）。"""
    ips = sorted(pick)
    parent = {ip: ip for ip in ips}

    def find(x: str) -> str:
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def join(a: str, b: str) -> None:
        parent[find(a)] = find(b)
    nets: dict[str, str] = {}
    marks: dict[str, list[str]] = {}
    kits = {ip: kit(acts[ip]) for ip in ips if ip in acts}
    for ip in ips:
        n = same_net(ip)
        if n in nets:
            join(ip, nets[n])
        nets.setdefault(n, ip)
        for k in kits.get(ip, ()):
            marks.setdefault(k, []).append(ip)
    seen: Counter[tuple[str, str]] = Counter()
    for k, who in marks.items():
        if len(who) < 2 or len(who) > 40:  # 太多人都有的不是特徵（常見的一行指令）
            continue
        strong = k.startswith("r:") or len(k) >= 60
        for other in who[1:]:
            pair = (who[0], other)
            seen[pair] += 2 if strong else 1
            if seen[pair] >= 2:
                join(*pair)
    groups: dict[str, list[str]] = {}
    for ip in ips:
        groups.setdefault(find(ip), []).append(ip)
    return sorted(groups.values(), key=lambda g: g[0])


def funnel(parts: Iterable[dict[str, Any]], knocked: int) -> list[dict[str, Any]]:
    """每一步有幾個來源做過。找門：敲過路由器的都算。"""
    n = [0] * 6
    real = total = 0
    for p in parts:
        total += 1
        for s in range(1, 6):
            n[s] += p["reached"][s]
        real += p["real"]
    n[0] = max(total, knocked)
    return [*({"stage": s, "name": STAGES[s], "hint": STAGE_HINT[s], "ips": n[s]} for s in range(6)), {"stage": 6, "name": "碰到真的 App", "hint": "不是誘餌，是你家真的入口；都被擋在門外", "ips": real}]
