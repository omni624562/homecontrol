"""路由器的主動防禦清單（App 產生、推到路由器，路由器上的 hosttools/router/homefw.sh 套用）。

- 台灣清單（hc_tw）：APNIC 登記在台灣的 IPv4，每週更新。App 的埠（轉送到樹莓派）只讓這些位址連；
  家人的裝置從外面連過的 IP（最近 90 天）一定放進去（所在的 /24），清單抓壞也不會把家人擋在外面。
- 封鎖清單（hc_block）：Spamhaus DROP（每天）＋掉進陷阱、帶著攻擊的 IP（30 天）。進來、出去都擋。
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


def can_block(ip: str, family_ips: Iterable[str], extra: Iterable[str] = ()) -> bool:
    """這個 IP 可不可以自動封：公開的 IPv4、不是家人用過的（同一個 /24 也不行）、不是公共 DNS、不在 extra（家裡的對外 IP、標過「是家人」的）。"""
    try:
        a = ipaddress.IPv4Address(ip)
    except ValueError:
        return False
    if not a.is_global or ip in set(extra) or any(a in n for n in NEVER):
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


def check_net(net: str, family_ips: Iterable[str], extra: Iterable[str] = ()) -> str:
    """家人要封的網段：公開的 IPv4、不能比 /16 大、不能包到家人用過的 IP、公共 DNS、家裡的對外 IP。回傳整理過的寫法（例如 43.224.224.0/22）。"""
    try:
        n = ipaddress.IPv4Network(net.strip(), strict=False)
    except ValueError as err:
        raise ValueError("要寫成 IP 或網段，例如 43.224.224.0/22") from err
    if n.prefixlen < 16:
        raise ValueError("一次最多封一個 /16（6 萬多個位址），太大可能擋到正常的網站")
    if not n.network_address.is_global or not n.broadcast_address.is_global:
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
                                  "ai_block": {}, "ai_allow": {}, "manual": {}}
        try:
            self.s.update(json.loads(self.path.read_text("utf-8")))
        except FileNotFoundError:
            pass
        except Exception:  # noqa: BLE001
            _LOGGER.exception("讀 routerfw.json 失敗")
        self.busy = False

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

    def manual_add(self, net: str, why: str, now: float) -> None:
        self.s.setdefault("manual", {})[net] = {"t": round(now), "why": why[:80]}
        self.save()

    def manual_del(self, net: str) -> bool:
        gone = self.s.setdefault("manual", {}).pop(net, None) is not None
        if gone:
            self.save()
        return gone

    def lists(self, family_ips: Iterable[str], attack_ips: Iterable[str]) -> tuple[list[str], list[str]]:
        tw = with_family(self.s["tw"], family_ips) if len(self.s["tw"]) >= TW_MIN else []
        fam = {ipaddress.ip_address(i) for i in family_ips if ":" not in i}
        block = [n for n in self.s["spam"] if not any(a in ipaddress.IPv4Network(n) for a in fam)]
        now = time.time()
        ai = [ip for ip, v in self.s["ai_block"].items() if now - v["t"] < AI_DAYS * 86400 and can_block(ip, family_ips)]
        allow = set(self.s["ai_allow"])
        block += [n for n in self.s.get("manual") or {} if not any(a in ipaddress.IPv4Network(n, strict=False) for a in fam)]
        block += [ip for ip in dict.fromkeys([*attack_ips, *ai]) if ":" not in ip and ipaddress.ip_address(ip) not in fam and ip not in allow]
        return tw, block

    @staticmethod
    def push_input(tw: list[str], block: list[str]) -> bytes:
        """送進 PUSH_CMD 的內容：台灣清單、一行「--」、封鎖清單（清單太長，放不進 SSH 的指令列）。"""
        return ("\n".join(tw) + "\n--\n" + "\n".join(block) + "\n").encode()

    def status(self) -> dict[str, Any]:
        return {"tw": len(self.s["tw"]), "tw_at": self.s["tw_at"] or None, "spam": len(self.s["spam"]), "spam_at": self.s["spam_at"] or None,
                "pushed_at": self.s["pushed_at"] or None, "error": self.s["error"], "counts": self.s["counts"],
                "ai_block": [{"ip": ip, **v} for ip, v in sorted(self.s["ai_block"].items(), key=lambda kv: -kv[1]["t"])], "ai_allow": sorted(self.s["ai_allow"]),
                "manual": [{"net": n, **v} for n, v in sorted((self.s.get("manual") or {}).items(), key=lambda kv: -kv[1]["t"])]}


# 從標準輸入讀兩份清單（中間一行「--」）→ 寫檔、跑腳本、回報計數
PUSH_CMD = (f"mkdir -p {DIR} && : > {DIR}/tw.txt.tmp && : > {DIR}/block.txt.tmp && "
            f"awk -v a={DIR}/tw.txt.tmp -v b={DIR}/block.txt.tmp 'BEGIN{{f=a}} /^--$/{{f=b; next}} /^[0-9]/{{print > f}}' && "
            f"mv {DIR}/tw.txt.tmp {DIR}/tw.txt && mv {DIR}/block.txt.tmp {DIR}/block.txt && "
            f"{{ [ -x {SCRIPT} ] && sh {SCRIPT} >/dev/null 2>&1; true; }}; ")
# 擋下幾次：HC_FWD／HC_IN／HC_JET 裡 DROP 規則的封包數
COUNT_CMD = "for c in HC_FWD HC_IN HC_JET; do iptables -L $c -v -n -x 2>/dev/null | awk -v c=$c '$3==\"DROP\"{print c\"|\"$1\"|\"$0}'; done"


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
        elif "hc_tw" in rule:
            out["geo"] += n
        elif "hc_block dst" in rule:
            out["block_out"] += n
        elif "hc_block" in rule:
            out["block_in"] += n
    return out
