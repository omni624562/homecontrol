"""路由器的主動防禦清單（App 產生、推到路由器，路由器上的 hosttools/router/homefw.sh 套用）。

- 台灣清單（hc_tw）：APNIC 登記在台灣的 IPv4，每週更新。App 的埠（轉送到樹莓派）只讓這些位址連；
  家人的裝置從外面連過的 IP（最近 90 天）一定放進去（所在的 /24），清單抓壞也不會把家人擋在外面。
- 封鎖清單（hc_block）：Spamhaus DROP（每天）、blocklist.de 和 IPsum（每 6 小時，正在到處攻擊的 IP）
  ＋掉進陷阱、帶著攻擊的 IP（30 天）＋同一個 /24 有 3 個以上攻擊者就封整段。進來、出去都擋。
- 家裡的裝置想連到封鎖清單（或 Jetson 想連不准的埠）：路由器記一行 HC_OUT／HC_JET，App 每分鐘讀，馬上通知是哪一台。
- Jetson：只能往外連 80/443/22（設定在 conf，腳本自己套用）。
- 家人自己指定要封的網段（manual，例如聽說在攻擊台灣網站的整段；不會到期，按「解除」才拿掉）。
- Claude 判定是真的攻擊的來源（ai_block，30 天）：馬上加進封鎖清單，不等 6 小時一次的更新。
  IP 是紀錄裡 App 自己記的來源，不是 Claude 講的；Claude 只能讓它「被封鎖」，不能解除、不能改別的。
  家人用過的 IP（所在的 /24）、常用的公共 DNS、不是公開位址的，一律不封（can_block）。家人標成誤報就解除，之後也不再封（ai_allow）。
這裡不碰其他路由器設定。關掉：/jffs/homefw/off（見 homefw.sh）。
"""
from __future__ import annotations

import ipaddress
import json
import logging
import re
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable, Iterable

_LOGGER = logging.getLogger(__name__)

APNIC = "https://ftp.apnic.net/stats/apnic/delegated-apnic-latest"
SPAMHAUS = "https://www.spamhaus.org/drop/drop_v4.json"
# 正在攻擊的 IP（公開、免金鑰；abuse.ch 從 2026-10 起要金鑰）
FEEDS = {
    "blde": ("https://lists.blocklist.de/lists/all.txt", "blocklist.de（最近 48 小時被回報在攻擊）"),
    "ipsum": ("https://raw.githubusercontent.com/stamparm/ipsum/master/levels/3.txt", "IPsum（3 個以上黑名單都有）"),
}
FEED_EVERY = 6 * 3600 - 600
FEED_MIN = 100  # 少於這麼多個就當成抓壞了，用上次的
BLOCK_MAX = 60000  # 路由器的 ipset 最多 65536 筆
NET24_MIN = 3  # 同一個 /24 有幾個攻擊者就封整段
HIT_KEEP = 100
HIT_NOTIFY_GAP = 6 * 3600  # 同一台裝置 6 小時內只通知一次
TW_EVERY = 7 * 86400
BLOCK_EVERY = 86400
TRAP_DAYS = 30
FAMILY_DAYS = 90
TW_MIN = 300  # 少於這麼多段就當成抓壞了，不換
DIR = "/jffs/homefw"
SCRIPT = "/jffs/scripts/homefw.sh"
# 陷阱裡「帶著攻擊」的網址：讀系統檔、穿越路徑、塞指令（只是亂逛首頁的不算）
AI_DAYS = 30
AI_MAX = 500
AI_KINDS = ("trap", "tripwire", "rule", "router")  # 這幾類紀錄的來源是外面打進來的
# 就算被判成攻擊也不封：常用的公共 DNS（來源位址可以假造，封了會害自己連不上）
NEVER = [ipaddress.IPv4Network(n) for n in ("1.1.1.0/24", "1.0.0.0/24", "8.8.8.0/24", "8.8.4.0/24", "9.9.9.0/24", "149.112.112.0/24",
                                            "208.67.222.0/24", "208.67.220.0/24", "168.95.1.0/24", "168.95.192.0/24", "101.101.101.0/24", "101.102.103.0/24")]
ATTACK = re.compile(r"\.\./|\.\.;|%2e%2e|\.\.%2f|etc/passwd|win\.ini|boot\.ini|/bin/(ba)?sh|cmd=|exec\(|eval\(|base64_decode|\$\{jndi|wget\s|curl\s|;stok=", re.I)


def tw_nets(text: str) -> list[str]:
    """APNIC 的 delegated 檔 → 台灣 IPv4 的 CIDR（合併過）。"""
    nets = []
    for ln in text.splitlines():
        f = ln.strip().split("|")
        if len(f) >= 7 and f[1] == "TW" and f[2] == "ipv4" and f[6] in ("allocated", "assigned"):
            a = ipaddress.IPv4Address(f[3])
            nets += ipaddress.summarize_address_range(a, a + int(f[4]) - 1)
    return [str(n) for n in ipaddress.collapse_addresses(nets)]


def spamhaus_nets(text: str) -> list[str]:
    out = []
    for ln in text.splitlines():
        try:
            c = json.loads(ln).get("cidr")
            if c:
                out.append(str(ipaddress.IPv4Network(c)))
        except (ValueError, AttributeError):
            continue
    return out


def with_family(nets: Iterable[str], family_ips: Iterable[str]) -> list[str]:
    """家人從外面連過的 IP 不在清單裡的，把它的 /24 加進去。"""
    nets = [ipaddress.IPv4Network(n) for n in nets]
    for ip in family_ips:
        try:
            a = ipaddress.ip_address(ip)
        except ValueError:
            continue
        if a.version == 4 and a.is_global and not any(a in n for n in nets):
            nets.append(ipaddress.IPv4Network(f"{ip}/24", strict=False))
    return [str(n) for n in ipaddress.collapse_addresses(nets)]


def attackers(rows: Iterable[tuple[str, str, str | None]], keep: Callable[[str], bool]) -> list[str]:
    """證據（ip, kind, path）→ 帶著攻擊的外面 IP。陷阱裡試帳密、拿假密碼回來用的也算。"""
    out = set()
    for ip, kind, path in rows:
        if not keep(ip):
            continue
        if kind in ("cred", "canary") or (kind == "trap" and path and ATTACK.search(path)):
            out.add(ip)
    return sorted(out)


_NOT_HOST = [ipaddress.IPv4Network(n) for n in ("224.0.0.0/4", "240.0.0.0/4", "192.88.99.0/24")]  # 群播、保留的、已經停用的轉接位址：不是外面的一台主機


def _host(a: ipaddress.IPv4Address) -> bool:
    """外面的一台主機用的位址（公開、不是群播或保留的）。"""
    return a.is_global and not a.is_multicast and not any(a in n for n in _NOT_HOST)


def can_block(ip: str, family_ips: Iterable[str], extra: Iterable[str] = ()) -> bool:
    """這個 IP 可不可以自動封：公開的 IPv4、不是家人用過的（同一個 /24 也不行）、不是公共 DNS、不在 extra（家裡的對外 IP、標過「是家人」的）。"""
    try:
        a = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    if not _host(a) or ip in set(extra) or any(a in n for n in NEVER):
        return False
    for f in family_ips:
        try:
            if a in ipaddress.IPv4Network(f"{f}/24", strict=False):
                return False
        except ValueError:
            continue
    return True


def quick_cmd(ip: str, add: bool) -> str:
    """馬上封／解除一個 IP（清單檔也改，路由器重開防火牆時還在）。ip 一定要先過 ipaddress 檢查。"""
    ip = str(ipaddress.IPv4Address(ip))
    if add:
        return f"ipset -! add hc_block {ip}; grep -qx {ip} {DIR}/block.txt 2>/dev/null || echo {ip} >> {DIR}/block.txt"
    return f"ipset -! del hc_block {ip}; sed -i '/^{ip.replace('.', chr(92) + '.')}$/d' {DIR}/block.txt"


def feed_ips(text: str) -> list[str]:
    """一行一個 IP 的清單（# 開頭是說明；IPsum 可能帶著次數）→ 公開的 IPv4。"""
    out = []
    for ln in text.splitlines():
        tok = ln.split("#", 1)[0].split()
        if not tok:
            continue
        try:
            a = ipaddress.IPv4Address(tok[0])
        except ValueError:
            continue
        if a.is_global:
            out.append(str(a))
    return out


def _p24(ip: str) -> str:
    return ip.rsplit(".", 1)[0]


NEVER24 = {_p24(str(n.network_address)) for n in NEVER}


def nets24(ips: Iterable[str], skip24: set[str]) -> list[str]:
    """攻擊者 IP → 有 NET24_MIN 個以上在同一個 /24 的整段（家人用過的、公共 DNS 那段不算）。"""
    cnt: dict[str, set[str]] = {}
    for ip in ips:
        if ":" in ip:
            continue
        cnt.setdefault(_p24(ip), set()).add(ip)
    return [f"{p}.0/24" for p, v in sorted(cnt.items()) if len(v) >= NET24_MIN and p not in skip24 and p not in NEVER24]


_HIT = re.compile(r"(HC_OUT|HC_JET) .*?MAC=([0-9a-f:]+) SRC=([0-9.]+) DST=([0-9.]+) .*?PROTO=(\w+)(?: SPT=(\d+) DPT=(\d+))?")
# 誘餌（樹莓派）的埠：攻擊者走了之後，誘餌掛斷的封包（RST、FIN）路由器會看成「樹莓派想連壞位址」。
# 只略過從這幾個埠送出、而且不是開新連線（SYN）的；真的往外開連線一定有 SYN，照樣通知
DECOY_SPORTS = {12222, 12323, 18080}
_SYN = re.compile(r"\bRES=0x\w+ SYN URGP")  # 只有 SYN、沒有 ACK：主動開新連線
_LOG_T = re.compile(r"^([A-Z][a-z]{2}) +(\d{1,2}) (\d\d):(\d\d):(\d\d) ")
_MON = {m: i for i, m in enumerate(("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"), 1)}
HIT_CMD = "grep -h 'HC_OUT \\|HC_JET ' /tmp/syslog.log-1 /tmp/syslog.log 2>/dev/null | tail -300"


def parse_hits(text: str, now: float) -> list[dict[str, Any]]:
    """路由器紀錄裡的 HC_OUT／HC_JET → [{t, what: out/jet, mac, src, dst, port, proto}]。紀錄沒有年份：比現在晚一天以上的算去年。"""
    year = time.localtime(now).tm_year
    out = []
    for ln in text.splitlines():
        m, h = _LOG_T.match(ln), _HIT.search(ln)
        if not m or not h or m.group(1) not in _MON:
            continue
        tt = (year, _MON[m.group(1)], int(m.group(2)), int(m.group(3)), int(m.group(4)), int(m.group(5)), 0, 0, -1)
        t = time.mktime(tt)
        if t > now + 86400:
            t = time.mktime((year - 1, *tt[1:]))
        if h.group(6) and int(h.group(6)) in DECOY_SPORTS and h.group(5) == "TCP" and not _SYN.search(ln):
            continue
        mac = h.group(2).split(":")
        src_mac = ":".join(mac[6:12]).upper() if len(mac) >= 12 else None  # MAC= 是 目的(6)＋來源(6)＋類型
        out.append({"t": int(t), "what": "out" if h.group(1) == "HC_OUT" else "jet", "mac": src_mac, "src": h.group(3),
                    "dst": h.group(4), "port": int(h.group(7)) if h.group(7) else None, "proto": h.group(5)})
    return out


def check_net(net: str, family_ips: Iterable[str], extra: Iterable[str] = ()) -> str:
    """家人要封的網段：公開的 IPv4、不能比 /16 大、不能包到家人用過的 IP、公共 DNS、家裡的對外 IP。回傳整理過的寫法（例如 43.224.224.0/22）。"""
    try:
        n = ipaddress.IPv4Network(net.strip(), strict=False)
    except ValueError as err:
        raise ValueError("要寫成 IP 或網段，例如 43.224.224.0/22") from err
    if n.prefixlen < 16:
        raise ValueError("一次最多封一個 /16（6 萬多個位址），太大可能擋到正常的網站")
    if not _host(n.network_address) or not _host(n.broadcast_address):
        raise ValueError("這不是外面的公開位址")
    if any(n.overlaps(x) for x in NEVER):
        raise ValueError("這段包含常用的公共 DNS，不能封")
    for f in [*family_ips, *extra]:
        try:
            if ipaddress.ip_address(f) in n:
                raise ValueError("家人從外面連過的 IP（或家裡自己的對外 IP）在這段裡，不能封")
        except ValueError as err:
            if "不能封" in str(err):
                raise
    return str(n) if n.prefixlen < 32 else str(n.network_address)


def quick_net_cmd(net: str, add: bool) -> str:
    """馬上封／解除一個網段（清單檔也改）。net 一定要先過 check_net。"""
    n = ipaddress.IPv4Network(net, strict=False)
    v = str(n) if n.prefixlen < 32 else str(n.network_address)
    if add:
        return f"ipset -! add hc_block {v}; grep -qxF {v} {DIR}/block.txt 2>/dev/null || echo {v} >> {DIR}/block.txt"
    return f"ipset -! del hc_block {v}; grep -vxF {v} {DIR}/block.txt > {DIR}/block.txt.x; mv {DIR}/block.txt.x {DIR}/block.txt"


def _get(url: str, timeout: float = 120) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "homehub-routerfw"})
    return urllib.request.urlopen(req, timeout=timeout).read().decode("utf-8", "replace")


class RouterFw:
    def __init__(self, data_dir: Path) -> None:
        self.path = Path(data_dir) / "routerfw.json"
        self.s: dict[str, Any] = {"tw": [], "tw_at": 0, "spam": [], "spam_at": 0, "pushed_at": 0, "error": None, "counts": {},
                                  "ai_block": {}, "ai_allow": {}, "manual": {}, "feeds": {}, "hits": [], "hit_seen": 0, "hit_notified": {}}
        try:
            self.s.update(json.loads(self.path.read_text("utf-8")))
        except FileNotFoundError:
            pass
        except Exception:  # noqa: BLE001
            _LOGGER.exception("讀 routerfw.json 失敗")
        self.busy = False
        self.new24: list[str] = []  # 剛新增、還沒通知的整段封鎖

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s), "utf-8")
        tmp.replace(self.path)

    def fetch(self, now: float) -> None:
        """在背景執行緒裡跑：該更新的清單抓下來（抓不到就用上次的）。"""
        if now - self.s["tw_at"] > TW_EVERY or not self.s["tw"]:
            try:
                nets = tw_nets(_get(APNIC, 300))
                if len(nets) >= TW_MIN:
                    self.s["tw"], self.s["tw_at"] = nets, now
                else:
                    _LOGGER.warning("APNIC 台灣清單只有 %d 段，不換", len(nets))
            except Exception as err:  # noqa: BLE001
                _LOGGER.info("抓 APNIC 失敗：%s", err)
        if now - self.s["spam_at"] > BLOCK_EVERY or not self.s["spam"]:
            try:
                nets = spamhaus_nets(_get(SPAMHAUS))
                if len(nets) >= 100:
                    self.s["spam"], self.s["spam_at"] = nets, now
            except Exception as err:  # noqa: BLE001
                _LOGGER.info("抓 Spamhaus DROP 失敗：%s", err)
        feeds = self.s.setdefault("feeds", {})
        for k, (url, _label) in FEEDS.items():
            if now - (feeds.get(k) or {}).get("at", 0) <= FEED_EVERY:
                continue
            try:
                ips = feed_ips(_get(url))
                if len(ips) >= FEED_MIN:
                    feeds[k] = {"ips": ips, "at": now}
                else:
                    _LOGGER.warning("%s 只有 %d 個，用上次的", k, len(ips))
            except Exception as err:  # noqa: BLE001
                _LOGGER.info("抓 %s 失敗：%s", k, err)

    def ai_add(self, ip: str, why: str, now: float) -> bool:
        """Claude 判定是真的攻擊的來源：記下來（30 天）。家人說過是誤報的不再加。"""
        if ip in self.s["ai_allow"]:
            return False
        live = {k: v for k, v in self.s["ai_block"].items() if now - v["t"] < AI_DAYS * 86400}
        live[ip] = {"t": round(now), "why": why[:80]}
        self.s["ai_block"] = dict(sorted(live.items(), key=lambda kv: kv[1]["t"])[-AI_MAX:])
        self.save()
        return True

    def ai_del(self, ip: str, now: float) -> None:
        """家人說是誤報：解除，之後任何清單都不再封它。"""
        self.s["ai_block"].pop(ip, None)
        self.s["ai_allow"][ip] = round(now)
        self.save()

    def allow_del(self, ip: str) -> bool:
        """收回「不要封」：之後它在哪一份清單上，就照那一份封。"""
        gone = self.s["ai_allow"].pop(ip, None) is not None
        if gone:
            self.save()
        return gone

    def manual_of(self, ip: str) -> str | None:
        """這個位址在你自己封鎖的哪一筆裡（整段的話是那一段）；不在就是 None。"""
        try:
            a = ipaddress.IPv4Address(ip)
        except ValueError:
            return None
        return next((n for n in self.s.get("manual") or {} if a in ipaddress.IPv4Network(n, strict=False)), None)

    def manual_add(self, net: str, why: str, now: float) -> None:
        self.s.setdefault("manual", {})[net] = {"t": round(now), "why": why[:80]}
        self.save()

    def manual_del(self, net: str) -> bool:
        gone = self.s.setdefault("manual", {}).pop(net, None) is not None
        if gone:
            self.save()
        return gone

    def lists(self, family_ips: Iterable[str], attack_ips: Iterable[str]) -> tuple[list[str], list[str]]:
        """台灣清單、封鎖清單。封鎖清單照重要的先排（太多時從後面砍）：自己封的、攻擊者、整段、Spamhaus、IPsum、blocklist.de。"""
        family_ips = list(family_ips)
        tw = with_family(self.s["tw"], family_ips) if len(self.s["tw"]) >= TW_MIN else []
        fam = {ipaddress.ip_address(i) for i in family_ips if ":" not in i}
        fam24 = {_p24(str(a)) for a in fam}
        now = time.time()
        allow = set(self.s["ai_allow"])
        ai = [ip for ip, v in self.s["ai_block"].items() if now - v["t"] < AI_DAYS * 86400 and can_block(ip, family_ips)]
        bad = [ip for ip in dict.fromkeys([*attack_ips, *ai]) if ":" not in ip and ipaddress.ip_address(ip) not in fam and ip not in allow]
        n24 = nets24(bad, fam24)
        told = self.s.get("nets24_told")
        if told is None:  # 第一次：現在已經封著的不用再講
            told = list(n24)
        self.new24 += [n for n in n24 if n not in told and n not in self.new24]
        self.s["nets24_told"] = [n for n in told if n in n24] + [n for n in n24 if n not in told]
        self.s["nets24"] = n24

        def ok_ip(ip: str) -> bool:
            p = _p24(ip)
            return p not in fam24 and p not in NEVER24 and ip not in allow
        block = [n for n in self.s.get("manual") or {} if not any(a in ipaddress.IPv4Network(n, strict=False) for a in fam)]
        block += bad + n24
        block += [n for n in self.s["spam"] if not any(a in ipaddress.IPv4Network(n) for a in fam)]
        for k in ("ipsum", "blde"):
            block += [ip for ip in (self.s.get("feeds") or {}).get(k, {}).get("ips", []) if ok_ip(ip)]
        return tw, list(dict.fromkeys(block))[:BLOCK_MAX]

    def which(self, ip: str) -> str:
        """這個位址為什麼被封（通知裡講）。"""
        try:
            a = ipaddress.IPv4Address(ip)
        except ValueError:
            return "封鎖清單"
        mine = self.manual_of(ip)
        if mine:
            return "你自己封鎖的網段" if "/" in mine else "你自己封鎖的"
        if ip in self.s["ai_block"]:
            return "Claude 判定在攻擊家裡的來源"
        if any(a in ipaddress.IPv4Network(n) for n in self.s.get("nets24") or []):
            return "好幾個攻擊者來自的整段"
        if any(a in ipaddress.IPv4Network(n) for n in self.s["spam"]):
            return "Spamhaus（犯罪集團控制的網段）"
        names = [FEEDS[k][1] for k in ("ipsum", "blde") if ip in set((self.s.get("feeds") or {}).get(k, {}).get("ips", []))]
        return "、".join(names) or "進了 App 誘餌的攻擊者"

    def add_hits(self, hits: list[dict[str, Any]], now: float, notify: bool = True) -> list[dict[str, Any]]:
        """新的紀錄記下來；回傳這次要通知的（每台 6 小時一次，一台一筆，帶著這段時間的次數）。notify=False：只記下來。"""
        seen = self.s.get("hit_seen") or 0
        new = [h for h in hits if h["t"] > seen]
        if not new:
            return []
        self.s["hit_seen"] = max(h["t"] for h in new)
        self.s["hits"] = (self.s.get("hits", []) + new)[-HIT_KEEP:]
        if not notify:
            self.save()
            return []
        notified = self.s.setdefault("hit_notified", {})
        out: dict[str, dict[str, Any]] = {}
        for h in new:
            key = h["mac"] or h["src"]
            if now - notified.get(key, 0) < HIT_NOTIFY_GAP:
                continue
            g = out.setdefault(key, {**h, "n": 0, "dsts": []})
            g["n"] += 1
            if h["dst"] not in g["dsts"]:
                g["dsts"].append(h["dst"])
        for key in out:
            notified[key] = now
        self.s["hit_notified"] = {k: v for k, v in notified.items() if now - v < 7 * 86400}
        self.save()
        return list(out.values())

    @staticmethod
    def push_input(tw: list[str], block: list[str]) -> bytes:
        """送進 PUSH_CMD 的內容：台灣清單、一行「--」、封鎖清單（清單太長，放不進 SSH 的指令列）。"""
        return ("\n".join(tw) + "\n--\n" + "\n".join(block) + "\n").encode()

    def status(self) -> dict[str, Any]:
        return {"tw": len(self.s["tw"]), "tw_at": self.s["tw_at"] or None, "spam": len(self.s["spam"]), "spam_at": self.s["spam_at"] or None,
                "pushed_at": self.s["pushed_at"] or None, "error": self.s["error"],
                "counts": count_sum(self.s, time.time()), "counts_since": self.s.get("count_since"), "counts_at": self.s.get("count_at"), "counts_hours": count_hours(self.s, time.time()),
                "ai_block": [{"ip": ip, **v} for ip, v in sorted(self.s["ai_block"].items(), key=lambda kv: -kv[1]["t"])], "ai_allow": sorted(self.s["ai_allow"]),
                "feeds": {k: {"n": len((self.s.get("feeds") or {}).get(k, {}).get("ips", [])), "at": (self.s.get("feeds") or {}).get(k, {}).get("at"), "label": FEEDS[k][1]} for k in FEEDS},
                "nets24": self.s.get("nets24") or [],
                "hits": list(reversed(self.s.get("hits") or []))[:30],
                "manual": [{"net": n, **v} for n, v in sorted((self.s.get("manual") or {}).items(), key=lambda kv: -kv[1]["t"])]}


# 從標準輸入讀兩份清單（中間一行「--」）→ 寫檔、跑腳本、回報計數
PUSH_CMD = (f"mkdir -p {DIR} && : > {DIR}/tw.txt.tmp && : > {DIR}/block.txt.tmp && "
            f"awk -v a={DIR}/tw.txt.tmp -v b={DIR}/block.txt.tmp 'BEGIN{{f=a}} /^--$/{{f=b; next}} /^[0-9]/{{print > f}}' && "
            f"mv {DIR}/tw.txt.tmp {DIR}/tw.txt && mv {DIR}/block.txt.tmp {DIR}/block.txt && "
            f"{{ [ -x {SCRIPT} ] && sh {SCRIPT} >/dev/null 2>&1; true; }}; ")
# 擋下幾次：HC_FWD／HC_IN／HC_JET 裡 DROP 規則的封包數（路由器從上次重建規則累計到現在）
COUNT_CHAINS = ("HC_FWD", "HC_IN", "HC_JET", "HC_OUT")
# 每一條鏈讀完多印一行「鏈|ok|」：少了哪一行就是那一條沒讀到（防火牆正在重建、表被鎖住），整次不算。-w：表被鎖住時等一下，不要直接失敗
COUNT_CMD = ("for c in " + " ".join(COUNT_CHAINS) + "; do iptables -w 3 -L $c -v -n -x 2>/dev/null </dev/null"
             " | awk -v c=$c '$3==\"DROP\"{print c\"|\"$1\"|\"$0} END{if(NR)print c\"|ok|\"}'; done")
COUNT_MARK = "==HC=="  # 推清單時前、後各讀一次計數，中間用這一行分開
COUNT_KINDS = ("block_in", "block_out", "geo", "jetson")
COUNT_KEEP = 8 * 24  # 一小時一格，留 8 天
COUNT_STALE = 2 * 3600  # 這麼久沒讀到新的：手上的數字不能再當成「最近 24 小時」


def parse_counts(text: str) -> dict[str, int]:
    """iptables 計數 → {"block_in", "block_out", "geo", "jetson"}（封包數）。"""
    out = {"block_in": 0, "block_out": 0, "geo": 0, "jetson": 0}
    for ln in text.splitlines():
        parts = ln.split("|", 2)
        if len(parts) < 3 or not parts[1].isdigit():
            continue
        c, n, rule = parts[0], int(parts[1]), parts[2]
        if c == "HC_JET":
            out["jetson"] += n
        elif c == "HC_OUT":
            out["block_out"] += n
        elif "hc_tw" in rule:
            out["geo"] += n
        elif "hc_block dst" in rule:
            out["block_out"] += n
        elif "hc_block" in rule:
            out["block_in"] += n
    return out


def counts_complete(text: str) -> bool:
    """四條鏈都讀到了才算數。少一條的話數字會變小，看起來像「歸零重來」，之後整段會被重複算一次。"""
    got = {ln.split("|", 1)[0] for ln in text.splitlines() if ln.endswith("|ok|")}
    return got >= set(COUNT_CHAINS)


def _hour(t: float) -> str:
    return time.strftime("%Y-%m-%d %H", time.localtime(t))


def count_add(s: dict[str, Any], counts: dict[str, int], now: float) -> None:
    """路由器的累計封包數 → 每小時多擋了幾個（s["count_hours"]）。
    推清單會重建規則、累計數歸零，所以不能只在推完那一刻讀（永遠是 0）：平常每 10 分鐘讀一次，把增加的量記下來。
    - 有一個數字變小＝規則重建過。四個是一起重建的，所以這次每一個都從 0 數起
      （只看自己有沒有變小的話，重建後馬上衝過舊數字的那一個會被少算）
    - 兩次讀數隔了好幾個小時（資安中心停過、路由器沒回）：中間多出來的平均分到那幾個小時，不全部算在現在這一小時
    - 第一次讀只記起點"""
    last, at = s.get("count_last"), s.get("count_at")
    hours = s.setdefault("count_hours", {})
    vals = {k: int(counts.get(k) or 0) for k in COUNT_KINDS}
    slots = [_hour(now)]
    if at and now - at >= 3600:
        n = min(int((now - at) // 3600), COUNT_KEEP - 1)
        slots = list(dict.fromkeys(_hour(now - i * 3600) for i in range(n, -1, -1)))
    if last is not None:
        reset = any(vals[k] < int(last.get(k) or 0) for k in COUNT_KINDS)
        for k in COUNT_KINDS:
            each, rest = divmod(vals[k] if reset else vals[k] - int(last.get(k) or 0), len(slots))
            for i, h in enumerate(slots):
                cur = hours.setdefault(h, {})
                cur[k] = cur.get(k, 0) + each + (rest if i == len(slots) - 1 else 0)
    hours.setdefault(_hour(now), {})
    s["count_last"], s["count_at"] = vals, round(now)
    s.setdefault("count_since", round(now))
    for h in sorted(hours)[:-COUNT_KEEP]:
        del hours[h]


def count_read(s: dict[str, Any], text: str, now: float) -> bool:
    """COUNT_CMD 的輸出 → 記下來。沒讀到、或只讀到一部分（路由器沒回、規則正在重建）就不動：當成 0 的話，下一次會把整段重複算一次。"""
    if not counts_complete(text):
        return False
    count_add(s, parse_counts(text), now)
    return True


def count_start(s: dict[str, Any], text: str, now: float) -> None:
    """剛推完清單（規則重建、累計數歸零）之後讀到的，當成新的起點。沒讀完整就從 0 起算：規則確定重建過了。"""
    s["count_last"] = parse_counts(text) if counts_complete(text) else dict.fromkeys(COUNT_KINDS, 0)
    s["count_at"] = round(now)
    s.setdefault("count_since", round(now))
    s.setdefault("count_hours", {})


def count_sum(s: dict[str, Any], now: float, hours: int = 24) -> dict[str, int] | None:
    """最近幾小時擋下的封包數（含現在這一小時）。還沒開始記、或已經 COUNT_STALE 沒讀到新的，回 None，不是 0：
    讀不到路由器的時候，「0」會被看成「沒有擋下任何東西」。"""
    if not s.get("count_since") or now - (s.get("count_at") or s["count_since"]) > COUNT_STALE:
        return None
    first = _hour(now - hours * 3600)
    out = dict.fromkeys(COUNT_KINDS, 0)
    for h, d in (s.get("count_hours") or {}).items():
        if h > first:
            for k in COUNT_KINDS:
                out[k] += d.get(k, 0)
    return out


def count_hours(s: dict[str, Any], now: float, hours: int = 24) -> float | None:
    """上面那個數字實際記了幾個小時（剛開始記的前 24 小時還沒記滿）。"""
    return round(min(float(hours), max(0.0, now - s["count_since"]) / 3600), 1) if s.get("count_since") else None
