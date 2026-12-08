"""慢慢偵察：駭客（尤其用 AI 的）可能潛伏很久，一點一點收集弱點，找到破口再一次攻擊。

這裡把外面每個來源留一年的精簡紀錄（哪幾天來、試過哪些網址、走哪個門），每小時看一次有沒有這些樣子：
- name：知道家裡網址的陌生人（直接敲 IP 的會進陷阱；拿網址來的才看得到真的門）
- app：猜到 App 裡才有的名稱（讀過程式碼、或有人告訴他）
- trip：碰了絆線（只寫在登入頁程式碼裡、從來沒人用的假位址）
- return：同一個來源（或同一個單位）連續好幾週回來
- grow：試過的網址越來越多（在畫地圖）
公開的資安研究掃描、屋主按過「是家人」的不算。
"""

from __future__ import annotations

import json
import logging
import os
import time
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
SIGNAL_TEXT = {"trip": "碰了絆線", "app": "猜到 App 裡才有的名稱", "name": "知道家裡網址的陌生人", "return": "好幾週一直回來", "grow": "試過的網址越來越多"}
SIGNAL_ORDER = ("trip", "app", "name", "return", "grow")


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
        try:
            d = json.loads(self.path.read_text("utf-8"))
            self.src = {k: v for k, v in (d.get("src") or {}).items() if isinstance(v, dict)}
            self.since = int(d.get("since") or self.since)
        except (OSError, ValueError, TypeError, AttributeError):
            pass

    def save(self, force: bool = False) -> None:
        now = self.clock()
        if not force and now - self._saved < SAVE_GAP:
            return
        self._saved = now
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"since": self.since, "src": self.src}, separators=(",", ":")), "utf-8")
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

    def analyze(self, org_of: Callable[[str], str | None], research: Callable[[str], bool], mine: set[str]) -> list[dict[str, Any]]:
        """現在看得到的偵察樣子，最嚴重的在前。同一個單位的來源合在一起看（換 IP 也認得）。"""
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
                        "first": g["first"], "last": g["last"], "door": sorted(g["door"])})
        rank = {s: i for i, s in enumerate(SIGNAL_ORDER)}
        return sorted(out, key=lambda x: (min(rank[s] for s in x["signals"]), -(x["last"] or 0)))

    def status(self, signals: list[dict[str, Any]]) -> dict[str, Any]:
        now = self.clock()
        today = _day(now)
        week = sum(1 for s in self.src.values() if today - _day(s.get("l", 0)) < 7)
        return {"since": self.since, "sources": len(self.src), "week": week, "signals": signals[:20], "text": SIGNAL_TEXT}
