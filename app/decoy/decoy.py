"""誘餌：假裝成 SSH、Telnet、網頁登入／AI 工具伺服器，把攻擊者送來的東西一行一行記到 /out/events.jsonl。

- 只回固定的假畫面，不執行任何指令、不開任何檔案、不主動往外連（樹莓派防火牆也擋住這個容器往外連、連主機）。
- 每條連線最多 30 秒、同時最多 100 條，內容只記前面一小段。
- 家庭中控（plughub）每幾分鐘讀這個檔案，整理成「攻擊情報」。
"""
from __future__ import annotations

import asyncio
import hashlib
import json
import os
import time

import asyncssh

OUT = os.environ.get("DECOY_OUT", "/out")
EVENTS = os.path.join(OUT, "events.jsonl")
MAX_FILE = 50 * 1024 * 1024
MAX_CONN = 100
CONN_S = 30
SSH_BANNER = "SSH-2.0-OpenSSH_8.9p1 Ubuntu-3ubuntu0.10"
_live = 0


def clip(v: object, n: int = 200) -> str:
    s = v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v)
    return "".join(ch if ch.isprintable() else "?" for ch in s)[:n]


def log(ev: dict) -> None:
    ev = {"t": round(time.time(), 3), **ev}
    try:
        if os.path.exists(EVENTS) and os.path.getsize(EVENTS) > MAX_FILE:
            os.replace(EVENTS, EVENTS + ".1")
        with open(EVENTS, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    except OSError:
        pass


def peer(w: asyncio.StreamWriter) -> str:
    p = w.get_extra_info("peername")
    return p[0] if p else "?"


def gate(fn):
    """同時太多條就直接關；每條最多 CONN_S 秒。"""
    async def wrap(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        global _live
        if _live >= MAX_CONN:
            w.close()
            return
        _live += 1
        try:
            await asyncio.wait_for(fn(r, w), CONN_S)
        except Exception:  # noqa: BLE001
            pass
        finally:
            _live -= 1
            try:
                w.close()
            except Exception:  # noqa: BLE001
                pass
    return wrap


# ---------- Telnet ----------

async def _line(r: asyncio.StreamReader) -> str:
    raw = await r.readline()
    raw = bytes(b for b in raw if b < 0xF0)  # 去掉 Telnet 協商的位元組
    return clip(raw.strip(), 80)


@gate
async def telnet(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    ip = peer(w)
    log({"ip": ip, "svc": "telnet", "kind": "connect"})
    w.write(b"\r\nUbuntu 22.04.4 LTS\r\n")
    for _ in range(3):
        w.write(b"login: ")
        await w.drain()
        user = await _line(r)
        w.write(b"Password: ")
        await w.drain()
        pw = await _line(r)
        if not user and not pw:
            return
        log({"ip": ip, "svc": "telnet", "kind": "login", "user": user, "pass": pw})
        await asyncio.sleep(1.5)
        w.write(b"\r\nLogin incorrect\r\n")


# ---------- 網頁 ----------

LOGIN_HTML = (b"<!doctype html><html><head><title>Login</title></head><body><form method=post action=/login>"
              b"<input name=username placeholder=Username><input name=password type=password placeholder=Password>"
              b"<button>Sign in</button></form></body></html>")
INDEX_HTML = b"<!doctype html><html><head><title>Welcome</title></head><body><h1>Welcome</h1><p><a href=/login>Admin login</a></p></body></html>"


def _resp(code: str, body: bytes, ctype: str = "text/html") -> bytes:
    return (f"HTTP/1.1 {code}\r\nServer: nginx/1.18.0 (Ubuntu)\r\nContent-Type: {ctype}\r\n"
            f"Content-Length: {len(body)}\r\nConnection: close\r\n\r\n").encode() + body


@gate
async def http(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    ip = peer(w)
    try:
        head = (await r.readuntil(b"\r\n\r\n"))[:8192]
    except (asyncio.IncompleteReadError, asyncio.LimitOverrunError) as err:
        raw = getattr(err, "partial", b"") or b""
        if raw:  # 不是 HTTP（例如拿 TLS、別的協定來試）：記前面一小段
            log({"ip": ip, "svc": "http", "kind": "raw", "body": raw[:200].hex() if raw[:1] in (b"\x16", b"\x80") else clip(raw, 200)})
        return
    lines = head.decode("latin-1", "replace").split("\r\n")
    parts = lines[0].split(" ")
    method, path = (parts + ["", ""])[:2]
    hdrs = [ln.split(":", 1) for ln in lines[1:] if ":" in ln]
    names = [h[0].strip().lower() for h in hdrs]
    hv = {h[0].strip().lower(): h[1].strip() for h in hdrs}
    body = b""
    try:
        n = min(int(hv.get("content-length") or 0), 4096)
        if n:
            body = await asyncio.wait_for(r.readexactly(n), 5)
    except Exception:  # noqa: BLE001
        pass
    fp = hashlib.sha1(("|".join(names) + "|" + hv.get("user-agent", "")).encode()).hexdigest()[:8]
    log({"ip": ip, "svc": "http", "kind": "request", "method": clip(method, 10), "path": clip(path, 300),
         "ua": clip(hv.get("user-agent", ""), 200), "host": clip(hv.get("host", ""), 100), "fp": fp,
         "hdrs": names[:20], "body": clip(body, 500)})
    low = path.lower()
    if "mcp" in low or low.startswith("/sse"):
        out = _resp("401 Unauthorized", b'{"jsonrpc":"2.0","error":{"code":-32001,"message":"Unauthorized"}}', "application/json")
    elif any(k in low for k in ("login", "admin", "logon", "signin", "portal", "vpn")):
        out = _resp("200 OK", LOGIN_HTML)
    elif path in ("/", "/index.html"):
        out = _resp("200 OK", INDEX_HTML)
    else:
        out = _resp("404 Not Found", b"<html><body><h1>404 Not Found</h1></body></html>")
    w.write(out)
    await w.drain()


# ---------- SSH ----------

class SSHServer(asyncssh.SSHServer):
    def connection_made(self, conn: asyncssh.SSHServerConnection) -> None:
        self.conn = conn
        p = conn.get_extra_info("peername")
        self.ip = p[0] if p else "?"
        self.ver = ""
        log({"ip": self.ip, "svc": "ssh", "kind": "connect"})

    def begin_auth(self, username: str) -> bool:
        # 這時候才拿得到對方工具送來的版本字串（例如 SSH-2.0-Go、SSH-2.0-libssh2_1.10.0）
        self.ver = clip(self.conn.get_extra_info("client_version") or "", 100)
        log({"ip": self.ip, "svc": "ssh", "kind": "client", "user": clip(username, 80), "ver": self.ver})
        return True

    def password_auth_supported(self) -> bool:
        return True

    async def validate_password(self, username: str, password: str) -> bool:
        log({"ip": self.ip, "svc": "ssh", "kind": "login", "user": clip(username, 80), "pass": clip(password, 80), "ver": self.ver})
        await asyncio.sleep(1.5)
        return False

    def public_key_auth_supported(self) -> bool:
        return True

    def validate_public_key(self, username: str, key: asyncssh.SSHKey) -> bool:
        log({"ip": self.ip, "svc": "ssh", "kind": "pubkey", "user": clip(username, 80), "key": clip(key.get_fingerprint(), 80), "ver": self.ver})
        return False


async def main() -> None:
    os.makedirs(OUT, exist_ok=True)
    keyf = os.path.join(OUT, "ssh_host_key")
    if not os.path.exists(keyf):
        asyncssh.generate_private_key("ssh-ed25519").write_private_key(keyf)
    await asyncssh.create_server(SSHServer, "", 2222, server_host_keys=[keyf], server_version=SSH_BANNER.removeprefix("SSH-2.0-"),
                                 login_timeout=CONN_S, keepalive_interval=0)
    await asyncio.start_server(telnet, "", 2323)
    await asyncio.start_server(http, "", 8080, limit=16384)
    log({"ip": "-", "svc": "decoy", "kind": "start"})
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
