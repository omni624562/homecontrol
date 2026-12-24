"""網頁推播（Web Push）：把通知送到「某一台配對過的裝置的那個瀏覽器」。

用途：手機在外面、通行金鑰失效時，把驗證碼推播回同一支手機，證明「就是當初那一台」，再讓它重新新增通行金鑰。
推播的訂閱綁在瀏覽器上（解密的金鑰在瀏覽器裡，複製不走），偷到通行證的人在別台電腦收不到。
所以訂閱只能在信任的環境做（在家、VPN，或在外面按過指紋之後）。

怎麼送：樹莓派把加密過的內容交給瀏覽器廠商的推播伺服器（Chrome → Google、Safari → Apple、Firefox → Mozilla），
它們再轉給手機。內容用訂閱裡的公鑰加密（RFC 8291），推播伺服器看不到；樹莓派用自己的金鑰簽名證明身分（VAPID，RFC 8292）。
簽名金鑰存在 data/push.json（600 權限），不會回傳給瀏覽器。

這裡自己實作加密和簽名（只用 cryptography），不另外裝套件。
"""

from __future__ import annotations

import base64
import json
import logging
import os
import struct
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.hazmat.primitives.asymmetric.utils import decode_dss_signature
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.hkdf import HKDF

_LOGGER = logging.getLogger(__name__)

# 只送到這些推播伺服器（訂閱的網址是瀏覽器給的，不能讓它指到別的地方）
HOSTS = ("fcm.googleapis.com", ".push.apple.com", "updates.push.services.mozilla.com", ".notify.windows.com")
SUBJECT = "mailto:webpush@example.com"  # VAPID 規定要有聯絡方式；不放真的信箱
TTL = 600  # 手機暫時收不到時，推播伺服器幫忙留幾秒


class PushError(Exception):
    pass


class Gone(PushError):
    """訂閱已經失效（瀏覽器取消了、清掉資料了）。"""


def b64(b: bytes) -> str:
    return base64.urlsafe_b64encode(b).rstrip(b"=").decode()


def unb64(s: str) -> bytes:
    return base64.urlsafe_b64decode(s + "=" * (-len(s) % 4))


def _point(key: ec.EllipticCurvePublicKey) -> bytes:
    return key.public_bytes(serialization.Encoding.X962, serialization.PublicFormat.UncompressedPoint)


def _hkdf(salt: bytes, ikm: bytes, info: bytes, n: int) -> bytes:
    return HKDF(algorithm=hashes.SHA256(), length=n, salt=salt, info=info).derive(ikm)


def clean(sub: Any) -> dict[str, Any]:
    """檢查瀏覽器給的訂閱：網址要是認得的推播伺服器，金鑰長度要對。"""
    try:
        endpoint = str(sub["endpoint"])
        p256dh, auth = str(sub["keys"]["p256dh"]), str(sub["keys"]["auth"])
        u = urlsplit(endpoint)
        host = (u.hostname or "").lower()
        if u.scheme != "https" or not any(host == h or (h.startswith(".") and host.endswith(h)) for h in HOSTS):
            raise PushError("不認得這個推播伺服器")
        if len(endpoint) > 1000 or len(unb64(p256dh)) != 65 or len(unb64(auth)) != 16:
            raise ValueError
    except PushError:
        raise
    except Exception as err:  # noqa: BLE001
        raise PushError("推播訂閱的資料不對") from err
    return {"endpoint": endpoint, "keys": {"p256dh": p256dh, "auth": auth}}


def encrypt(sub: dict[str, Any], data: bytes) -> bytes:
    """RFC 8291（aes128gcm）：用訂閱的公鑰加密，只有那個瀏覽器解得開。"""
    ua_pub = unb64(sub["keys"]["p256dh"])
    auth = unb64(sub["keys"]["auth"])
    mine = ec.generate_private_key(ec.SECP256R1())
    my_pub = _point(mine.public_key())
    shared = mine.exchange(ec.ECDH(), ec.EllipticCurvePublicKey.from_encoded_point(ec.SECP256R1(), ua_pub))
    ikm = _hkdf(auth, shared, b"WebPush: info\x00" + ua_pub + my_pub, 32)
    salt = os.urandom(16)
    key = _hkdf(salt, ikm, b"Content-Encoding: aes128gcm\x00", 16)
    nonce = _hkdf(salt, ikm, b"Content-Encoding: nonce\x00", 12)
    body = AESGCM(key).encrypt(nonce, data + b"\x02", None)  # 0x02 = 最後一段
    return salt + struct.pack(">IB", 4096, len(my_pub)) + my_pub + body


class Push:
    def __init__(self, data_dir: Path, clock=time.time) -> None:
        self.path = Path(data_dir) / "push.json"
        self.clock = clock
        self._key: ec.EllipticCurvePrivateKey | None = None

    def _private(self) -> ec.EllipticCurvePrivateKey:
        if self._key is None:
            try:
                pem = json.loads(self.path.read_text("utf-8"))["vapid"].encode()
                self._key = serialization.load_pem_private_key(pem, None)  # type: ignore[assignment]
            except (OSError, ValueError, KeyError, TypeError):
                self._key = ec.generate_private_key(ec.SECP256R1())
                pem = self._key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
                tmp = self.path.with_suffix(".tmp")
                tmp.write_text(json.dumps({"vapid": pem.decode()}), "utf-8")
                os.chmod(tmp, 0o600)
                tmp.replace(self.path)
        return self._key  # type: ignore[return-value]

    def public_key(self) -> str:
        """給瀏覽器訂閱用的公鑰（applicationServerKey）。"""
        return b64(_point(self._private().public_key()))

    def _vapid(self, endpoint: str) -> str:
        u = urlsplit(endpoint)
        head = b64(json.dumps({"typ": "JWT", "alg": "ES256"}, separators=(",", ":")).encode())
        claims = b64(json.dumps({"aud": f"{u.scheme}://{u.netloc}", "exp": int(self.clock()) + 12 * 3600, "sub": SUBJECT}, separators=(",", ":")).encode())
        r, s = decode_dss_signature(self._private().sign(f"{head}.{claims}".encode(), ec.ECDSA(hashes.SHA256())))
        return f"vapid t={head}.{claims}.{b64(r.to_bytes(32, 'big') + s.to_bytes(32, 'big'))}, k={self.public_key()}"

    def request(self, sub: dict[str, Any], payload: dict[str, Any], ttl: int = TTL) -> urllib.request.Request:
        sub = clean(sub)
        body = encrypt(sub, json.dumps(payload, ensure_ascii=False).encode("utf-8"))
        return urllib.request.Request(sub["endpoint"], data=body, method="POST", headers={
            "Content-Encoding": "aes128gcm", "Content-Type": "application/octet-stream", "TTL": str(ttl), "Urgency": "high",
            "Authorization": self._vapid(sub["endpoint"])})

    def send(self, sub: dict[str, Any], payload: dict[str, Any], ttl: int = TTL) -> None:
        """送一則推播（ttl：手機收不到時，推播伺服器幫忙留幾秒；會連到外面，要在背景執行緒跑）。訂閱失效丟 Gone，其他失敗丟 PushError。"""
        req = self.request(sub, payload, ttl)
        try:
            urllib.request.urlopen(req, timeout=10).read()
        except urllib.error.HTTPError as err:
            if err.code in (404, 410):
                raise Gone("這台的推播訂閱失效了，要重新打開") from None
            _LOGGER.warning("推播沒送出去：%s %s", err.code, err.read(200))
            raise PushError(f"推播伺服器不收（{err.code}）") from None
        except OSError as err:
            raise PushError("連不上推播伺服器") from err
