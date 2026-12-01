"""配對：只有配對過的手機、電腦才能用 API。

以前區網裡任何裝置都能開關插座、改設定、呼叫「問家裡」。現在每台裝置要先輸入一次
6 位數配對碼，之後瀏覽器記住一個通行證（cookie，只存它的雜湊在 data/auth.json）。
通行證每 30 天自動換一張新的（使用者感覺不到）；舊的再多認 1 天，免得同時送出的請求被擋。
被偷的通行證最多只能用到下次換新，不會一直有效。

配對碼從哪裡來（10 分鐘有效、用一次就失效）：
- 已經配對的裝置：設定 → 安全與備份 → 新增裝置（平常用「裝置與權限 → 加一台」的 QR code）
- 配對畫面按「傳配對碼到手機通知」（LINE）；伺服器的紀錄檔也會印出來
- 樹莓派上：docker exec plughub python -m plughub.auth

樹莓派本機（Matterbridge 外掛、nginx 問通行證）不用配對。
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sys
import time
import uuid
from pathlib import Path
from typing import Any

CODE_TTL = 10 * 60
MAX_FAILS = 5  # 10 分鐘內輸錯這麼多次就暫停 5 分鐘
FAIL_WINDOW = 10 * 60
LOCK_S = 5 * 60
COOKIE = "plughub_token"
COOKIE_MAX_AGE = 400 * 86400  # 瀏覽器最多也只記 400 天；每次換新會重新算
ROTATE_AFTER = 30 * 86400  # 通行證用多久換新
ROTATE_GRACE = 86400  # 換新後舊的再認多久
HANDOFF_TTL = 120  # 「用網址打開這一頁」的一次性通行碼幾秒內有效
INVITE_TTL = 5 * 60  # 「加一台裝置」的 QR code 幾秒內有效
BOOT_S = 10 * 60  # 用通行碼換到網址後，幾秒內可以（從外面）登記第一把通行金鑰


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


class Auth:
    def __init__(self, data_dir: Path, clock=time.time) -> None:
        self.path = data_dir / "auth.json"
        self.code_path = data_dir / "pair_code.json"  # 命令列產生的配對碼（另一個程序）
        self.clock = clock
        self.devices: list[dict[str, Any]] = []
        self._code: tuple[str, float] | None = None
        self.invited_view = False
        self._handoffs: dict[str, tuple[dict[str, Any] | None, float]] = {}  # 通行碼的雜湊 → (來源裝置, 到幾點)
        self._fails: list[float] = []
        self._locked_until = 0.0
        self._last_save = 0.0
        try:
            self.devices = json.loads(self.path.read_text("utf-8")).get("devices", [])
        except (OSError, ValueError):
            self.devices = []
        # 以前換到網址的記錄沒記來源：用名字對回去（「某某（網址）」←「某某」）
        for d in self.devices:
            if "from" not in d and d.get("name", "").endswith("（網址）"):
                src = next((x for x in self.devices if x is not d and x.get("name") == d["name"][:-4]), None)
                if src:
                    d["from"] = src["id"]

    # ---- 存檔 ----

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"devices": self.devices}, ensure_ascii=False, indent=1), "utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)
        self._last_save = self.clock()

    # ---- 配對碼 ----

    def new_code(self) -> str:
        code = f"{secrets.randbelow(10**6):06d}"
        self._code = (code, self.clock() + CODE_TTL)
        return code

    def code_left(self) -> int:
        if not self._code:
            return 0
        return max(0, round(self._code[1] - self.clock()))

    def _file_code(self) -> tuple[str, float] | None:
        try:
            d = json.loads(self.code_path.read_text("utf-8"))
            return d["hash"], float(d["expires"])
        except (OSError, ValueError, KeyError, TypeError):
            return None

    def locked_for(self) -> int:
        return max(0, round(self._locked_until - self.clock()))

    def pair(self, code: str, name: str = "", ua: str = "") -> tuple[str, dict[str, Any]] | None:
        """配對碼對了就回傳（通行證, 裝置）；錯了回傳 None。"""
        now = self.clock()
        if self.locked_for():
            return None
        code = "".join(ch for ch in str(code) if ch.isdigit())
        ok = False
        if self._code and self._code[1] > now and hmac.compare_digest(code, self._code[0]):
            ok = True
            self._code = None
        else:
            fc = self._file_code()
            if fc and fc[1] > now and hmac.compare_digest(_hash(code), fc[0]):
                ok = True
                self.code_path.unlink(missing_ok=True)
        if not ok:
            self._fails = [t for t in self._fails if now - t < FAIL_WINDOW] + [now]
            if len(self._fails) >= MAX_FAILS:
                self._locked_until = now + LOCK_S
                self._fails = []
            return None
        self._fails = []
        token = secrets.token_urlsafe(32)
        device = {
            "id": uuid.uuid4().hex[:8],
            "name": (name or "").strip()[:40] or _guess_name(ua),
            "hash": _hash(token),
            "issued": round(now),
            "created": round(now),
            "last_seen": round(now),
        }
        self.devices.append(device)
        self.save()
        return token, device

    # ---- 換到另一個網址（同一台裝置、同一個瀏覽器）----
    # 瀏覽器把「用 IP 開」和「用網址開」當成兩個網站，通行證不會帶過去。已經配對的裝置在家（含 VPN）
    # 可以要一張一次性的通行碼，帶到網址那邊換一張新的通行證，不用再輸入配對碼。
    # 通行碼是 256 位元的亂數、2 分鐘有效、用一次就失效，所以從外面也可以換（配對碼只有 6 位數，才限定在家）。

    def handoff_new(self, device: dict[str, Any] | None, ttl: float = HANDOFF_TTL) -> str:
        now = self.clock()
        self._handoffs = {h: v for h, v in self._handoffs.items() if v[1] > now}
        token = secrets.token_urlsafe(32)
        self._handoffs[_hash(token)] = (device, now + ttl)
        return token

    def invite_new(self, name: str = "", remote: bool = True, view: bool = False) -> str:
        """已經信任的裝置邀請一台新裝置（給它掃 QR code）：一樣是一次性的通行碼，換到的是一台全新的裝置。
        新裝置人在外面也能用這個加進來（配對碼只能在家用），加進來後還是要自己新增通行金鑰。"""
        return self.handoff_new({"invite": True, "name": (name or "").strip()[:40], "remote": bool(remote), "view": bool(view)}, INVITE_TTL)

    def handoff_claim(self, token: str, ua: str = "") -> tuple[str, dict[str, Any]] | None:
        now = self.clock()
        src, until = self._handoffs.pop(_hash(str(token)), (None, 0.0))
        if until <= now:
            return None
        new = secrets.token_urlsafe(32)
        invite = bool(src and src.get("invite"))
        device = {
            "id": uuid.uuid4().hex[:8],
            "name": ((src or {}).get("name") or _guess_name(ua)) if invite else ((src or {}).get("name") or _guess_name(ua))[:34] + "（網址）",
            "hash": _hash(new),
            "issued": round(now),
            "created": round(now),
            "last_seen": round(now),
            "from": None if invite else (src or {}).get("id"),  # 同一台裝置在 IP 那一邊的記錄（畫面上合成一筆）
            "remote": bool((src or {}).get("remote")),  # 來源那台核准過在外面用，這張才能在外面用
            "boot_until": round(now + BOOT_S),
        }
        self.devices.append(device)
        self.save()
        self.invited_view = invite and bool(src.get("view"))  # 邀請時說好要給看攝影機的權限（main 那邊加進名單）
        return new, device

    def allow_boot(self, device_id: str) -> dict[str, Any] | None:
        """已經信任的裝置點頭：讓這台在 BOOT_S 秒內（從外面）新增它的通行金鑰。"""
        for d in self.devices:
            if d["id"] == device_id:
                d["boot_until"] = round(self.clock() + BOOT_S)
                self.save()
                return d
        return None

    def booting(self, device: dict[str, Any] | None) -> bool:
        """剛用通行碼換過來、還在可以登記第一把通行金鑰的時間內。"""
        return bool(device) and device.get("boot_until", 0) > self.clock()

    # ---- 檢查通行證 ----

    def check(self, token: str | None) -> dict[str, Any] | None:
        if not token:
            return None
        h = _hash(token)
        now = self.clock()
        for d in self.devices:
            if hmac.compare_digest(d["hash"], h) or (
                d.get("prev_hash") and d.get("prev_until", 0) > now and hmac.compare_digest(d["prev_hash"], h)
            ):
                d["last_seen"] = round(now)
                if now - self._last_save > 3600:  # 最後使用時間不用每次都寫
                    self.save()
                return d
        return None

    def is_current(self, device: dict[str, Any], token: str) -> bool:
        """是這台裝置目前這張通行證（不是寬限期內的舊的）。"""
        return "hash" in device and hmac.compare_digest(device["hash"], _hash(token))

    def rotate_due(self, device: dict[str, Any], token: str) -> bool:
        """這張通行證該換新了嗎（只換目前這張；寬限期內的舊通行證不再換）。"""
        if not self.is_current(device, token):
            return False
        return self.clock() - device.get("issued", device.get("created", 0)) >= ROTATE_AFTER

    def rotate(self, device: dict[str, Any], grace: float = ROTATE_GRACE) -> str:
        """發一張新的通行證；舊的再認 grace 秒（0 = 舊的馬上失效）。"""
        now = self.clock()
        token = secrets.token_urlsafe(32)
        if grace > 0:
            device["prev_hash"] = device["hash"]
            device["prev_until"] = round(now + grace)
        else:
            device.pop("prev_hash", None)
            device.pop("prev_until", None)
        device["hash"] = _hash(token)
        device["issued"] = round(now)
        self.save()
        return token

    def remove(self, device_id: str) -> bool:
        before = len(self.devices)
        self.devices = [d for d in self.devices if d["id"] != device_id]
        if len(self.devices) != before:
            self.save()
            return True
        return False

    def rename(self, device_id: str, name: str) -> bool:
        for d in self.devices:
            if d["id"] == device_id:
                d["name"] = name.strip()[:40] or d["name"]
                self.save()
                return True
        return False

    def link(self, device_id: str, home_id: str | None) -> bool:
        """這兩筆是同一台裝置：device_id 是網址那邊的，home_id 是家裡 IP 那邊的（None = 拆開）。畫面上合成一筆。"""
        d = next((x for x in self.devices if x["id"] == device_id), None)
        if d is None or home_id == device_id:
            return False
        if home_id is not None:
            src = next((x for x in self.devices if x["id"] == home_id), None)
            seen, cur = {device_id}, src
            while cur is not None and cur.get("from"):  # 不能繞成一圈
                if cur["id"] in seen:
                    return False
                seen.add(cur["id"])
                cur = next((x for x in self.devices if x["id"] == cur["from"]), None)
            if src is None or (cur is not None and cur["id"] in seen):
                return False
        d["from"] = home_id
        self.save()
        return True

    def set_remote(self, device_id: str, on: bool) -> bool:
        """「在外面也能用」：只有打開的裝置能從家裡以外的網路連進來。"""
        for d in self.devices:
            if d["id"] == device_id:
                d["remote"] = bool(on)
                self.save()
                return True
        return False

    def public(self, current: str | None = None) -> list[dict[str, Any]]:
        return [
            {"id": d["id"], "name": d["name"], "created": d["created"], "last_seen": d["last_seen"], "current": d["id"] == current, "mac": d.get("mac"),
             "remote": bool(d.get("remote")), "last_remote": d.get("last_remote"), "boot": self.booting(d), "push": bool(d.get("push")), "from": d.get("from")}
            for d in self.devices
        ]


def _guess_name(ua: str) -> str:
    ua = ua or ""
    for key, name in (("iPhone", "iPhone"), ("iPad", "iPad"), ("Android", "Android 手機"), ("Macintosh", "Mac"), ("Windows", "Windows 電腦"), ("Linux", "Linux 電腦")):
        if key in ua:
            return name
    return "裝置"


def main() -> None:
    """樹莓派上產生配對碼：docker exec plughub python -m plughub.auth"""
    data = Path(os.environ.get("PLUGHUB_DATA", "/data"))
    code = f"{secrets.randbelow(10**6):06d}"
    path = data / "pair_code.json"
    path.write_text(json.dumps({"hash": _hash(code), "expires": time.time() + CODE_TTL}), "utf-8")
    os.chmod(path, 0o600)
    print(f"配對碼：{code}（10 分鐘內有效，用一次就失效）", file=sys.stdout)


if __name__ == "__main__":
    main()
