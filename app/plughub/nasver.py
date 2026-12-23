"""讀 Synology NAS 的 DSM 版本（要登入），拿來比對漏洞是不是真的會中。

- 帳號密碼只存在樹莓派的 secrets.json（跟 API 金鑰同一個檔，只有擁有者讀得到），畫面和 API 不會回傳密碼
- 每次：登入 → 讀版本 → 登出。只連家裡內網的 NAS；密碼用 POST 送，不放在網址裡
- NAS 多半用自己簽的憑證，所以不驗證憑證（只在家裡內網）
- 建議用一個權限最小、不開兩步驟驗證的帳號
"""
from __future__ import annotations

import ipaddress
import json
import re
import ssl
import urllib.parse
import urllib.request
from typing import Any

Ver = tuple[int, int, int, int, int]  # 主版本.次版本.修訂-組建-更新，例如 7.2.2-72806-3
_VER = re.compile(r"(\d+)\.(\d+)(?:\.(\d+))?-(\d{4,6})(?:(?:-| Update )(\d+))?", re.I)
_BEFORE = re.compile(r"\bbefore\b(.*?)(?:\ballows?\b|\bcould\b|\bmay\b|$)", re.I | re.S)
ERRORS = {400: "帳號或密碼不對", 401: "帳號停用了", 402: "這個帳號沒有權限", 403: "這個帳號開了兩步驟驗證，請換一個沒開的帳號", 404: "兩步驟驗證失敗",
          406: "這個帳號被要求開兩步驟驗證", 407: "NAS 把樹莓派的 IP 擋掉了（登入失敗太多次）", 408: "密碼過期了", 409: "密碼過期了", 410: "要先改密碼"}


def clean_url(url: str) -> str:
    """NAS 管理頁的網址：只收家裡內網的 IP（不讓它連到外面去）。"""
    u = urllib.parse.urlsplit(url.strip() if "://" in url else "https://" + url.strip())
    if u.scheme not in ("http", "https") or not u.hostname:
        raise ValueError("網址要像 https://10.0.2.42:5001")
    try:
        ip = ipaddress.ip_address(u.hostname)
    except ValueError:
        raise ValueError("請用 NAS 在家裡的 IP（例如 10.0.2.42），不要用網址名稱") from None
    if not ip.is_private or ip.is_loopback:
        raise ValueError("只能填家裡內網的 IP")
    return f"{u.scheme}://{u.hostname}" + (f":{u.port}" if u.port else "")


def parse_ver(text: str) -> Ver | None:
    m = _VER.search(text or "")
    return (int(m[1]), int(m[2]), int(m[3] or 0), int(m[4]), int(m[5] or 0)) if m else None


def ver_text(v: Ver) -> str:
    return f"{v[0]}.{v[1]}" + (f".{v[2]}" if v[2] else "") + f"-{v[3]}" + (f"-{v[4]}" if v[4] else "")


def affected(desc: str, ver: Ver) -> bool | None:
    """漏洞說明（「… before 7.2.1-69057-12, 7.2.2-72806-9 and 7.4-90075 allows …」）對這個版本：True 會中、False 已經補好、None 看不出來。"""
    m = _BEFORE.search(desc or "")
    fixes = [parse_ver(x.group(0)) for x in _VER.finditer(m[1])] if m else []
    fixes = [f for f in fixes if f]
    if not fixes:
        return None
    if ver[0] < min(f[0] for f in fixes):
        return None  # 整個大版本都沒提到（例如 DSM 6）：不知道有沒有影響
    same = [f for f in fixes if f[:3] == ver[:3]]
    if same:  # 同一個分支有修補版：比組建和更新
        return ver[3:] < max(same)[3:]
    return ver < max(fixes)  # 這個分支沒列：比全部修補版都新才算補好


def _call(url: str, path: str, params: dict[str, str], timeout: float = 15) -> dict[str, Any]:
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    req = urllib.request.Request(f"{url}/webapi/{path}", data=urllib.parse.urlencode(params).encode(), headers={"User-Agent": "home-hub"})
    with urllib.request.urlopen(req, timeout=timeout, context=ctx) as resp:  # noqa: S310（clean_url 只放行內網 http/https）
        return json.loads(resp.read())


def dsm_info(url: str, user: str, password: str) -> dict[str, Any]:
    """登入 → 讀版本 → 登出。→ {"model", "version", "ver"}；失敗丟 RuntimeError（白話）。"""
    try:
        got = _call(url, "auth.cgi", {"api": "SYNO.API.Auth", "version": "6", "method": "login", "account": user, "passwd": password, "session": "homehub", "format": "sid"})
    except Exception as err:  # noqa: BLE001
        raise RuntimeError(f"連不上 NAS：{str(err)[:120]}") from err
    if not got.get("success"):
        code = (got.get("error") or {}).get("code")
        raise RuntimeError(ERRORS.get(code, f"登入失敗（代碼 {code}）"))
    sid = (got.get("data") or {}).get("sid") or ""
    try:
        info = _call(url, "entry.cgi", {"api": "SYNO.DSM.Info", "version": "2", "method": "getinfo", "_sid": sid})
        if not info.get("success"):
            raise RuntimeError(f"這個帳號讀不到版本（代碼 {(info.get('error') or {}).get('code')}）")
        d = info.get("data") or {}
        ver = parse_ver(str(d.get("version_string") or ""))
        if not ver:
            raise RuntimeError("看不懂 NAS 回的版本")
        return {"model": str(d.get("model") or "NAS")[:40], "version": ver_text(ver), "ver": list(ver)}
    finally:
        try:
            _call(url, "auth.cgi", {"api": "SYNO.API.Auth", "version": "6", "method": "logout", "session": "homehub", "_sid": sid}, timeout=8)
        except Exception:  # noqa: BLE001, S110
            pass
