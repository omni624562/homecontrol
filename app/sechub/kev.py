"""跟家裡設備有關的警告：美國 CISA 的「正在被攻擊的漏洞」清單（KEV），每天對一次。

清單有一千多筆，絕大部分跟家裡無關。只留家裡真的有的東西：
- gear 設備：路由器、插座、攝影機、NAS、交換器、Jetson、樹莓派上的服務。新的會通知
- pc 電腦和手機：Windows、Android、Chrome… 幾乎每週都有，開著自動更新就好，只列出來、不通知
型號對得上（例如 RT-AX86U）才說「就是你家的」；只有廠牌對得上的說「看一下型號」。
"""
from __future__ import annotations

import json
import os
import re
import time
import urllib.request
from pathlib import Path
from typing import Any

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
        self.s: dict[str, Any] = {"at": 0, "total": 0, "items": [], "done": [], "seen": None}
        try:
            self.s.update(json.loads(self.path.read_text("utf-8")))
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, ensure_ascii=False), "utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    def update(self, vulns: list[dict[str, Any]], models: list[str], now: float) -> list[tuple[str, str, str]]:
        """對一次；回傳要發的通知。第一次只列出來（都是以前的），不通知。"""
        items = [m for v in vulns if (m := match(v, models))]
        first = self.s["seen"] is None
        seen = set(self.s["seen"] or [])
        fresh = [] if first else [i for i in items if i["id"] not in seen and i["kind"] == "gear" and not i["others"]]
        self.s.update(at=round(now), total=len(vulns), seen=sorted({i["id"] for i in items}), items=sorted(items, key=lambda i: str(i["added"]), reverse=True)[:150])
        self.save()
        out = []
        for i in fresh[:3]:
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

    def status(self, now: float | None = None) -> dict[str, Any]:
        now = now or time.time()
        year = time.strftime("%Y-%m-%d", time.localtime(now - 365 * 86400))
        items = [{**i, "done": i["id"] in self.s["done"]} for i in self.s["items"]]
        gear = [i for i in items if i["kind"] == "gear" and (i["model"] or not i["others"])]  # 講明是別的型號的不列
        return {"at": self.s["at"] or None, "total": self.s["total"], "gear": [i for i in gear if i["model"] or str(i["added"]) >= year],
                "pc": [i for i in items if i["kind"] == "pc" and str(i["added"]) >= time.strftime("%Y-%m-%d", time.localtime(now - 30 * 86400))],
                "old": len([i for i in gear if not i["model"] and str(i["added"]) < year])}
