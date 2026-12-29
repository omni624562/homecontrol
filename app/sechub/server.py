"""資安中心的網站：HTTPS 8444（家裡、VPN）和本機的 8101（家庭中控代轉、健康檢查）。

誰能用：家庭中控認得的裝置（同一個主機名稱、不同埠，瀏覽器會帶同一張通行證；問家庭中控對不對）。
家庭中控停了：最近 24 小時內確認過的裝置照樣能看。外面的來源一律不給。
"""
from __future__ import annotations

import asyncio
import contextlib
import hashlib
import hmac
import ipaddress
import logging
import os
import ssl
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

import uvicorn
from fastapi import Body, FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from plughub import intel as intelmod

from .bridge import HEADER, Bridge, BridgeError
from .core import Core, import_old
from .machines import MAX_BODY

_LOGGER = logging.getLogger(__name__)
COOKIE = "plughub_token"  # 跟家庭中控同一張（plughub/auth.py）
CHECK_KEEP = 60
CHECK_OFFLINE = 86400
CHECK_WAIT = 1.0  # 認得的裝置：家庭中控一秒沒回就先照上次的（24 小時內）
CHECK_DOWN = 30  # 剛剛才沒回：這段時間不用每個請求都再等一次
CSP = ("default-src 'self'; img-src 'self' data: https://tile.openstreetmap.org; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; "
       "frame-ancestors 'none'; base-uri 'none'; form-action 'self'")


def inside(host: str | None) -> bool:
    """家裡、VPN、本機（不是網際網路上的位址）。"""
    try:
        ip = ipaddress.ip_address((host or "").split("%")[0])
    except ValueError:
        return False
    ip = getattr(ip, "ipv4_mapped", None) or ip
    return not ip.is_global


def host_ok(header: str, names: set[str]) -> bool:
    """網址列上是家裡的 IP 或認得的名稱。別的網域名稱指到這裡（DNS rebinding）不給。"""
    h = urlsplit(f"//{header}").hostname or ""
    if h in names or h == "localhost" or h.endswith(".local"):
        return True
    return inside(h)


class Gate:
    """這個來源是不是家庭中控認得的裝置。"""

    def __init__(self, bridge: Bridge) -> None:
        self.bridge = bridge
        self.seen: dict[str, tuple[float, dict[str, Any]]] = {}
        self.down = 0.0

    def check(self, ip: str, token: str | None, now: float | None = None) -> dict[str, Any] | None:
        now = now or time.time()
        k = hashlib.sha256(f"{ip}|{token or ''}".encode()).hexdigest()
        old = self.seen.get(k)
        if old and now - old[0] < CHECK_KEEP:
            return old[1]
        known = bool(old) and now - old[0] < CHECK_OFFLINE  # type: ignore[index]
        if known and 0 <= now - self.down < CHECK_DOWN:
            return old[1]  # type: ignore[index]
        try:
            d = self.bridge.call("POST", "check", {"ip": ip, "token": token}, timeout=CHECK_WAIT if known else 5)
        except BridgeError as err:
            if err.status == 0:
                self.down = now
            return old[1] if err.status == 0 and known else None  # type: ignore[index]
        self.down = 0.0
        if not d.get("ok"):
            self.seen.pop(k, None)
            return None
        self.seen = {x: v for x, v in self.seen.items() if now - v[0] < CHECK_OFFLINE}
        self.seen[k] = (now, d)
        return d


class Assets(StaticFiles):
    """網頁的程式和樣式：檔名裡有內容的雜湊，內容變了檔名就變，所以可以叫瀏覽器留一年、不用每次來問。"""

    async def get_response(self, path: str, scope: Any) -> Response:
        resp = await super().get_response(path, scope)
        if resp.status_code == 200:
            resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp


def create_app(core: Core, web: Path | None = None, start: bool = True) -> FastAPI:
    gate = Gate(core.bridge)
    tasks: list[asyncio.Task[Any]] = []

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        # 預設只有 8 個執行緒：幾個慢的查詢同時跑就要排隊
        asyncio.get_running_loop().set_default_executor(ThreadPoolExecutor(24, thread_name_prefix="work"))
        if start:
            tasks.append(asyncio.create_task(core.loop()))
        yield
        for t in tasks:
            t.cancel()

    app = FastAPI(title="資安中心", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(GZipMiddleware, minimum_size=1024)  # 程式和統計都是文字，壓起來剩三分之一：從 VPN、手機開差很多
    app.state.gate = gate

    @app.middleware("http")
    async def guard(request: Request, call_next):
        ip, path = request.client.host if request.client else None, request.url.path
        names = {str(n).lower() for n in core.ctx.get("names") or []}
        key = core.bridge.key
        bridged = bool(key) and ip in ("127.0.0.1", "::1") and hmac.compare_digest(request.headers.get(HEADER, "").encode(), key.encode())
        request.state.bridged = bridged
        request.state.device = None
        agent = request.method == "POST" and path in ("/api/agent/hello", "/api/agent/report")  # 家裡的電腦回報：沒有通行證，看簽名（machines.py）
        if agent and not inside(ip):
            return JSONResponse({"detail": "只在家裡或連 VPN 時能用"}, status_code=403)
        if agent and int(request.headers.get("content-length") if (request.headers.get("content-length") or "").isdigit() else 1 << 30) > 2 * MAX_BODY:
            return JSONResponse({"detail": "太大了"}, status_code=413)
        if not bridged and not agent and path != "/api/health":
            if not inside(ip):
                return JSONResponse({"detail": "只在家裡或連 VPN 時能用"}, status_code=403)
            if not host_ok(request.headers.get("host", ""), names):
                return JSONResponse({"detail": "網址不對"}, status_code=421)
            if request.method not in ("GET", "HEAD", "OPTIONS"):
                origin = request.headers.get("origin")
                if not origin or urlsplit(origin).netloc != request.headers.get("host", ""):  # 別的網站（包括同一台的其他埠）不能借通行證按東西
                    return JSONResponse({"detail": "不接受其他網站的請求"}, status_code=403)
            if path.startswith("/api/"):
                request.state.device = await asyncio.to_thread(gate.check, ip or "", request.cookies.get(COOKIE))
                if not request.state.device and path != "/api/auth":
                    return JSONResponse({"detail": "先在家庭中控登入", "unpaired": True}, status_code=401)
        response = await call_next(request)
        if request.method not in ("GET", "HEAD", "OPTIONS") and response.status_code < 400 and path != "/api/agent/hello":
            core._stale()  # 按了什麼、電腦回報了什麼：事件和總覽馬上重新整理（每個按鈕都算，不用一個一個記得）
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault("Content-Security-Policy", CSP)
        if path.startswith("/api/"):
            response.headers.setdefault("Cache-Control", "no-store")
        return response

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"ok": True}

    @app.get("/api/auth")
    def auth(request: Request) -> dict[str, Any]:
        d = request.state.device
        return {"paired": bool(d), "device": {"name": d.get("name")} if d else None, "app_port": 8443}

    @app.get("/api/overview")
    async def overview() -> dict[str, Any]:
        return await asyncio.to_thread(core.overview)

    # ---- 攻擊情報 ----
    def _days(days: int) -> int:
        return max(1, min(90, int(days)))

    @app.get("/api/intel")
    async def intel_get(days: int = 7) -> dict[str, Any]:
        """最近幾天（1～90）的整理、週報、AbuseIPDB 狀態。"""
        st, now = await asyncio.to_thread(lambda: (core.stats(_days(days)), core.intel.status()))
        return {**now, "stats": st, "days": _days(days), "abuse_on": bool(core.abuse_key())}

    @app.get("/api/intel/map")
    async def intel_map(days: int = 7) -> dict[str, Any]:
        return await asyncio.to_thread(core.map, _days(days))

    @app.post("/api/intel/analyze")
    async def intel_analyze(days: int = 7) -> dict[str, Any]:
        """現在請 Claude 看新出現的東西（不用等 3 小時）。"""
        try:
            await core.analyze(time.time())
        except Exception as err:  # noqa: BLE001
            raise HTTPException(409, f"分析沒做成：{err}") from err
        return await intel_get(days)

    @app.post("/api/intel/report")
    async def intel_report(days: int = 7) -> dict[str, Any]:
        try:
            await core.report(time.time())
        except Exception as err:  # noqa: BLE001
            raise HTTPException(409, f"週報沒寫成：{err}") from err
        return await intel_get(days)

    @app.put("/api/intel/abuseipdb")
    async def intel_abuse(body: dict = Body(...)) -> dict[str, Any]:
        """{"key"}：設定 AbuseIPDB 金鑰（空的＝關掉）。先試一次能不能用。"""
        key = str(body.get("key") or "").strip()
        if key:
            try:
                await asyncio.to_thread(intelmod._abuse_get, key, "check", {"ipAddress": "127.0.0.1", "maxAgeInDays": "1"})
            except Exception as err:  # noqa: BLE001
                raise HTTPException(400, f"AbuseIPDB 不接受這把金鑰：{err}") from err
        core.set_abuse_key(key)
        return await intel_get()

    # ---- 自動防禦（路由器）----
    @app.get("/api/routerfw")
    def fw_get() -> dict[str, Any]:
        return core.fw_status()

    @app.post("/api/routerfw/push")
    async def fw_push() -> dict[str, Any]:
        await core.fw_push()
        return core.fw_status()

    @app.post("/api/routerfw/block")
    async def fw_block(body: dict = Body(...)) -> dict[str, Any]:
        """自己指定要封的 IP 或網段：{"net", "why"}。不會到期。"""
        if not core.router:
            raise HTTPException(409, "還沒設定路由器")
        try:
            await core.block(str(body.get("net") or ""), str(body.get("why") or ""))
        except ValueError as err:
            raise HTTPException(400, str(err)) from err
        return core.fw_status()

    def _ip(body: dict[str, Any]) -> str:
        try:
            return str(ipaddress.IPv4Address(str(body.get("ip") or "")))
        except ValueError as err:
            raise HTTPException(400, "要給一個 IP") from err

    @app.post("/api/routerfw/allow")
    async def fw_allow(body: dict = Body(...)) -> dict[str, Any]:
        """「不要封」：正常的位址被公開清單誤列。之後任何清單都不再封它：{"ip"}。{"ip", "on": false} 是收回這句話。"""
        await core.allow(_ip(body), body.get("on") is not False)
        return core.fw_status()

    @app.post("/api/routerfw/unblock")
    async def fw_unblock(body: dict = Body(...)) -> dict[str, Any]:
        """解除 Claude 自動封鎖的來源 {"ip"}（之後也不再封），或自己封的網段 {"net"}。"""
        if body.get("net"):
            if not await core.unblock_net(str(body["net"])):
                raise HTTPException(404, "這段不在自己封鎖的名單裡")
            return core.fw_status()
        ip = str(body.get("ip") or "")
        if ip not in core.fw.s["ai_block"]:
            raise HTTPException(404, "這個 IP 不在自動封鎖的名單裡")
        await core.allow(ip)
        try:  # 家庭中控的安全巡查紀錄上標「已解除」
            await asyncio.to_thread(core.bridge.call, "POST", "unblocked", {"ip": ip})
        except BridgeError as err:
            _LOGGER.info("家庭中控還不知道解除了 %s：%s", ip, err)
        return core.fw_status()

    # ---- 家裡的誘餌、證據保險箱 ----
    @app.get("/api/inside")
    def inside_get() -> dict[str, Any]:
        return core.inside.status()

    @app.post("/api/inside/quiet")
    def inside_quiet(body: dict = Body(...)) -> dict[str, Any]:
        """「這是正常的」：這台只碰一下不再通知（想登入還是會）。{"who", "on"}"""
        if not core.inside.set_quiet(str(body.get("who") or ""), bool(body.get("on", True))):
            raise HTTPException(404, "找不到這台")
        core.note("家裡的誘餌：這台是正常的" if body.get("on", True) else "家裡的誘餌：恢復通知", who=str(body.get("who"))[:40])
        return core.inside.status()

    @app.get("/api/habits")
    def habits_get() -> dict[str, Any]:
        return core.habits.status(core.ctx.get("devs") or [])

    @app.post("/api/habits/ok")
    def habits_ok(body: dict = Body(...)) -> dict[str, Any]:
        """這一筆是正常的：{"id"}。"""
        if not core.habits.ack(str(body.get("id") or "")):
            raise HTTPException(404, "找不到這一筆")
        return habits_get()

    @app.post("/api/habits/watch")
    def habits_watch(body: dict = Body(...)) -> dict[str, Any]:
        """要不要看這台：{"mac", "on"}。不看的時候，學到的也刪掉。"""
        mac = str(body.get("mac") or "").upper()
        if mac not in {d["mac"] for d in core.ctx.get("devs") or []}:
            raise HTTPException(404, "找不到這台")
        core.habits.watch(mac, bool(body.get("on")))
        return habits_get()

    @app.get("/api/stories")
    async def stories() -> dict[str, Any]:
        """串起來的事件：誰、試了什麼、被什麼擋下、要不要處理。"""
        try:
            got = await asyncio.to_thread(core.stories)  # 背景每分鐘重讀一次（Core.warm）；在這裡結案、回答之後會馬上重算
        except (BridgeError, ValueError) as err:
            raise HTTPException(503, f"現在串不起來：{err}") from err
        # 要看的全部給；不用處理的，外面來的和家裡的各自有上限（以前合在一起只給前 80 件，外面的一多，家裡的就整批被擠掉）
        rest = [m for m in got if not m["open"]]
        show = [m for m in got if m["open"]] + [m for m in rest if m["side"] == "out"][:60] + [m for m in rest if m["side"] == "in"][:40]
        return {"stories": [{k: v for k, v in m.items() if k != "all_ips"} for m in show], "days": 14}

    @app.get("/api/analysis")
    async def analysis(days: int = 14) -> dict[str, Any]:
        """攻擊分析：外面的來源做到哪一步、用了哪些手法、想做什麼。沒給天數就是 14 天（跟「事件」同一段時間）；
        攻擊情報頁會給 1、7、30，整頁的數字都算同一段。"""
        try:
            return await asyncio.to_thread(core.attack_summary, time.time(), max(1, min(30, int(days))))
        except (BridgeError, ValueError) as err:
            raise HTTPException(503, f"現在分析不了：{err}") from err

    @app.get("/api/entity")
    async def entity(ip: str | None = None, dev: str | None = None) -> dict[str, Any]:
        """一個 IP 或一台裝置的所有資料放在一起（畫面上點 IP、裝置名稱就是看這個）。"""
        try:
            if ip:
                try:
                    a = ipaddress.ip_address(ip.strip()[:45])
                except ValueError as err:
                    raise HTTPException(400, "要給一個 IP") from err
                if not a.is_global:
                    raise HTTPException(400, "這是家裡的位址，請點裝置的名字")
                got = await asyncio.to_thread(core.entity_ip, str(a), time.time())
                if got is None:
                    raise HTTPException(400, "這是家人用過的位址（或家裡自己的對外 IP），不會當成外面的來源來看")
                return got
            got = await asyncio.to_thread(core.entity_dev, str(dev or "")[:60], time.time())
        except (BridgeError, ValueError) as err:
            raise HTTPException(503, f"現在讀不到：{err}") from err
        if not got:
            raise HTTPException(404, "找不到這台裝置")
        return got

    @app.post("/api/stories/close")
    async def stories_close(body: dict = Body(...)) -> dict[str, Any]:
        """處理好了：{"key", "on"}。之後又有新的動作會再打開。"""
        key = str(body.get("key") or "")[:120]
        try:
            m = next((m for m in await asyncio.to_thread(core.stories) if m["key"] == key), None)
        except (BridgeError, ValueError) as err:
            raise HTTPException(503, f"現在串不起來：{err}") from err
        if not m:
            raise HTTPException(404, "找不到這一件，重新整理再試")
        await asyncio.to_thread(core.close_story, m, bool(body.get("on", True)), time.time())
        await core.anote("事件處理好了" if body.get("on", True) else "事件重新打開", key=key)
        return await stories()

    # ---- 電腦和 Jetson ----
    @app.post("/api/agent/hello")
    def agent_hello(body: dict = Body(...)) -> dict[str, str]:
        got = core.machines.hello(str(body.get("id") or ""), str(body.get("nonce") or ""), time.time())
        if not got:
            raise HTTPException(401, "不認得這台")
        return got

    @app.post("/api/agent/report")
    def agent_report(request: Request, body: dict = Body(...)) -> dict[str, bool]:
        got = core.machines.report(*(str(body.get(k) or "") for k in ("id", "once", "sig", "body")), time.time())
        if not got:
            raise HTTPException(401, "簽名不對，或這份已經送過了")
        core.machine_events(*got)
        core.machines.came_from(str(body["id"]), request.client.host if request.client else "", core.ctx.get("devs") or [], core.ctx.get("ips") or {})
        core.machine_check(str(body["id"]), time.time())
        return {"ok": True}

    @app.get("/api/machines")
    def machines_get() -> dict[str, Any]:
        return {"machines": core.machines.status(time.time())}

    @app.post("/api/machines/add")
    def machines_add(request: Request, body: dict = Body(...)) -> dict[str, Any]:
        """加一台：{"name", "os"} → 要在那台執行的程式（裡面有它自己的密碼，只給這一次）。"""
        host = urlsplit(f"//{request.headers.get('host', '')}").netloc
        try:
            got = core.machines.add(str(body.get("name") or ""), str(body.get("os") or ""), [f"https://{host}"], time.time())
        except ValueError as err:
            raise HTTPException(400, str(err)) from err
        core.note("加了電腦", name=str(body.get("name"))[:30])
        return {**got, **machines_get()}

    @app.post("/api/machines/rename")
    def machines_rename(body: dict = Body(...)) -> dict[str, Any]:
        """改名：{"id", "name"}。那台電腦上不用重裝。"""
        try:
            got = core.machines.rename(str(body.get("id") or ""), str(body.get("name") or ""))
        except ValueError as err:
            raise HTTPException(400, str(err)) from err
        if not got:
            raise HTTPException(404, "找不到這台")
        core.note("電腦改名", name=got[1], old=got[0])
        return machines_get()

    @app.post("/api/machines/remove")
    def machines_remove(body: dict = Body(...)) -> dict[str, Any]:
        name = core.machines.remove(str(body.get("id") or ""))
        if not name:
            raise HTTPException(404, "找不到這台")
        core.note("拿掉電腦", name=name)
        return machines_get()

    @app.post("/api/machines/recheck")
    def machines_recheck(body: dict = Body(...)) -> dict[str, Any]:
        """弄好了，再看一次：從樹莓派重新連連看。不是埠的項目要等那台下次回報。"""
        i = str(body.get("id") or "")
        if i not in core.machines.s["m"]:
            raise HTTPException(404, "找不到這台")
        if not core.machine_check(i, time.time(), force=True):
            raise HTTPException(409, "那台電腦沒有回應，可能睡著了。打開它再按一次")
        return machines_get()

    @app.post("/api/machines/keep")
    def machines_keep(body: dict = Body(...)) -> dict[str, Any]:
        """健檢的這一項我要用，不要再提：{"id", "item", "on"}。"""
        if not core.machines.keep(str(body.get("id") or ""), str(body.get("item") or ""), bool(body.get("on", True)), time.time()):
            raise HTTPException(404, "找不到這一項")
        return machines_get()

    @app.post("/api/machines/ok")
    def machines_ok(body: dict = Body(...)) -> dict[str, Any]:
        if not core.machines.ack(str(body.get("id") or ""), str(body.get("event") or ""), bool(body.get("on", True))):
            raise HTTPException(404, "找不到這一筆")
        return machines_get()

    # ---- 練習：每月演習、小課 ----
    @app.get("/api/drill")
    def drill_get() -> dict[str, Any]:
        st = core.stats(7)
        return {**core.drill.status(time.time()), "facts": {"logins": st["logins"], "ips": st["ips"], "passwords": [p for p, _n in st["passwords"][:5]], "users": [u for u, _n in st["users"][:3]]}}

    @app.post("/api/drill/run")
    async def drill_run() -> dict[str, Any]:
        try:
            await core.run_drill(time.time())
        except ValueError as err:
            raise HTTPException(409, str(err)) from err
        return await asyncio.to_thread(drill_get)

    @app.post("/api/drill/seen")
    def drill_seen(body: dict = Body(...)) -> dict[str, Any]:
        """那則測試通知有沒有到手機：{"t", "ok"}。"""
        if not isinstance(body.get("t"), int) or not core.drill.seen(body["t"], bool(body.get("ok"))):
            raise HTTPException(404, "找不到這次演習")
        return drill_get()

    @app.post("/api/drill/lesson")
    def drill_lesson(body: dict = Body(...)) -> dict[str, Any]:
        core.drill.lesson(str(body.get("id") or ""), bool(body.get("on", True)), time.time())
        return drill_get()

    @app.get("/api/kev")
    def kev_get() -> dict[str, Any]:
        return core.kev_status()

    @app.post("/api/kev/version")
    def kev_version(body: dict = Body(...)) -> dict[str, Any]:
        """不會自己回答版本的 NAS，家人填：{"mac", "text"}。"""
        mac = str(body.get("mac") or "")
        if mac not in {d["mac"] for d in core.nas_devs()}:
            raise HTTPException(404, "找不到這台")
        try:
            core.versions.type_in(mac, str(body.get("text") or "")[:80], time.time())
        except ValueError as err:
            raise HTTPException(400, str(err)) from err
        with contextlib.suppress(BridgeError):  # 分數晚一點再更新
            core.tell_nas()
        return core.kev_status()

    @app.post("/api/kev/done")
    def kev_done(body: dict = Body(...)) -> dict[str, Any]:
        """處理好了：{"id", "on"}。"""
        if not core.kev.ack(str(body.get("id") or ""), bool(body.get("on", True))):
            raise HTTPException(404, "找不到這一筆")
        return core.kev_status()

    # ---- 監測：資料是家庭中控收的（跟插座、樹莓派、路由器綁在一起），這裡原樣拿來看 ----
    # 路徑（{ip} 要是一個 IP）→ 可以帶的參數
    SHOW: dict[str, dict[str, tuple[str, ...]]] = {
        "GET": {"/api/netwatch": (), "/api/secwatch": (), "/api/dnsflow": (), "/api/secwatch/notes": (), "/api/net/events": ("days",), "/api/evidence": ("ip", "from", "to"), "/api/evidence.csv": ("ip", "from", "to"),
                "/api/guard": (), "/api/guard/stats": ("days",), "/api/guard/map": ("days",), "/api/trap": (), "/api/trap/report/{ip}": (), "/api/recon": ()},
        "POST": {p: () for p in ("/api/netwatch/check", "/api/netwatch/accept", "/api/netwatch/reboot", "/api/netwatch/speedtest", "/api/secwatch/run", "/api/secwatch/nas", "/api/secwatch/mark", "/api/secwatch/ai", "/api/secwatch/notify",
                                 "/api/secwatch/notes/run", "/api/secwatch/notes/state", "/api/guard/mine", "/api/guard/lookup/{ip}")},
        "PUT": {"/api/guard": ()},
        "DELETE": {"/api/guard/bans/{ip}": ()},
    }

    async def monitor(request: Request) -> Response:
        """只轉列出來的這幾個：家庭中控把本機來的當成自己人，不能什麼都轉。"""
        path = request.scope["route"].path
        ip = request.path_params.get("ip")
        if ip is not None:
            try:
                path = path.replace("{ip}", quote(str(ipaddress.ip_address(ip)), safe=""))
            except ValueError as err:
                raise HTTPException(400, "要給一個 IP") from err
        q = {k: request.query_params[k][:64] for k in SHOW[request.method][request.scope["route"].path] if request.query_params.get(k)}
        try:
            code, raw = await asyncio.to_thread(core.bridge.raw, request.method, path + (f"?{urlencode(q)}" if q else ""), (await request.body()) or None, 180)
        except BridgeError as err:
            raise HTTPException(503, str(err)) from err
        if path == "/api/evidence.csv" and code == 200:
            return Response(raw, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="evidence.csv"'})
        return Response(raw, status_code=code, media_type="application/json")

    for method, paths in SHOW.items():
        for p in paths:
            app.add_api_route(p, monitor, methods=[method])

    @app.get("/api/vault")
    def vault_get() -> dict[str, Any]:
        return core.vault.status()

    @app.post("/api/vault/check")
    async def vault_check() -> dict[str, Any]:
        """現在複製一次、驗一次。"""
        try:
            await asyncio.to_thread(core.vault_run)
            await asyncio.to_thread(core.vault_check)
        except Exception as err:  # noqa: BLE001
            raise HTTPException(409, f"沒有驗成：{err}") from err
        return core.vault.status()

    @app.post("/api/vault/seen")
    def vault_seen() -> dict[str, Any]:
        """「NAS 上的證據被動過」：我知道了。紀錄留著，只是不再提醒。"""
        a = core.vault.get("alarm")
        if a and not a.get("seen"):
            core.vault.put("alarm", {**a, "seen": round(time.time())})
            core.note("知道 NAS 上的證據被動過", file=a["name"])
        return core.vault.status()

    # ---- 只給家庭中控（帶金鑰）----
    def _only_app(request: Request) -> None:
        if not request.state.bridged:
            raise HTTPException(403, "只給家庭中控用")

    @app.post("/api/bridge/ai-block")
    async def bridge_ai_block(request: Request, body: dict = Body(...)) -> dict[str, Any]:
        _only_app(request)
        return {"block": await core.ai_block(_ip(body), str(body.get("why") or "")[:80])}

    @app.post("/api/bridge/ai-unblock")
    async def bridge_ai_unblock(request: Request, body: dict = Body(...)) -> dict[str, Any]:
        _only_app(request)
        await core.allow(_ip(body))
        return {"ok": True}

    @app.get("/api/bridge/fw")
    def bridge_fw(request: Request) -> dict[str, Any]:
        _only_app(request)
        st = core.fw.status()
        return {"counts": st["counts"], "counts_since": st["counts_since"], "counts_hours": st["counts_hours"], "ai_block": core.fw.s["ai_block"]}

    if web and web.is_dir():
        app.mount("/assets", Assets(directory=web / "assets"), name="assets")

        @app.get("/")
        def index() -> FileResponse:
            return FileResponse(web / "sec.html", headers={"Cache-Control": "no-cache"})

        @app.get("/icon.svg")
        def icon() -> FileResponse:
            return FileResponse(web / "sec-icon.svg", media_type="image/svg+xml")
    return app


class Certs:
    """憑證跟家庭中控拿（它會自動換新），存一份在自己的資料夾；換了就直接載入，不用重開。"""

    def __init__(self, bridge: Bridge, d: Path) -> None:
        self.bridge, self.dir = bridge, d / "tls"
        self.main: ssl.SSLContext | None = None
        self.pub: ssl.SSLContext | None = None
        self.host: str | None = None

    def fetch(self) -> bool:
        """拿最新的；有變回 True。家庭中控連不上就用手上的。"""
        try:
            d = self.bridge.call("GET", "cert")
        except BridgeError as err:
            _LOGGER.info("拿不到憑證，用手上的：%s", err)
            return False
        self.dir.mkdir(mode=0o700, exist_ok=True)
        changed = False
        for name in ("server.crt", "server.key", "public.crt", "public.key", "host"):
            p, v = self.dir / name, d.get(name) or ""
            if (p.read_text("utf-8") if p.exists() else "") != v:
                tmp = p.with_suffix(p.suffix + ".tmp")
                tmp.write_text(v, "utf-8")
                tmp.chmod(0o600)
                tmp.replace(p)
                changed = True
        return changed

    def _load(self, ctx: ssl.SSLContext, name: str) -> None:
        ctx.load_cert_chain(str(self.dir / f"{name}.crt"), str(self.dir / f"{name}.key"))

    def attach(self, ctx: ssl.SSLContext) -> None:
        self.main = ctx
        ctx.minimum_version = ssl.TLSVersion.TLSv1_2
        self.reload()

        def pick(sock: ssl.SSLObject, name: str | None, _ctx: ssl.SSLContext) -> None:
            if self.pub and name and name.lower() == self.host:  # 用家裡的網址連：換成路由器的 Let's Encrypt 憑證
                sock.context = self.pub
        ctx.sni_callback = pick

    def reload(self) -> None:
        if self.main:
            self._load(self.main, "server")
        host = self.dir / "host"
        self.host = host.read_text("utf-8").strip().lower() or None if host.exists() else None
        self.pub = None
        if self.host and (self.dir / "public.crt").exists() and (self.dir / "public.crt").stat().st_size:
            ctx = ssl.create_default_context(ssl.Purpose.CLIENT_AUTH)
            ctx.minimum_version = ssl.TLSVersion.TLSv1_2
            self._load(ctx, "public")
            self.pub = ctx

    async def loop(self) -> None:
        while True:
            await asyncio.sleep(600)
            if await asyncio.to_thread(self.fetch):
                try:
                    self.reload()
                    _LOGGER.info("換上新的憑證")
                except (OSError, ssl.SSLError) as err:
                    _LOGGER.warning("新的憑證載入不了：%s", err)


class _Quiet(uvicorn.Server):
    """第二個埠：訊號交給主要的那個處理。"""

    def capture_signals(self):  # type: ignore[override]
        return contextlib.nullcontext()


async def serve() -> None:
    env = os.environ.get
    data, shared = Path(env("SEC_DATA", "/data")), Path(env("SEC_BRIDGE", "/bridge"))
    await asyncio.to_thread(import_old, data, shared)
    bridge = Bridge(env("SEC_APP", "http://127.0.0.1:8100"), shared / "key", data)
    await asyncio.to_thread(bridge.refresh, None, True)
    core = Core(data, bridge, Path(env("SEC_GEO", "/shared")), Path(env("SEC_DECOY", "/decoy/events.jsonl")), lure_dir=Path(env("SEC_LURE", "/lure")))
    app = create_app(core, Path(env("SEC_WEB", "/app/web")))
    local = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=int(env("SEC_LOCAL_PORT", "8101")), proxy_headers=False, server_header=False, log_level="warning", timeout_graceful_shutdown=3))
    certs = Certs(bridge, data)

    async def https() -> None:
        while not (await asyncio.to_thread(certs.fetch) or (certs.dir / "server.crt").exists()):
            await asyncio.sleep(10)  # 第一次啟動、家庭中控還沒好
        cfg = uvicorn.Config(app, host="0.0.0.0", port=int(env("SEC_PORT", "8444")), ssl_certfile=str(certs.dir / "server.crt"), ssl_keyfile=str(certs.dir / "server.key"),
                             lifespan="off", proxy_headers=False, server_header=False, log_level="warning", timeout_graceful_shutdown=3)
        cfg.load()
        certs.attach(cfg.ssl)  # type: ignore[arg-type]
        renew = asyncio.create_task(certs.loop())
        _LOGGER.info("資安中心開在 %s 埠", cfg.port)
        try:
            await _Quiet(cfg).serve()
        finally:
            renew.cancel()
    side = asyncio.create_task(https())
    try:
        await local.serve()
    finally:
        side.cancel()
