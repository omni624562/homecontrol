"""誘餌：假裝成 SSH、Telnet、網頁登入／AI 工具伺服器，把攻擊者送來的東西一行一行記到 /out/events.jsonl。

- 只回固定的假畫面，不執行任何指令、不開任何檔案、不主動往外連（樹莓派防火牆也擋住這個容器往外連、連主機）。
- 同一個 IP 試到第 3 次密碼就「登入成功」，進到假的指令畫面（fake.py：純文字對文字，什麼都不執行），記下他打的指令和下載網址。
  一次最多 5 分鐘（90 秒沒打字就切斷）、60 個指令；同時最多 8 個；同一個 IP 一天最多 10 次。轉送連線（拿來當跳板）、傳檔案一律拒絕。
- /mcp 是假的 AI 工具伺服器：看攻擊者會叫 AI 工具做什麼。
- 假檔案（.env、.git/config、維護手冊）裡的密碼每個來源一把、記在 given.jsonl：之後在哪裡被拿來用，都知道是給了誰。
  只看有沒有人用，不拿它去連任何人。
- 每條連線最多 30 秒（假的指令畫面 5 分半）、同時最多 100 條，內容只記前面一小段。
- 家庭中控（plughub）每幾分鐘讀這個檔案，整理成「攻擊情報」。
"""
from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import os
import re
import resource
import secrets
import time

import asyncssh

import fake

OUT = os.environ.get("DECOY_OUT", "/out")
EVENTS = os.path.join(OUT, "events.jsonl")
MAX_FILE = 50 * 1024 * 1024
GIVEN = os.path.join(OUT, "given.jsonl")  # 發出去的假密碼：家庭中控（plughub/honeypot.py）也會查，才認得出有人拿到真的入口去用
MAX_GIVEN = 5000  # 最多記幾個來源
CANARY = re.compile(r"hp7[a-z0-9]{16}")  # 跟 App 的誘餌（plughub/honeypot.py）發的長得一樣
MAX_CONN = 100
MAX_MEM = 192 * 1024 * 1024  # 樹莓派的核心不理 Docker 的 mem_limit，自己限制（超過就 MemoryError，那條連線斷掉）
CONN_S = 30
SHELL_S = 300  # 人和 AI agent 會看回應、想一下：太短就看不到他們的樣子
SHELL_IDLE = 90  # 這麼久沒打字就切斷
SHELL_CMDS = 60
SHELL_LIVE = 8
SHELL_DAY = 10  # 同一個 IP 一天幾次
IP_CONN = 12  # 同一個 IP 同時幾條：一個來源不能把位子全占走
IP_EVENTS = 4000  # 同一個 IP 一小時最多記幾筆：灌爆紀錄會把別人真的動作擠掉
TRY_OK = 3  # 第幾次密碼就放進來
SSH_BANNER = "SSH-2.0-OpenSSH_8.9p1 Ubuntu-3ubuntu0.10"
_live = 0


def clip(v: object, n: int = 200) -> str:
    s = v.decode("utf-8", "replace") if isinstance(v, bytes) else str(v)
    return "".join(ch if ch.isprintable() else "?" for ch in s)[:n]


_count: dict[str, int] = {}
_hour = 0


def enough(ip: str) -> bool:
    """這個來源這一小時記太多了。"""
    global _hour
    h = int(time.time() // 3600)
    if h != _hour or len(_count) > 50000:
        _hour = h
        _count.clear()
    _count[ip] = _count.get(ip, 0) + 1
    return _count[ip] > IP_EVENTS


def log(ev: dict) -> None:
    if enough(str(ev.get("ip"))):
        return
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


_given: dict[str, str] = {}  # 來源 → 給它的那一把
_issued: set[str] = set()  # 真的發過的（包含上一份檔案裡的）：自己編一個長得像的不算


def new_mark() -> None:
    """假檔案裡放密碼的記號每次啟動都換：原始碼看得到固定的記號，打 echo 記號就會露餡。"""
    new = f"@@{secrets.token_hex(8)}@@"
    for k in ("ENV", "RUNBOOK", "GIT"):
        setattr(fake, k, getattr(fake, k).replace(fake.KEY, new))
    for k, v in fake.FILES.items():
        fake.FILES[k] = v.replace(fake.KEY, new)
    fake.KEY = new


def load_given() -> None:
    for path in (GIVEN + ".1", GIVEN):
        try:
            with open(path, encoding="utf-8") as f:
                for ln in f:
                    try:
                        d = json.loads(ln)
                        if CANARY.fullmatch(d["tok"]):
                            _issued.add(d["tok"])
                            if path == GIVEN and len(_given) < MAX_GIVEN:
                                _given[str(d["ip"])] = d["tok"]
                    except (ValueError, KeyError, TypeError):
                        continue
        except OSError:
            pass


def fill(ip: str, svc: str, text: str, path: str) -> str:
    """把假檔案裡密碼的位置換成這個來源專用的一把；第一次給的時候記下來。"""
    if fake.KEY not in text:
        return text
    tok = _given.get(ip)
    if tok is None:
        tok = "hp7" + "".join(secrets.choice("abcdefghijklmnopqrstuvwxyz0123456789") for _ in range(16))
        if len(_given) >= MAX_GIVEN:  # 太多了：從頭來過（舊的那份留著當 .1，還查得到）
            _given.clear()
            try:
                os.replace(GIVEN, GIVEN + ".1")
            except OSError:
                pass
        _given[ip] = tok
        _issued.add(tok)
        try:
            with open(GIVEN, "a", encoding="utf-8") as f:
                f.write(json.dumps({"t": round(time.time()), "ip": ip, "path": clip(path, 60), "tok": tok}) + "\n")
        except OSError:
            pass
        log({"ip": ip, "svc": svc, "kind": "bait", "body": tok})
    return text.replace(fake.KEY, tok)


def used(ip: str, svc: str, where: str, *texts: str) -> bool:
    """送來的東西裡有沒有我們發過的假密碼；有就記一筆（where：用在哪裡）。"""
    toks = sorted({t for x in texts for t in CANARY.findall(x) if t in _issued})[:3]
    for t in toks:
        log({"ip": ip, "svc": svc, "kind": "canary", "method": where, "body": t})
    return bool(toks)


def basic(v: str) -> str:
    """Authorization: Basic … 解開來看（假密碼會包在裡面）。"""
    try:
        return base64.b64decode(v.split(" ", 1)[1][:400], validate=False).decode("utf-8", "replace") if v.lower().startswith("basic ") else ""
    except (ValueError, IndexError):
        return ""


_tries: dict[str, int] = {}
_sess: dict[tuple[str, int], int] = {}
_shells = 0


def let_in(ip: str, ours: bool = False) -> bool:
    """這次密碼要不要假裝正確。ours：用的是我們發出去的假密碼，第一次就對。"""
    if len(_tries) > 20000:
        _tries.clear()
    _tries[ip] = _tries.get(ip, 0) + 1
    day = int(time.time() // 86400)
    for k in [k for k in _sess if k[1] != day]:
        del _sess[k]
    if (_tries[ip] < TRY_OK and not ours) or _shells >= SHELL_LIVE or _sess.get((ip, day), 0) >= SHELL_DAY or len(_sess) > 20000:
        return False
    _tries[ip] = 0
    _sess[(ip, day)] = _sess.get((ip, day), 0) + 1
    return True


def log_cmd(ip: str, svc: str, line: str, ver: str = "") -> None:
    log({"ip": ip, "svc": svc, "kind": "cmd", "body": clip(line, fake.MAX_CMD), "ver": ver, "urls": [clip(u, 300) for u in fake.urls(line)]})
    used(ip, svc, "指令", line[:4096])


async def run_shell(ip: str, svc: str, read, write, ver: str = "", echo_nl: str = "\n") -> None:
    """假的指令畫面：read() 回一行（None＝斷線），write(文字) 送出去。"""
    global _shells
    _shells += 1
    try:
        write(f"Welcome to Ubuntu 22.04.4 LTS (GNU/Linux 5.15.0-107-generic x86_64){echo_nl}{echo_nl}root@{fake.HOST}:~# ")
        async with asyncio.timeout(SHELL_S):
            for _ in range(SHELL_CMDS):
                line = await asyncio.wait_for(read(), SHELL_IDLE)
                if line is None:
                    return
                if line.strip():
                    log_cmd(ip, svc, line, ver)
                    if line.strip() in ("exit", "logout", "quit"):
                        return
                    await asyncio.sleep(0.2)
                    out = fill(ip, svc, fake.shell_raw(line), "/var/www/.env")
                    if out:
                        write(out.replace("\n", echo_nl))
                write(f"root@{fake.HOST}:~# ")
    except TimeoutError:
        pass
    finally:
        _shells -= 1


_by_ip: dict[str, int] = {}


def left(ip: str) -> None:
    n = _by_ip.get(ip, 0) - 1
    if n > 0:
        _by_ip[ip] = n
    else:
        _by_ip.pop(ip, None)


def gate(fn, limit: int = CONN_S):
    """同時太多條就直接關；每條最多 limit 秒。"""
    async def wrap(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
        global _live
        ip = peer(w)
        if _live >= MAX_CONN or _by_ip.get(ip, 0) >= IP_CONN:
            w.close()
            return
        _live += 1
        _by_ip[ip] = _by_ip.get(ip, 0) + 1
        try:
            await asyncio.wait_for(fn(r, w), limit)
        except Exception:  # noqa: BLE001
            pass
        finally:
            _live -= 1
            left(ip)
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


async def telnet(r: asyncio.StreamReader, w: asyncio.StreamWriter) -> None:
    ip = peer(w)
    log({"ip": ip, "svc": "telnet", "kind": "connect"})
    w.write(b"\r\nUbuntu 22.04.4 LTS\r\n")
    for _ in range(TRY_OK):
        w.write(b"login: ")
        await w.drain()
        user = await asyncio.wait_for(_line(r), CONN_S)
        w.write(b"Password: ")
        await w.drain()
        pw = await asyncio.wait_for(_line(r), CONN_S)
        if not user and not pw:
            return
        log({"ip": ip, "svc": "telnet", "kind": "login", "user": user, "pass": pw})
        ours = used(ip, "telnet", "Telnet 密碼", user, pw)
        await asyncio.sleep(1.5)
        if user and "HTTP/" not in user and let_in(ip, ours):
            log({"ip": ip, "svc": "telnet", "kind": "shell", "user": user, "pass": pw})
            w.write(b"\r\n")

            async def read() -> str | None:
                await w.drain()
                raw = await r.readline()
                return bytes(b for b in raw if b < 0xF0).decode("utf-8", "replace").strip("\r\n\0") if raw else None
            await run_shell(ip, "telnet", read, lambda s: w.write(s.encode()), echo_nl="\r\n")
            return
        w.write(b"\r\nLogin incorrect\r\n")


# ---------- 網頁 ----------

LOGIN_HTML = (b"<!doctype html><html><head><title>Login</title></head><body><form method=post action=/login>"
              b"<input name=username placeholder=Username><input name=password type=password placeholder=Password>"
              b"<button>Sign in</button></form></body></html>")
INDEX_HTML = b"<!doctype html><html><head><title>Welcome</title></head><body><h1>Welcome</h1><p><a href=/login>Admin login</a></p><!-- staff notes: /internal/notes.txt --></body></html>"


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
    # 只看送出來的內容和登入用的標頭。網址裡的不算：把假密碼放進連結，騙別人的瀏覽器、網址檢查程式來開，就能賴給無辜的人
    used(ip, "http", "網頁", body.decode("utf-8", "replace") if method == "POST" else "", basic(hv.get("authorization", "")))
    low = path.lower()
    page = fake.web(path) if method in ("GET", "HEAD") else None
    if page is not None:
        out = _resp("200 OK", fill(ip, "http", page, path).encode(), "text/plain")
        if method == "HEAD":
            out = out.split(b"\r\n\r\n", 1)[0] + b"\r\n\r\n"
    elif ("mcp" in low or low.startswith("/sse")) and method == "POST":
        ans, notes = fake.mcp(body)
        for what, text in notes:
            log({"ip": ip, "svc": "mcp", "kind": "mcp", "method": clip(what, 80), "body": clip(text, fake.MAX_CMD), "fp": fp,
                 "ua": clip(hv.get("user-agent", ""), 200), "urls": [clip(u, 300) for u in fake.urls(text)]})
        out = _resp("202 Accepted", b"") if ans is None else _resp("200 OK", fill(ip, "mcp", json.dumps(ans), "/var/www/.env").encode(), "application/json")
    elif "mcp" in low or low.startswith("/sse"):
        out = _resp("405 Method Not Allowed", b'{"jsonrpc":"2.0","id":null,"error":{"code":-32000,"message":"Method not allowed. Use POST."}}', "application/json")
    elif any(k in low for k in ("login", "admin", "logon", "signin", "portal", "vpn")):
        out = _resp("200 OK", LOGIN_HTML)
    elif path in ("/", "/index.html"):
        out = _resp("200 OK", INDEX_HTML)
    else:
        out = _resp("404 Not Found", b"<html><body><h1>404 Not Found</h1></body></html>")
    w.write(out)
    await w.drain()


# ---------- SSH ----------

_ssh_live = 0


class SSHServer(asyncssh.SSHServer):
    def connection_made(self, conn: asyncssh.SSHServerConnection) -> None:
        global _ssh_live
        _ssh_live += 1
        self.conn = conn
        # 不管在做什麼，時間到就切斷
        self.timer = asyncio.get_running_loop().call_later(CONN_S + SHELL_S, conn.abort)
        p = conn.get_extra_info("peername")
        self.ip = p[0] if p else "?"
        _by_ip[self.ip] = _by_ip.get(self.ip, 0) + 1
        if _ssh_live > MAX_CONN or _by_ip[self.ip] > IP_CONN:
            asyncio.get_running_loop().call_soon(conn.abort)
        self.ver = ""
        log({"ip": self.ip, "svc": "ssh", "kind": "connect"})

    def connection_lost(self, exc: Exception | None) -> None:
        global _ssh_live
        _ssh_live -= 1
        left(self.ip)
        self.timer.cancel()

    def connection_requested(self, dest_host: str, dest_port: int, orig_host: str, orig_port: int) -> bool:
        """想拿這裡當跳板連到別的地方：記下目的地，一律拒絕。"""
        log({"ip": self.ip, "svc": "ssh", "kind": "relay", "body": clip(f"{dest_host}:{dest_port}", 200), "ver": self.ver})
        return False

    def server_requested(self, listen_host: str, listen_port: int) -> bool:
        return False

    def begin_auth(self, username: str) -> bool:
        # 這時候才拿得到對方工具送來的版本字串（例如 SSH-2.0-Go、SSH-2.0-libssh2_1.10.0）
        self.ver = clip(self.conn.get_extra_info("client_version") or "", 100)
        log({"ip": self.ip, "svc": "ssh", "kind": "client", "user": clip(username, 80), "ver": self.ver})
        return True

    def password_auth_supported(self) -> bool:
        return True

    async def validate_password(self, username: str, password: str) -> bool:
        log({"ip": self.ip, "svc": "ssh", "kind": "login", "user": clip(username, 80), "pass": clip(password, 80), "ver": self.ver})
        ours = used(self.ip, "ssh", "SSH 密碼", username[:200], password[:200])
        await asyncio.sleep(1.5)
        if not let_in(self.ip, ours):
            return False
        log({"ip": self.ip, "svc": "ssh", "kind": "shell", "user": clip(username, 80), "pass": clip(password, 80), "ver": self.ver})
        return True

    def public_key_auth_supported(self) -> bool:
        return True

    def validate_public_key(self, username: str, key: asyncssh.SSHKey) -> bool:
        log({"ip": self.ip, "svc": "ssh", "kind": "pubkey", "user": clip(username, 80), "key": clip(key.get_fingerprint(), 80), "ver": self.ver})
        return False


async def ssh_session(p: asyncssh.SSHServerProcess) -> None:
    peername = p.get_extra_info("peername")
    ip = peername[0] if peername else "?"
    ver = clip(p.get_extra_info("client_version") or "", 100)
    try:
        if p.subsystem:
            return
        if p.command is not None:  # ssh 主機 "指令"
            log_cmd(ip, "ssh", p.command, ver)
            p.stdout.write(fill(ip, "ssh", fake.shell_raw(p.command), "/var/www/.env"))
            return

        async def read() -> str | None:
            while True:
                try:
                    return (await p.stdin.readline()).rstrip("\r\n") if not p.stdin.at_eof() else None
                except asyncssh.TerminalSizeChanged:
                    continue
        await run_shell(ip, "ssh", read, p.stdout.write, ver)
    except Exception:  # noqa: BLE001
        pass
    finally:
        p.exit(0)


async def main() -> None:
    resource.setrlimit(resource.RLIMIT_DATA, (MAX_MEM, MAX_MEM))
    os.makedirs(OUT, exist_ok=True)
    new_mark()
    load_given()
    keyf = os.path.join(OUT, "ssh_host_key")
    if not os.path.exists(keyf):
        asyncssh.generate_private_key("ssh-ed25519").write_private_key(keyf)
    await asyncssh.create_server(SSHServer, "", 2222, server_host_keys=[keyf], server_version=SSH_BANNER.removeprefix("SSH-2.0-"),
                                 login_timeout=CONN_S, keepalive_interval=0, process_factory=ssh_session, sftp_factory=None, allow_scp=False,
                                 agent_forwarding=False, x11_forwarding=False)
    await asyncio.start_server(gate(telnet, CONN_S + SHELL_S), "", 2323)
    await asyncio.start_server(http, "", 8080, limit=16384)
    log({"ip": "-", "svc": "decoy", "kind": "start"})
    await asyncio.Event().wait()


if __name__ == "__main__":
    asyncio.run(main())
