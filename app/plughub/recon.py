"""慢慢偵察：駭客（尤其用 AI 的）可能潛伏很久，一點一點收集弱點，找到破口再一次攻擊。

這裡把外面每個來源留一年的精簡紀錄（哪幾天來、試過哪些網址、走哪個門），每小時看一次有沒有這些樣子：
- name：知道家裡網址的陌生人（直接敲 IP 的會進陷阱；拿網址來的才看得到真的門）
- app：猜到 App 裡才有的名稱（讀過程式碼、或有人告訴他）
- trip：碰了絆線（只寫在登入頁程式碼裡、從來沒人用的假位址）
- return：同一個來源（或同一個單位）連續好幾週回來
- grow：試過的網址越來越多（在畫地圖）
- relay：跳板輪換——同一支工具幾分鐘內從 3 個以上不同的網路來（代理池、住宅代理、VPN 換出口）
每個來源也貼上網路種類：Tor、VPN 業者、雲端主機、公開研究掃描、一般網路（家用或公司；住宅代理也長這樣）。
公開的資安研究掃描、屋主按過「是家人」的不算。
"""

from __future__ import annotations

import ipaddress
import json
import logging
import os
import time
import urllib.request
from pathlib import Path
from typing import Any, Callable

_LOGGER = logging.getLogger(__name__)

KEEP_DAYS = 400
MAX_SOURCES = 20000
PATHS_MAX = 40
SAVE_GAP = 60
RETURN_WEEKS = 4  # 90 天內幾個不同的週
GROW_PATHS = 15
TRAP_KINDS = ("trap", "cred", "canary")
SKIP_KINDS = ("login", "ban")
# 絆線：只寫在登入頁的程式碼裡（web/src/lib/api.ts 的 LEGACY_ADMIN），從來沒有東西會叫
TRIP_PATHS = ("/api/admin/backup/export", "/api/v1/keys/rotate", "/api/internal/debug/dump")
SIGNAL_TEXT = {"trip": "碰了絆線", "app": "猜到 App 裡才有的名稱", "relay": "跳板輪換", "name": "知道家裡網址的陌生人", "return": "好幾週一直回來", "grow": "試過的網址越來越多"}
SIGNAL_ORDER = ("trip", "app", "relay", "name", "return", "grow")
# 跳板輪換：同一支工具（標頭指紋）RELAY_WINDOW 秒內從 RELAY_NETS 個以上不同的網路來
RELAY_WINDOW = 300
RELAY_NETS = 3
HITS_MAX = 5000
HITS_DAYS = 90
# 網路種類（看 RDAP 登記的名稱）。Tor 看 Tor 官方公開的出口清單，每天更新一次
TOR_URL = "https://check.torproject.org/torbulkexitlist"
TOR_EVERY = 86400
NET_TEXT = {"tor": "Tor 匿名網路", "vpn": "VPN 業者", "cloud": "雲端主機", "research": "研究掃描", "isp": "一般網路"}
VPN_WORDS = ("m247", "datacamp", "internet security", "packethub", "proton", "mullvad", "nordvpn", "tefincom", "surfshark", "expressvpn",
             "private internet access", "cdn77", "clouvider", "tzulo", "hostroyale", "vpn", "proxy", "anonymous")
CLOUD_WORDS = ("microsoft", "google", "amazon", "aws", "digitalocean", "linode", "akamai", "ovh", "hetzner", "alibaba", "tencent", "oracle", "vultr",
               "contabo", "choopa", "scaleway", "cloudflare", "huawei cloud", "ucloud", "scloud", "constant company", "zenlayer", "amarutu", "hosting",
               "server", "datacenter", "data center", "vps", "cloud", "colocation", "leaseweb", "ionos", "hostinger", "kamatera", "netcup", "cogent",
               "neterra", "aeza", "stark industries", "pfcloud", "bl networks", "internet-magnate", "internet magnate")


def net_kind(info: dict[str, Any] | None, research: bool = False, tor: bool = False) -> str | None:
    """這個來源是哪一種網路。查不到登記資料就回 None。"""
    if tor:
        return "tor"
    if research:
        return "research"
    if not info:
        return None
    text = " ".join(str(info.get(k) or "") for k in ("org", "name")).lower()
    if any(w in text for w in VPN_WORDS):
        return "vpn"
    if any(w in text for w in CLOUD_WORDS):
        return "cloud"
    return "isp"


def _net_of(ip: str, org: str | None) -> str:
    """「同一個網路」：同一個登記單位；查不到就看 IP 前段（IPv4 /16、IPv6 /32）。"""
    if org:
        return org
    try:
        a = ipaddress.ip_address(ip)
    except ValueError:
        return ip
    return str(ipaddress.ip_network(f"{ip}/{16 if a.version == 4 else 32}", strict=False))


def _day(t: float) -> int:
    return int((t + 8 * 3600) // 86400)  # 台灣時間的第幾天


def _week(day: int) -> int:
    return (day + 3) // 7  # 1970-01-01 是週四：週一開始算一週


class Recon:
    def __init__(self, data_dir: Path, clock: Callable[[], float] = time.time) -> None:
        self.path = Path(data_dir) / "recon.json"
        self.clock = clock
        self.src: dict[str, dict[str, Any]] = {}
        self.since = round(clock())
        self._saved = 0.0
        self.hits: list[list[Any]] = []  # [時間, ip, 工具指紋]：沒登入的外面請求，找跳板輪換用
        self.tor: set[str] = set()
        self.tor_at = 0.0
        self.tor_path = Path(data_dir) / "tor-exits.txt"
        try:
            d = json.loads(self.path.read_text("utf-8"))
            self.src = {k: v for k, v in (d.get("src") or {}).items() if isinstance(v, dict)}
            self.since = int(d.get("since") or self.since)
            self.hits = [h for h in (d.get("hits") or []) if isinstance(h, list) and len(h) == 3]
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        try:
            self.tor = {x for x in self.tor_path.read_text("utf-8").split() if x}
            self.tor_at = self.tor_path.stat().st_mtime
        except OSError:
            pass

    def save(self, force: bool = False) -> None:
        now = self.clock()
        if not force and now - self._saved < SAVE_GAP:
            return
        self._saved = now
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"since": self.since, "src": self.src, "hits": self.hits}, separators=(",", ":")), "utf-8")
            os.chmod(tmp, 0o600)
            tmp.replace(self.path)
        except OSError as err:
            _LOGGER.warning("偵察紀錄存不了：%s", err)

    def see(self, ip: str, kind: str, path: str | None = None, device: str | None = None) -> None:
        """外面連線紀錄每多一筆就叫一次（守門的 _add）。家人的裝置、登入、封鎖不算。"""
        if device or kind in SKIP_KINDS:
            return
        now = self.clock()
        s = self.src.get(ip)
        if s is None:
            if len(self.src) >= MAX_SOURCES:
                self._prune(now, force=True)
            s = self.src[ip] = {"f": round(now), "d": [], "p": [], "door": []}
        s["l"] = round(now)
        d = _day(now)
        if not s["d"] or s["d"][-1] != d:
            s["d"] = (s["d"] + [d])[-120:]
        door = "ip" if kind in TRAP_KINDS else "name"
        if door not in s["door"]:
            s["door"].append(door)
        if path:
            p = path.split("?")[0][:60]
            if p not in s["p"] and len(s["p"]) < PATHS_MAX:
                s["p"].append(p)
            if p in TRIP_PATHS:
                s["trip"] = True
        self.save()

    def hit(self, ip: str, fp: str) -> None:
        """外面沒登入的請求，連同工具指紋（honeypot.fingerprint）記一筆；同一個 IP、同一支工具 1 分鐘內只記一次。"""
        now = round(self.clock())
        for h in self.hits[-50:]:
            if h[1] == ip and h[2] == fp and now - h[0] < 60:
                return
        self.hits.append([now, ip, fp])
        if len(self.hits) > HITS_MAX or (self.hits and now - self.hits[0][0] > HITS_DAYS * 86400):
            self.hits = [h for h in self.hits if now - h[0] <= HITS_DAYS * 86400][-HITS_MAX:]
        self.save()

    def tor_due(self) -> bool:
        return self.clock() - self.tor_at > TOR_EVERY

    def refresh_tor(self) -> bool:
        """下載 Tor 官方的出口節點清單（公開的，不送任何資料）。失敗就沿用舊的，隔一天再試。"""
        self.tor_at = self.clock()
        try:
            req = urllib.request.Request(TOR_URL, headers={"User-Agent": "home-hub"})
            with urllib.request.urlopen(req, timeout=30) as resp:  # noqa: S310
                text = resp.read(4_000_000).decode("ascii", "replace")
            got = set()
            for line in text.split():
                try:
                    got.add(str(ipaddress.ip_address(line.strip())))
                except ValueError:
                    continue
            if len(got) < 100:
                raise ValueError(f"清單太短（{len(got)}）")
        except (OSError, ValueError) as err:
            _LOGGER.warning("Tor 出口清單下載不了：%s", err)
            return False
        self.tor = got
        try:
            self.tor_path.write_text("\n".join(sorted(got)), "utf-8")
        except OSError:
            pass
        return True

    def flag(self, ip: str, sig: str) -> None:
        """主程式看到的：app（沒登入卻叫 App 真的有的位址、或想拿 App 內部程式）、trip（碰了絆線）。"""
        s = self.src.get(ip)
        if s is None:
            self.see(ip, "probe")
            s = self.src[ip]
        s[sig] = True
        self.save(force=True)

    def _prune(self, now: float, force: bool = False) -> None:
        old = [k for k, v in self.src.items() if now - v.get("l", 0) > KEEP_DAYS * 86400]
        for k in old:
            del self.src[k]
        if force and len(self.src) >= MAX_SOURCES:
            for k in sorted(self.src, key=lambda k: self.src[k].get("l", 0))[: MAX_SOURCES // 10]:
                del self.src[k]

    def kind_of(self, ip: str, info_of: Callable[[str], dict[str, Any] | None], research: Callable[[str], bool]) -> str | None:
        return net_kind(info_of(ip), research(ip), ip in self.tor)

    def analyze(self, info_of: Callable[[str], dict[str, Any] | None], research: Callable[[str], bool], mine: set[str],
                ua_of: Callable[[str], str | None] = lambda fp: None) -> list[dict[str, Any]]:
        """現在看得到的偵察樣子，最嚴重的在前。同一個單位的來源合在一起看（換 IP 也認得）。"""

        def org_of(ip: str) -> str | None:
            return (info_of(ip) or {}).get("org")

        now = self.clock()
        self._prune(now)
        today = _day(now)
        groups: dict[str, dict[str, Any]] = {}
        for ip, s in self.src.items():
            if ip in mine or research(ip):
                continue
            org = org_of(ip)
            key = org or ip
            g = groups.setdefault(key, {"key": key, "org": org, "ips": [], "days": set(), "paths": set(), "door": set(), "trip": False, "app": False,
                                        "first": s.get("f"), "last": s.get("l")})
            g["ips"].append(ip)
            g["days"].update(s.get("d") or [])
            g["paths"].update(s.get("p") or [])
            g["door"].update(s.get("door") or [])
            g["trip"] |= bool(s.get("trip"))
            g["app"] |= bool(s.get("app"))
            g["first"] = min(g["first"] or now, s.get("f") or now)
            g["last"] = max(g["last"] or 0, s.get("l") or 0)
        out = []
        for g in groups.values():
            recent = today - _day(g["last"] or 0) <= 30
            weeks = {_week(d) for d in g["days"] if today - d <= 90}
            sig = []
            if g["trip"]:
                sig.append("trip")
            if g["app"]:
                sig.append("app")
            if "name" in g["door"] and recent:
                sig.append("name")
            if len(weeks) >= RETURN_WEEKS:
                sig.append("return")
            if len(g["paths"]) >= GROW_PATHS:
                sig.append("grow")
            if not sig:
                continue
            out.append({"key": g["key"], "org": g["org"], "ips": sorted(g["ips"])[-5:], "nips": len(g["ips"]), "signals": sig,
                        "weeks": len(weeks), "days": len(g["days"]), "paths": sorted(g["paths"])[:12], "npaths": len(g["paths"]),
                        "first": g["first"], "last": g["last"], "door": sorted(g["door"]), "kind": self.kind_of(g["ips"][0], info_of, research)})
        out += self._relays(info_of, research, mine, ua_of)
        rank = {s: i for i, s in enumerate(SIGNAL_ORDER)}
        return sorted(out, key=lambda x: (min(rank[s] for s in x["signals"]), -(x["last"] or 0)))

    def _relays(self, info_of: Callable[[str], dict[str, Any] | None], research: Callable[[str], bool], mine: set[str],
                ua_of: Callable[[str], str | None]) -> list[dict[str, Any]]:
        """跳板輪換：同一支工具幾分鐘內從好幾個不同的網路來。一個人不可能幾秒內同時在中國和美國的家裡——是代理池在換出口。"""
        by_fp: dict[str, list[list[Any]]] = {}
        for h in self.hits:
            if h[1] not in mine and not research(h[1]):
                by_fp.setdefault(h[2], []).append(h)
        out = []
        for fp, hs in by_fp.items():
            hs.sort(key=lambda h: h[0])
            caught: dict[str, float] = {}
            best = 0.0
            j = 0
            for i in range(len(hs)):
                while hs[i][0] - hs[j][0] > RELAY_WINDOW:
                    j += 1
                win = hs[j : i + 1]
                nets = {_net_of(h[1], (info_of(h[1]) or {}).get("org")) for h in win}
                if len(nets) >= RELAY_NETS:
                    for h in win:
                        caught[h[1]] = h[0]
                    best = best or (hs[i][0] - hs[j][0])
            if not caught:
                continue
            ips = sorted(caught)
            nets_n: dict[str, dict[str, Any]] = {}
            for ip in ips:
                org = (info_of(ip) or {}).get("org")
                k = _net_of(ip, org)
                i = info_of(ip) or {}
                n = nets_n.setdefault(k, {"name": org or k, "net": i.get("name"), "kind": self.kind_of(ip, info_of, research), "n": 0, "country": i.get("country")})
                n["n"] += 1
            paths: set[str] = set()
            days: set[int] = set()
            for ip in ips:
                paths.update((self.src.get(ip) or {}).get("p") or [])
                days.update((self.src.get(ip) or {}).get("d") or [])
            today = _day(self.clock())
            weeks = {_week(d) for d in days if today - d <= 90}
            ts = [h[0] for h in hs if h[1] in caught]
            out.append({"key": f"fp:{fp}", "org": None, "tool": ua_of(fp) or "（沒有說自己是誰）", "ips": ips[-5:], "nips": len(ips), "signals": ["relay"],
                        "weeks": len(weeks), "days": len(days), "paths": sorted(paths)[:12], "npaths": len(paths), "first": min(ts), "last": max(ts),
                        "door": [], "kind": None, "nets": sorted(nets_n.values(), key=lambda x: -x["n"]), "span": round(best)})
        return out

    def mix(self, info_of: Callable[[str], dict[str, Any] | None], research: Callable[[str], bool], days: int = 30) -> dict[str, int]:
        """最近幾天外面來源的網路種類各有幾個（查不到登記資料的不算）。"""
        today = _day(self.clock())
        out: dict[str, int] = {}
        for ip, s in self.src.items():
            if today - _day(s.get("l", 0)) < days:
                k = self.kind_of(ip, info_of, research)
                if k:
                    out[k] = out.get(k, 0) + 1
        return out

    def status(self, signals: list[dict[str, Any]], mix: dict[str, int] | None = None) -> dict[str, Any]:
        now = self.clock()
        today = _day(now)
        week = sum(1 for s in self.src.values() if today - _day(s.get("l", 0)) < 7)
        return {"since": self.since, "sources": len(self.src), "week": week, "signals": signals[:20], "text": SIGNAL_TEXT,
                "mix": mix or {}, "net_text": NET_TEXT, "tor": len(self.tor)}
