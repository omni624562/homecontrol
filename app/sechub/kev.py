"""跟家裡設備有關的警告：美國 CISA 的「正在被攻擊的漏洞」清單（KEV），每天對一次。

清單有一千多筆，絕大部分跟家裡無關。只留家裡真的有的東西：
- gear 設備：路由器、插座、攝影機、NAS、交換器、Jetson、樹莓派上的服務。新的會通知
- pc 電腦和手機：Windows、Android、Chrome… 幾乎每週都有，開著自動更新就好，只列出來、不通知
型號對得上（例如 RT-AX86U）才說「就是你家的」；只有廠牌對得上的說「看一下型號」。
Linux、路由器、NAS：拿每台的版本（versions.py）跟公開的「哪一版修好」比，每台都修好的不列、不通知。
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from pathlib import Path
from typing import Any

from . import versions as vermod

URL = "https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json"
EVERY = 86400
MIN_ITEMS = 500  # 比這個少就是抓壞了
# (家裡的東西, 廠牌, 產品要像這樣, 產品是這樣就不是, 哪一類)
RULES: list[tuple[str, str, str, str, str]] = [
    ("ASUS 路由器", r"^asus", r"router|rt-|asuswrt|firmware", r"live update|armoury", "gear"),
    ("TP-Link 插座", r"tp-?link", r"kasa|tapo|\bhs1|\bkp\d|\bep\d", "", "gear"),
    ("Synology NAS", r"synology", r".", "", "gear"),
    ("Foscam 攝影機", r"foscam", r".", "", "gear"),
    ("Zyxel 交換器", r"zyxel", r"switch|gs1\d", "", "gear"),
    ("Jetson", r"nvidia", r"jetson|tegra", "", "gear"),
    ("樹莓派、Jetson 的 Linux", r"^linux", r"kernel", "", "gear"),
    ("樹莓派上的 Docker", r"^docker|^moby|^opencontainers", r".", r"desktop", "gear"),
    ("樹莓派上的服務", r"jellyfin|portainer|adguard|home.?assistant|postgres|^f5|nginx", r"jellyfin|portainer|adguard|home.?assistant|postgres|nginx", r"plus|big-ip|manager", "gear"),
    ("遠端登入（SSH）", r"openbsd|openssh", r"openssh", "", "gear"),
    ("Windows 電腦", r"^microsoft", r"windows|edge|office|defender", r"server|exchange|sharepoint", "pc"),
    ("Android 手機、平板", r"^android|^qualcomm|^samsung|^arm$|^google", r"android|pixel|chipset|mobile|mali|galaxy", "", "pc"),
    ("Chrome 瀏覽器", r"^google", r"chrom", "", "pc"),
    ("iPhone、iPad", r"^apple", r"ios|ipados|multiple", "", "pc"),
]


LINUX, NAS, ROUTER = "樹莓派、Jetson 的 Linux", "Synology NAS", "ASUS 路由器"
CHECKED = (LINUX, NAS, ROUTER)  # 會比對版本的
CVE_URL = "https://cveawg.mitre.org/api/cve/"
FIX_KEEP = 7 * 86400  # 之後別的版本也可能補上修正：一星期重查一次


def _ver(text: Any) -> tuple[int, int, int] | None:
    m = re.match(r"(\d+)(?:\.(\d+))?(?:\.(\d+))?", str(text or ""))
    return (int(m[1]), int(m[2] or 0), int(m[3] or 0)) if m else None


def fixed_ranges(d: dict[str, Any]) -> list[list[str]]:
    """CVE 的公開資料 → 沒問題的版本範圍 [[從, 到, 含不含]]。不是 kernel.org 寫的（舊的）看不出來，回空的。"""
    out = []
    for a in ((d.get("containers") or {}).get("cna") or {}).get("affected") or []:
        if a.get("defaultStatus") != "affected":
            continue
        for x in a.get("versions") or []:
            end, incl = x.get("lessThanOrEqual") or x.get("lessThan"), "lessThanOrEqual" in x
            if x.get("status") == "unaffected" and _ver(x.get("version")) and re.fullmatch(r"\*|\d+(\.\d+)*(\.\*)?", str(end or "")):
                out.append([str(x["version"])[:20], str(end)[:20], "1" if incl else ""])
    return out


def judge(kernel: str | None, ranges: list[list[str]]) -> tuple[str, str | None]:
    """這個核心修好了沒 → ("fixed"｜"open"｜"unknown", 同一個系列要到哪一版)。
    5.15.0-217 這種（Ubuntu、舊的 Debian）是自己把修正補回去的，版本號碼看不出來。"""
    v = _ver(kernel)
    if not v or not ranges or re.match(r"\d+\.\d+\.0-\d", kernel or ""):
        return "unknown", None
    need = None
    for a, b, incl in ranges:
        lo = _ver(a) or (0, 0, 0)
        if b == "*":
            ok = True
        elif b.endswith(".*"):
            n = [int(x) for x in b[:-2].split(".")]
            ok = list(v[:len(n)]) == n
            if ok and v < lo:
                need = a
        else:
            hi = _ver(b) or (0, 0, 0)
            ok = v <= hi if incl else v < hi
        if ok and v >= lo:
            return "fixed", None
    return "open", need


def judge_nvd(kernel: str | None, bad: list[list[Any]]) -> tuple[str, str | None]:
    """舊的 CVE 沒有 kernel.org 的資料：用 NVD 的「哪些版本有問題」。"""
    v = _ver(kernel)
    if not v or not bad or re.match(r"\d+\.\d+\.0-\d", kernel or ""):
        return "unknown", None
    for a, b in bad:
        if a <= list(v) < b:
            return "open", ".".join(map(str, b))
    return "fixed", None


def fetch_fix(cve: str, gear: str = LINUX) -> dict[str, Any]:
    """公開的「哪一版修好」。只送出 CVE 編號。r：kernel.org 的；b：有問題的範圍；u：沒說的範圍。"""
    if not re.fullmatch(r"CVE-\d{4}-\d{4,7}", cve):
        return {"b": []}
    if gear == ROUTER:
        return {"b": vermod.fetch_nvd(cve, "asus")}
    req = urllib.request.Request(CVE_URL + cve, headers={"User-Agent": "homehub-sechub"})
    with urllib.request.urlopen(req, timeout=30) as r:
        d = json.loads(r.read(3_000_000))
    if gear == NAS:
        bad, unknown = vermod.dsm_ranges(d)
        return {"b": bad, "u": unknown}
    good = fixed_ranges(d)
    return {"r": good, "b": [] if good else vermod.fetch_nvd(cve, "linux").get("linux_kernel") or []}


def match(v: dict[str, Any], models: list[str]) -> dict[str, Any] | None:
    """清單上的一筆 → 家裡的哪個東西；沒有就 None。models：家裡的型號（RT-BE92U、HS105…）。"""
    vendor, product = str(v.get("vendorProject") or ""), str(v.get("product") or "")
    text = f"{product} {v.get('vulnerabilityName') or ''}"
    for label, ven, yes, no, kind in RULES:
        if re.search(ven, vendor, re.I) and re.search(yes, text, re.I) and not (no and re.search(no, text, re.I)):
            full = f"{text} {v.get('shortDescription') or ''}"
            exact = next((m for m in models if re.search(rf"(?<![A-Z0-9]){re.escape(m)}(?![A-Z0-9])", full, re.I)), None)
            other = re.findall(r"\b(?:RT|GT|TUF|DSL|HS|KP|EP|GS|NAS|WR|AX|AC)-?[A-Z]{0,3}\d{2,5}[A-Z0-9]*\b", full, re.I) if not exact else []
            return {"id": v.get("cveID"), "gear": label, "kind": kind, "model": exact, "others": list(dict.fromkeys(other))[:6], "product": product[:100], "name": str(v.get("vulnerabilityName") or "")[:200],
                    "desc": str(v.get("shortDescription") or "")[:400], "added": v.get("dateAdded"), "ransom": v.get("knownRansomwareCampaignUse") == "Known"}
    return None


def fetch() -> list[dict[str, Any]]:
    req = urllib.request.Request(URL, headers={"User-Agent": "homehub-sechub"})
    with urllib.request.urlopen(req, timeout=60) as r:
        got = json.loads(r.read()).get("vulnerabilities") or []
    if len(got) < MIN_ITEMS:
        raise RuntimeError(f"CISA 的清單只有 {len(got)} 筆，不像是完整的")
    return got


class Kev:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "kev.json"
        self.s: dict[str, Any] = {"at": 0, "total": 0, "items": [], "done": [], "seen": None, "fix": {}}
        try:
            self.s.update(json.loads(self.path.read_text("utf-8")))
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, ensure_ascii=False), "utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    # ---- Linux：每台修好了沒 ----
    def want_fix(self, now: float, items: list[dict[str, Any]] | None = None) -> list[tuple[str, str]]:
        """還要去查「哪一版修好」的 CVE（一年內的）→ [(CVE, 哪一種)]。"""
        year = time.strftime("%Y-%m-%d", time.localtime(now - 365 * 86400))
        ids = [(i["id"], i["gear"]) for i in (self.s["items"] if items is None else items) if i["gear"] in CHECKED and not i["others"] and str(i["added"]) >= year]
        return [(c, g) for c, g in ids if now - (self.s["fix"].get(c) or {}).get("t", 0) > FIX_KEEP or "b" not in self.s["fix"][c]][:30]

    def set_fix(self, cve: str, fix: dict[str, Any], now: float) -> None:
        self.s["fix"][cve] = {"t": round(now), "b": [], **fix}
        self.save()

    def where(self, i: dict[str, Any], hosts: dict[str, list[dict[str, Any]]]) -> list[dict[str, Any]]:
        """這個漏洞，每一台修好了沒。hosts：{哪一種: [{"name", "text", …}]}。"""
        f, out = self.s["fix"].get(i["id"]) or {}, []
        for h in hosts.get(i["gear"]) or [] if i["gear"] in CHECKED else []:
            if i["gear"] == LINUX:
                text = ".".join(map(str, _ver(h["text"]))) if _ver(h["text"]) else None
                got = judge(h["text"], f["r"]) if f.get("r") else judge_nvd(h["text"], f.get("b") or [])
            elif i["gear"] == NAS:
                text, got = h["text"], vermod.judge_dsm(h.get("v"), f.get("b") or [], f.get("u") or [])
            else:
                text, got = h["text"], vermod.judge_router(h, i["id"], f.get("b") or {})
            out.append({"name": h["name"], "ver": text, "state": got[0], "need": got[1]})
        return out

    def update(self, vulns: list[dict[str, Any]], models: list[str], now: float, hosts: dict[str, list[dict[str, Any]]] | None = None) -> list[tuple[str, str, str]]:
        """對一次；回傳要發的通知。第一次只列出來（都是以前的），不通知。"""
        items = [m for v in vulns if (m := match(v, models))]
        first = self.s["seen"] is None
        seen = set(self.s["seen"] or [])
        fresh = [] if first else [i for i in items if i["id"] not in seen and i["kind"] == "gear" and not i["others"]]
        self.s.update(at=round(now), total=len(vulns), ids=sorted(str(v.get("cveID")) for v in vulns), seen=sorted({i["id"] for i in items}), items=sorted(items, key=lambda i: str(i["added"]), reverse=True)[:150])
        self.save()
        out = []
        for i in fresh:
            w = self.where(i, hosts or {})
            if w and all(x["state"] in ("fixed", "other") for x in w):
                continue
            if len(out) == 3:
                break
            if any(x["state"] == "open" for x in w):
                names = "、".join(f"{x['name']}（{x['ver']}{'，要 ' + x['need'] + ' 以上' if x['need'] else ''}）" for x in w if x["state"] == "open")
                out.append((f"正在被攻擊的漏洞，{next(x['name'] for x in w if x['state'] == 'open')} 還沒修", f"{i['id']}：{names}。有更新就更新；廠商還沒出的話先等。細節在資安中心「家裡的裝置」。", "high"))
                continue
            head = f"你家的 {i['model']} 有正在被攻擊的漏洞" if i["model"] else f"{i['gear']}有正在被攻擊的漏洞"
            out.append((head, f"{i['id']}（{i['product']}）。" + ("到它的管理頁更新韌體；還沒有更新的話，先不要讓它從外面連得到。" if i["model"] else "看一下家裡的型號和版本有沒有在裡面，有更新就更新。") + "細節在資安中心「家裡的裝置」。",
                        "urgent" if i["model"] else "high"))
        return out

    def ack(self, cve: str, on: bool) -> bool:
        if not any(i["id"] == cve for i in self.s["items"]):
            return False
        self.s["done"] = [c for c in self.s["done"] if c != cve] + ([cve] if on else [])
        self.save()
        return True

    def status(self, now: float | None = None, hosts: dict[str, list[dict[str, Any]]] | None = None) -> dict[str, Any]:
        now = now or time.time()
        year = time.strftime("%Y-%m-%d", time.localtime(now - 365 * 86400))
        items = [{**i, "done": i["id"] in self.s["done"]} for i in self.s["items"]]
        gear = [i for i in items if i["kind"] == "gear" and (i["model"] or not i["others"])]  # 講明是別的型號的不列
        show = [i for i in gear if i["model"] or str(i["added"]) >= year]
        for i in show:
            if w := self.where(i, hosts or {}):
                i["where"] = w
        clear = [i for i in show if i.get("where") and all(x["state"] in ("fixed", "other") for x in i["where"])]
        return {"at": self.s["at"] or None, "hosts": [{k: h.get(k) for k in ("name", "model", "text", "src", "t", "new", "mac")} for hs in (hosts or {}).values() for h in hs], "total": self.s["total"], "gear": [i for i in show if i not in clear], "clear": len(clear),
                "pc": [i for i in items if i["kind"] == "pc" and str(i["added"]) >= time.strftime("%Y-%m-%d", time.localtime(now - 30 * 86400))],
                "old": len([i for i in gear if not i["model"] and str(i["added"]) < year])}
