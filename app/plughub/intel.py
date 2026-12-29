"""攻擊情報：持續收集外面的人在做什麼，整理成看得懂的東西（只收集、只分析，不反擊）。

資料來源：
- 敲門紀錄（knock）：路由器把外面連進來的每個新連線記在記憶體的 ipset hc_knock（來源 IP、協定和埠、封包數，24 小時沒再來就消失），
  App 每 30 分鐘讀一次，存成每天一筆。不會寫進路由器的快閃記憶體。
- 誘餌（decoy）：docker-compose 的 decoy 容器假裝成 SSH／Telnet／網頁，記下對方送來的帳號密碼、網址、工具版本（data/decoy/events.jsonl）。

整理：國家、網路業者（ASN）、在哪些黑名單、工具指紋分群；每週請 Claude 寫一份報告（放在安全頁，不推播）。
AbuseIPDB（有填金鑰才開）：確認在攻擊的來源每 7 天回報一次，讓別人也擋得掉；週報裡最常來的幾個查它的信譽。
原始資料留 90 天。
"""
from __future__ import annotations

import ipaddress
import json
import logging
import os
import re
import sqlite3
import threading
import time
import urllib.parse
import urllib.request
from collections import Counter
from pathlib import Path
from typing import Any, Callable, Iterable

from . import attacker

_LOGGER = logging.getLogger(__name__)

KEEP_DAYS = 90
LAN_DAYS = 14  # 家裡的位址連過誘餌的整理：留這麼多天
P2P_IPS = 50  # 同一天有這麼多不同的 IP 敲同一個高位 UDP 埠、每個只丟一兩個封包：是家裡裝置用過的點對點埠（對方還在找它），不是攻擊
P2P_PORT = 32768
SAID_DAYS = 14  # 認「別的 IP 也打一模一樣的指令」時往前看幾天（腳本常每天換 IP，只看當天會把它當成 AI agent）
# 敲門紀錄，和家裡裝置正在用的 UDP 埠（點對點連線：對方的封包可能比家裡先到，看起來像敲門，不算）
KNOCK_CMD = ("ipset list hc_knock 2>/dev/null | grep -E '^[0-9]'; echo --; "
             "grep -o 'udp .*src=10\\.[0-9.]* dst=[0-9.]* sport=[0-9]*' /proc/net/nf_conntrack 2>/dev/null | sed 's/.*sport=//' | sort -u")
KNOCK_EVERY = 1800
_KNOCK = re.compile(r"^(\d+\.\d+\.\d+\.\d+),(\w+):(\d+)\b.*?\bpackets (\d+)")
AI_EVERY = 3 * 3600  # 每 3 小時請 Claude 看一次新出現的東西（沒有新東西就不問）
MAP_MAX = 300  # 地圖最多畫幾點（太多手機會卡）：先留進到假系統的、碰誘餌的，再來是 IP 多的敲門
AI_SEEN_MAX = 5000
AI_ITEMS_MAX = 40
COMMON_PW = {"123456", "password", "admin", "root", "12345678", "1234", "12345", "123456789", "qwerty", "111111", "1qaz2wsx", "admin123",
             "test", "user", "guest", "default", "ubnt", "support", "000000", "123", "pass", "toor", "raspberry", "changeme", ""}
ABUSE_URL = "https://api.abuseipdb.com/api/v2/"
ABUSE_GAP = 7 * 86400  # 同一個 IP 7 天回報一次
ABUSE_DAY_MAX = 200  # 免費方案一天 1000 筆，留餘裕
ABUSE_CHECK_KEEP = 7 * 86400
# AbuseIPDB 分類：14 掃描埠、15 入侵、18 暴力破解、21 網頁攻擊、22 SSH、23 IoT
EXPLOIT = re.compile(r"\.\./|%2e%2e|etc/passwd|win\.ini|/bin/(ba)?sh|cmd=|exec\(|eval\(|base64_decode|\$\{jndi|wget\s|curl\s|chmod|/tmp/|;stok=|<\?php", re.I)


_URL = re.compile(r"(?:https?|ftp)://[^\s'\"<>;|)\\]+", re.I)


def parse_knocks(text: str) -> list[tuple[str, str, int, int]]:
    """ipset list 的成員 → [(ip, proto, port, packets)]（只要外面的公開 IP）。
    「--」後面是家裡裝置正在用的 UDP 埠：敲到這些埠的 UDP 是點對點連線的對方，不算。"""
    head, _, tail = text.partition("\n--\n") if "\n--\n" in text else (text.removesuffix("--\n").removesuffix("--"), "", "")
    busy = {int(x) for x in tail.split() if x.isdigit()}
    out = []
    for ln in head.splitlines():
        m = _KNOCK.match(ln.strip())
        if not m:
            continue
        ip = m.group(1)
        try:
            if not ipaddress.IPv4Address(ip).is_global:
                continue
        except ValueError:
            continue
        proto, port = m.group(2).lower(), int(m.group(3))
        if proto == "udp" and port in busy:
            continue
        out.append((ip, proto, port, int(m.group(4))))
    return out


def _public(ip: Any) -> bool:
    try:
        return ipaddress.ip_address(str(ip)).is_global
    except ValueError:
        return False


_DOCKER = ipaddress.IPv4Network("172.16.0.0/12")  # Docker 的虛擬網路：從樹莓派自己連誘餌，看起來會是這裡的位址


def _lan(ip: Any) -> bool:
    """家裡網路上的另一台裝置（不是外面、不是樹莓派自己經過 Docker 或本機位址）。"""
    try:
        a = ipaddress.IPv4Address(str(ip))
    except ValueError:
        return False
    return a.is_private and not a.is_loopback and not a.is_link_local and a not in _DOCKER


def read_new(path: Path, state: dict[str, Any], lan: list[dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """從上次讀到的地方接著讀誘餌的紀錄（檔案被換掉＝從頭讀）。state 存 {ino, pos}。
    lan：家裡的位址連誘餌的那幾筆放進這裡（不算外面的攻擊，但正常的裝置不會去連那幾個埠，資安中心要知道）。"""
    try:
        st = path.stat()
    except FileNotFoundError:
        return []
    tail = b""
    old = path.with_name(path.name + ".1")
    if state.get("ino") not in (None, st.st_ino):  # 檔案剛換掉：先把舊的那份還沒讀的部分讀完，不然換檔前最後幾分鐘會不見
        try:
            if old.stat().st_ino == state["ino"]:
                with open(old, "rb") as f:
                    f.seek(state.get("pos", 0))
                    tail = f.read(8 * 1024 * 1024)
                    if len(tail) == 8 * 1024 * 1024:  # 還沒讀完：這次只讀舊的，下次再接著
                        cut = tail.rfind(b"\n") + 1
                        state["pos"] += cut or len(tail)
                        return _parse(tail[:cut], lan)
        except OSError:
            pass
    if state.get("ino") != st.st_ino or st.st_size < state.get("pos", 0):
        state.update(ino=st.st_ino, pos=0)
    with open(path, "rb") as f:
        f.seek(state["pos"])
        data = f.read(8 * 1024 * 1024)
    end = data.rfind(b"\n") + 1  # 最後一行還沒寫完的下次再讀
    state["pos"] += end
    return _parse(tail[:tail.rfind(b"\n") + 1], lan) + _parse(data[:end], lan)


def _parse(data: bytes, lan: list[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out = []
    for ln in data.splitlines():
        try:
            ev = json.loads(ln)
        except ValueError:
            continue
        if isinstance(ev, dict) and _public(ev.get("ip")):  # 家裡、內部的位址（自己測試）不算
            out.append(ev)
        elif lan is not None and isinstance(ev, dict) and _lan(ev.get("ip")):
            lan.append(ev)
    return out


def abuse_cats(svc: str, kinds: set[str], exploit: bool) -> list[int]:
    if svc == "ssh":
        return [18, 22]
    if svc == "telnet":
        return [18, 23]
    if exploit:
        return [21, 15]
    return [14, 21] if "request" in kinds else [14]


def abuse_comment(svc: str, n: int, exploit: bool) -> str:
    """回報給 AbuseIPDB 的說明：只講對方做了什麼，不帶家裡的任何資訊。"""
    what = {"ssh": "SSH login attempts", "telnet": "Telnet login attempts"}.get(svc) or ("HTTP exploit attempts" if exploit else "HTTP scanning")
    return f"Honeypot: {what} ({n} in 24h)"


DECOY_QUIET = 2 * 3600  # 誘餌這麼久沒有新紀錄就當成停了（14 天裡最長只空過 22 分鐘）


class Intel:
    def __init__(self, data_dir: Path) -> None:
        self.dir = Path(data_dir)
        self.path = self.dir / "intel.json"
        self.decoy_file = self.dir / "decoy" / "events.jsonl"
        self.s: dict[str, Any] = {"decoy_pos": {}, "knock_at": 0, "reports": [], "reported": {}, "abuse_day": {}, "abuse_checks": {}, "error": None}
        try:
            self.s.update(json.loads(self.path.read_text("utf-8")))
        except FileNotFoundError:
            pass
        except Exception:  # noqa: BLE001
            _LOGGER.exception("讀 intel.json 失敗")
        self._lock = threading.Lock()
        self.db = sqlite3.connect(str(self.dir / "intel.db"), check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS knock (day TEXT, ip TEXT, proto TEXT, port INTEGER, pkts INTEGER, PRIMARY KEY (day, ip, proto, port));
            CREATE TABLE IF NOT EXISTS decoy (t REAL, ip TEXT, svc TEXT, kind TEXT, usr TEXT, pw TEXT, path TEXT, method TEXT, ua TEXT, fp TEXT, ver TEXT, body TEXT);
            CREATE INDEX IF NOT EXISTS decoy_t ON decoy (t);
            CREATE INDEX IF NOT EXISTS decoy_ip ON decoy (ip, kind);
            CREATE INDEX IF NOT EXISTS knock_day ON knock (day);
        """)

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, ensure_ascii=False), "utf-8")
        tmp.replace(self.path)

    # ---- 收集 ----
    def add_knocks(self, rows: Iterable[tuple[str, str, int, int]], now: float) -> int:
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        rows = list(rows)
        with self._lock:
            self.db.executemany("INSERT INTO knock VALUES (?,?,?,?,?) ON CONFLICT (day, ip, proto, port) DO UPDATE SET pkts = MAX(pkts, excluded.pkts)",
                                [(day, ip, proto, port, max(1, pk)) for ip, proto, port, pk in rows])
            self.db.commit()
        self.s["knock_at"] = now
        self._p2p = (0.0, set())
        return len(rows)

    def p2p_ports(self) -> set[int]:
        """家裡的裝置用過的點對點 UDP 埠（下載、通話、遊戲）：裝置不用了以後，對方還會來找好幾天。
        路由器讀的那一刻埠已經關了，parse_knocks 就認不出來，幾千個電信用戶的位址會被算成「來敲門的」。
        認法：高位 UDP 埠，某一天有 P2P_IPS 個以上不同的 IP 來、平均不到 3 個封包。掃描的人不會幾千個 IP 一起敲同一個隨機的埠。留 10 分鐘。"""
        at, got = getattr(self, "_p2p", (0.0, set()))
        if time.time() - at < 600:
            return got
        with self._lock:
            got = {r[0] for r in self.db.execute("SELECT DISTINCT port FROM (SELECT port FROM knock WHERE proto = 'udp' AND port >= ? GROUP BY day, port HAVING COUNT(DISTINCT ip) >= ? AND AVG(pkts) <= 3)", (P2P_PORT, P2P_IPS))}
        self._p2p = (time.time(), got)
        return got

    def real_knock(self, proto: str, port: int) -> bool:
        return not (proto == "udp" and port in self.p2p_ports())

    def ingest_decoy(self) -> list[dict[str, Any]]:
        def _private(ip: Any) -> bool:  # 172. 開頭的不全是家裡的位址，要真的算
            try:
                return ipaddress.ip_address(str(ip)).is_private
            except ValueError:
                return False

        lan: list[dict[str, Any]] = []
        evs = [e for e in read_new(self.decoy_file, self.s.setdefault("decoy_pos", {}), lan)
               if not (str(e.get("path") or "").startswith("/drill-") and _private(e["ip"]))]  # 資安中心每月演習敲的
        self.lan_add(lan)
        if evs:
            with self._lock:
                self.db.executemany("INSERT INTO decoy VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", [
                    (float(e.get("t") or time.time()), str(e["ip"])[:45], str(e.get("svc") or "")[:10], str(e.get("kind") or "")[:10],
                     e.get("user"), e.get("pass"), e.get("path"), e.get("method"), e.get("ua"), e.get("fp"), e.get("ver"),
                     (e.get("body") or "")[:500] or None) for e in evs])
                self.db.commit()
        self.save()
        return evs

    def lan_add(self, evs: list[dict[str, Any]], now: float | None = None) -> None:
        """家裡的位址連過誘餌：每個位址留一筆整理過的（第一次、最後一次、猜了幾次密碼、進去幾次、打了幾個指令、要了幾次網頁）。留 LAN_DAYS 天。
        只留次數，打的字、帳號密碼不留（那可能是家人自己在試）。"""
        now = now or time.time()
        lan = self.s.setdefault("lan", {})
        for e in evs:
            if str(e.get("path") or "").startswith("/drill-"):
                continue
            t = float(e.get("t") or now)
            d = lan.setdefault(str(e["ip"]), {"first": t, "last": t, "logins": 0, "shells": 0, "cmds": 0, "reqs": 0, "conns": 0})
            d["first"], d["last"] = min(d["first"], t), max(d["last"], t)
            k = {"login": "logins", "shell": "shells", "cmd": "cmds", "request": "reqs", "raw": "reqs"}.get(str(e.get("kind")), "conns")
            d[k] += 1
        for ip in [ip for ip, d in lan.items() if now - d["last"] > LAN_DAYS * 86400]:
            del lan[ip]

    def prune(self, now: float) -> None:
        cut = now - KEEP_DAYS * 86400
        with self._lock:
            self.db.execute("DELETE FROM decoy WHERE t < ?", (cut,))
            self.db.execute("DELETE FROM knock WHERE day < ?", (time.strftime("%Y-%m-%d", time.localtime(cut)),))
            self.db.commit()

    # ---- 整理 ----
    def stats(self, since: float, until: float, geo: Callable[[str], dict[str, Any] | None], asn: Callable[[str], dict[str, Any] | None],
              tags: Callable[[str], list[str]], skip: set[str] = frozenset()) -> dict[str, Any]:
        """一段時間的整理（給畫面和週報）。skip：家人用過的 IP（不算）。"""
        d0, d1 = time.strftime("%Y-%m-%d", time.localtime(since)), time.strftime("%Y-%m-%d", time.localtime(until))
        with self._lock:
            kn = self.db.execute("SELECT ip, proto, port, pkts FROM knock WHERE day >= ? AND day <= ?", (d0, d1)).fetchall()
            dc = self.db.execute("SELECT t, ip, svc, kind, usr, pw, path, method, ua, fp, ver, body FROM decoy WHERE t >= ? AND t < ?", (since, until)).fetchall()
            before = {r[0] for r in self.db.execute("SELECT DISTINCT path FROM decoy WHERE t < ? AND t >= ? AND path IS NOT NULL", (since, since - 28 * 86400))}
            said = self.db.execute("SELECT DISTINCT ip, body FROM decoy WHERE kind = 'cmd' AND body IS NOT NULL AND t < ? AND t >= ?", (since, since - SAID_DAYS * 86400)).fetchall()
        kn = [r for r in kn if r[0] not in skip and self.real_knock(r[1], r[2])]
        dc = [r for r in dc if r[1] not in skip]
        ips = {r[0] for r in kn} | {r[1] for r in dc}
        country, org = Counter(), Counter()
        for ip in ips:
            country[(geo(ip) or {}).get("country") or "?"] += 1
            a = asn(ip) or {}
            org[f"AS{a['asn']} {a.get('org') or ''}".strip() if a.get("asn") else "?"] += 1
        port_ips: dict[str, set[str]] = {}
        port_pk = Counter()
        for ip, proto, port, pk in kn:
            k = f"{proto} {port}"
            port_ips.setdefault(k, set()).add(ip)
            port_pk[k] += pk
        svc = Counter(r[2] for r in dc if r[3] in ("login", "request", "raw", "pubkey", "client"))
        logins = [r for r in dc if r[3] == "login"]
        cmds = [r for r in dc if r[3] == "cmd" and r[11]]
        calls = [r for r in dc if r[3] == "mcp"]
        urls = Counter(u for r in dc if r[3] in ("cmd", "mcp") and r[11] for u in dict.fromkeys(_URL.findall(r[11])))
        paths = Counter(r[6] for r in dc if r[6])
        fps: dict[str, set[str]] = {}
        for r in dc:
            if r[9]:
                fps.setdefault(r[9], set()).add(r[1])
        exploit_ips = {r[1] for r in dc if (r[6] and EXPLOIT.search(r[6])) or (r[11] and EXPLOIT.search(r[11]))}
        tw = sorted({ip for ip in ips if (geo(ip) or {}).get("country") == "TW"})
        top = Counter({ip: 0 for ip in ips})
        for ip, _p, _port, pk in kn:
            top[ip] += pk
        for r in dc:
            top[r[1]] += 5
        kinds = attacker.label(((r[1], {"t": r[0], "kind": r[3], "body": r[11], "method": r[7], "ua": r[8], "path": r[6]}) for r in dc),
                               [r for r in said if r[0] not in skip])
        groups: dict[str, list[dict[str, Any]]] = {k: [] for k in attacker.TYPES}
        for ip, k in kinds.items():
            groups[k["type"]].append({"ip": ip, "sure": k["sure"], "why": k["why"], "n": top[ip], "country": (geo(ip) or {}).get("country"), "org": (asn(ip) or {}).get("org")})
        order = {"high": 0, "mid": 1, "low": 2}
        who = [{"type": k, "label": attacker.TYPES[k], "ips": len(v), "top": sorted(v, key=lambda x: (order[x["sure"]], -x["n"]))[:10]} for k, v in groups.items()]
        top_ips = [{"ip": ip, "who": (kinds.get(ip) or {}).get("type"), "n": n, "country": (geo(ip) or {}).get("country"), "org": (asn(ip) or {}).get("org"), "tags": tags(ip)}
                   for ip, n in top.most_common(15)]
        return {
            "since": since, "until": until,
            "ips": len(ips), "knock_ips": len({r[0] for r in kn}), "decoy_ips": len({r[1] for r in dc}),
            "countries": country.most_common(10), "orgs": org.most_common(10),
            "ports": [{"port": k, "ips": len(v), "pkts": port_pk[k]} for k, v in sorted(port_ips.items(), key=lambda kv: -len(kv[1]))[:15]],
            "services": dict(svc),
            "logins": len(logins),
            "shells": len([r for r in dc if r[3] == "shell"]), "shell_ips": len({r[1] for r in dc if r[3] == "shell"}),
            "commands": Counter(r[11] for r in cmds).most_common(20),
            "urls": urls.most_common(10),
            "mcp": Counter(f"{r[7] or ''} {r[11] or ''}".strip() for r in calls).most_common(15), "mcp_ips": len({r[1] for r in calls}),
            "relays": Counter(r[11] for r in dc if r[3] == "relay" and r[11]).most_common(10),
            "users": Counter(r[4] for r in logins if r[4]).most_common(10),
            "passwords": Counter(r[5] for r in logins if r[5]).most_common(10),
            "pairs": Counter(f"{r[4]} / {r[5]}" for r in logins).most_common(10),
            "paths": paths.most_common(15),
            "new_paths": [p for p, _ in paths.most_common(200) if p not in before][:15],
            "tools": Counter(r[10] for r in dc if r[10]).most_common(10),
            "uas": Counter(r[8] for r in dc if r[8]).most_common(10),
            "clusters": [{"fp": k, "ips": len(v)} for k, v in sorted(fps.items(), key=lambda kv: -len(kv[1])) if len(v) >= 2][:10],
            "exploit_ips": len(exploit_ips),
            "taiwan": tw[:20],
            "who": who,
            "top": top_ips,
        }

    def map_points(self, since: float, until: float, geo: Callable[[str], dict[str, Any] | None], asn: Callable[[str], dict[str, Any] | None],
                   skip: set[str] = frozenset(), limit: int = MAP_MAX) -> tuple[list[dict[str, Any]], int]:
        """攻擊情報的地圖：同一個城市、同一層合成一點，n 是幾個 IP（不是次數：一個 IP 可以試上千次密碼）。
        一個 IP 只算在最深的一層：knock 只敲門、decoy 碰了誘餌、inside 進到假系統或用了假 AI 工具。回傳 (點, 太多沒畫的有幾個)。"""
        d0, d1 = time.strftime("%Y-%m-%d", time.localtime(since)), time.strftime("%Y-%m-%d", time.localtime(until))
        with self._lock:
            kn = self.db.execute("SELECT ip, proto, port, day FROM knock WHERE day >= ? AND day <= ?", (d0, d1)).fetchall()
            dc = self.db.execute("SELECT ip, svc, kind, path, method, t FROM decoy WHERE t >= ? AND t < ?", (since, until)).fetchall()
        per: dict[str, dict[str, Any]] = {}

        def get(ip: str) -> dict[str, Any]:
            return per.setdefault(ip, {"tag": "knock", "days": set(), "what": Counter(), "tries": 0, "last": None})
        for ip, svc, kind, path, method, t in dc:
            if ip in skip:
                continue
            g = get(ip)
            inside = kind in ("shell", "cmd") or (kind == "mcp" and (method or "").startswith("tools/call"))
            if inside or g["tag"] == "knock":
                g["tag"] = "inside" if inside else "decoy"
            g["days"].add(time.strftime("%Y-%m-%d", time.localtime(t)))
            g["what"][path or {"ssh": "SSH", "telnet": "Telnet", "http": "網頁", "mcp": "AI 工具"}.get(svc, svc)] += 1
            g["tries"] += kind in ("login", "request", "raw", "cmd", "mcp", "relay")
            g["last"] = max(g["last"] or 0, t)
        for ip, proto, port, day in kn:
            if not self.real_knock(proto, port):
                continue
            if ip in skip:
                continue
            g = get(ip)
            g["days"].add(day)
            if g["tag"] == "knock":
                g["what"][f"{proto} {port}"] += 1
        pts: dict[tuple[float, float, str], dict[str, Any]] = {}
        for ip, g in per.items():
            loc = geo(ip)
            if not loc:
                continue
            p = pts.setdefault((round(loc["lat"], 1), round(loc["lon"], 1), g["tag"]), {
                "lat": loc["lat"], "lon": loc["lon"], "city": loc.get("city"), "country": loc.get("country"), "tags": [g["tag"]],
                "n": 0, "tries": 0, "days": Counter(), "last": None, "_org": Counter(), "_what": Counter(), "ip_list": []})
            p["n"] += 1
            p["tries"] += g["tries"]
            p["days"].update(g["days"])
            p["_what"].update(g["what"].keys())
            p["_org"][(asn(ip) or {}).get("org") or "不知道"] += 1
            if g["last"]:
                p["last"] = max(p["last"] or 0, g["last"])
            if len(p["ip_list"]) < 5:
                p["ip_list"].append(ip)
        rank = {"inside": 0, "decoy": 1, "knock": 2}
        out = sorted(pts.values(), key=lambda p: (rank[p["tags"][0]], -p["n"]))
        for p in out:
            p["ips"] = p["n"]
            p["orgs"] = [o for o, _ in p.pop("_org").most_common(4)]
            p["paths"] = [w for w, _ in p.pop("_what").most_common(6)]
        return out[:limit], max(0, len(out) - limit)

    # ---- AbuseIPDB ----
    def abuse_candidates(self, now: float) -> list[dict[str, Any]]:
        """最近 24 小時在誘餌真的動手的來源（試帳密、帶攻擊內容）：還沒在 7 天內回報過的。"""
        with self._lock:
            rows = self.db.execute("SELECT ip, svc, kind, path, body FROM decoy WHERE t >= ?", (now - 86400,)).fetchall()
        per: dict[str, dict[str, Any]] = {}
        for ip, svc, kind, path, body in rows:
            ex = bool((path and EXPLOIT.search(path)) or (body and EXPLOIT.search(body)))
            if kind not in ("login",) and not ex:
                continue
            g = per.setdefault(ip, {"ip": ip, "svc": svc, "n": 0, "kinds": set(), "exploit": False})
            g["n"] += 1
            g["kinds"].add(kind)
            g["exploit"] = g["exploit"] or ex
        rep = self.s.setdefault("reported", {})
        return [g for ip, g in per.items() if now - rep.get(ip, 0) >= ABUSE_GAP]

    def abuse_report(self, key: str, now: float, post: Callable[..., Any] | None = None, can: Callable[[str], bool] = lambda ip: True) -> int:
        """回報給 AbuseIPDB（在執行緒裡跑）。回傳這次回報幾筆。"""
        post = post or _abuse_post
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        done = self.s.setdefault("abuse_day", {})
        n = 0
        for g in self.abuse_candidates(now):
            if done.get(day, 0) >= ABUSE_DAY_MAX:
                break
            if not can(g["ip"]):
                continue
            cats = abuse_cats(g["svc"], g["kinds"], g["exploit"])
            try:
                post(key, "report", {"ip": g["ip"], "categories": ",".join(map(str, cats)), "comment": abuse_comment(g["svc"], g["n"], g["exploit"])})
            except Exception as err:  # noqa: BLE001
                self.s["error"] = f"AbuseIPDB：{err}"[:200]
                break
            self.s["reported"][g["ip"]] = round(now)
            done[day] = done.get(day, 0) + 1
            n += 1
        self.s["reported"] = {k: v for k, v in self.s["reported"].items() if now - v < ABUSE_GAP}
        self.s["abuse_day"] = {k: v for k, v in done.items() if k >= time.strftime("%Y-%m-%d", time.localtime(now - 7 * 86400))}
        if n:
            self.s["error"] = None
        self.save()
        return n

    def abuse_check(self, key: str, ips: list[str], now: float, get: Callable[..., Any] | None = None) -> dict[str, dict[str, Any]]:
        """查 AbuseIPDB 的信譽（快取 7 天）：{ip: {score, reports, usage, isp}}。"""
        get = get or _abuse_get
        cache = self.s.setdefault("abuse_checks", {})
        out = {}
        for ip in ips:
            c = cache.get(ip)
            if not c or now - c.get("t", 0) > ABUSE_CHECK_KEEP:
                try:
                    d = (get(key, "check", {"ipAddress": ip, "maxAgeInDays": "30"}) or {}).get("data") or {}
                except Exception as err:  # noqa: BLE001
                    self.s["error"] = f"AbuseIPDB：{err}"[:200]
                    break
                c = {"t": round(now), "score": d.get("abuseConfidenceScore"), "reports": d.get("totalReports"), "usage": d.get("usageType"), "isp": d.get("isp")}
                cache[ip] = c
            out[ip] = {k: v for k, v in c.items() if k != "t"}
        self.s["abuse_checks"] = {k: v for k, v in cache.items() if now - v.get("t", 0) <= ABUSE_CHECK_KEEP}
        self.save()
        return out

    # ---- 持續分析（Claude）----
    def novel(self, since: float) -> list[dict[str, Any]]:
        """since 之後誘餌裡第一次看到的東西（網址、帶的內容、工具版本、不常見的密碼）。看過的記在 ai_seen，不會再問。"""
        with self._lock:
            rows = self.db.execute("SELECT ip, svc, kind, usr, pw, path, method, ua, ver, body FROM decoy WHERE t >= ?", (since,)).fetchall()
        seen = set(self.s.get("ai_seen") or [])
        out: dict[str, dict[str, Any]] = {}

        def add(key: str, item: dict[str, Any], ip: str) -> None:
            if key in seen:
                return
            g = out.setdefault(key, {**item, "n": 0, "ips": set()})
            g["n"] += 1
            g["ips"].add(ip)
        for ip, svc, kind, usr, pw, path, method, ua, ver, body in rows:
            if path:
                add("p:" + path, {"what": "網址", "svc": svc, "method": method, "path": path, "ua": (ua or "")[:80]}, ip)
            if kind == "cmd" and body:
                add("x:" + body[:200], {"what": "在誘餌裡打的指令", "svc": svc, "body": body[:400]}, ip)
            if kind == "mcp":
                add(f"m:{method}:{(body or '')[:200]}", {"what": "對假 AI 工具做的事", "svc": svc, "method": method, "body": f"{method} {body or ''}".strip()[:400]}, ip)
            if kind == "relay" and body:
                add("r:" + body[:200], {"what": "想拿誘餌當跳板連到", "svc": svc, "body": body[:200]}, ip)
            if body and kind in ("request", "raw"):
                add("b:" + body[:200], {"what": "送來的內容", "svc": svc, "path": path, "body": body[:300]}, ip)
            if ver:
                add("v:" + ver, {"what": "工具版本", "svc": svc, "ver": ver}, ip)
            if kind == "login" and pw not in COMMON_PW and usr is not None:
                add(f"c:{usr}/{pw}", {"what": "帳號密碼", "svc": svc, "user": usr, "pass": pw}, ip)
        # 指令、AI 工具、跳板最有內容，排前面；帳號密碼最多也最普通，排最後（一次只問 AI_ITEMS_MAX 項）
        rank = {"x": 0, "m": 0, "r": 0, "p": 1, "b": 1, "v": 1, "c": 2}
        items = sorted(out.items(), key=lambda kv: (rank[kv[0][0]], -kv[1]["n"]))[:AI_ITEMS_MAX]
        return [{**v, "key": k, "ips": len(v["ips"])} for k, v in items]

    def mark_seen(self, keys: Iterable[str]) -> None:
        self.s["ai_seen"] = ((self.s.get("ai_seen") or []) + list(keys))[-AI_SEEN_MAX:]
        self.save()

    def add_analysis(self, a: dict[str, Any]) -> None:
        self.s["analyses"] = ((self.s.get("analyses") or []) + [a])[-40:]
        self.save()

    def status(self) -> dict[str, Any]:
        with self._lock:
            n_dc = self.db.execute("SELECT COUNT(*) FROM decoy").fetchone()[0]
            n_kn = self.db.execute("SELECT COUNT(*) FROM knock").fetchone()[0]
        return {"knock_at": self.s.get("knock_at") or None, "decoy_rows": n_dc, "knock_rows": n_kn,
                "decoy_live": self.decoy_file.exists() and time.time() - os.path.getmtime(self.decoy_file) < DECOY_QUIET,
                "reports": self.s.get("reports", [])[-8:][::-1], "analyses": (self.s.get("analyses") or [])[-15:][::-1],
                "ai_at": self.s.get("ai_at") or None, "reported_7d": len(self.s.get("reported") or {}),
                "reported_today": (self.s.get("abuse_day") or {}).get(time.strftime("%Y-%m-%d"), 0), "error": self.s.get("error")}


def _abuse_req(key: str, method: str, what: str, data: dict[str, str]) -> Any:
    q = urllib.parse.urlencode(data)
    url = ABUSE_URL + what + (f"?{q}" if method == "GET" else "")
    req = urllib.request.Request(url, data=q.encode() if method == "POST" else None, method=method,
                                 headers={"Key": key, "Accept": "application/json", "User-Agent": "homehub-intel"})
    with urllib.request.urlopen(req, timeout=20) as r:
        return json.loads(r.read() or b"{}")


def _abuse_post(key: str, what: str, data: dict[str, str]) -> Any:
    return _abuse_req(key, "POST", what, data)


def _abuse_get(key: str, what: str, data: dict[str, str]) -> Any:
    return _abuse_req(key, "GET", what, data)
