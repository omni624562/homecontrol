"""裝置金鑰：把通行證綁在「那一個瀏覽器」上，被複製到別台也沒用。

通行證（cookie）是「拿到就能用」的東西。這裡再加一層：瀏覽器自己產生一把簽名用的金鑰（P-256），
私鑰設成程式讀不出來（WebCrypto 的 non-extractable），存在瀏覽器的資料庫裡；公鑰交給伺服器記在那台裝置名下。
從外面連的時候，除了通行證還要一張 20 分鐘的「短期通行證」，只有用那把私鑰簽了伺服器出的題目才換得到。
所以就算兩張通行證都被複製走，最多用 20 分鐘，之後對方簽不出來就換不到新的。
（做法跟 Chrome 的 Device Bound Session Credentials 一樣，只是自己做，iPhone、電腦也能用。）

- 只管外面來的連線；在家（區網、VPN）不檢查，出問題回家一定進得來
- 私鑰在瀏覽器的資料裡，不是安全晶片：拿得到整支手機檔案的人還是複製得走，所以強度比通行金鑰低，是補通行金鑰的洞
  （通行金鑰驗過後 30 天內不用再按，這段時間通行證被偷的話靠這一層擋）
- 金鑰不見了（清了瀏覽器資料）：用通行金鑰按一次指紋就能換一把新的
- 題目、短期通行證都只放在記憶體：重新啟動後瀏覽器會自己重簽一次，使用者沒感覺
"""

from __future__ import annotations

import base64
import hashlib
import secrets
import time
from typing import Any

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import encode_dss_signature

COOKIE = "plughub_proof"
PROOF_TTL = 20 * 60  # 短期通行證管多久（瀏覽器開著時每 5 分鐘會自己換新）
NONCE_TTL = 60


def _unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def clean_pub(pub: Any) -> str | None:
    """瀏覽器給的公鑰（P-256 未壓縮的點，base64url）；格式不對回 None。"""
    try:
        raw = _unb64(str(pub))
        ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), raw)
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode() if len(raw) == 65 else None
    except Exception:  # noqa: BLE001
        return None


class Proofs:
    def __init__(self, clock=time.time) -> None:
        self.clock = clock
        self._nonces: dict[str, tuple[bytes, float]] = {}  # 裝置 → (題目, 到幾點)
        self._proofs: dict[str, tuple[str, float]] = {}  # 短期通行證的雜湊 → (裝置, 到幾點)

    def challenge(self, device_id: str) -> str:
        nonce = secrets.token_bytes(32)
        self._nonces[device_id] = (nonce, self.clock() + NONCE_TTL)
        return base64.urlsafe_b64encode(nonce).rstrip(b"=").decode()

    def issue(self, device_id: str) -> str:
        """發一張短期通行證（呼叫的人要先確認過：簽名對了，或剛用通行金鑰按過指紋）。"""
        now = self.clock()
        self._proofs = {h: v for h, v in self._proofs.items() if v[1] > now}
        token = secrets.token_urlsafe(32)
        self._proofs[hashlib.sha256(token.encode()).hexdigest()] = (device_id, now + PROOF_TTL)
        return token

    def prove(self, device: dict[str, Any], sig: Any) -> str | None:
        """簽名對了就發一張短期通行證；不對回 None。題目用一次就失效。"""
        nonce, until = self._nonces.pop(device["id"], (b"", 0.0))
        if not nonce or until < self.clock() or not device.get("dk"):
            return None
        try:
            raw = _unb64(str(sig))
            if len(raw) != 64:
                return None
            pub = ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), _unb64(device["dk"]))
            pub.verify(encode_dss_signature(int.from_bytes(raw[:32], "big"), int.from_bytes(raw[32:], "big")), nonce, ec.ECDSA(hashes.SHA256()))
        except (InvalidSignature, ValueError, TypeError):
            return None
        return self.issue(device["id"])

    def ok(self, token: str | None, device: dict[str, Any]) -> bool:
        if not token:
            return False
        got = self._proofs.get(hashlib.sha256(token.encode()).hexdigest())
        return bool(got) and got[0] == device["id"] and got[1] > self.clock()

    def drop(self, device_id: str) -> None:
        """這台換金鑰了（或被移除）：之前發的短期通行證都作廢。"""
        self._proofs = {h: v for h, v in self._proofs.items() if v[0] != device_id}
