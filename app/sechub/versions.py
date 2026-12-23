"""路由器和 NAS 現在是哪一版（給 kev.py 比對「修好了沒」）。只讀，不改任何設定。

- 路由器：用資安中心本來就有的金鑰讀韌體版本，和它自己查到的新版。Asuswrt-Merlin 的版本號碼跟原廠不一樣，
  不能拿原廠的「哪一版修好」比，改看 Merlin 的更新說明裡有沒有寫那個漏洞
- NAS：Synology Assistant 用的「找 NAS」，問一次它就回答型號和版本，不用登入。舊的不回答，家人自己填
"""
from __future__ import annotations

import json
import os
import re
import socket
import time
import urllib.request
from pathlib import Path
from typing import Any

EVERY = 6 * 3600
MAGIC = b"\x12\x34\x56\x78SYNO"
ASK = MAGIC + b"\xa4\x04\x00\x00\x02\x01\xa6\x04\x78\x00\x00\x00\x01\x04\x01\x00\x00\x00"
ROUTER_CMD = "for k in productid firmver buildno extendno webs_state_flag webs_state_info cfg_device_list; do echo \"$k=$(nvram get $k)\"; done; uname -a"
LOGS = {"3006": "https://www.asuswrt-merlin.net/changelog-3006", "3004": "https://www.asuswrt-merlin.net/changelog"}


# ---- NAS ----
def parse_dsm(text: str) -> list[int] | None:
    """「DSM 6.2.4-25556 Update 9」「7.4.1-90080-2」→ [6, 2, 4, 25556, 9]。"""
    m = re.search(r"(?<!\d)(\d)\.(\d{1,2})(?:\.(\d{1,2}))?\s*-\s*(\d{4,6})(?:\s*(?:-|update)\s*(\d{1,3}))?", text or "", re.I)
    return [int(m[1]), int(m[2]), int(m[3] or 0), int(m[4]), int(m[5] or 0)] if m else None


def dsm_text(v: list[int]) -> str:
    return f"DSM {v[0]}.{v[1]}" + (f".{v[2]}" if v[2] else "") + f"-{v[3]}" + (f" Update {v[4]}" if v[4] else "")


def read_answer(d: bytes) -> dict[str, Any] | None:
    """NAS 的回答 → 型號和版本（裡面還有序號之類的，不留）。"""
    if not d.startswith(MAGIC):
        return None
    i, o = len(MAGIC), {}
    while i + 2 <= len(d):
        t, n = d[i], d[i + 1]
        o[t] = d[i + 2:i + 2 + n]
        i += 2 + n
    num = lambda t: int.from_bytes(o.get(t, b""), "little") if len(o.get(t, b"")) == 4 else 0  # noqa: E731
    ver = o.get(0x77, b"").decode("ascii", "replace")
    v = parse_dsm(f"{ver}-{num(0x49)}-{num(0x90)}")
    if not v:
        return None
    return {"model": re.sub(r"[^A-Za-z0-9+ -]", "", o.get(0x78, b"").decode("ascii", "replace"))[:20], "v": v}


def find_nas(ips: list[str], wait: float = 4) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    if not ips:
        return out
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        s.bind(("", 9999))
        s.settimeout(0.5)
        for ip in ips:
            s.sendto(ASK, (ip, 9999))
        end = time.time() + wait
        while time.time() < end and len(out) < len(ips):
            try:
                d, a = s.recvfrom(4096)
            except TimeoutError:
                continue
            if a[0] in ips and d != ASK and (got := read_answer(d)):  # 只收問過的那幾台的
                out[a[0]] = got
    return out


# ---- 路由器 ----
def _merlin(text: str) -> list[int] | None:
    m = re.fullmatch(r"(\d{4})[._](\d+)[._](\d+)(?:[._](\d+))?", text.strip())
    return [int(m[1]), int(m[2]), int(m[3]), int(m[4] or 0)] if m else None


def merlin_text(v: list[int]) -> str:
    return f"{v[0]}.{v[1]}.{v[2]}" + (f"_{v[3]}" if v[3] else "")


def parse_router(out: str) -> dict[str, Any] | None:
    kv = dict(ln.split("=", 1) for ln in out.splitlines() if re.match(r"[a-z_]+=", ln))
    if not kv.get("productid") or not kv.get("firmver"):
        return None
    nodes = [f[1] for f in (x.split(">") for x in kv.get("cfg_device_list", "").split("<")) if len(f) == 4 and f[3] == "0" and re.fullmatch(r"\d{1,3}(\.\d{1,3}){3}", f[1])]
    r: dict[str, Any] = {"model": re.sub(r"[^A-Za-z0-9_-]", "", kv["productid"])[:20], "nodes": nodes, "new": None}
    ext = re.match(r"\d+", kv.get("extendno", ""))
    if "merlin" in out.lower():
        v = _merlin(f"{kv['firmver'].replace('.', '')}.{kv.get('buildno', '')}.{ext[0] if ext else 0}")
        new = _merlin(kv.get("webs_state_info", "")) if kv.get("webs_state_flag") not in (None, "", "0") else None
        r.update(kind="merlin", v=v, text=f"Merlin {merlin_text(v)}" if v else "看不出來", new=new if v and new and new > v else None)
    else:
        v = [int(x) for x in re.findall(r"\d+", f"{kv['firmver']}.{kv.get('buildno', '')}")] + [int(ext[0]) if ext else 0]
        r.update(kind="asus", v=v, text=f"{kv['firmver']}.{kv.get('buildno')}_{kv.get('extendno')}"[:40])
        info = kv.get("webs_state_info", "")
        r["newer"] = info[:40] if kv.get("webs_state_flag") not in (None, "", "0") and re.fullmatch(r"[\w.-]+", info) else None
    return r


def cves(text: str) -> set[str]:
    """「CVE-2026-58469/58470」這種連寫的也拆開。"""
    out = set()
    for y, n, more in re.findall(r"CVE-(\d{4})-(\d{4,7})((?:/\d{4,7})*)", text):
        out |= {f"CVE-{y}-{x}" for x in [n, *more.split("/")] if x}
    return out


def parse_log(html: str) -> list[dict[str, Any]]:
    """Merlin 的更新說明 → [{"v", "cves"}]，新的在前。還沒出的（日期是 xx）不算。"""
    text = re.sub(r"<[^>]*>", "", html)
    heads = [m for m in re.finditer(r"^\s*(\d{4}\.\d+\.\d+(?:_\d+)?) \((\w+-\w+-\w+)\)\s*$", text, re.M)]
    out = []
    for m, nxt in zip(heads, [*heads[1:], None]):
        if (v := _merlin(m[1])) and re.match(r"\d", m[2]):
            out.append({"v": v, "cves": sorted(cves(text[m.end():nxt.start() if nxt else len(text)]))})
    return out[:40]


def fetch_log(series: str) -> list[dict[str, Any]]:
    req = urllib.request.Request(LOGS[series], headers={"User-Agent": "homehub-sechub"})
    with urllib.request.urlopen(req, timeout=30) as r:
        got = parse_log(r.read(3_000_000).decode("utf-8", "replace"))
    if len(got) < 3:
        raise ValueError("Merlin 的更新說明讀不懂")
    return got


class Versions:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "versions.json"
        self.s: dict[str, Any] = {"at": 0, "nas": {}, "typed": {}, "routers": [], "logs": {}, "told": None}
        try:
            self.s.update(json.loads(self.path.read_text("utf-8")))
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, ensure_ascii=False), "utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    def type_in(self, mac: str, text: str, now: float) -> str:
        v = parse_dsm(text)
        if not v:
            raise ValueError("看不懂：要像「DSM 6.2.4-25556 Update 9」（控制台 → 資訊中心）")
        self.s["typed"][mac] = {"v": v, "t": round(now)}
        self.save()
        return dsm_text(v)

    def newer(self, r: dict[str, Any]) -> dict[str, Any] | None:
        """這台有新版的話：哪一版、中間補了哪些漏洞。"""
        if r.get("newer"):
            return {"text": r["newer"], "cves": []}
        if not r.get("new"):
            return None
        got = {c for e in self.s["logs"].get(str(r["v"][0])) or [] if r["v"] < e["v"] <= r["new"] for c in e["cves"]}
        return {"text": merlin_text(r["new"]), "cves": sorted(got)}

    def notes(self) -> list[tuple[str, str, str]]:
        """新版韌體有補漏洞：每一版講一次。第一次只記下來。"""
        first, told = self.s["told"] is None, self.s["told"] or []
        out = []
        for r in self.s["routers"]:
            n = self.newer(r)
            k = f"{r['model']} {n['text']}" if n else ""
            if n and n["cves"] and k not in told:
                told = [*told, k][-30:]
                if not first:
                    out.append((f"{r['model']} 有新韌體，補了 {len(n['cves'])} 個漏洞", f"現在 {r['text']}，新版 {n['text']}。到路由器管理頁更新；更新時全家會斷網幾分鐘。", "default"))
        self.s["told"] = told
        return out

    def hosts(self, nas: list[dict[str, Any]], hot: set[str]) -> dict[str, list[dict[str, Any]]]:
        """nas：家裡的 NAS（家庭中控的裝置）。"""
        rs = []
        for r in self.s["routers"]:
            n = self.newer(r)
            rs.append({**{k: r.get(k) for k in ("model", "kind", "v", "text")}, "name": r["model"], "src": "auto", "t": self.s["at"],
                       "new": {"text": n["text"], "n": len(n["cves"]), "hot": sorted(set(n["cves"]) & hot)} if n else None, "log": self.s["logs"].get(str((r.get("v") or [0])[0])) or []})
        ns = []
        for d in nas:
            a, t = self.s["nas"].get(d["mac"]), self.s["typed"].get(d["mac"])
            got = a or t
            ns.append({"name": d["name"], "mac": d["mac"], "model": (a or {}).get("model"), "v": got["v"] if got else None, "text": dsm_text(got["v"]) if got else None, "src": "auto" if a else "typed" if t else None, "t": got["t"] if got else None})
        return {"router": rs, "nas": ns}


# ---- 修好了沒 ----
def judge_dsm(v: list[int] | None, bad: list[list[Any]], unknown: list[list[Any]]) -> tuple[str, str | None]:
    """bad、unknown：[[從, 到（不含）]]，都是 [主, 次, 小, 組建, Update]。"""
    if not v or not bad:
        return "unknown", None
    for a, b in bad:
        if a <= v < b:
            return "open", dsm_text(b).replace("DSM ", "")
    if any(v[:3] == b[:3] and v >= b for _a, b in bad):  # 同一個系列、已經到修好的那一版
        return "fixed", None
    if any(a <= v < b for a, b in unknown):
        return "unknown", None
    return ("fixed", None) if v >= max(b for _a, b in bad) else ("unknown", None)


def dsm_ranges(d: dict[str, Any]) -> tuple[list[list[Any]], list[list[Any]]]:
    """Synology 寫的 CVE 資料 → (有問題的範圍, 沒說的範圍)。"""
    def key(t: Any) -> list[int] | None:
        if v := parse_dsm(str(t)):
            return v
        m = re.fullmatch(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(t or ""))
        return [int(m[1]), int(m[2] or 0), int(m[3] or 0), 0, 0] if m else None
    bad, unknown = [], []
    for a in ((d.get("containers") or {}).get("cna") or {}).get("affected") or []:
        if "DSM" in str(a.get("product")) or "DiskStation" in str(a.get("product")):
            for x in a.get("versions") or []:
                lo, hi = key(x.get("version")), key(x.get("lessThan"))
                if lo and hi and x.get("status") in ("affected", "unknown"):
                    (bad if x["status"] == "affected" else unknown).append([lo, hi])
    return bad, unknown


def judge_router(h: dict[str, Any], cve: str, bad: dict[str, list[list[Any]]]) -> tuple[str, str | None]:
    """bad：NVD 的 {型號: [[從, 到（不含）]]}。"""
    if not h.get("v"):
        return "unknown", None
    if h["kind"] == "merlin":
        e = next((e for e in reversed(h.get("log") or []) if cve in e["cves"]), None)  # 最早修好的那一版
        return ("unknown", None) if not e else ("fixed", None) if h["v"] >= e["v"] else ("open", merlin_text(e["v"]))
    rows = bad.get(h["model"].lower())
    if rows is None:
        return ("other", None) if bad else ("unknown", None)  # 有列型號、沒有這一台
    for a, b in rows:
        if a <= h["v"] < b:
            return "open", ".".join(map(str, b))
    return "fixed", None


def nvd_ranges(d: dict[str, Any], vendor: str) -> dict[str, list[list[Any]]]:
    """NVD 的 {產品: [[從, 到（不含）]]}。"""
    key = lambda t: [int(x) for x in re.findall(r"\d+", str(t))]  # noqa: E731
    out: dict[str, list[list[Any]]] = {}
    for v in d.get("vulnerabilities") or []:
        for c in (v.get("cve") or {}).get("configurations") or []:
            for n in c.get("nodes") or []:
                for m in n.get("cpeMatch") or []:
                    p = str(m.get("criteria")).split(":")
                    if not m.get("vulnerable") or len(p) < 6 or p[3] != vendor:
                        continue
                    name = p[4].removesuffix("_firmware")
                    if m.get("versionEndExcluding") or m.get("versionEndIncluding"):
                        hi = key(m.get("versionEndExcluding")) if m.get("versionEndExcluding") else [*key(m["versionEndIncluding"]), 1]
                        out.setdefault(name, []).append([key(m.get("versionStartIncluding") or m.get("versionStartExcluding") or "0"), hi])
                    elif p[5] not in ("*", "-") and p[5]:
                        out.setdefault(name, []).append([key(p[5]), [*key(p[5]), 0, 1]])
    return out


def fetch_nvd(cve: str, vendor: str) -> dict[str, list[list[Any]]]:
    req = urllib.request.Request(f"https://services.nvd.nist.gov/rest/json/cves/2.0?cveId={cve}", headers={"User-Agent": "homehub-sechub"})
    with urllib.request.urlopen(req, timeout=40) as r:
        return nvd_ranges(json.loads(r.read(5_000_000)), vendor)
