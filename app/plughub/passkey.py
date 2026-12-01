"""通行金鑰（FIDO2 / WebAuthn）：從外面連進來時，除了通行證（cookie）還要按一次指紋。

為什麼：cookie 是「拿到就能用」的東西，被偷了對方就是你。通行金鑰的私鑰鎖在手機的安全晶片裡拿不出來，
每次驗證都要本人按指紋（或臉、螢幕鎖），伺服器只收到一個簽名。

- 只有外面來的連線要驗；在家（區網、VPN）照舊
- 通行金鑰綁在網址（路由器的 DDNS 名稱）上，不能綁 IP：要用那個網址開的頁面才能登記、驗證
- 驗過之後這台裝置在一段時間內（1 小時～30 天，預設 30 天）不用再按；驗證成功時通行證順便換新，
  之前被偷的通行證當場失效
- 這裡只存公鑰、名稱和使用時間（data/passkeys.json），都不是秘密
- 預設關閉；至少登記一把才能打開，最後一把移除時自動關掉（不會把自己鎖在外面）
"""

from __future__ import annotations

import json
import os
import secrets
import time
from pathlib import Path
from typing import Any

HOURS = (1, 24, 168, 720)  # 驗一次管多久：1 小時、1 天、7 天、30 天
CHALLENGE_TTL = 5 * 60
MAX_KEYS = 12


class PasskeyError(ValueError):
    pass


def _lib():
    import webauthn
    from webauthn.helpers import base64url_to_bytes, bytes_to_base64url, structs

    return webauthn, structs, bytes_to_base64url, base64url_to_bytes


class Passkeys:
    def __init__(self, data_dir: Path, clock=time.time) -> None:
        self.path = Path(data_dir) / "passkeys.json"
        self.clock = clock
        self.on = False
        self.hours = 720
        self.keys: list[dict[str, Any]] = []
        self._challenges: dict[tuple[str, str], tuple[bytes, float]] = {}  # (做什麼, 哪台裝置) → (挑戰, 到幾點)
        try:
            d = json.loads(self.path.read_text("utf-8"))
            self.keys = [k for k in d.get("keys", []) if k.get("id") and k.get("pub")]
            self.hours = d.get("hours") if d.get("hours") in HOURS else 720
            self.on = bool(d.get("on")) and bool(self.keys)
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        try:
            _lib()
            self.ok = True
        except ImportError:  # 沒裝 webauthn 套件
            self.ok = False

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"on": self.on, "hours": self.hours, "keys": self.keys}, ensure_ascii=False, indent=1), "utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    # ---- 設定 ----

    def public(self) -> dict[str, Any]:
        return {"on": self.on, "hours": self.hours, "choices": list(HOURS), "supported": self.ok,
                "keys": [{"id": k["id"], "name": k["name"], "created": k["created"], "last_used": k.get("last_used")} for k in self.keys]}

    def set(self, on: bool | None = None, hours: int | None = None) -> None:
        if hours is not None:
            if hours not in HOURS:
                raise PasskeyError("多久再驗一次只能選 1 小時、1 天、7 天、30 天")
            self.hours = hours
        if on is not None:
            if on and not self.keys:
                raise PasskeyError("要先登記至少一把通行金鑰，才能打開")
            self.on = bool(on)
        self.save()

    def remove(self, key_id: str) -> bool:
        before = len(self.keys)
        self.keys = [k for k in self.keys if k["id"] != key_id]
        if len(self.keys) == before:
            return False
        if not self.keys:
            self.on = False  # 沒有金鑰了還開著，在外面就永遠進不來
        self.save()
        return True

    # ---- 這台裝置驗過了沒 ----

    def required(self) -> bool:
        return self.on and bool(self.keys)

    def left(self, device: dict[str, Any] | None) -> int:
        """這台裝置的驗證還剩幾秒（0 = 要重驗）。"""
        if not device or not device.get("pk_at"):
            return 0
        return max(0, round(device["pk_at"] + self.hours * 3600 - self.clock()))

    def fresh(self, device: dict[str, Any] | None) -> bool:
        return not self.required() or self.left(device) > 0

    # ---- 挑戰 ----

    def _challenge(self, what: str, who: str) -> bytes:
        now = self.clock()
        for k, (_, until) in list(self._challenges.items()):
            if until < now:
                del self._challenges[k]
        c = secrets.token_bytes(32)
        self._challenges[(what, who)] = (c, now + CHALLENGE_TTL)
        return c

    def _take(self, what: str, who: str) -> bytes:
        c, until = self._challenges.pop((what, who), (b"", 0.0))
        if not c or until < self.clock():
            raise PasskeyError("等太久了，再按一次")
        return c

    # ---- 登記 ----

    def register_options(self, who: str, rp_id: str) -> dict[str, Any]:
        if len(self.keys) >= MAX_KEYS:
            raise PasskeyError(f"最多登記 {MAX_KEYS} 把，先移除不用的")
        webauthn, st, _b64, unb64 = _lib()
        opts = webauthn.generate_registration_options(
            rp_id=rp_id, rp_name="家庭中控", user_id=b"homecontrol", user_name="家庭中控", user_display_name="家庭中控",
            challenge=self._challenge("reg", who),
            exclude_credentials=[st.PublicKeyCredentialDescriptor(id=unb64(k["id"])) for k in self.keys],
            authenticator_selection=st.AuthenticatorSelectionCriteria(
                resident_key=st.ResidentKeyRequirement.PREFERRED, user_verification=st.UserVerificationRequirement.REQUIRED),
            timeout=CHALLENGE_TTL * 1000)
        return json.loads(webauthn.options_to_json(opts))

    def register(self, who: str, rp_id: str, origin: str, credential: dict[str, Any], name: str = "") -> dict[str, Any]:
        webauthn, _st, b64, _unb64 = _lib()
        challenge = self._take("reg", who)
        try:
            v = webauthn.verify_registration_response(credential=credential, expected_challenge=challenge, expected_rp_id=rp_id,
                                                      expected_origin=origin, require_user_verification=True)
        except Exception as err:  # noqa: BLE001  套件丟的例外種類很多，對使用者都是「沒成功」
            raise PasskeyError("通行金鑰沒有登記成功，再試一次") from err
        kid = b64(v.credential_id)
        if any(k["id"] == kid for k in self.keys):
            raise PasskeyError("這把已經登記過了")
        key = {"id": kid, "pub": b64(v.credential_public_key), "count": v.sign_count,
               "name": (name or "").strip()[:40] or "通行金鑰", "created": round(self.clock()), "last_used": None}
        self.keys.append(key)
        self.save()
        return key

    # ---- 驗證 ----

    def auth_options(self, who: str, rp_id: str) -> dict[str, Any]:
        if not self.keys:
            raise PasskeyError("還沒登記通行金鑰")
        webauthn, st, _b64, unb64 = _lib()
        opts = webauthn.generate_authentication_options(
            rp_id=rp_id, challenge=self._challenge("auth", who),
            allow_credentials=[st.PublicKeyCredentialDescriptor(id=unb64(k["id"])) for k in self.keys],
            user_verification=st.UserVerificationRequirement.REQUIRED, timeout=CHALLENGE_TTL * 1000)
        return json.loads(webauthn.options_to_json(opts))

    def verify(self, who: str, rp_id: str, origin: str, credential: dict[str, Any]) -> dict[str, Any]:
        """簽名對了就回傳那把金鑰；不對丟 PasskeyError。"""
        webauthn, _st, _b64, unb64 = _lib()
        challenge = self._take("auth", who)
        key = next((k for k in self.keys if k["id"] == str(credential.get("id") or "")), None)
        if key is None:
            raise PasskeyError("這把通行金鑰沒有登記過")
        try:
            v = webauthn.verify_authentication_response(
                credential=credential, expected_challenge=challenge, expected_rp_id=rp_id, expected_origin=origin,
                credential_public_key=unb64(key["pub"]), credential_current_sign_count=key.get("count", 0), require_user_verification=True)
        except Exception as err:  # noqa: BLE001
            raise PasskeyError("通行金鑰驗證沒有過，再試一次") from err
        key["count"] = v.new_sign_count
        key["last_used"] = round(self.clock())
        self.save()
        return key
