"""陷阱（畫面和通知上叫「App 的誘餌」）：從外面直接敲 IP（不是用家裡網址）的訪客，送進假網站，記下他們做了什麼。真的 App 他們看不到。

- 換門：外面來、Host 不是家裡網址的 → 進陷阱；用網址來的（家人）照常到真的 App
- 假門：Fortinet VPN、路由器（LuCI）登入頁、外洩的 .env / .git/config、AI 工具連接口；記下他們打的帳號密碼
- 有記號的餌：假檔案裡的密碼每次都不一樣、記住是給了誰；之後有人拿來用（換 IP 也一樣）就知道是同一夥
- 下載陷阱：攻擊內容裡「去 X 下載」的網址只記下來，絕不去連
- 拖住：亂猜網址的回應一秒一個字慢慢給（同時最多 MAX_SLOW 條，不會拖慢樹莓派）
- 認人：用 HTTP 工具特徵（User-Agent、標頭順序）把換了 IP 的同一夥歸成一群
- 檢舉：準備好附證據的英文檢舉信，屋主自己按寄出

假網站完全不碰真的資料；外面送來的字一律截短、只當資料，不執行、不照做。
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import os
import re
import secrets
import time
from pathlib import Path
from typing import Any, AsyncIterator, Callable
from urllib.parse import parse_qsl, unquote_plus

_LOGGER = logging.getLogger(__name__)

EVENTS_MAX = 600
GROUPS_MAX = 300
CANARY_MAX = 2000
CANARY_TTL = 180 * 86400
BODY_MAX = 16_384
SAVE_GAP = 30
MAX_SLOW = 12  # 同時拖住幾條連線
SLOW_STEP = 3.0  # 每隔幾秒給一點
SLOW_STEPS = 20  # 最多拖 60 秒
CRED_KEYS = ("user", "username", "login", "account", "luci_username", "email", "name", "uid")
PASS_KEYS = ("password", "passwd", "pass", "pwd", "credential", "luci_password", "secret", "token", "key")
CANARY_PREFIX = "hp7"  # 我們發出去的假密碼都長這樣：hp7 + 16 個小寫英數

_URL = re.compile(r"(?i)\b(?:https?|ftp|tftp)://[a-z0-9.\-_:@\[\]]{3,80}(?:/[^\s'\"<>;|&`)]{0,120})?")
_FETCH_BEFORE = re.compile(r"(?i)\b(?:wget|curl|tftp|fetch)\b[^;|&]{0,40}$")
_FETCH = re.compile(r"(?i)\b(?:wget|curl|tftp|busybox\s+wget|fetch)\b[^;|&]{0,40}?\b((?:\d{1,3}\.){3}\d{1,3}(?::\d+)?(?:/[^\s;|&'\"]{0,80})?)")
_IP = re.compile(r"^\d{1,3}(?:\.\d{1,3}){3}$")
_CANARY = re.compile(rf"{CANARY_PREFIX}[a-z0-9]{{16}}")


def clean(s: Any, n: int = 120) -> str:
    """外面送來的字：只留看得懂的 ASCII、截短。"""
    return "".join(ch if 32 <= ord(ch) < 127 else "?" for ch in str(s or ""))[:n]


def host_of(header: str | None) -> str:
    h = (header or "").strip().lower()
    if h.startswith("["):
        return h.split("]")[0] + "]"
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


def wants(host_header: str | None, names: set[str]) -> bool:
    """外面的訪客要不要進陷阱：家裡網址還不知道（還沒設定在外面用）就不設陷阱，免得把家人關在外面。"""
    if not names:
        return False
    return host_of(host_header) not in names


def fingerprint(headers: list[tuple[str, str]]) -> tuple[str, str]:
    """工具特徵：User-Agent + 標頭的名稱和順序（同一支掃描程式換 IP 也一樣）。回 (8 碼代號, 看得懂的 UA)。"""
    names = [k.lower() for k, _ in headers if k.lower() not in ("host", "content-length", "cookie", "x-forwarded-for")]
    ua = next((v for k, v in headers if k.lower() == "user-agent"), "")
    accept = next((v for k, v in headers if k.lower() == "accept"), "")
    raw = "|".join([ua, accept, ",".join(names)])
    return hashlib.sha1(raw.encode("utf-8", "replace")).hexdigest()[:8], clean(ua, 100) or "（沒有說自己是誰）"


def creds_from(fields: dict[str, str]) -> list[str]:
    """表單或 JSON 裡的帳號密碼。"""
    low = {k.lower(): v for k, v in fields.items()}
    user = next((low[k] for k in CRED_KEYS if low.get(k)), "")
    pw = next((low[k] for k in PASS_KEYS if low.get(k)), "")
    return [clean(user, 40), clean(pw, 40)] if (user or pw) else []


def parse_body(body: bytes, ctype: str) -> dict[str, str]:
    text = body[:BODY_MAX].decode("utf-8", "replace")
    if "json" in ctype or text.lstrip().startswith("{"):
        try:
            d = json.loads(text)
            if isinstance(d, dict):
                return {str(k): str(v) for k, v in d.items() if isinstance(v, (str, int, float))}
        except (ValueError, RecursionError):
            pass
    try:
        return {k: v for k, v in parse_qsl(text, keep_blank_values=True)}
    except ValueError:
        return {}


def _url_host(u: str) -> str:
    h = re.sub(r"^[a-z]+://", "", u.lower()).split("/")[0]
    return h.rsplit(":", 1)[0] if h.count(":") == 1 else h


def find_urls(*texts: str, fetch_only: tuple[str, ...] = (), skip_hosts: tuple[str, ...] = ()) -> list[str]:
    """攻擊內容裡要叫我們去下載東西的位址（只記下來，不會去連）。
    fetch_only 裡的文字只認「wget／curl 叫去下載」的（例如 User-Agent：掃描程式常在裡面放自己的說明網頁，那不是病毒）。
    skip_hosts：家裡自己的位址（瀏覽器說「從哪一頁來」會帶到）不算。"""
    out: list[str] = []
    for t in (*texts, *fetch_only):
        t = unquote_plus(t or "")
        only = t in fetch_only
        for m in _URL.finditer(t):
            if not only or _FETCH_BEFORE.search(t[: m.start()]):
                out.append(m.group(0))
        for m in _FETCH.finditer(t):
            out.append(m.group(1))
    out = [u for u in out if not any(o != u and o.endswith("://" + u) for o in out)]  # 同一個位址有沒有 http:// 都抓到：留完整的
    skip = {h.lower() for h in skip_hosts if h}
    out = [u for u in out if _url_host(u) not in skip]
    seen: list[str] = []
    for u in out:
        u = clean(u, 160)
        if u not in seen:
            seen.append(u)
    return seen[:8]


def basic_auth(headers: list[tuple[str, str]]) -> str:
    """Authorization: Basic … 解開來看：拿假密碼來登入的，密碼會包在裡面。"""
    v = next((v for k, v in headers if k.lower() == "authorization"), "")
    if not v.lower().startswith("basic "):
        return ""
    try:
        return base64.b64decode(v[6:400]).decode("utf-8", "replace")
    except ValueError:
        return ""


def new_canary() -> str:
    alphabet = "abcdefghijklmnopqrstuvwxyz0123456789"
    return CANARY_PREFIX + "".join(secrets.choice(alphabet) for _ in range(16))


# ---- 假頁面（只是外表，沒有任何真的功能） ----

FORTI = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>SSL VPN</title></head><body>
<form method="post" action="/remote/logincheck"><h3>SSL-VPN Portal</h3>
<input name="username" placeholder="Username"><input name="credential" type="password" placeholder="Password">
<input type="hidden" name="realm" value=""><button>Login</button></form></body></html>"""
LUCI = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>LuCI - Login</title></head><body>
<form method="post" action="/cgi-bin/luci"><h2>Authorization Required</h2>
<input name="luci_username" value="root"><input name="luci_password" type="password"><button>Login</button></form></body></html>"""
ROUTER = """<!DOCTYPE html><html><head><meta charset="utf-8"><title>Login</title></head><body>
<form method="post" action="/login"><h2>Device Management</h2><input name="username"><input name="password" type="password">
<button>Sign in</button></form></body></html>"""


def fake_env(host: str, a: str, b: str) -> str:
    return (f"APP_ENV=production\nAPP_URL=https://{host}\nADMIN_PATH=/admin\nADMIN_USER=ops\nADMIN_PASSWORD={a}\n"
            f"DB_HOST=127.0.0.1\nDB_USER=app\nDB_PASSWORD={b}\nREDIS_URL=redis://127.0.0.1:6379/0\n")


def fake_git(host: str, a: str) -> str:
    return (f"[core]\n\trepositoryformatversion = 0\n\tbare = false\n[remote \"origin\"]\n"
            f"\turl = https://deploy:{a}@{host}/git/app.git\n\tfetch = +refs/heads/*:refs/remotes/origin/*\n")


def page_for(method: str, path: str) -> str:
    """這個網址要假裝成什麼。"""
    p = path.lower()
    if p.startswith("/remote/") or "sslvpn" in p or p.startswith("/dana-"):
        return "forti"
    if p.startswith("/cgi-bin/luci"):
        return "luci"
    if p in ("/.env", "/.env.bak", "/.env.production", "/app/.env", "/api/.env", "/backend/.env", "/admin/.env"):
        return "env"
    if p in ("/.git/config", "/.git/head"):
        return "git"
    if p.rstrip("/") in ("/mcp", "/api/mcp", "/sse", "/v1/models"):
        return "mcp"
    if p in ("/", "/login", "/login.html", "/index.html", "/admin", "/admin/", "/admin/login") or method == "POST":
        return "login"
    return "slow"


class Trap:
    def __init__(self, data_dir: Path, clock: Callable[[], float] = time.time) -> None:
        self.extra_page: Callable[[str], str | None] | None = None  # 主程式接上：攻擊者筆記裡家人開過的假頁面（網址 → 範本名稱）
        self.path = Path(data_dir) / "honeypot.json"
        self.decoy_given = Path(data_dir) / "decoy" / "given.jsonl"  # 另一個誘餌（SSH／網頁）發出去的假密碼
        self._decoy_keys: tuple[Any, dict[str, dict[str, Any]]] = (None, {})
        self.clock = clock
        self.events: list[dict[str, Any]] = []
        self.groups: dict[str, dict[str, Any]] = {}
        self.canaries: dict[str, dict[str, Any]] = {}
        self.since = round(clock())
        self._saved = 0.0
        self._slow = asyncio.Semaphore(MAX_SLOW)
        self.on_find: Callable[[str, str, str, str, str], Any] | None = None  # (種類, key, 標題, 內容, 來源 IP)：抓到餌被用、下載位址時叫它
        self.on_visit: Callable[[str, str, str], Any] | None = None  # (ip, kind, path)：讓外面連線紀錄也算到
        self.on_record: Callable[[dict[str, Any], str], Any] | None = None  # (這一筆, UA)：存成證據
        self.home_names: tuple[str, ...] = ()  # 家裡的網址（主程式接上）：出現在攻擊內容裡不算病毒位址
        try:
            d = json.loads(self.path.read_text("utf-8"))
            self.events = [e for e in d.get("events", []) if isinstance(e, dict)][-EVENTS_MAX:]
            self.groups = {k: v for k, v in (d.get("groups") or {}).items() if isinstance(v, dict)}
            self.canaries = {k: v for k, v in (d.get("canaries") or {}).items() if isinstance(v, dict)}
            self.since = int(d.get("since") or self.since)
        except (OSError, ValueError, TypeError, AttributeError):
            pass
        self.false_urls = self._reclean()

    def _reclean(self) -> list[str]:
        """以前誤記的病毒位址（家裡自己的位址、掃描程式 User-Agent 裡的說明網頁）：移到 urls_false，紀錄留著。回這次移掉的位址。"""
        moved: list[str] = []
        for e in self.events:
            ua = (self.groups.get(e.get("fp") or "") or {}).get("ua", "").lower()
            keep, bad = [], []
            for u in e.get("urls", []):
                h = _url_host(u)
                own = h == (e.get("to") or "").lower()
                in_ua = bool(h) and (h in ua or h.rsplit(".", 1)[0] in ua)
                # GET 沒有內容、網址裡也沒有：只可能是標頭帶的（以前連「從哪一頁來」、User-Agent 的說明網頁都算進去）
                from_hdr = e.get("m", "GET") in ("GET", "HEAD") and u not in (e.get("path") or "") and "wget" not in ua and "curl" not in ua
                (bad if own or in_ua or from_hdr else keep).append(u)
            if bad:
                e["urls_false"] = sorted(set(e.get("urls_false", []) + bad))
                if keep:
                    e["urls"] = keep
                else:
                    e.pop("urls", None)
                moved += bad
        if moved:
            for g in self.groups.values():
                g["urls"] = 0
            for e in self.events:
                if e.get("fp") in self.groups:
                    self.groups[e["fp"]]["urls"] += len(e.get("urls", []))
            self.save(force=True)
        return sorted(set(moved))
    def save(self, force: bool = False) -> None:
        now = self.clock()
        if not force and now - self._saved < SAVE_GAP:
            return
        self._saved = now
        try:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"since": self.since, "events": self.events, "groups": self.groups, "canaries": self.canaries}, ensure_ascii=False), "utf-8")
            os.chmod(tmp, 0o600)
            tmp.replace(self.path)
        except OSError as err:
            _LOGGER.warning("陷阱紀錄存不了：%s", err)

    # ---- 記 ----

    def _give(self, ip: str, fp: str, path: str) -> str:
        tok = new_canary()
        self.canaries[tok] = {"ip": ip, "fp": fp, "path": clean(path, 60), "t": round(self.clock())}
        now = self.clock()
        for k in [k for k, v in self.canaries.items() if now - v.get("t", 0) > CANARY_TTL]:
            del self.canaries[k]
        for k in sorted(self.canaries, key=lambda k: self.canaries[k].get("t", 0))[:-CANARY_MAX]:
            del self.canaries[k]
        return tok

    def _from_decoy(self, tok: str) -> dict[str, Any] | None:
        """這把假密碼是不是 SSH／網頁誘餌發的。檔案沒變就用上次讀的（外面的人一直送假的來，也不會每次重讀）。
        那個容器直接面對外面，寫的東西不能相信：只認普通檔案、最多讀 2 MB、每一欄都檢查。"""
        files = [f for f in (self.decoy_given.with_name("given.jsonl.1"), self.decoy_given) if f.is_file() and not f.is_symlink()]
        try:
            mark = [(f.name, f.stat().st_size, f.stat().st_mtime) for f in files]
            if mark != self._decoy_keys[0]:
                keys: dict[str, dict[str, Any]] = {}
                for f in files:
                    with open(f, "rb") as fh:
                        for ln in fh.read(2 * 1024 * 1024).splitlines():
                            try:
                                d = json.loads(ln)
                                if _CANARY.fullmatch(d["tok"]):
                                    keys[d["tok"]] = {"ip": clean(d["ip"], 45), "path": clean(d.get("path"), 60), "t": int(d["t"])}
                            except (ValueError, KeyError, TypeError, OverflowError):
                                continue
                self._decoy_keys = (mark, keys)
        except OSError:
            return None
        return self._decoy_keys[1].get(tok)

    def record(self, ip: str, method: str, path: str, query: str, headers: list[tuple[str, str]], body: bytes, ctype: str, page: str,
               to: str | None = None) -> dict[str, Any]:
        """記一次來訪；回這次的紀錄（含抓到的帳密、下載位址、被用的餌）。"""
        now = round(self.clock())
        fp, ua = fingerprint(headers)
        fields = {**dict(parse_qsl(query, keep_blank_values=True)), **parse_body(body, ctype)} if (body or query) else {}
        cred = creds_from(fields)
        hdr_text = " ".join(v for k, v in headers if k.lower() not in ("host",))
        # 「從哪一頁來」（Referer、Origin）是瀏覽器自己帶的；User-Agent 只認 wget／curl 那種
        plain_hdr = " ".join(v for k, v in headers if k.lower() not in ("host", "referer", "origin", "user-agent"))
        ua_hdr = " ".join(v for k, v in headers if k.lower() == "user-agent")
        body_text = body[:BODY_MAX].decode("utf-8", "replace")
        urls = find_urls(path, query, body_text, plain_hdr, fetch_only=(ua_hdr,), skip_hosts=(to or "", *self.home_names))
        used = sorted({m for m in _CANARY.findall(" ".join([body_text if method == "POST" else "", basic_auth(headers)]))})
        # 網址、Referer 裡的不算：把假密碼放進連結，騙別人的瀏覽器或網址檢查程式來開，就能賴給無辜的人
        hits = [{"tok": t, **got} for t in used if (got := self.canaries.get(t) or self._from_decoy(t))]
        e: dict[str, Any] = {"t": now, "ip": ip, "m": clean(method, 8), "path": clean(path + (f"?{query}" if query else ""), 160), "fp": fp, "page": page}
        if to and _IP.match(to):
            e["to"] = to
        if cred:
            e["cred"] = cred
        if urls:
            e["urls"] = urls
        if hits:
            e["canary"] = [{"from": h["ip"], "given": h["t"], "path": h["path"], "fp": h.get("fp")} for h in hits]
        self.events.append(e)
        del self.events[:-EVENTS_MAX]

        g = self.groups.get(fp)
        if g is None:
            g = self.groups[fp] = {"ua": ua, "first": now, "ips": [], "n": 0, "paths": [], "cred": 0, "urls": 0, "link": []}
        g["n"] += 1
        g["last"] = now
        if ip not in g["ips"]:
            g["ips"] = (g["ips"] + [ip])[-30:]
            g["nips"] = g.get("nips", len(g["ips"]) - 1) + 1
        p = clean(path, 60)
        if p not in g["paths"] and len(g["paths"]) < 8:
            g["paths"].append(p)
        g["cred"] += bool(cred)
        g["urls"] += len(urls)
        for h in hits:  # 拿了餌的那一群和用餌的這一群，是同一夥
            if h.get("fp") and h["fp"] != fp and h["fp"] not in g["link"]:
                g["link"].append(h["fp"])
                if h["fp"] in self.groups and fp not in self.groups[h["fp"]].setdefault("link", []):
                    self.groups[h["fp"]]["link"].append(fp)
        if len(self.groups) > GROUPS_MAX:
            for k in sorted(self.groups, key=lambda k: self.groups[k].get("last", 0))[: len(self.groups) - GROUPS_MAX]:
                del self.groups[k]

        if self.on_record:
            try:
                self.on_record(e, ua)
            except Exception:  # noqa: BLE001
                _LOGGER.exception("陷阱紀錄存成證據失敗")
        if self.on_visit:
            kind = "canary" if hits else "cred" if cred else "trap"
            self.on_visit(ip, kind, path)
        if self.on_find:
            for h in hits:
                self.on_find("canary", h["tok"], "有人拿誘餌裡的假密碼回來用",
                             f"{ip} 用了 {time.strftime('%m/%d %H:%M', time.localtime(h['t']))} 給 {h['ip']} 的假密碼（{h['path']}），很可能是同一夥人" +
                             ("，而且換了 IP" if h["ip"] != ip else ""), ip)
            for u in urls:
                self.on_find("payload", u, "抓到攻擊者放病毒的位址", f"{ip} 叫我們去下載 {u}（沒有去連，只記下來，可以拿去檢舉）", ip)
        self.save(force=bool(cred or urls or hits))
        return e

    # ---- 回應 ----

    async def respond(self, request: Any) -> Any:
        """處理一次陷阱來訪（FastAPI Request → Response）。"""
        from starlette.responses import HTMLResponse, JSONResponse, PlainTextResponse, Response, StreamingResponse  # noqa: PLC0415

        ip = request.client.host if request.client else "?"
        body = b""
        if request.method in ("POST", "PUT", "PATCH"):
            async for chunk in request.stream():
                body += chunk
                if len(body) >= BODY_MAX:
                    break
        path, method = request.url.path, request.method
        page = (self.extra_page(path) if self.extra_page and method == "GET" else None) or page_for(method, path)  # 家人開過的假頁面（攻擊者筆記建議的）優先
        host = clean(host_of(request.headers.get("host")), 60) or "localhost"
        e = self.record(ip, method, path, request.url.query, [(k.decode("latin-1"), v.decode("latin-1")) for k, v in request.scope.get("headers", [])],
                        body, request.headers.get("content-type", ""), page, host)
        hdr = {"Server": "nginx", "Cache-Control": "no-store"}
        if page == "forti":
            if method == "POST":
                return PlainTextResponse("ret=0,redir=/remote/login?&err=sslvpn_login_permission_denied", headers=hdr)
            return HTMLResponse(FORTI, headers=hdr)
        if page == "luci":
            return HTMLResponse(LUCI, status_code=403 if method == "POST" else 200, headers=hdr)
        if page == "env":
            return PlainTextResponse(fake_env(host, self._give(ip, e["fp"], path), self._give(ip, e["fp"], path)), headers=hdr)
        if page == "git":
            return PlainTextResponse(fake_git(host, self._give(ip, e["fp"], path)), headers=hdr)
        if page == "mcp":
            return JSONResponse({"jsonrpc": "2.0", "error": {"code": -32001, "message": "Unauthorized"}}, status_code=401, headers=hdr)
        if page == "login":
            if method == "POST":
                return HTMLResponse(ROUTER.replace("<button>", "<p>Invalid username or password</p><button>"), status_code=401, headers=hdr)
            return HTMLResponse(ROUTER, headers=hdr)
        if self._slow.locked():
            return Response(status_code=404, headers=hdr)
        return StreamingResponse(self._drip(), status_code=200, media_type="text/html", headers=hdr)

    async def _drip(self) -> AsyncIterator[bytes]:
        """一點一點給，讓掃描程式卡在這裡（最多 60 秒；同時最多 MAX_SLOW 條）。"""
        async with self._slow:
            yield b"<!DOCTYPE html><html><head><title>Loading</title></head><body>"
            for _ in range(SLOW_STEPS):
                await asyncio.sleep(SLOW_STEP)
                yield b" "
            yield b"</body></html>"

    # ---- 給畫面 ----

    def status(self, info: Callable[[str], dict[str, Any] | None], tag: Callable[[dict[str, Any] | None], str]) -> dict[str, Any]:
        now = self.clock()
        week = [e for e in self.events if now - e["t"] < 7 * 86400]
        creds: dict[str, int] = {}
        for e in week:
            if e.get("cred"):
                k = " / ".join(e["cred"])
                creds[k] = creds.get(k, 0) + 1
        urls: dict[str, dict[str, Any]] = {}
        for e in self.events:
            for u in e.get("urls", []):
                x = urls.setdefault(u, {"url": u, "n": 0, "ips": []})
                x["n"] += 1
                x["last"] = e["t"]
                if e["ip"] not in x["ips"] and len(x["ips"]) < 5:
                    x["ips"].append(e["ip"])
        groups = []
        for fp, g in sorted(self.groups.items(), key=lambda kv: -kv[1].get("last", 0)):
            if now - g.get("last", 0) > 30 * 86400:
                continue
            orgs = [o for o in dict.fromkeys((info(ip) or {}).get("org") for ip in g["ips"]) if o][:3]
            tags = {tag(info(ip)) for ip in g["ips"] if info(ip)}
            groups.append({"fp": fp, "ua": g["ua"], "n": g["n"], "nips": g.get("nips", len(g["ips"])), "ips": g["ips"][-5:], "first": g["first"], "last": g.get("last"),
                           "paths": g["paths"], "cred": g["cred"], "urls": g["urls"], "link": g.get("link", []), "orgs": orgs,
                           "research": bool(tags) and tags == {"research"}})
        canary = [{"t": e["t"], "ip": e["ip"], **c} for e in self.events for c in e.get("canary", [])]
        return {"since": self.since, "week": len(week), "ips": len({e["ip"] for e in week}), "given": len(self.canaries),
                "creds": sorted(([k, v] for k, v in creds.items()), key=lambda kv: -kv[1])[:12],
                "urls": sorted(urls.values(), key=lambda x: -x.get("last", 0))[:10],
                "canary": canary[-10:][::-1], "groups": groups[:20],
                "recent": [{k: v for k, v in e.items()} for e in self.events[-15:][::-1]]}

    def report(self, ip: str, info: dict[str, Any] | None) -> dict[str, Any]:
        """給這個來源網路業者的英文檢舉信（屋主自己寄）。附這個 IP 在陷阱裡做的事，時間用 UTC。"""
        rows = [e for e in self.events if e["ip"] == ip][-30:]
        if not rows:
            raise KeyError(ip)
        lines = []
        for e in rows:
            t = time.strftime("%Y-%m-%d %H:%M:%S UTC", time.gmtime(e["t"]))
            extra = []
            if e.get("cred"):
                extra.append("tried login credentials")
            if e.get("urls"):
                extra.append("payload URL(s): " + ", ".join(e["urls"]))
            if e.get("canary"):
                extra.append("re-used decoy credentials planted earlier")
            lines.append(f"{t}  {e['m']} {e['path']}" + (f"  [{'; '.join(extra)}]" if extra else ""))
        tos = [e["to"] for e in rows if e.get("to")]
        our_ip = max(set(tos), key=tos.count) if tos else None
        target = f" against {our_ip}" if our_ip else ""
        body = (f"Hello,\n\nThe IP address {ip}, which belongs to your network, made unsolicited intrusion attempts{target} "
                f"(a home network). Log excerpt from our server (times in UTC):\n\n" + "\n".join(lines) +
                "\n\nThis looks like an automated exploit or credential-stuffing attempt, possibly from a compromised host. "
                "Please investigate and take appropriate action.\n\nThank you.\n")
        return {"to": (info or {}).get("abuse"), "subject": f"Abuse report: intrusion attempts from {ip}", "body": body, "n": len(rows)}
