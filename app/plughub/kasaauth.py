"""新款 Kasa／Tapo 插座的帳號密碼。

比較新的插座（EP25 硬體 2.6、Tapo 全系列，還有一些更新過韌體的舊款）在區網裡也要用
TP-Link 帳號密碼登入才肯聽話；舊款不用。帳號密碼只存在樹莓派上（data/kasa_auth.json），
密碼加密後才寫進去（secretbox.py），不會回傳給瀏覽器，也只會送給家裡的插座、不送到 TP-Link 的伺服器。
"""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from .secretbox import SecretBox


class KasaAuth:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "kasa_auth.json"
        self.box = SecretBox(data_dir / "secret.key")
        self.need: dict[str, str] = {}  # 要帳號密碼才連得上的插座：IP → 型號（或名稱）

    def _load(self) -> dict[str, Any]:
        try:
            return json.loads(self.path.read_text("utf-8"))
        except Exception:  # noqa: BLE001
            return {}

    def credentials(self):
        """給 python-kasa 用的帳密；沒設定（或解不開）→ None。"""
        d = self._load()
        pw = self.box.open(d.get("password") or "") if d.get("username") else None
        if not pw:
            return None
        from kasa import Credentials  # noqa: PLC0415

        return Credentials(d["username"], pw)

    def set(self, username: str, password: str) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"username": username, "password": self.box.seal(password)}), "utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)
        self.need.clear()

    def clear(self) -> None:
        self.path.unlink(missing_ok=True)

    def status(self) -> dict[str, Any]:
        """給前端：有沒有設定、帳號（遮起來）、哪些插座在等帳密。密碼不回傳。"""
        d = self._load()
        user = d.get("username") or ""
        name, _, dom = user.partition("@")
        masked = (name[:2] + "…" + ("@" + dom if dom else "")) if user else ""
        ok = bool(user) and self.box.open(d.get("password") or "") is not None
        return {"set": ok, "username": masked, "broken": bool(user) and not ok,
                "need": [{"host": h, "model": m} for h, m in sorted(self.need.items())]}
