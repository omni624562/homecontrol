"""家裡的誘餌（lure/，假的 NAS）：平常沒有人該碰它，所以有人碰就通知是哪一台。

- 強：想登入、10 分鐘內碰 3 個以上的埠 → 緊急通知
- 弱：只碰了一下 → 一般通知；剛裝好的第一天只記錄（有些裝置會定期看家裡有誰，先認識它們）
- 家人說「這是正常的」的裝置：只碰一下不再通知，想登入還是會
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

LEARN_S = 86400
WINDOW = 600
MANY_PORTS = 3
GAP = 6 * 3600
KEEP = 300
KEEP_S = 90 * 86400
PORTS = {21: "FTP", 22: "SSH", 23: "Telnet", 80: "網頁", 139: "網路芳鄰", 443: "網頁", 445: "網路芳鄰", 548: "Mac 檔案分享", 873: "rsync", 2049: "NFS", 3306: "資料庫", 5000: "NAS 管理頁",
         5001: "NAS 管理頁", 5432: "資料庫", 8080: "網頁"}


class Inside:
    def __init__(self, data_dir: Path, folder: Path) -> None:
        self.path = data_dir / "inside.json"
        self.file, self.alive_file = folder / "events.jsonl", folder / "alive"
        self.drill: dict[str, Any] = {}  # 演習中：這個 IP 碰的不算事件（drill.py）
        self.s: dict[str, Any] = {"events": [], "pos": {}, "quiet": {}, "told": {}, "since": None}
        try:
            self.s.update(json.loads(self.path.read_text("utf-8")))
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, ensure_ascii=False), "utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    def alive(self, now: float | None = None) -> bool:
        try:
            return (now or time.time()) - self.alive_file.stat().st_mtime < 300
        except OSError:
            return False

    def _read(self) -> list[dict[str, Any]]:
        try:
            st = self.file.stat()
        except OSError:
            return []
        pos = self.s["pos"]
        if pos.get("ino") != st.st_ino or st.st_size < pos.get("at", 0):
            pos.update(ino=st.st_ino, at=0)
        if st.st_size == pos["at"]:
            return []
        with open(self.file, "rb") as f:
            f.seek(pos["at"])
            data = f.read(2 * 1024 * 1024)
        end = data.rfind(b"\n") + 1
        pos["at"] += end
        out = []
        for ln in data[:end].splitlines():
            try:
                e = json.loads(ln)
                out.append({**e, "t": float(e["t"]), "port": int(e["port"]), "ip": str(e["ip"]), "kind": str(e["kind"])})
            except (ValueError, KeyError, TypeError):
                continue
        return out

    @staticmethod
    def who(e: dict[str, Any]) -> str:
        return e.get("mac") or e["ip"]

    def poll(self, now: float, name: Any) -> tuple[list[dict[str, Any]], list[tuple[str, str, str]]]:
        """讀新的紀錄 → (新的紀錄, 要發的通知 [(標題, 內容, 等級)])。name(e) 給裝置名稱。"""
        if not self.s["since"] and self.alive(now):
            self.s["since"] = round(now)
            self.save()
        new = self._read()
        if now < self.drill.get("until", 0):
            mine = [e for e in new if e["ip"] == self.drill["ip"] and e["kind"] != "login"]
            self.drill["hit"] += len(mine)
            new = [e for e in new if e not in mine]
            if mine and not new:
                self.save()
        if not new:
            return [], []
        for e in new:
            e["name"] = name(e)
        ev = self.s["events"] = [e for e in [*self.s["events"], *new] if now - e["t"] < KEEP_S][-KEEP:]
        out = []
        for w in dict.fromkeys(self.who(e) for e in new):
            mine = [e for e in ev if self.who(e) == w and now - e["t"] < WINDOW]
            fresh = [e for e in new if self.who(e) == w]
            if not mine:
                continue  # 很久以前的（剛接上、補讀）：只記下來
            tries = [e for e in mine if e["kind"] == "login"]
            ports = sorted({e["port"] for e in mine})
            quiet = w in self.s["quiet"]
            strong = bool(tries) or (len(ports) >= MANY_PORTS and not quiet)
            learning = now - (self.s["since"] or now) < LEARN_S
            if not strong and (quiet or learning):
                continue
            told = self.s["told"].get(w) or {}
            if now - told.get("t", 0) < GAP and (told.get("strong") or not strong):
                continue
            self.s["told"][w] = {"t": round(now), "strong": strong}
            n, ip = fresh[-1]["name"], fresh[-1]["ip"]
            label = "、".join(dict.fromkeys(f"{PORTS.get(p, '埠')}（{p}）" for p in ports[:6]))
            did = f"想登入 {len(tries)} 次" + (f"（帳號 {'、'.join(dict.fromkeys(e.get('user') or '空的' for e in tries))[:60]}）" if tries else "") if tries else f"碰了 {label}"
            if strong:
                out.append((f"家裡有裝置在找目標：{n}", f"{n}（{ip}）{did}{'，還碰了 ' + label if tries else ''}。那台「NAS-BACKUP」是假的，平常沒有人會用。"
                            "如果不是你或家人自己在試：先把這台裝置斷網，再查它裝了什麼。", "urgent"))
            else:
                out.append((f"有裝置碰了家裡的誘餌：{n}", f"{n}（{ip}）{did}。可能只是 App 在找家裡的裝置；是的話到資安中心「家裡的誘餌」按「這是正常的」。", "high"))
        self.s["told"] = {k: v for k, v in self.s["told"].items() if now - v["t"] < 7 * 86400}
        self.save()
        return new, out

    def set_quiet(self, who: str, on: bool) -> bool:
        e = next((x for x in reversed(self.s["events"]) if self.who(x) == who), None)
        if on:
            if not e:
                return False
            self.s["quiet"][who] = {"name": e["name"], "t": round(time.time())}
        elif not self.s["quiet"].pop(who, None):
            return False
        self.save()
        return True

    def status(self, now: float | None = None) -> dict[str, Any]:
        """畫面用：一台一列（最近的在前）。"""
        now = now or time.time()
        by: dict[str, dict[str, Any]] = {}
        for e in self.s["events"]:
            d = by.setdefault(self.who(e), {"who": self.who(e), "n": 0, "logins": 0, "ports": set(), "users": set(), "first": e["t"]})
            d.update(name=e["name"], ip=e["ip"], last=e["t"])
            d["n"] += 1
            d["ports"].add(e["port"])
            if e["kind"] == "login":
                d["logins"] += 1
                d["users"].add(e.get("user") or "")
        rows = [{**d, "ports": [{"port": p, "label": PORTS.get(p, "")} for p in sorted(d["ports"])], "users": sorted(d["users"])[:10], "quiet": k in self.s["quiet"]} for k, d in by.items()]
        since = self.s["since"]
        return {"alive": self.alive(now), "since": since, "learning": bool(since) and now - since < LEARN_S, "learn_until": since + LEARN_S if since else None,
                "devices": sorted(rows, key=lambda d: -d["last"]), "ports": {str(k): v for k, v in PORTS.items()}}
