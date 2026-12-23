"""家裡的誘餌：假裝成一台 NAS。只聽、只記錄誰來碰、碰哪個埠、有沒有想登入。

- 不執行任何東西、不存檔案、不主動連線（entry.sh 的規則也擋住）
- 密碼一律不記，只記「有沒有輸入」：家人可能不小心打了真的密碼
- 記到 /out/events.jsonl；/out/alive 每分鐘更新一次（資安中心看它知道還活著）
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import time
from urllib.parse import parse_qs

import asyncssh

OUT = os.environ.get("LURE_OUT", "/out")
EVENTS = os.path.join(OUT, "events.jsonl")
MAX_FILE = 20 * 1024 * 1024
MAX_CONN = 60
CONN_S = 20
QUIET_S = 10  # 同一個來源、同一個埠這麼久內只記一次連線
WEB = (80, 5000)
SILENT = (21, 23, 139, 443, 445, 548, 873, 2049, 3306, 5001, 5432, 8080)  # 只接起來、記第一段、不回話
_live = 0
_last: dict[tuple[str, int], float] = {}


def clip(v: object, n: int = 80) -> str:
    s = v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v)
    return "".join(ch if ch.isprintable() else "?" for ch in s)[:n]


def mac_of(ip: str) -> str | None:
    """跟它講過話的裝置：這個容器自己的 ARP 表。"""
    try:
        with open("/proc/net/arp", encoding="ascii") as f:
            for ln in f:
                p = ln.split()
                if p and p[0] == ip and p[3] != "00:00:00:00:00:00":
                    return p[3].upper()
    except OSError:
        pass
    return None


def log(ip: str, port: int, kind: str, **kw: object) -> None:
    now = time.time()
    if kind == "connect":
        if now - _last.get((ip, port), 0) < QUIET_S:
            return
        if len(_last) > 5000:
            _last.clear()
        _last[(ip, port)] = now
    ev = {"t": round(now, 2), "ip": ip, "mac": mac_of(ip), "port": port, "kind": kind, **kw}
    try:
        if os.path.exists(EVENTS) and os.path.getsize(EVENTS) > MAX_FILE:
            os.replace(EVENTS, EVENTS + ".1")
        with open(EVENTS, "a", encoding="utf-8") as f:
            f.write(json.dumps(ev, ensure_ascii=False) + "\n")
    except OSError:
        pass


def what(raw: bytes) -> str:
    """對方第一句話像什麼。"""
    if raw[:1] == b"\x16":
        return "TLS"
    if raw[4:8] in (b"\xffSMB", b"\xfeSMB"):
        return "SMB1" if raw[4:5] == b"\xff" else "SMB2"
    if re.match(rb"(GET|POST|HEAD|OPTIONS|PUT) ", raw):
        return "HTTP " + clip(raw.split(b"\r\n")[0], 60)
    return clip(raw, 40) if raw else ""


LOGIN = b"""<!doctype html><html lang="zh-Hant"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width"><title>NAS-BACKUP</title>
<style>body{font-family:sans-serif;background:#e9edf2;display:grid;place-items:center;min-height:100vh;margin:0}form{background:#fff;padding:32px;border-radius:8px;width:280px}
input,button{width:100%;box-sizing:border-box;padding:10px;margin-top:12px;font-size:16px}</style></head><body><form method="post" action="/login"><h2>NAS-BACKUP</h2>
<input name="user" placeholder="\xe5\xb8\xb3\xe8\x99\x9f" autocomplete="off"><input name="pw" type="password" placeholder="\xe5\xaf\x86\xe7\xa2\xbc" autocomplete="off"><button>\xe7\x99\xbb\xe5\x85\xa5</button></form></body></html>"""


async def web(ip: str, port: int, r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    head = (await r.readuntil(b"\r\n\r\n"))[:8192]
    line = head.split(b"\r\n")[0].decode("latin-1")
    method, _, rest = line.partition(" ")
    path = rest.split(" ")[0]
    m = re.search(rb"\r\ncontent-length:\s*(\d{1,6})", head, re.I)
    body = await asyncio.wait_for(r.readexactly(min(int(m.group(1)), 4096)), 5) if m else b""
    ua = re.search(rb"\r\nuser-agent:\s*([^\r]*)", head, re.I)
    if method == "POST":
        f = parse_qs(body.decode("utf-8", "replace"))
        log(ip, port, "login", user=clip((f.get("user") or [""])[0]), pw=bool((f.get("pw") or [""])[0]), ua=clip(ua.group(1) if ua else "", 150))
        await asyncio.sleep(1)
    else:
        log(ip, port, "web", path=clip(path.split("?")[0], 120), ua=clip(ua.group(1) if ua else "", 150))
    page = LOGIN if path.split("?")[0] in ("/", "/login", "/index.html") else b"<h1>404 Not Found</h1>"
    code = "200 OK" if page is LOGIN else "404 Not Found"
    w.write(f"HTTP/1.1 {code}\r\nServer: nginx\r\nContent-Type: text/html; charset=utf-8\r\nContent-Length: {len(page)}\r\nCache-Control: no-store\r\nConnection: close\r\n\r\n".encode() + page)
    await w.drain()


def handler(port: int):
    async def run(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        global _live
        p = w.get_extra_info("peername")
        ip = p[0] if p else "?"
        log(ip, port, "connect")
        if _live >= MAX_CONN:
            w.close()
            return
        _live += 1
        try:
            async with asyncio.timeout(CONN_S):
                if port in WEB:
                    await web(ip, port, r, w)
                else:
                    said = what(await r.read(256))
                    if said:
                        log(ip, port, "hello", said=said)
        except Exception:  # noqa: BLE001
            pass
        finally:
            _live -= 1
            w.close()
    return run


class SSH(asyncssh.SSHServer):
    ip = "?"

    def connection_made(self, conn: asyncssh.SSHServerConnection) -> None:
        self.conn = conn
        p = conn.get_extra_info("peername")
        self.ip = p[0] if p else "?"
        log(self.ip, 22, "connect")

    def begin_auth(self, username: str) -> bool:
        return True

    def password_auth_supported(self) -> bool:
        return True

    async def validate_password(self, username: str, password: str) -> bool:
        log(self.ip, 22, "login", user=clip(username), pw=bool(password), ua=clip(self.conn.get_extra_info("client_version") or "", 100))
        await asyncio.sleep(1.5)
        return False


async def main() -> None:
    os.umask(0o022)
    keyf = os.path.join(OUT, "ssh_host_key")
    if not os.path.exists(keyf):
        asyncssh.generate_private_key("ssh-ed25519").write_private_key(keyf)
    await asyncssh.create_server(SSH, "", 22, server_host_keys=[keyf], server_version="OpenSSH_8.2", login_timeout=CONN_S, agent_forwarding=False, allow_scp=False)
    for port in (*WEB, *SILENT):
        await asyncio.start_server(handler(port), "", port, limit=16384)
    while True:
        with open(os.path.join(OUT, "alive"), "w", encoding="ascii") as f:
            f.write(str(int(time.time())))
        await asyncio.sleep(60)


if __name__ == "__main__":
    asyncio.run(main())
