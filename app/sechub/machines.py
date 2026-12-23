"""電腦和 Jetson：每台自己把狀況送過來（sechub/agents/），這裡比對有沒有變。

這裡不放任何能登入那些電腦的鑰匙：資安中心就算被闖進來，也進不了家裡的電腦。
- 每台一把自己的密碼，只能「回報」，不能看資料、不能改設定
- 先確認對面真的是資安中心才送（筆電帶出門時，別人家網路上的同一個 IP 騙不到內容）；每份報告簽名、只能用一次
- 第一次回報當成平常的樣子，之後多出來的才算事件
"""
from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import os
import re
import secrets
import threading
import time
from pathlib import Path
from typing import Any

from . import checkup

HERE = Path(__file__).parent / "agents"
FILES = {"linux": ("linux.py", "homesec.py"), "windows": ("windows.ps1", "homesec.ps1")}
ONCE_S = 120
MAX_BODY = 200_000
SILENT = 3600  # 一直開著的（Linux）這麼久沒回報就提醒；電腦會睡覺，不提醒
UPDATE_DAYS = 45
SIG_DAYS = 7
BUSY = 60
BUSY_N = 3
KEEP_S = 90 * 86400
# 多出來就算事件：欄位 → (說法, Linux 的等級, Windows 的等級)。Windows 裝個軟體就會多開機程式和埠，只記著不通知
SETS = {"admins": ("多了管理員帳號", "high", "high"), "users": ("多了可以登入的帳號", "high", "high"), "keys": ("多了可以免密碼登入的 SSH 金鑰", "high", "high"),
        "auto": ("多了會自己啟動的東西", "mid", "low"), "ports": ("多開了埠", "mid", "low"), "containers": ("多了容器", "mid", "low"), "logins": ("有新的地方登入", "mid", "mid")}


NOISE = re.compile(r"task:(ActionCenter|SoftLanding)\w*Task")  # Windows 自己一直加減的提醒，不是裝了什麼


def sign(secret: str, what: str, *parts: str) -> str:
    return hmac.new(secret.encode(), "|".join((what, *parts)).encode(), hashlib.sha256).hexdigest()


def _clean(x: Any, depth: int = 0) -> Any:
    """別台送來的東西：長度、數量都限制住，只留文字和數字。"""
    if x is None or isinstance(x, (bool, int, float)):
        return x
    if isinstance(x, str):
        return re.sub(r"[\x00-\x1f\x7f]", " ", x)[:120]
    if isinstance(x, list) and depth < 3:
        return [_clean(v, depth + 1) for v in x[:300]]
    if isinstance(x, dict) and depth < 3:
        return {str(k)[:30]: _clean(v, depth + 1) for k, v in list(x.items())[:40]}
    return None


def _strs(v: Any) -> list[str]:
    return [x for x in v if isinstance(x, str) and x] if isinstance(v, list) else []


def _abroad(login: str) -> bool:
    try:
        return ipaddress.ip_address(login.rsplit(" ", 1)[-1]).is_global
    except ValueError:
        return False


class Machines:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "machines.json"
        self.s: dict[str, Any] = {"m": {}}
        self.once: dict[str, tuple[str, float]] = {}
        self.lock = threading.RLock()
        try:
            self.s.update(json.loads(self.path.read_text("utf-8")))
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self.s, f, ensure_ascii=False)
        tmp.replace(self.path)

    # ---- 加、改名、拿掉 ----
    @staticmethod
    def _name(name: str) -> str:
        name = re.sub(r"[\x00-\x1f\x7f<>\"'`$\\]", "", name).strip()[:30]
        if not name:
            raise ValueError("要取一個名字")
        return name

    def _free(self, name: str, but: str | None = None) -> None:
        if any(m["name"] == name for i, m in self.s["m"].items() if i != but):
            raise ValueError("已經有一台叫這個名字")

    def rename(self, i: str, name: str) -> tuple[str, str] | None:
        """改名：那台電腦上不用動。以前的名字留著，舊紀錄才會跟著換。"""
        name = self._name(name)
        with self.lock:
            m = self.s["m"].get(i)
            if not m:
                return None
            self._free(name, i)
            old, m["name"] = m["name"], name
            m["was"] = [n for n in dict.fromkeys([*(m.get("was") or []), old]) if n != name][-10:]
            m["aka"] = [n for n in m.get("aka") or [] if n != name]
            self.save()
            return old, name

    def add(self, name: str, kind: str, urls: list[str], now: float) -> dict[str, str]:
        """新的一台：回傳要在那台執行的程式（裡面有它自己的密碼，只給這一次）。"""
        name = self._name(name)
        if kind not in FILES:
            raise ValueError("只有 Windows 和 Linux")
        with self.lock:
            self._free(name)
            if len(self.s["m"]) >= 20:
                raise ValueError("最多 20 台")
            i, secret = secrets.token_hex(6), secrets.token_hex(32)
            self.s["m"][i] = {"name": name, "os": kind, "secret": secret, "added": round(now), "at": None, "facts": {}, "known": {}, "events": [], "busy": {}}
            self.save()
        src, out = FILES[kind]
        text = (HERE / src).read_text("utf-8")
        for k, v in (("@ID@", i), ("@SECRET@", secret), ("@URL@", " ".join(urls))):
            text = text.replace(k, v)
        return {"id": i, "file": out, "text": ("﻿" if kind == "windows" else "") + text}  # Windows 內建的 PowerShell 要有 BOM 才認得中文

    def remove(self, i: str) -> str | None:
        with self.lock:
            m = self.s["m"].pop(i, None)
            self.save()
        return m["name"] if m else None

    # ---- 那台電腦來的 ----
    def hello(self, i: str, nonce: str, now: float) -> dict[str, str] | None:
        """證明這裡知道它的密碼，再給一個只能用一次的號碼。"""
        with self.lock:
            m = self.s["m"].get(i)
            if not m or not re.fullmatch(r"[0-9a-f]{16,64}", nonce):
                return None
            self.once = {k: v for k, v in self.once.items() if now - v[1] < ONCE_S}
            mine = [k for k, v in self.once.items() if v[0] == i]
            for k in mine[:-4]:  # 一台最多留 5 個：灌爆它也擠不掉別台的
                self.once.pop(k)
            once = secrets.token_hex(16)
            self.once[once] = (i, now)
            return {"proof": sign(m["secret"], "hello", nonce), "once": once}

    def report(self, i: str, once: str, sig: str, body: str, now: float) -> tuple[str, list[dict[str, Any]]] | None:
        """收一份報告 → (那台的名字, 新的事件)。簽名不對、號碼用過就 None。"""
        with self.lock:
            m = self.s["m"].get(i)
            if not m or len(body) > MAX_BODY or not hmac.compare_digest(sign(m["secret"], "report", once, body).encode(), sig.encode()):
                return None
            got = self.once.pop(once, None)
            if not got or got[0] != i or now - got[1] > ONCE_S:
                return None
            try:
                f = _clean(json.loads(body))
            except (ValueError, RecursionError):
                return None
            if not isinstance(f, dict):
                return None
            new = self._compare(m, f, now)
            m["at"], m["facts"] = round(now), f
            for e in m["events"]:
                if e.get("what") == "silent" and not e.get("gone"):
                    e["gone"] = round(now)
            m["events"] = [e for e in [*m["events"], *new] if now - e["t"] < KEEP_S or self._live(e)][-200:]
            self.save()
            return m["name"], new

    @staticmethod
    def _live(e: dict[str, Any]) -> bool:
        return bool(e.get("cond")) and not e.get("gone")

    @staticmethod
    def _event(now: float, what: str, level: str, text: str, **kw: Any) -> dict[str, Any]:
        return {"id": secrets.token_hex(5), "t": round(now), "what": what, "level": level, "text": text[:400], **kw}

    def _cond(self, m: dict[str, Any], now: float, what: str, on: bool | None, level: str, text: str) -> list[dict[str, Any]]:
        """一直持續的狀況（防毒關著）：開始算一件，好了自己結案。None＝這次沒讀到，不判斷。"""
        cur = next((e for e in m["events"] if e["what"] == what and self._live(e)), None)
        if on and not cur:
            return [self._event(now, what, level, text, cond=True)]
        if on is False and cur:
            cur["gone"] = round(now)
        return []

    def _compare(self, m: dict[str, Any], f: dict[str, Any], now: float) -> list[dict[str, Any]]:
        win = m["os"] == "windows"
        out = []
        for k, (label, lin, w) in SETS.items():
            if not isinstance(f.get(k), list):
                continue  # 這次沒讀到：不能當成「都不見了」
            cur = [x for x in _strs(f[k]) if not NOISE.match(x)]
            known = m["known"].get(k)
            m["known"][k] = list(dict.fromkeys([*(known or []), *cur]))[-1000:]
            fresh = [x for x in dict.fromkeys(cur) if x not in known] if known is not None else []
            if fresh:
                level = "high" if k == "logins" and any(_abroad(x) for x in fresh) else w if win else lin
                out.append(self._event(now, k, level, f"{label}：{'、'.join(fresh[:6])}" + (f" 等 {len(fresh)} 個" if len(fresh) > 6 else "")))
        for x in _strs(f.get("miners"))[:5]:
            if not any(e["what"] == "miner" and e.get("item") == x and now - e["t"] < 86400 for e in m["events"]):
                out.append(self._event(now, "miner", "high", f"有挖礦程式在跑：{x}", item=x))
        for x in f.get("threats") or []:
            if isinstance(x, list) and len(x) == 2 and not any(e["what"] == "threat" and e.get("item") == str(x[0]) for e in [*m["events"], *out]):
                out.append(self._event(now, "threat", "high", f"防毒抓到：{x[1]}", item=str(x[0])))
        out += self._busy(m, f, now)
        av, fw, up = (f.get(k) if isinstance(f.get(k), dict) else {} for k in ("av", "fw", "updates"))
        out += self._cond(m, now, "av_off", None if av.get("on") is None else not av["on"], "high", "防毒沒有開")
        out += self._cond(m, now, "av_old", None if not isinstance(av.get("age"), (int, float)) else av["age"] > SIG_DAYS, "mid", f"防毒的病毒碼超過 {SIG_DAYS} 天沒更新")
        off = _strs(fw.get("off")) if isinstance(fw.get("off"), list) else None
        out += self._cond(m, now, "fw_off", None if off is None else bool(off), "high", f"防火牆關著（{'、'.join(off or [])}）")
        out += self._cond(m, now, "rdp", f.get("rdp") if isinstance(f.get("rdp"), bool) else None, "low", "遠端桌面開著：沒在用的話關掉比較安全")
        last = up.get("last")
        old = isinstance(last, (int, float)) and now - last > UPDATE_DAYS * 86400
        out += self._cond(m, now, "updates", None if not isinstance(last, (int, float)) else old, "mid", f"超過 {UPDATE_DAYS} 天沒有裝系統更新")
        sec = up.get("security")
        out += self._cond(m, now, "secup", None if not isinstance(sec, int) else self._waited(m, sec, now), "mid", "有安全更新放了一星期還沒裝")
        return out

    @staticmethod
    def _waited(m: dict[str, Any], n: int, now: float) -> bool:
        """安全更新通常隔天就自動裝好：放一星期才算。"""
        m["sec_since"] = (m.get("sec_since") or round(now)) if n else None
        return bool(n) and now - m["sec_since"] > 7 * 86400

    def _busy(self, m: dict[str, Any], f: dict[str, Any], now: float) -> list[dict[str, Any]]:
        """挖礦程式常改名字：沒看過的程式連續 3 次都很忙就算（第一天看到的當成平常的）。"""
        if not isinstance(f.get("busy"), list):
            return []
        known = m["known"].setdefault("busy", [])
        cur = {f"{x[0]} 的 {x[1]}": x[2] for x in f["busy"] if isinstance(x, list) and len(x) == 3 and isinstance(x[2], (int, float)) and x[2] >= BUSY}
        m["busy"] = {k: m["busy"].get(k, 0) + 1 for k in cur}
        out = []
        for k, n in m["busy"].items():
            if k in known:
                continue
            if now - m["added"] < 86400:
                known.append(k)
            elif n >= BUSY_N:
                known.append(k)
                out.append(self._event(now, "busy", "mid", f"沒看過的程式一直很忙：{k}（{round(cur[k])}%）"))
        return out

    def silent(self, now: float) -> list[tuple[str, dict[str, Any]]]:
        """一直開著的機器突然不回報了：可能關機，也可能是被人關掉。"""
        out = []
        with self.lock:
            for m in self.s["m"].values():
                if m["os"] == "linux" and m["at"] and now - m["at"] > SILENT:
                    new = self._cond(m, now, "silent", True, "mid", "超過一小時沒有回報：可能關機、斷網，或回報被關掉了")
                    m["events"] += new
                    out += [(m["name"], e) for e in new]
            if out:
                self.save()
        return out

    def ack(self, i: str, event: str, on: bool) -> bool:
        with self.lock:
            e = next((e for e in (self.s["m"].get(i) or {"events": []})["events"] if e["id"] == event), None)
            if not e:
                return False
            e["ok"] = on
            self.save()
            return True

    def ack_range(self, name: str, a: float, b: float) -> None:
        """在「事件」整件結案：這台那段時間的一起算處理好了。"""
        with self.lock:
            for m in self.s["m"].values():
                for e in m["events"] if m["name"] == name else []:
                    if a <= e["t"] <= b:
                        e["ok"] = True
            self.save()

    # ---- 健檢（checkup.py）----
    @staticmethod
    def _reach(m: dict[str, Any]) -> dict[int, bool] | None:
        r = (m.get("probe") or {}).get("open")
        return None if r is None else {int(p): v for p, v in r.items()}

    def probe_want(self, i: str, now: float) -> set[int] | None:
        """要不要從樹莓派連連看：開的埠變了，或超過 6 小時。"""
        with self.lock:
            m = self.s["m"].get(i)
            if not m:
                return None
            want, old = checkup.ports(m["facts"]), m.get("probe") or {}
            return want if sorted(want) != old.get("want") or now - old.get("t", 0) > 6 * 3600 else None

    def checked(self, i: str, want: set[int] | None, got: dict[int, bool] | None, now: float) -> tuple[str, list[dict[str, Any]]] | None:
        """記下連的結果。第一次健檢只列出來；之後才冒出來的算事件。"""
        with self.lock:
            m = self.s["m"].get(i)
            if not m:
                return None
            if want is not None and got is not None:
                m["probe"] = {"t": round(now), "want": sorted(want), "open": {str(p): v for p, v in got.items()}}
            items = checkup.look(m["os"], m["facts"], self._reach(m))
            first, seen = "seen" not in m, m.setdefault("seen", [])
            new = [x for x in items if x["id"] not in seen]
            seen += [x["id"] for x in new]
            ev = [] if first else [self._event(now, "checkup", "mid", f"{x['title']}。{x['why']}") for x in new if x["level"] != "low"]
            m["events"] += ev
            self.save()
            return m["name"], ev

    def ip(self, i: str) -> str | None:
        return (self.s["m"].get(i) or {}).get("ip")

    def came_from(self, i: str, ip: str, devs: list[dict[str, Any]] = (), ips: dict[str, str] | None = None) -> None:
        """從哪個 IP 回報的；順便認出它在家庭中控叫什麼（同一台不要有兩個名字）。"""
        with self.lock:
            m = self.s["m"].get(i)
            if not m:
                return
            m["ip"] = ip
            real = {d["name"] for d in devs if d.get("name")}
            host = {x.split("\\")[0] for x in _strs(m["facts"].get("admins")) if re.fullmatch(r"[A-Za-z0-9-]{1,15}\\.+", x)}  # Windows 的電腦名稱
            aka = {n for n in ({(ips or {}).get(ip)} | host) if n in real and n not in {x["name"] for x in self.s["m"].values()}}
            if aka:  # 用 VPN 回報時認不出來：留著上次的
                m["aka"] = sorted(aka)

    def alias(self) -> dict[str, str]:
        """家庭中控的名字 → 這裡取的名字。"""
        return {n: m["name"] for m in self.s["m"].values() for n in [*(m.get("was") or []), *(m.get("aka") or [])]}

    def keep(self, i: str, item: str, on: bool, now: float) -> bool:
        with self.lock:
            m = self.s["m"].get(i)
            if not m or item not in {x["id"] for x in checkup.look(m["os"], m["facts"], self._reach(m))}:
                return False
            k = m.setdefault("keep", {})
            if on:
                k[item] = round(now)
            else:
                k.pop(item, None)
            self.save()
            return True

    # ---- 畫面 ----
    @staticmethod
    def is_open(e: dict[str, Any]) -> bool:
        return e["level"] != "low" and not e.get("ok") and not e.get("gone")

    def status(self, now: float) -> list[dict[str, Any]]:
        out = []
        with self.lock:
            for i, m in self.s["m"].items():
                f = m["facts"]
                out.append({"id": i, "name": m["name"], "os": m["os"], "at": m["at"], "added": m["added"], "checkup": [{**x, "keep": x["id"] in (m.get("keep") or {})} for x in checkup.look(m["os"], f, self._reach(m))] if m["at"] else [],
                            "late": bool(m["os"] == "linux" and m["at"] and now - m["at"] > SILENT),
                            "events": sorted((e for e in m["events"] if self.is_open(e) or now - e["t"] < 14 * 86400), key=lambda e: (not self.is_open(e), -e["t"]))[:20],
                            "facts": {k: f.get(k) for k in ("ver", "kernel", "av", "fw", "rdp", "updates", "ports", "admins", "users", "auto", "containers", "keys", "logins", "busy")}})
        return sorted(out, key=lambda m: m["name"])

    def events(self, since: float) -> list[tuple[str, dict[str, Any]]]:
        with self.lock:
            return [(m["name"], dict(e)) for m in self.s["m"].values() for e in m["events"] if e["t"] >= since or self._live(e)]
