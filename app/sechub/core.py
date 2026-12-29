"""資安中心的工作：收集誘餌和敲門紀錄、更新路由器的封鎖清單、請 Claude 分析（透過家庭中控）。

2026-12-23 從 plughub/main.py 搬過來；判斷的程式（plughub/intel.py、routerfw.py、attacker.py、geoip.py）兩邊共用。
"""
from __future__ import annotations

import asyncio
import contextlib
import ipaddress
import json
import logging
import os
import platform
import shutil
import socket
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from plughub import attacker
from plughub import intel as intelmod
from plughub import routerfw as routerfwmod
from plughub.dnsflow import COUNTRY, classify
from plughub.geoip import Asn, Geo

from . import habits as habitsmod
from . import kev as kevmod
from .bridge import Bridge, BridgeError
from . import checkup, risk, tactics
from . import versions as vermod
from . import story as storymod
from . import drill as drillmod
from .inside import MANY_PORTS, PORTS, Inside
from .machines import Machines
from .vault import Vault

_LOGGER = logging.getLogger(__name__)

FW_EVERY = 6 * 3600
KEEP = 300.0  # 統計和地圖算一次留多久（誘餌每 5 分鐘才讀一次新的，敲門 30 分鐘；留更短也不會更新）
STORY_KEEP = 90.0  # 事件：背景每分鐘重讀一次，留 90 秒，中間不會有空檔
WARM_DAYS = (1, 7, 30)  # 總覽看 24 小時，攻擊情報一打開看 7 天，切換有 30 天：三種都先算好
LONG_KEEP = 1800.0  # 14 天以上的統計要算 3 秒，而且幾分鐘內看不出變化：留半小時
APPLY_WAIT = 0.8  # 按了封鎖／解除最多等路由器這麼久；來不及就先回「正在套用」，背景做完
INTEL_WEEKDAY, INTEL_HOUR = 0, 9  # 每週一早上 9 點多寫週報
DOOR_PATHS = 300  # 一個來源在真的入口要過的網址，最多記這麼多種
JET_QUIET = {("UDP", 123)}  # Jetson 對時被擋是正常的（DNS 已經導到樹莓派），不通知
MOVE = ("intel.db", "intel.json", "routerfw.json", "router_known_hosts", "secrets.json")


def _my_ip() -> str | None:
    """這台樹莓派在家裡網路的位址。不會真的送封包：只是問系統「往家裡出去會用哪個位址」。"""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("10.255.255.255", 1))
            return str(s.getsockname()[0])
    except OSError:
        return None


MY_IP = _my_ip()


def import_old(data_dir: Path, shared: Path, wait: float = 120) -> bool:
    """第一次啟動：把家庭中控以前的資料接過來（它會先放在 shared/import，放好才有 done）。已經有自己的資料就不動。"""
    if (data_dir / "routerfw.json").exists() or (data_dir / "intel.db").exists():
        return False
    src, end = shared / "import", time.time() + wait
    while not (src / "done").exists():
        if time.time() >= end:
            _LOGGER.warning("等不到家庭中控以前的資料，從空的開始")
            return False
        time.sleep(1)
    for name in MOVE:
        if (src / name).exists():
            shutil.copyfile(src / name, data_dir / f"{name}.part")
            os.chmod(data_dir / f"{name}.part", 0o600)
            (data_dir / f"{name}.part").replace(data_dir / name)
    _LOGGER.info("接過家庭中控以前的攻擊情報和封鎖清單")
    return True


def _gave(extra: Any) -> list[str]:
    """入口的一筆「拿假密碼回來用」→ 那幾把當初是給了哪些 IP。"""
    try:
        rows = json.loads(extra)["canary"] if isinstance(extra, str) else (extra or {}).get("canary") or []
        return [str(ipaddress.ip_address(c["from"])) for c in rows[:20] if c.get("from")]
    except (ValueError, KeyError, TypeError, AttributeError):
        return []


class Core:
    def __init__(self, data_dir: Path, bridge: Bridge, geo_dir: Path, decoy_file: Path, router_key: str = "/keys/router", lure_dir: Path = Path("/lure")) -> None:
        self.dir = data_dir
        self.bridge = bridge
        self.fw = routerfwmod.RouterFw(data_dir)
        self.intel = intelmod.Intel(data_dir)
        self.intel.decoy_file = decoy_file
        self.inside = Inside(data_dir, lure_dir)
        self.vault = Vault(data_dir)
        self._vlock = threading.Lock()  # 複製和驗證一次只做一個（同時寫同一個檔案會看起來像被動過）
        self.habits = habitsmod.Habits(data_dir)
        self.kev = kevmod.Kev(data_dir)
        self.versions = vermod.Versions(data_dir)
        self.story = storymod.Story(data_dir)
        self.machines = Machines(data_dir)
        self.drill = drillmod.Drill(data_dir)
        self._story: tuple[float, list[dict[str, Any]]] = (0.0, [])
        self.static: set[str] = set()  # 路由器固定發的 IP：才能確定過去 7 天都是同一台
        self.geo_dir = geo_dir
        self.geo, self.asn = Geo(geo_dir), Asn(geo_dir)
        self._geo_at = time.time()
        self.router_key = router_key
        self.started = time.time()
        self._ans: dict[int, tuple[float, dict[str, Any], float]] = {}  # 幾天的 → (什麼時候整理的, 結果, 留幾秒)
        # 打開畫面不用等：大的統計先算好留著（keep 秒），每分鐘在背景把快過期的重算（warm）。0＝每次都重算（測試用）
        self.keep = KEEP
        self._stats: dict[float, tuple[float, dict[str, Any]]] = {}
        self._maps: dict[int, tuple[float, dict[str, Any]]] = {}
        self._sums: dict[int, tuple[float, dict[str, Any]]] = {}  # 攻擊分析（attack_summary）：幾天的 → (什麼時候, 結果)
        self._src: tuple[float, dict[str, Any]] = (0.0, {})
        self._gen = 0  # 封鎖清單、結案…每變一次加一：背景算到一半時變了，那一份就不要留
        self._poke = asyncio.Event()  # 有變：背景馬上重新整理
        self._loop: asyncio.AbstractEventLoop | None = None
        self._todo: dict[str, int] = dict.fromkeys(self.fw.s.get("todo") or [], 0)  # 還沒套用到路由器的位址／網段 → 第幾次改的（重開還在）
        self._seq = 0
        self._fwl = asyncio.Lock()  # 改路由器的清單一次只做一件（整份更新、單筆封鎖）
        self._worker: asyncio.Task[None] | None = None
        self.apply_error: str | None = None
        self._sw: dict[str, Any] = {}  # 家庭中控上次給的安全巡查紀錄：它暫時連不上的時候先用這一份
        self._cnt = asyncio.Lock()  # 讀路由器「擋下幾次」一次只做一個
        self.nvd_gap = 7.0

    # ---- 家裡的狀況（家庭中控給的）----
    @property
    def ctx(self) -> dict[str, Any]:
        return self.bridge.ctx

    def family(self) -> list[str]:
        return list(self.ctx.get("family") or [])

    def ours(self) -> set[str]:
        """不能封、不算攻擊的：按過「是家人」的、家裡自己的對外 IP。"""
        return set(self.ctx.get("mine") or []) | set(self.ctx.get("home") or []) | ({self.ctx["wan_ip"]} if self.ctx.get("wan_ip") else set())

    @property
    def router(self) -> bool:
        r = self.ctx.get("router") or {}
        return bool(r.get("host") and r.get("user") and os.path.exists(self.router_key))

    async def run_cmd(self, cmd: str, timeout: float = 30, data: bytes | None = None, host: str | None = None) -> str:
        """用路由器的金鑰跑一段指令（跟 plughub/router.py 的 run_cmd 一樣）。"""
        r = self.ctx.get("router") or {}
        proc = await asyncio.create_subprocess_exec(
            "ssh", "-T", "-i", self.router_key, "-p", str(int(r.get("port") or 22)), "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=10",
            "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={self.dir / 'router_known_hosts'}", f"{r['user']}@{host or r['host']}", cmd,
            stdin=asyncio.subprocess.DEVNULL if data is None else asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            out, err = await asyncio.wait_for(proc.communicate(data), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise RuntimeError("路由器沒有回應") from None
        if proc.returncode == 255:
            raise RuntimeError((err.decode(errors="replace").strip().splitlines() or ["連不上路由器"])[-1])
        return out.decode(errors="replace")

    async def _apply(self, net: str, wait: float | None = None) -> bool:
        """把這一筆現在該有的樣子（封或不封）套用到路由器。最多等 wait 秒；還沒好就回 False，背景繼續做，連不上每分鐘再試。"""
        if not self.router:
            return False
        self._seq += 1
        self._todo[net] = self._seq
        self._keep_todo()
        self._start_apply()
        await asyncio.wait({self._worker}, timeout=APPLY_WAIT if wait is None else wait)  # type: ignore[arg-type]
        return net not in self._todo

    def _keep_todo(self) -> None:
        if (self.fw.s.get("todo") or []) != list(self._todo):
            self.fw.s["todo"] = list(self._todo)
            self.fw.save()

    def _start_apply(self) -> None:
        if self._worker is None or self._worker.done():
            self._worker = asyncio.create_task(self._apply_all())

    async def _apply_all(self) -> None:
        """照「現在」的清單決定，不是照按的順序：封了又馬上解除，最後一定跟畫面一樣。"""
        async with self._fwl:
            while self._todo:
                net, seq = next(iter(self._todo.items()))
                attack = [ip for ip in self.ctx.get("attack") or [] if ip not in self.ours()]
                try:
                    _tw, block = await asyncio.to_thread(self.fw.lists, self.family(), attack)
                    on = net in set(block)
                    out = await self.run_cmd(routerfwmod.quick_net_cmd(net, on) + (f"; ipset -q test hc_block {net} && echo HC=1 || echo HC=0" if on else ""), timeout=15)
                    if "HC=0" in out:
                        raise RuntimeError("路由器沒有收下這一筆")
                except Exception as err:  # noqa: BLE001
                    self.apply_error = str(err)[:200]
                    _LOGGER.warning("路由器還沒套用 %s，等一下再試：%s", net, err)
                    return
                self.apply_error = None
                if self._todo.get(net) == seq:  # 做到一半又改了：再做一次
                    del self._todo[net]
                    self._keep_todo()

    def pending(self, net: str | None) -> bool:
        return bool(net) and net in self._todo

    # ---- 路由器防火牆 ----
    def fw_status(self) -> dict[str, Any]:
        """自動防禦那一頁。被擋下的每一筆加上：是家裡哪一台（name）、為什麼被擋（why）、是不是在你自己封鎖的那一段裡（manual：這種按「不要封」沒有用）。"""
        st = self.fw.status()
        hits = [{**h, "name": self._hit_name(h), "why": self.fw.which(h["dst"]) if h["what"] == "out" else None, "manual": self.fw.manual_of(h["dst"]) if h["what"] == "out" else None}
                for h in st.get("hits") or []]
        return {**st, "hits": hits, "pending": list(self._todo), "apply_error": self.apply_error if self._todo else None, "n_tw": self.fw.s.get("n_tw"), "n_block": self.fw.s.get("n_block"), "n_attack": self.fw.s.get("n_attack")}

    async def fw_push(self) -> None:
        if not self.router or self.fw.busy:
            return
        self.fw.busy = True
        held = False
        try:
            now = time.time()
            await asyncio.to_thread(self.bridge.refresh, now, True)
            if not self.bridge.ctx_at:
                raise RuntimeError("還不知道家人用過哪些 IP，先不更新（怕把家人擋在外面）")
            await asyncio.to_thread(self.fw.fetch, now)
            await self._fwl.acquire()
            held = True
            todo = dict(self._todo)  # 這些都在這一份裡了
            attack = [ip for ip in self.ctx.get("attack") or [] if ip not in self.ours()]
            tw, block = await asyncio.to_thread(self.fw.lists, self.family(), attack)
            # 推清單會重建規則、擋下的累計數歸零：重建前先讀一次（不然上次讀到現在的會漏掉），重建後再讀一次當新的起點。
            # 跟每 10 分鐘那次讀數不能交錯（兩邊的結果先後顛倒的話，同一段會被算兩次），所以用同一把鎖
            async with self._cnt:
                out = await self.run_cmd(routerfwmod.COUNT_CMD + f"; echo '{routerfwmod.COUNT_MARK}'; " + routerfwmod.PUSH_CMD + routerfwmod.COUNT_CMD,
                                         timeout=90, data=self.fw.push_input(tw, block))
                before, _mark, after = out.partition(routerfwmod.COUNT_MARK)
                at = time.time()
                routerfwmod.count_read(self.fw.s, before, at)
                routerfwmod.count_start(self.fw.s, after, at)
            for net, seq in todo.items():
                if self._todo.get(net) == seq:
                    del self._todo[net]
            self._keep_todo()
            self.fw.s.update(pushed_at=round(now), error=None, n_tw=len(tw), n_block=len(block), n_attack=len(attack))
        except Exception as err:  # noqa: BLE001
            self.fw.s["error"] = str(err)[:200]
            _LOGGER.warning("更新路由器防禦清單失敗：%s", err)
        finally:
            if held:
                self._fwl.release()
            self.fw.busy = False
            self.fw.save()
            self._stale()

    async def fw_count(self, now: float) -> None:
        """每 10 分鐘讀一次路由器擋下的封包數，記成每小時多了幾個。畫面和每天總結看的是最近 24 小時。"""
        async with self._cnt:
            if self.fw.busy:  # 正在推清單：那邊自己會讀
                return
            if routerfwmod.count_read(self.fw.s, await self.run_cmd(routerfwmod.COUNT_CMD), now):
                self.fw.save()

    async def block(self, net: str, why: str) -> bool:
        """回傳路由器是不是已經套用了（False：記下來了，還在送）。"""
        net = routerfwmod.check_net(net, self.family(), self.ours())
        self.fw.manual_add(net, why or "自己加的", time.time())
        await self.anote("封鎖", net=net, why=why)
        self._stale()
        return await self._apply(net)

    async def unblock_net(self, net: str) -> bool:
        if not self.fw.manual_del(net):
            return False
        await self.anote("解除封鎖", net=net)
        self._stale()
        await self._apply(net)
        return True

    async def allow(self, ip: str, on: bool = True) -> None:
        whole = str(ipaddress.ip_network(f"{ip}/24", strict=False))
        if self.router and whole in (self.fw.s.get("nets24") or []) and not self.pending(whole):  # 整段是因為裡面有 3 個攻擊者才封的：少一個，整段可能要一起解開
            self._seq += 1
            self._todo[whole] = self._seq
        if not on:  # 收回「不要封」：它還在哪一份清單上，就馬上照那一份封回去
            if self.fw.allow_del(ip):
                await self.anote("收回不要封", net=ip)
                self._stale()
                if (await asyncio.to_thread(self.blocked_fn))(ip):
                    await self._apply(ip)
            return
        self.fw.ai_del(ip, time.time())
        await self.anote("不要封", net=ip)
        self._stale()
        await self._apply(ip)

    async def ai_block(self, ip: str, why: str) -> dict[str, Any] | None:
        """家庭中控的 Claude 判定是真的攻擊：封 30 天。家人用過的、家裡自己的、公共 DNS 不封。"""
        now = time.time()
        await asyncio.to_thread(self.bridge.refresh, now, True)
        if not self.router or not routerfwmod.can_block(ip, self.family(), self.ours()) or not self.fw.ai_add(ip, why, now):
            return None
        await self.anote("Claude 判定後自動封鎖", net=ip, why=why)
        self._stale()
        await self._apply(ip, 15)
        _LOGGER.info("Claude 判定是真的攻擊，路由器封鎖 %s（%s）", ip, why)
        return {"ip": ip, "t": round(now), "days": routerfwmod.AI_DAYS}

    def _hit_name(self, h: dict[str, Any]) -> str:
        n = (self.ctx.get("macs") or {}).get((h.get("mac") or "").upper()) or (self.ctx.get("ips") or {}).get(h["src"]) or h["src"]
        return self.machines.alias().get(n, n)

    async def fw_watch_once(self, now: float) -> list[dict[str, Any]]:
        """家裡的裝置想連到封鎖清單（或 Jetson 想連不准的埠）→ 馬上通知是哪一台。"""
        hits = routerfwmod.parse_hits(await self.run_cmd(routerfwmod.HIT_CMD), now)
        hits = [h for h in hits if not (h["what"] == "jet" and ((h["proto"], h["port"]) in JET_QUIET or h["proto"] == "ICMP"))]
        first = not self.fw.s.get("hit_seen")
        groups = self.fw.add_hits(hits, now, notify=not first)  # 第一次讀：以前的紀錄只記下來，不通知
        if first:
            self.fw.s["hit_seen"] = max(self.fw.s.get("hit_seen") or 0, int(now))
            self.fw.save()
        for g in groups:
            name = self._hit_name(g)
            dst = "、".join(g["dsts"][:3]) + (f" 等 {len(g['dsts'])} 個" if len(g["dsts"]) > 3 else "")
            port = f"（{g['proto']} {g['port']}）" if g.get("port") else ""
            if g["what"] == "out":
                title = f"家裡有裝置想連壞位址：{name}"
                text = (f"{name}（{g['src']}）想連 {dst}{port}，路由器已經擋下（{g['n']} 次）。這個位址在「{self.fw.which(g['dsts'][0])}」裡。"
                        "可能是中毒或裝了有問題的程式；如果是正常的網站被誤封，到資安中心「自動防禦」按「不要封」。")
            else:
                title = f"Jetson 想往外連不准的埠：{name}"
                text = f"{name} 想連 {dst}{port}，路由器已經擋下（{g['n']} 次）。Jetson 只准連 80/443/22，之前被裝過挖礦程式，請檢查是什麼程式在連。"
            await asyncio.to_thread(self.bridge.notify, title, text, "high", "fw")
        return groups

    # ---- 家裡的誘餌 ----
    async def inside_once(self, now: float) -> None:
        new, notes = await asyncio.to_thread(self.inside.poll, now, self._hit_name_of)
        if new:  # 先收進保險箱再通知
            await asyncio.to_thread(self.vault.add, [{"src": "家裡的誘餌", **e} for e in new])
        for title, text, level in notes:
            _LOGGER.warning("家裡的誘餌：%s", title)
            await asyncio.to_thread(self.bridge.notify, title, text, level)

    def _hit_name_of(self, e: dict[str, Any]) -> str:
        return self._hit_name({"mac": e.get("mac"), "src": e["ip"]})

    async def inside_loop(self) -> None:
        """每 5 秒看一次：有東西碰誘餌要馬上知道。"""
        while True:
            try:
                await self.inside_once(time.time())
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("讀家裡的誘餌失敗：%s", err)
            await asyncio.sleep(5)

    # ---- 機器的習慣 ----
    def _country(self, ip: str) -> str | None:
        c = (self.geo.lookup(ip) or {}).get("country")
        return COUNTRY.get(c, c) if c else None

    def _org(self, ip: str) -> str | None:
        return (self.asn.lookup(ip) or {}).get("org")

    async def _tell(self, events: list[dict[str, Any]], now: float) -> None:
        if events:
            await asyncio.to_thread(self.vault.add, [{"src": "機器的習慣", **{k: v for k, v in e.items() if k != "id"}} for e in events])
        for title, text, level in self.habits.notes(events, now):
            _LOGGER.warning("機器的習慣：%s｜%s", title, text)
            await asyncio.to_thread(self.bridge.notify, title, text, level, "inside")

    async def habits_sites(self, now: float) -> None:
        """AdGuard 每小時整理的：有新的才看。IP 會換人的（不是固定發的）不看，不然會把手機查的算到機器上。"""
        if not self.static:
            text = await self.run_cmd("nvram get dhcp_staticlist")
            self.static = {p[1] for p in (x.split(">") for x in text.split("<")) if len(p) > 1 and p[1].count(".") == 3}
        got = await asyncio.to_thread(self.bridge.call, "GET", "flows")
        got["devices"] = {ip: v for ip, v in got["devices"].items() if ip in self.static}
        await self._tell(self.habits.sites(got, got["macs"], self.ctx.get("devs") or [], lambda s: classify(s)[0], self._country, now), now)

    async def habits_flows(self, now: float) -> None:
        rows = habitsmod.parse_flows(await self.run_cmd(habitsmod.FLOW_CMD))
        await self._tell(self.habits.flows(rows, self.ctx.get("devs") or [], self._org, self._country, now), now)
        await self._links(rows, now)

    async def _links(self, rows: list[tuple[str, str, str, int, int, int]], now: float) -> None:
        bad = await asyncio.to_thread(self.attackers, now)
        devs = self.ctx.get("devs") or []
        kinds = self.habits.machines(devs)
        for x in self.story.link(rows, bad, devs, now, self.pi_ips()):
            await asyncio.to_thread(self.vault.add, [{"src": "串起來看", **x}])
            _LOGGER.warning("%s 連到攻擊過我們的 %s", x["name"], x["ip"])
            await asyncio.to_thread(self.bridge.notify, f"{x['name']} 連到攻擊過你家的 IP", f"{x['name']} 主動連到 {x['ip']}（{x['port']} 埠）。這個 IP {x['did']}。"
                                    "可能中毒了：先把它斷網，再到資安中心「事件」看經過。如果那是你自己的主機或雲端服務，就沒關係。", "urgent" if x["mac"] in kinds or storymod._who(x["name"]) == "樹莓派" else "high")

    # ---- 電腦和 Jetson ----
    def machine_events(self, name: str, events: list[dict[str, Any]]) -> None:
        """記進保險箱；重要的馬上通知，不重要的只記著。"""
        if not events:
            return
        self.vault.add([{"src": "電腦", "name": name, **{k: e[k] for k in ("t", "what", "level", "text")}} for e in events])
        tell = [e for e in events if e["level"] != "low"]
        if tell:
            _LOGGER.warning("%s：%s", name, "｜".join(e["text"] for e in tell))
            high = any(e["level"] == "high" for e in tell)
            self.bridge.notify(f"{name}：{tell[0]['text'][:60]}" + (f" 等 {len(tell)} 件" if len(tell) > 1 else ""),
                               "\n".join(e["text"] for e in tell[:5]) + "\n是你自己做的就到資安中心「事件」按「處理好了」；不是的話，先把這台斷網。", "urgent" if high else "high")

    def machine_check(self, i: str, now: float, force: bool = False) -> bool:
        """健檢：從樹莓派連連看它開的埠。電腦沒回應就用上次的（False）。只連回報的那台自己。"""
        ip = self.machines.ip(i)
        want = self.machines.probe_want(i, 0 if force else now)
        if force and want is None:
            want = checkup.ports(self.machines.s["m"][i]["facts"]) if i in self.machines.s["m"] else None
        got = checkup.probe(ip, want) if ip and want is not None and ipaddress.ip_address(ip).is_private else None
        r = self.machines.checked(i, want, got, now)
        if r:
            self.machine_events(*r)
        return got is not None

    def machine_silent(self, now: float) -> None:
        for name, e in self.machines.silent(now):
            self.machine_events(name, [e])

    # ---- 每月演習 ----
    async def run_drill(self, now: float) -> dict[str, Any]:
        r = await self.drill.run(self, now)
        bad = [x["label"] for x in r["rows"] if x["ok"] is False]
        await self.anote("演習", ok=not bad, bad=bad)
        if bad:
            await asyncio.to_thread(self.bridge.notify, "演習有沒過的", f"{'、'.join(bad)}。到資安中心「練習」看是哪裡。", "high", "drill")
        return r

    def close_story(self, m: dict[str, Any], on: bool, now: float) -> None:
        """整件結案（或重新打開）。結案時，別的頁面上同一件事也一起記成處理好了。"""
        self.story.close(m, on, now)
        if m["side"] == "in" and on:
            names = {m["who"], *(k for k, v in self.machines.alias().items() if v == m["who"])}  # 同一台在家庭中控的名字
            self.machines.ack_range(m["who"], m["t"], m["last"])
            self.habits.ack_range(names, m["t"], m["last"])
        self._stale()  # 全部記好了才重新整理，不然會整理到只記了一半的

    # ---- 事件（串起來看）----
    def _stale(self) -> None:
        """封鎖清單、結案有變：下次看的時候馬上重新整理（不等快取過期，不然剛按完「封鎖」畫面還說沒封）。背景也馬上重算一次。"""
        self._gen += 1
        self._src, self._story, self._sums = (0.0, {}), (0.0, []), {}
        if self._loop and not self._loop.is_closed():
            self._loop.call_soon_threadsafe(self._poke.set)

    def pi_ips(self) -> set[str]:
        return {ip for ip, n in (self.ctx.get("ips") or {}).items() if n == "樹莓派自己"}

    def attackers(self, now: float) -> dict[str, str]:
        """真的動手過的外面 IP → 做了什麼（tactics.acted：進過假系統、送過攻擊指令、想當跳板、在真的登入流程裡試過、猜過 3 次以上密碼…）。
        只是敲門、看一眼的不算：雲端主機的 IP 常換人用。"""
        src = self.story_sources(now)
        out = {}
        for ip, an in src["an"].items():
            did = tactics.acted(an, (src["acts"].get(ip) or {}).get("logins", 0))
            if did:
                out[ip] = did
        for ip in self.ctx.get("attack") or []:
            out.setdefault(ip, "對家裡的 App 發動過攻擊")
        return {ip: t for ip, t in out.items() if ip not in self.skip()}

    def _decoy_by_ip(self, since: float) -> dict[str, dict[str, Any]]:
        with self.intel._lock:
            rows = self.intel.db.execute("""SELECT ip, MIN(t), MAX(t), SUM(kind='login'), SUM(kind='shell'), SUM(kind='cmd'), SUM(kind='relay'), SUM(kind IN ('request','raw')),
                SUM(kind='mcp' AND method LIKE 'tools/call%'), MIN(CASE WHEN kind IN ('shell','cmd') THEN t END), SUM(kind='canary') FROM decoy WHERE t >= ? GROUP BY ip""", (since,)).fetchall()
        return {r[0]: dict(zip(("first", "last", "logins", "shells", "cmds", "relays", "reqs", "mcp", "in", "keys"), r[1:])) for r in rows}

    # ---- 攻擊分析、風險（tactics.py、risk.py）----
    def analysis(self, now: float, n_days: int = storymod.DAYS, fresh: bool = False) -> dict[str, Any]:
        """最近 14 天（攻擊情報頁可以換成 1、7、30 天），外面每個來源在誘餌做過的事、敲過路由器的哪些埠：{"acts", "an", "actor", "days", "research", "tools", "last", "knock"}。
        整理一次留 1～5 分鐘（資料越多、整理越久，就留越久）。真的入口（App）記到的不在這裡，每次看事件的時候才加進去（story_sources），才不會慢半拍。"""
        at, got, ttl = self._ans.get(n_days) or (0.0, {}, 60.0)
        if got and not fresh and 0 <= now - at < ttl + min(120.0, ttl):  # 多等一下：背景（warm）會在過期前重算，看的人不用自己算
            return got
        since, skip = now - n_days * 86400, self.skip()
        with self.intel._lock:
            rows = self.intel.db.execute("SELECT t, ip, kind, body, method, ua, path, svc FROM decoy WHERE t >= ? AND kind IN ('login','shell','cmd','request','raw','relay','mcp','bait','canary') ORDER BY t", (since,)).fetchall()
            kn = self.intel.db.execute("SELECT DISTINCT ip, day, port, proto FROM knock WHERE day >= ?", (time.strftime("%Y-%m-%d", time.localtime(since)),)).fetchall()
        knock: dict[str, dict[str, Any]] = {}
        for ip, day, port, proto in kn:
            if ip not in skip and self.intel.real_knock(proto, port):  # 家裡裝置用過的點對點埠，對方還在找它：不算敲門
                knock.setdefault(ip, {"days": {}})["days"].setdefault(day, set()).add(port)
        for k in knock.values():
            k["ports"], k["first"] = len(set().union(*k["days"].values())), time.mktime(time.strptime(min(k["days"]), "%Y-%m-%d"))
        acts: dict[str, dict[str, Any]] = {}
        days: dict[str, set[int]] = {}
        last: dict[str, float] = {}
        tools: set[str] = set()
        evs = []
        for t, ip, kind, body, method, ua, path, svc in rows:
            if ip in skip:
                continue
            a = acts.setdefault(ip, tactics.empty())
            days.setdefault(ip, set()).add(int((t + 8 * 3600) // 86400))
            last[ip] = t
            if kind in ("bait", "canary"):
                a["given" if kind == "bait" else "used"].add(body)
                continue
            a["svcs"].add("http" if svc == "mcp" else svc)
            if kind == "login":
                a["logins"] += 1
            elif kind == "shell":
                a["shells"] += 1
            elif kind == "cmd" and body:
                a["cmds"][body[:tactics.CMD_LEN]] += 1
            elif kind in ("request", "raw"):
                a["reqs"] += 1
                if ua:
                    a["uas"].add(ua)
                if path or method:
                    a["paths"][(method or "", (path or "")[:200])] += 1
                if ua and attacker.SCANNER.search(ua):
                    tools.add(ip)  # 自己在瀏覽器名稱寫 curl、scanner…：只是它自己說的，誰都能寫，不拿來判斷是不是攻擊
            elif kind == "relay" and body:
                a["relays"][body[:80]] += 1
            elif kind == "mcp":
                a["calls"] += 1
                a["tools"] += (method or "").startswith("tools/call")
            evs.append((ip, {"t": t, "kind": kind, "body": body, "method": method, "ua": ua, "path": path}))
        for ip, a in acts.items():
            if ip in knock:
                a["knocks"] = knock[ip]["ports"]
                days[ip] = days.get(ip, set()) | {int((time.mktime(time.strptime(d, "%Y-%m-%d")) + 8 * 3600) // 86400) for d in knock[ip]["days"]}
        if keys := sorted({k for a in acts.values() for k in a["used"]}):  # 假密碼可能是更早以前給的：從留著的全部紀錄找是給了誰
            with self.intel._lock:
                gave = self.intel.db.execute(f"SELECT DISTINCT ip, body FROM decoy WHERE kind = 'bait' AND body IN ({','.join('?' * len(keys[:500]))})", keys[:500]).fetchall()
            for ip, k in gave:
                if ip not in skip:
                    acts.setdefault(ip, tactics.empty())["given"].add(k)
        self._fresh_geo()
        research = {ip for ip in acts if attacker.source_tag(self.asn.lookup(ip)) == "research"}  # 照 IP 登記的單位（Censys、Shodan、Shadowserver…），不是照它自己怎麼說
        got = {"acts": acts, "an": {ip: tactics.analyze(a) for ip, a in acts.items()}, "actor": attacker.label(evs), "days": days, "research": research, "tools": tools, "last": last, "knock": knock}
        self._ans[n_days] = (now, got, self.keep_of(n_days))  # 誘餌 5 分鐘才讀一次新的，不用更常重算
        return got

    def tell_new24(self) -> None:
        """新封了一整段（同一段有 3 個以上攻擊者）：講一聲。整段封會連裡面沒做壞事的位址一起擋，家人剛好用到那一段會連不進來。"""
        self.blocked_fn()  # 照現在的清單算一次
        new, self.fw.new24 = self.fw.new24, []
        if not new:
            return
        self.fw.save()
        self.bridge.notify("封了一整段位址", f"{'、'.join(new[:3])}{' 等' if len(new) > 3 else ''}：同一段有 3 個以上的攻擊者，整段 256 個位址進出都擋。"
                           "家人在外面突然連不進來的話，到「自動防禦」把其中一個按「不要封」就會解開。", "default", "fw")

    def blocked_fn(self) -> Callable[[str], str | None]:
        """路由器現在有沒有封這個來源；有的話回傳是哪一份清單。照真的送到路由器的那份清單算（routerfw.lists）：
        過期的、家人用過的那一段、你說「不要封」的都不在裡面；還沒設定路由器就是都沒封。"""
        if not self.router:
            return lambda _ip: None
        s = self.fw.s
        attack = [ip for ip in self.ctx.get("attack") or [] if ip not in self.ours()]
        _tw, block = self.fw.lists(self.family(), attack)
        manual, n24 = set(s.get("manual") or {}), set(s.get("nets24") or [])
        feeds = {ip: routerfwmod.FEEDS[k][1] for k in reversed(list(routerfwmod.FEEDS)) for ip in (s.get("feeds") or {}).get(k, {}).get("ips", [])}
        ai, trap = set(s.get("ai_block") or {}), set(attack)
        ips: dict[str, str] = {}
        nets: dict[int, list[tuple[ipaddress.IPv4Network, str]]] = {}
        for x in block:
            if x in manual:
                why = "你自己封鎖的網段" if "/" in x else "你自己封鎖的"
            elif "/" in x:
                why = "好幾個攻擊者來自的整段" if x in n24 else "Spamhaus（犯罪集團控制的網段）"
            else:
                why = "Claude 判定在攻擊家裡的來源" if x in ai else "進了 App 誘餌的攻擊者" if x in trap else feeds.get(x, "封鎖清單")
            if "/" in x:
                n = ipaddress.IPv4Network(x, strict=False)
                nets.setdefault(int(n.network_address) >> 24 if n.prefixlen >= 8 else -1, []).append((n, why))  # 照第一段分開放：一個 IP 只要比同一段開頭的
            else:
                ips[x] = why
        memo: dict[str, str | None] = {}

        def blocked(ip: str) -> str | None:
            if ip not in memo:
                try:
                    a = ipaddress.IPv4Address(ip)
                    memo[ip] = ips.get(ip) or next((why for n, why in [*nets.get(int(a) >> 24, ()), *nets.get(-1, ())] if a in n), None)
                except ValueError:
                    memo[ip] = None
            return memo[ip]
        return blocked

    def attack_summary(self, now: float, n_days: int = storymod.DAYS, fresh: bool = False) -> dict[str, Any]:
        """攻擊分析，留 STORY_KEEP 秒（背景每分鐘重算，見 warm）。"""
        hit = None if fresh else self._sums.get(n_days)
        if hit and 0 <= now - hit[0] < min(self.keep, STORY_KEEP):
            return hit[1]
        gen, got = self._gen, self._attack_summary(now, n_days)
        if gen == self._gen:
            self._sums[n_days] = (now, got)
        return got

    def _attack_summary(self, now: float, n_days: int) -> dict[str, Any]:
        """最近 14 天（跟「事件」同一段時間）外面的來源：每一步有幾個做過、用了哪些手法、想做什麼。
        n_days 換成別的天數：整份都只算那段時間（攻擊情報頁上面的切換，一頁只有一個時間範圍）。
        todo：現在有幾件外面來的事在等你（跟天數無關，事件頁的那幾件）。"""
        since = now - n_days * 86400
        if n_days == storymod.DAYS:
            src = self.story_sources(now)
        else:  # 跟 story_sources 同一個做法：誘餌和敲門的整理，再加上真的入口記到的
            base, skip = self.analysis(now, n_days), self.skip()
            an = dict(base["an"])
            door: dict[str, dict[str, Any]] = {}
            for r in self.vault.rows(("入口",), since):
                if r.get("device") or r["kind"] == "login" or r["ip"] in skip:
                    continue
                d = door.setdefault(r["ip"], {"kinds": Counter(), "paths": []})
                d["kinds"][r["kind"]] += 1
                if r.get("path") and len(d["paths"]) < DOOR_PATHS and r["path"] not in d["paths"]:
                    d["paths"].append(r["path"])
            for ip, d in door.items():
                an[ip] = tactics.analyze({**(base["acts"].get(ip) or {**tactics.empty(), "knocks": (base["knock"].get(ip) or {}).get("ports", 0)}), "door": d["kinds"], "door_paths": d["paths"]})
            src = {"an": an}
        try:
            todo = sum(1 for m in self.stories(now) if m["open"] and m["side"] == "out" and m["need"] == "do")
        except (BridgeError, ValueError):
            todo = 0
        ips = list(src["an"])
        p2p = self.intel.p2p_ports()
        with self.intel._lock:
            knocked = len({ip for ip, proto, port in self.intel.db.execute("SELECT DISTINCT ip, proto, port FROM knock WHERE day >= ?", (time.strftime("%Y-%m-%d", time.localtime(since)),))
                           if not (proto == "udp" and port in p2p)})
        tech: dict[str, dict[str, Any]] = {}
        goal: Counter[str] = Counter()
        for ip in ips:
            an = src["an"][ip]
            goal[an["intent"][0] if an["intent"] else ""] += 1
            for t in an["tech"]:
                x = tech.setdefault(t["id"], {"id": t["id"], "stage": t["stage"], "name": t["name"], "ips": 0, "n": 0, "top": [], "eg": t["eg"]})
                x["ips"] += 1
                x["n"] += t["n"]
                x["top"].append((t["n"], ip))
        for x in tech.values():
            x["top"] = [ip for _n, ip in sorted(x["top"], reverse=True)[:6]]
        return {"days": n_days, "todo": todo, "sources": len(ips), "funnel": tactics.funnel([src["an"][ip] for ip in ips], knocked),
                "tech": sorted(tech.values(), key=lambda x: (-x["stage"], -x["ips"])),
                "goal": [{"label": tactics.INTENT[k] if k else "只是掃描、猜密碼", "ips": n} for k, n in goal.most_common()], "stages": tactics.STAGES}

    def entity_ip(self, ip: str, now: float) -> dict[str, Any] | None:
        """一個外面的來源：是誰、做過什麼、封了沒、跟哪些事有關。家人用過的位址、家裡自己的對外 IP 不看（回 None）：
        別的頁面都把它們排除在外，這裡也不能把家人在誘餌或入口打過的字秀出來。"""
        if ip in self.skip():
            return None
        src, base = self.story_sources(now), self.analysis(now)
        an = src["an"].get(ip) or tactics.analyze({**tactics.empty(), "knocks": (src["knock"].get(ip) or {}).get("ports", 0)})
        self._fresh_geo()
        geo, org = self.geo.lookup(ip) or {}, self.asn.lookup(ip) or {}
        mine = [m for m in self.stories(now) if ip in m.get("all_ips", ())]
        since = now - storymod.DAYS * 86400
        with self.intel._lock:
            ports = [r[0] for r in self.intel.db.execute("SELECT DISTINCT port FROM knock WHERE ip = ? AND day >= ? ORDER BY port LIMIT 40", (ip, time.strftime("%Y-%m-%d", time.localtime(since))))]
            pairs = [f"{u or ''} / {p or ''}" for u, p in self.intel.db.execute("SELECT usr, pw FROM decoy WHERE ip = ? AND kind = 'login' AND t >= ? GROUP BY usr, pw ORDER BY COUNT(*) DESC LIMIT 5", (ip, since))]
        door = src["door"].get(ip)
        seen = ip in src["decoy"] or bool(door)  # 真的連上來過（誘餌或入口有紀錄）。只有敲門紀錄的，來源位址可以假造：不提供一鍵封鎖，免得被人騙去封掉正常的網站
        can = bool(self.router) and routerfwmod.can_block(ip, self.family(), self.ours())
        manual = self.fw.manual_of(ip)
        return {"kind": "ip", "ip": ip, "manual": manual,  # 你自己封鎖的那一筆（整段的話是那一段）：面板上可以直接解除
                "country": COUNTRY.get(geo.get("country"), geo.get("country")), "city": geo.get("city"), "org": org.get("org"),
                "tags": [routerfwmod.FEEDS[k][1] if k in routerfwmod.FEEDS else "Claude 判定" for k in self._tags()(ip)], "blocked": src["blocked"](ip), "pending": self.pending(ip) or self.pending(manual),
                "can_block": can and seen, "block_note": "它只敲過路由器的門，沒有真的連上來。敲門的來源位址可以假造，所以這裡不提供封鎖。" if can and not seen else None,
                "actor": base["actor"].get(ip), "days": len(src["days"].get(ip) or ()),
                "last": src["last"].get(ip), "research": ip in base["research"], "tool": ip in base["tools"],
                "an": {"stage": an["stage"], "reached": an["reached"], "intent": [tactics.INTENT[k] for k in an["intent"]], "tech": [{k: t[k] for k in ("id", "stage", "text", "n", "eg")} for t in an["tech"]]},
                "knock": ports, "pairs": pairs, "door": {"n": sum(door["kinds"].values()), "paths": door["paths"][:6]} if door else None,
                "stories": [{k: m[k] for k in ("key", "who", "title", "open", "need", "last", "n_ips")} | {"word": m["risk"]["word"], "score": m["risk"]["score"]} for m in mine],
                "peers": [x for m in mine if m["key"] != "out:plain" for x in m["all_ips"] if x != ip][:12],  # 「另外 N 個來源」那一列只是合在一起顯示，不是同一夥
                "linked": sorted({ln["name"] for ln in src["links"] if ln["ip"] == ip and now - ln["t"] <= storymod.DAYS * 86400})}

    def entity_dev(self, name: str, now: float) -> dict[str, Any] | None:
        """家裡的一台裝置：跟它有關的事、弱點、版本、平常的習慣，放在一起看。名字要完全一樣（不是「裡面有這幾個字」就算）。"""
        alias = self.machines.alias()
        names = {name, *(k for k, v in alias.items() if v == name)}
        dev = next((d for d in self.ctx.get("devs") or [] if d.get("name") in names or storymod._who(d.get("name") or "") == name), None)
        machine = next((m for m in self.machines.status(now) if m["name"] == name), None)
        mine = [m for m in self.stories(now) if m["side"] == "in" and m["who"] == name]
        kev = self.kev_status()
        host = [h for h in kev["hosts"] if h["name"] == name or (h.get("model") and (h["model"] in name.split() or (name == "路由器" and h["model"].startswith(("RT-", "GT-", "TUF")))))
                or (dev and h.get("mac") and h.get("mac") == dev.get("mac"))]
        if not dev and not machine and not mine and not host:
            return None
        habit = next((m for m in self.habits.status(self.ctx.get("devs") or [], now)["machines"] if dev and m["mac"] == dev.get("mac")), None)
        lure = next((d for d in self.inside.status(now)["devices"] if d["name"] in names), None)
        hits = [h for h in self.fw.s.get("hits") or [] if self._hit_name(h) == name]
        return {"kind": "dev", "name": name, "aka": sorted(names - {name}), "ip": (dev or {}).get("ip") or (self.machines.ip(machine["id"]) if machine else None), "vendor": (dev or {}).get("vendor"),
                "type": habitsmod.KINDS.get(habitsmod.kind_of(dev) or "") if dev else None, "personal": bool((dev or {}).get("personal")),
                "stories": [{k: m[k] for k in ("key", "who", "title", "open", "need", "last")} | {"word": m["risk"]["word"], "score": m["risk"]["score"]} for m in mine],
                "weak": self.weak_spots(now).get(name) or [],
                "machine": {"at": machine["at"], "late": machine["late"], "os": machine["os"], "ver": machine["facts"].get("ver"), "checkup": [{k: t[k] for k in ("title", "level", "keep")} for t in machine["checkup"]]} if machine else None,
                "versions": [{k: h.get(k) for k in ("text", "new", "src")} for h in host],
                "vulns": [{"id": i["id"], **w} for i in kev["gear"] if not i["done"] for w in i.get("where") or [] if w["name"] in {h["name"] for h in host} | {name} and w["state"] != "fixed"],
                "habits": {"sites": len(habit["sites"]), "orgs": len(habit["orgs"]), "learning": habit["learning"], "up_day": habit["up_day"]} if habit else None,
                "lure": {"n": lure["n"], "logins": lure["logins"], "last": lure["last"]} if lure else None,
                "hits": {"n": len(hits), "last": max(h["t"] for h in hits)} if hits else None}

    def own_gear(self) -> dict[str, str]:
        """家裡有的、攻擊者會專門找的設備：tactics 的代號 → 名稱。"""
        text = " ".join(f"{d.get('name') or ''} {d.get('vendor') or ''}" for d in self.ctx.get("devs") or []).lower() + " " + " ".join(self.ctx.get("models") or []).lower()
        return {k: name for k, name, words in (("asus-router", "ASUS 路由器", ("rt-a", "rt-b", "asus")), ("synology-nas", "Synology NAS", ("synology",)), ("foscam-camera", "Foscam 攝影機", ("foscam",)))
                if any(w in text for w in words)}

    def weak_spots(self, now: float) -> dict[str, list[str]]:
        """每台本來就有的弱點（健檢裡要改的、還沒補的漏洞）：出事的時候，這台比較危險。"""
        out: dict[str, list[str]] = {}
        for m in self.machines.status(now):
            for t in m["checkup"]:
                if t["level"] != "low" and not t["keep"]:
                    out.setdefault(m["name"], []).append(t["title"])
        for i in self.kev_status()["gear"]:
            for w in i.get("where") or []:
                if w["state"] == "open" and not i["done"]:
                    out.setdefault(w["name"], []).append(f"{i['id']} 還沒修")
        return out

    def story_sources(self, now: float, fresh: bool = False) -> dict[str, Any]:
        """事件要用的全部材料。留 90 秒、背景每分鐘重讀（點 IP、點裝置的面板共用這一份，不用每點一次重讀一次）；fresh：現在就重讀。"""
        if not fresh and self._src[1] and 0 <= now - self._src[0] < min(self.keep, STORY_KEEP):
            return self._src[1]
        gen, since = self._gen, now - storymod.DAYS * 86400
        base = self.analysis(now)
        knock = base["knock"]
        door: dict[str, dict[str, Any]] = {}
        blocks, skip = [], self.skip()
        for r in self.vault.rows(("入口", "資安中心"), since):
            if r["src"] == "資安中心":
                if r.get("net") and "封" in r.get("what", ""):
                    nets = [ipaddress.ip_network(r["net"], strict=False)]
                    blocks.append({"t": r["t"], "ips": [], "nets": nets, "text": f"{r['what']}：{r['net']}" + (f"（{r['why']}）" if r.get("why") else "")})
                continue
            if r.get("device") or r["kind"] == "login" or r["ip"] in skip:
                continue
            d = door.setdefault(r["ip"], {"first": r["t"], "last": r["t"], "kinds": Counter(), "paths": [], "days": set()})
            d["first"], d["last"] = min(d["first"], r["t"]), max(d["last"], r["t"])
            d["kinds"][r["kind"]] += 1
            d["days"].add(int((r["t"] + 8 * 3600) // 86400))
            if r["kind"] == "canary":
                d.setdefault("from", set()).update(ip for ip in _gave(r.get("extra")) if ip not in skip and ip != r["ip"])
            if r.get("path") and len(d["paths"]) < DOOR_PATHS and r["path"] not in d["paths"]:  # 每一種網址都要看：只看前幾種的話，先丟幾個普通的網址就能把後面的攻擊藏起來
                d["paths"].append(r["path"])
        inside: list[tuple[str, dict[str, Any]]] = []
        st = storymod._step
        for d in self.inside.status(now)["devices"]:
            what = f"想登入假的 NAS {d['logins']} 次" if d["logins"] else f"碰了假的 NAS（{'、'.join(PORTS.get(p['port'], str(p['port'])) for p in d['ports'][:4])}）"
            sign = "lure_login" if d["logins"] else "lure_scan" if len(d["ports"]) >= MANY_PORTS else "lure_touch"
            inside.append((d["name"], st(d["first"], "家裡的誘餌", what, "high" if d["logins"] or len(d["ports"]) >= MANY_PORTS else "mid", done=d["quiet"] and not d["logins"], end=d["last"], sign=sign)))
        names_ip, me = self.ctx.get("ips") or {}, self.pi_ips() | ({MY_IP} if MY_IP else set())
        for ip, d in list((self.intel.s.get("lan") or {}).items()):  # 家裡的裝置去碰樹莓派上給外面攻擊者的誘餌：正常的裝置不會連那幾個埠
            if ip in me or d["last"] < since:
                continue
            did = "、".join(x for x in (f"猜了 {d['logins']} 次密碼" if d["logins"] else "", f"進到誘餌裡面 {d['shells']} 次" if d["shells"] else "", f"打了 {d['cmds']} 個指令" if d["cmds"] else "",
                                        f"要了 {d['reqs']} 次網頁" if d["reqs"] else "") if x) or f"連了 {d['conns']} 次"
            hard = bool(d["logins"] or d["shells"] or d["cmds"])
            inside.append((names_ip.get(ip) or ip, st(d["first"], "誘餌", f"從家裡連到樹莓派上的誘餌（給外面攻擊者碰的那一個）：{did}", "high" if hard else "mid", end=d["last"], sign="lure_login" if hard else "lure_scan", ip=ip)))
        for e in self.habits.s["events"]:
            text = {"site": f"第一次連到 {e.get('site')}", "org": f"第一次連到 {e.get('org')}（{e.get('port')} 埠）", "port": f"往外連 {e.get('ip')} 的 {e.get('port')} 埠：{e.get('why')}",
                    "upload": f"一天往外傳了 {e.get('mb')} MB，平常最多 {e.get('usual')} MB"}[e["what"]]
            for n in e["names"][:5]:
                inside.append((n, st(e["t"], "機器的習慣", text, "high" if e["what"] == "port" else "mid", done=bool(e.get("ok")), sign={"port": "port", "upload": "upload"}.get(e["what"], "new_place"))))
        allow = set(self.fw.s.get("ai_allow") or {})
        hits: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for h in self.fw.s.get("hits") or []:
            hits.setdefault((self._hit_name(h), h["what"]), []).append(h)
        for (n, what), hs in hits.items():
            dst = "、".join(dict.fromkeys(h["dst"] for h in hs))[:60]
            inside.append((n, st(min(h["t"] for h in hs), "路由器", f"想連{'封鎖清單裡的' if what == 'out' else '不准的埠：'} {dst}，擋下 {len(hs)} 次", "mid", done=all(h["dst"] in allow for h in hs), end=max(h["t"] for h in hs), sign="block_out" if what == "out" else "jet_port")))
        for n, e in self.machines.events(since):
            inside.append((n, st(e["t"], "電腦回報", e["text"] + ("（已經好了）" if e.get("gone") else ""), e["level"], done=bool(e.get("ok") or e.get("gone")), sign=risk.machine_sign(e))))
        try:  # 家庭中控暫時連不上：先用上次拿到的那一份，事件和分析照樣看得到（不然整頁都是錯誤）
            code, raw = self.bridge.raw("GET", "/api/secwatch", None, 30)
            sw = json.loads(raw) if code == 200 else None
        except (BridgeError, ValueError, OSError):
            sw = None
        if isinstance(sw, dict):
            self._sw = sw
        sw = self._sw
        # 真的入口（App）記到的每次都重新加進去，不跟誘餌那一份一起留好幾分鐘：有人拿陷阱裡的假密碼回來用，不能慢半拍才看到
        acts, an, last, days = dict(base["acts"]), dict(base["an"]), dict(base["last"]), dict(base["days"])
        for ip, d in door.items():
            acts[ip] = {**(acts.get(ip) or {**tactics.empty(), "knocks": (knock.get(ip) or {}).get("ports", 0)}), "door": d["kinds"], "door_paths": d["paths"]}
            an[ip] = tactics.analyze(acts[ip])
            last[ip], days[ip] = max(last.get(ip, 0), d["last"]), (days.get(ip) or set()) | d["days"]
        for ip, d in door.items():  # 誘餌的假密碼被拿到真的入口用：把當初拿到它的那個來源連起來（換了 IP 也看得出是同一夥）
            for g in d.get("from") or ():
                for who in (ip, g):
                    a = acts.get(who) or tactics.empty()
                    acts[who] = {**a, "given": a["given"] | {f"from:{g}"}}
                an.setdefault(g, tactics.analyze(acts[g]))
        got = (now, {"alias": self.machines.alias(), "findings": [*(sw.get("findings") or []), *(sw.get("background") or [])],
                           "decoy": {ip: d for ip, d in self._decoy_by_ip(since).items() if ip not in skip}, "door": door,
                           "knock": knock, "blocks": blocks, "inside": inside, "links": self.story.s["links"],
                           "acts": acts, "an": an, "actor": base["actor"], "days": days, "last": last, "research": base["research"], "tools": base["tools"], "blocked": self.blocked_fn(),
                           "own": self.own_gear(), "weak": self.weak_spots(now),
                           "names": sorted({d["name"] for d in self.ctx.get("devs") or [] if d.get("name")}, key=len, reverse=True)})
        if gen == self._gen:  # 整理到一半有人結案、封鎖：這一份已經舊了，不要留著
            self._src = got
        return got[1]

    def stories(self, now: float | None = None, fresh: bool = False) -> list[dict[str, Any]]:
        now = now or time.time()
        if fresh or not 0 <= now - self._story[0] <= STORY_KEEP:
            gen, got = self._gen, storymod.build(self.story_sources(now, fresh), self.story.s["closed"], now)
            if gen != self._gen:
                return got
            self._story = (now, got)
        return self._story[1]

    def explain_decoy(self, now: float) -> int:
        """路由器擋下的攻擊其實是在打誘餌：告訴家庭中控，安全巡查那一筆收到「原本就這樣」，不用家人判斷。"""
        src = self.story_sources(now)
        n = 0
        for f in src["findings"]:
            ip = storymod.aimed_at_decoy(f, src)
            if ip and not f.get("bg") and not f.get("mark"):
                d = src["decoy"].get(ip) or {}
                did = f"（猜了 {d['logins']} 次密碼）" if d.get("logins") else ""
                self.bridge.call("POST", "explained", {"t": f["t"], "title": f["title"], "text": f"資安中心對過了：這個 IP 打的是誘餌{did}，不是你家的 App。"})
                n += 1
        return n

    async def kev_update(self, now: float) -> None:
        vulns, models = await asyncio.to_thread(kevmod.fetch), self.ctx.get("models") or []
        await self.kev_fixes(now, [m for v in vulns if (m := kevmod.match(v, models))])  # 先知道哪一版修好，才決定要不要通知
        for title, text, level in self.kev.update(vulns, models, now, self.gear_hosts()):
            await asyncio.to_thread(self.bridge.notify, title, text, level, "inside")

    async def kev_fixes(self, now: float, items: list[dict[str, Any]] | None = None) -> None:
        for n, (cve, gear) in enumerate(self.kev.want_fix(now, items)):
            if n:
                await asyncio.sleep(self.nvd_gap)  # NVD 沒有金鑰時每 30 秒最多 5 次
            try:
                self.kev.set_fix(cve, await asyncio.to_thread(kevmod.fetch_fix, cve, gear), now)
            except (OSError, ValueError) as err:
                _LOGGER.info("查 %s 哪一版修好：%s", cve, err)  # 這次當成看不出來，下次再查

    def nas_devs(self) -> list[dict[str, Any]]:
        return [d for d in self.ctx.get("devs") or [] if habitsmod.kind_of(d) == "nas" and d.get("ip") and d["ip"] != drillmod.LURE]

    async def versions_update(self, now: float) -> None:
        """路由器和 NAS 現在哪一版；Merlin 的更新說明。讀不到就留著上次的。"""
        s = self.versions.s
        if self.router:
            main = vermod.parse_router(await self.run_cmd(vermod.ROUTER_CMD))
            got = [main] if main else []
            for ip in (main or {}).get("nodes") or []:
                try:
                    if ipaddress.ip_address(ip).is_private and (r := vermod.parse_router(await self.run_cmd(vermod.ROUTER_CMD, host=ip))):
                        got.append(r)
                except (RuntimeError, ValueError) as err:
                    _LOGGER.info("讀節點 %s 的版本：%s", ip, err)
                    got += [r for r in s["routers"] if r.get("ip") == ip]
                else:
                    got[-1]["ip"] = ip
            s["routers"] = got or s["routers"]
            for series in {str(r["v"][0]) for r in got if r.get("kind") == "merlin" and r.get("v")} & vermod.LOGS.keys():
                try:
                    s["logs"][series] = await asyncio.to_thread(vermod.fetch_log, series)
                except (OSError, ValueError) as err:
                    _LOGGER.info("Merlin 的更新說明：%s", err)
        nas = {d["ip"]: d["mac"] for d in self.nas_devs()}
        try:
            for ip, a in (await asyncio.to_thread(vermod.find_nas, list(nas))).items():
                s["nas"][nas[ip]] = {**a, "t": round(now)}
        except OSError as err:
            _LOGGER.info("問 NAS 的版本：%s", err)
        s["at"] = round(now)
        notes = self.versions.notes()
        self.versions.save()
        try:
            await asyncio.to_thread(self.tell_nas)
        except BridgeError as err:
            _LOGGER.info("NAS 的版本等下次再給家庭中控：%s", err)
        for title, text, level in notes:
            await asyncio.to_thread(self.bridge.notify, title, text, level, "inside")

    def tell_nas(self) -> None:
        """NAS 的版本告訴家庭中控（安全分數用）。"""
        v = {n["mac"]: n for n in self.versions.hosts(self.nas_devs(), set())["nas"]}
        self.bridge.call("POST", "nas", {"nas": [{"mac": d["mac"], "ip": d["ip"], "name": d["name"], "model": v[d["mac"]]["model"], "v": v[d["mac"]]["v"]} for d in self.nas_devs()]})

    def gear_hosts(self) -> dict[str, list[dict[str, Any]]]:
        """每一台現在哪一版。Linux：樹莓派（容器裡看到的就是它的核心）和自己回報的。"""
        v = self.versions.hosts(self.nas_devs(), set(self.kev.s.get("ids") or []))
        linux = [{"name": "樹莓派", "text": platform.release(), "src": "auto"}, *({"name": m["name"], "text": m["facts"].get("kernel"), "src": "auto", "t": m["at"]} for m in self.machines.status(time.time()) if m["os"] == "linux" and m["at"])]
        return {kevmod.LINUX: linux, kevmod.ROUTER: v["router"], kevmod.NAS: v["nas"]}

    def kev_status(self) -> dict[str, Any]:
        return self.kev.status(None, self.gear_hosts())

    # ---- 證據保險箱 ----
    def note(self, what: str, **kw: Any) -> None:
        """資安中心自己做的事（封鎖、解除、設定）也收進保險箱。"""
        self.vault.add([{"src": "資安中心", "t": round(time.time()), "what": what, **kw}])

    async def anote(self, what: str, **kw: Any) -> None:
        """寫資料庫可能要等（正在驗封條、複製）：放到別的執行緒，不擋其他人。"""
        await asyncio.to_thread(self.note, what, **kw)

    def vault_collect(self) -> int:
        """新的紀錄收進保險箱：家庭中控的入口紀錄和安全巡查、誘餌裡有動作的。"""
        n = 0
        seen = self.vault.get("app_seen", {"visit": 0, "finding": 0})
        for _ in range(20):
            got = self.bridge.call("POST", "evidence", seen, 30)
            rows = [{"src": "入口", **r} for r in got["visits"]] + [{"src": "安全巡查", **f} for f in got["findings"]]
            seen = {"visit": got["visit"], "finding": got["finding"]}
            if not rows:
                break
            n += self.vault.add(rows, {"app_seen": seen})
        last = self.vault.get("decoy_seen", 0)
        with self.intel._lock:
            rows = self.intel.db.execute("SELECT rowid, t, ip, svc, kind, usr, pw, path, method, ua, ver, body FROM decoy WHERE rowid > ? ORDER BY rowid LIMIT 20000", (last,)).fetchall()
        keys = ("t", "ip", "svc", "kind", "user", "pass", "path", "method", "ua", "ver", "body")
        keep = [{"src": "誘餌", **{k: v for k, v in zip(keys, r[1:]) if v is not None}} for r in rows if r[4] not in ("connect", "client")]
        if rows:
            n += self.vault.add(keep, {"decoy_seen": rows[-1][0]})
        return n

    def vault_copy(self) -> None:
        """還沒在 NAS 上的寫過去。NAS 上的檔案跟上次留的不一樣長：有人動過，通知並另外寫一份完整的。"""
        for day in self.vault.pending_days():
            fixed = False
            while part := self.vault.next_part(day):
                got = self.bridge.call("POST", "vault", {"do": "append", "name": part["name"], "at": part["at"], "data": part["data"]}, 60)
                if got.get("ok"):
                    self.vault.written(day, part)
                    self.vault.put("nas_at", round(time.time()))
                    continue
                if fixed:
                    raise RuntimeError(f"NAS 上的檔案一直對不起來：{part['name']}")
                fixed = True
                self._vault_alarm(day, part["name"], f"應該有 {part['at']} 位元組，現在是 {got.get('size')}")
        self.vault.put("nas_error", None)

    def _vault_alarm(self, day: str, name: str, why: str) -> None:
        ver = self.vault.restart(day)
        self.vault.put("alarm", {"t": round(time.time()), "name": name, "why": why})
        self.note("NAS 上的證據被動過", file=name, why=why)
        self.bridge.notify("NAS 上的證據被動過", f"{name}：{why}。已經另外寫一份完整的（第 {ver} 份），原本的留著。如果不是你自己刪或改的，要查是誰能碰 NAS。", "urgent", "vault")

    def vault_check(self, days: int = 7) -> dict[str, Any]:
        """驗封條，再把 NAS 上最近幾天的檔案跟手上的比一次。"""
        with self._vlock:
            return self._vault_check(days)

    def _vault_check(self, days: int) -> dict[str, Any]:
        v = self.vault.verify()
        if not v["ok"]:
            self.bridge.notify("證據的封條對不起來", f"樹莓派上第 {v['bad']} 筆紀錄被改過或少了。NAS 上的那份可以拿來比。", "urgent", "vault")
        bad = 0
        for day in self.vault.days(days):
            want = self.vault.expect(day)
            if not want:
                continue
            got = self.bridge.call("POST", "vault", {"do": "hash", "name": want["name"]}, 120)
            if got.get("sha") != want["sha"]:
                bad += 1
                self._vault_alarm(day, want["name"], "檔案不見了" if got.get("size") is None else "內容跟當初寫的不一樣")
        if bad:
            self.vault_copy()
        res = {"t": round(time.time()), "ok": v["ok"] and not bad, "days": len(self.vault.days(days)), "bad": bad, "seal": v["ok"]}
        self.vault.put("checked", res)
        return res

    def vault_run(self) -> None:
        with self._vlock:
            self._vault_run()

    def _vault_run(self) -> None:
        self.vault_collect()
        try:
            self.vault_copy()
        except (BridgeError, RuntimeError) as err:
            self.vault.put("nas_error", {"t": (self.vault.get("nas_error") or {}).get("t") or round(time.time()), "why": str(err)[:200]})
            raise

    # ---- 攻擊情報 ----
    def _tags(self) -> Callable[[str], list[str]]:
        feeds = {k: set((self.fw.s.get("feeds") or {}).get(k, {}).get("ips", [])) for k in routerfwmod.FEEDS}
        ai = set(self.fw.s.get("ai_block") or {})
        return lambda ip: [k for k, v in feeds.items() if ip in v] + (["claude"] if ip in ai else [])

    def skip(self) -> set[str]:
        return set(self.family()) | self.ours()

    def _fresh_geo(self) -> None:
        """位置資料庫由家庭中控每月下載：每天重開一次檔案，才讀得到新的。"""
        if time.time() - self._geo_at > 86400:
            self.geo, self.asn, self._geo_at = Geo(self.geo_dir), Asn(self.geo_dir), time.time()

    def keep_of(self, days: float) -> float:
        return max(self.keep, LONG_KEEP) if self.keep and days > storymod.DAYS else self.keep

    def stats(self, days: float, now: float | None = None, fresh: bool = False) -> dict[str, Any]:
        """一段時間的統計。「到現在為止」的（now 沒給）留 keep 秒：算一次要一到三秒，每開一次畫面就重算太慢。
        拿到的人不要改它（週報用的是另外給 now 算的那一份）。"""
        live, now = now is None, now or time.time()
        hit = self._stats.get(days) if live and not fresh else None
        if hit and 0 <= now - hit[0] < self.keep_of(days):
            return hit[1]
        self._fresh_geo()
        got = self.intel.stats(now - days * 86400, now, self.geo.lookup, self.asn.lookup, self._tags(), self.skip())
        if live:
            self._stats[days] = (now, got)
        return got

    def map(self, days: int, fresh: bool = False) -> dict[str, Any]:
        now = time.time()
        hit = None if fresh else self._maps.get(days)
        if hit and 0 <= now - hit[0] < self.keep_of(days):
            return hit[1]
        self._fresh_geo()
        ready = self.geo.ready
        pts, hidden = self.intel.map_points(now - days * 86400, now, self.geo.lookup, self.asn.lookup, self.skip()) if ready else ([], 0)
        got = {"ready": ready, "busy": False, "error": None, "points": pts, "hidden": hidden}
        if ready:
            self._maps[days] = (now, got)
        return got

    def warm(self, now: float) -> None:
        """每分鐘：把畫面一打開就會問的東西先算好，快過期的重算。這樣打開的人拿到的都是現成的，不用等。
        事件每分鐘重讀；統計每 keep 秒（長的 LONG_KEEP）。一項算不出來不影響其他的。"""
        def soon(at: float, d: float) -> bool:  # 下一次來之前會過期的，現在就重算
            return now - at >= max(0.0, self.keep_of(d) - 90)

        def do(what: str, fn: Callable[[], Any]) -> None:
            try:
                fn()
            except Exception as err:  # noqa: BLE001
                _LOGGER.info("預先整理%s：%s", what, err)
        order = sorted({storymod.DAYS, *WARM_DAYS})
        if soon((self._ans.get(storymod.DAYS) or (0.0,))[0], storymod.DAYS):  # 先算這個：下面的事件、攻擊分析都用它
            do("分析", lambda: self.analysis(now, fresh=True))
        do("事件", lambda: self.stories(now, fresh=True))
        for d in order:
            if soon((self._ans.get(d) or (0.0,))[0], d):
                do("分析", lambda d=d: self.analysis(now, d, fresh=True))
            do("攻擊分析", lambda d=d: self.attack_summary(now, d, fresh=True))
        for d in WARM_DAYS:
            if soon(self._stats.get(d, (0.0,))[0], d):
                do("統計", lambda d=d: self.stats(d, fresh=True))
        for d in sorted({*WARM_DAYS, *self._maps}):
            if soon(self._maps.get(d, (0.0,))[0], d):
                do("地圖", lambda d=d: self.map(d, fresh=True))

    def _secrets(self) -> dict[str, Any]:
        try:
            return json.loads((self.dir / "secrets.json").read_text("utf-8"))
        except (OSError, ValueError):
            return {}

    def abuse_key(self) -> str | None:
        return self._secrets().get("abuseipdb_key") or None

    def set_abuse_key(self, key: str) -> None:
        tmp = self.dir / "secrets.tmp"
        tmp.write_text(json.dumps({"abuseipdb_key": key} if key else {}), "utf-8")
        tmp.chmod(0o600)
        tmp.replace(self.dir / "secrets.json")

    async def report(self, now: float) -> dict[str, Any]:
        """這週的攻擊情報週報（Claude 寫，不推播）。"""
        week = await asyncio.to_thread(self.stats, 7, now)
        last = await asyncio.to_thread(self.stats, 7, now - 7 * 86400)
        key = self.abuse_key()
        if key:
            checks = await asyncio.to_thread(self.intel.abuse_check, key, [t["ip"] for t in week["top"][:10]], now)
            for t in week["top"]:
                if t["ip"] in checks:
                    t["abuse"] = checks[t["ip"]]
        keep = ("ips", "ports", "services", "logins", "users", "passwords", "paths", "tools", "countries", "exploit_ips", "who")
        reports = self.intel.s.get("reports") or []
        notes = [{"t": a["t"], "summary": a["summary"], "watch": [f"{i['what']}：{i.get('path') or i.get('ver') or i.get('user') or ''} → {i['meaning']}"
                                                                   for i in a["items"] if i.get("severity") in ("watch", "home")][:8]}
                 for a in self.intel.s.get("analyses") or [] if a["t"] >= now - 7 * 86400]
        for st in (week, last):  # 只送每種幾個 IP，和少見的（人、agent）是哪些
            st["who"] = {"ips": {w["label"]: w["ips"] for w in st["who"]}, "notable": [{"type": w["label"], **t} for w in st["who"] if w["type"] in ("person", "agent", "hybrid") for t in w["top"][:5]]}
        data = {**week, "last_week": {k: last[k] for k in keep}, "last_report": reports[-1] if reports else None, "analyses": notes[-20:]}
        got = await asyncio.to_thread(self.bridge.call, "POST", "claude", {"what": "weekly", "data": json.dumps(data, ensure_ascii=False, default=list)}, 120)
        rep = {**got, "t": round(now), "ips": week["ips"], "logins": week["logins"]}
        self.intel.s["reports"] = (reports + [rep])[-12:]
        self.intel.save()
        return rep

    async def analyze(self, now: float) -> dict[str, Any] | None:
        """把最近第一次看到的東西給 Claude 看（沒有新東西就不問）；衝著家裡有的設備才推播。"""
        since = self.intel.s.get("ai_at") or now - intelmod.AI_EVERY
        items = await asyncio.to_thread(self.intel.novel, since)
        if items:
            got = await asyncio.to_thread(self.bridge.call, "POST", "claude", {"what": "analyze", "data": json.dumps(items, ensure_ascii=False)}, 120)
        self.intel.s["ai_at"] = now
        if not items:
            self.intel.save()
            return None
        by = {i["key"]: i for i in got["items"]}
        rec = {"t": round(now), "summary": got["summary"], "notify": got["notify"], "notify_text": got["notify_text"],
               "items": [{**i, "meaning": (by.get(i["key"]) or {}).get("meaning", ""), "severity": (by.get(i["key"]) or {}).get("severity", "info")} for i in items]}
        self.intel.add_analysis(rec)
        self.intel.mark_seen(i["key"] for i in items)
        if got["notify"] and got["notify_text"]:
            await asyncio.to_thread(self.bridge.notify, "攻擊情報：有衝著家裡設備的手法", got["notify_text"] + "（細節在資安中心「攻擊情報」）", "high", "intel")
        return rec

    def report_due(self, now: float) -> bool:
        lt = time.localtime(now)
        if lt.tm_wday != INTEL_WEEKDAY or lt.tm_hour != INTEL_HOUR:
            return False
        last = (self.intel.s.get("reports") or [{}])[-1].get("t") or 0
        return now - last > 3 * 86400 and now - (self.intel.s.get("report_try") or 0) > 3600

    def overview(self) -> dict[str, Any]:
        """總覽：一眼看得到有沒有事、每個部分有沒有在跑。"""
        now = time.time()
        st = self.stats(1)  # 留著的那一份（給 now 的話每次都會重算，總覽要等一秒）
        s, fw = self.intel.status(), self.fw_status()
        who = {w["type"]: w["ips"] for w in st["who"]}
        last = s["analyses"][0] if s["analyses"] else None
        parts = [
            {"key": "decoy", "label": "誘餌", "ok": s["decoy_live"], "text": f"24 小時內 {st['decoy_ips']:,} 個 IP 碰過" if s["decoy_live"] else "超過 2 小時沒有新紀錄：可能停了"},
            {"key": "knock", "label": "敲門紀錄", "ok": bool(s["knock_at"]) and now - s["knock_at"] < 2 * 3600, "text": f"24 小時內 {st['knock_ips']:,} 個 IP 敲過路由器", "at": s["knock_at"]},
            {"key": "fw", "label": "路由器封鎖清單", "ok": not fw["error"] and bool(fw["pushed_at"]) and now - fw["pushed_at"] < 2 * FW_EVERY,
             "text": fw["error"] or f"{fw['n_block'] or 0:,} 筆", "at": fw["pushed_at"]},
            {"key": "app", "label": "跟家庭中控的連線", "ok": now - self.bridge.ctx_at < 900,
             "text": f"有 {len(self.bridge.pending)} 則通知還沒送出去" if self.bridge.pending else "正常" if now - self.bridge.ctx_at < 900 else "連不上：照樣收集和擋，通知先記著", "at": self.bridge.ctx_at or None},
        ]
        ins, va = self.inside.status(now), self.vault.status()
        late = va["nas_error"] and now - va["nas_error"]["t"] > 3 * 3600
        parts[1:1] = [{"key": "inside", "label": "家裡的誘餌", "ok": ins["alive"], "text": ("第一天先認識家裡的裝置，只有很可疑的才通知" if ins["learning"] else "有人碰就通知") if ins["alive"] else "沒有回應：可能停了", "at": None}]
        parts.insert(-1, {"key": "vault", "label": "證據複製到 NAS", "ok": bool(va["nas_at"]) and not late and (va["checked"] or {"ok": True})["ok"],
                          "text": f"寫不進 NAS：{va['nas_error']['why']}（先存在樹莓派，恢復再補）" if va["nas_error"] else f"{va['total']:,} 筆", "at": va["nas_at"]})
        ms = self.machines.status(now)
        if ms:
            quiet = [m["name"] for m in ms if m["late"]]
            tips = sum(not x["keep"] for m in ms for x in m["checkup"])
            parts.insert(2, {"key": "machines", "label": "電腦和 Jetson", "ok": not quiet, "text": f"{'、'.join(quiet)} 超過一小時沒回報" if quiet else f"{sum(bool(m['at']) for m in ms)} 台在回報" + (f"，健檢有 {tips} 件可以改" if tips else ""),
                             "at": max((m["at"] or 0 for m in ms), default=0) or None})
        day = [h for h in fw["hits"] if now - h["t"] < 86400]
        alerts = []
        if day:
            alerts.append({"tab": "fw", "need": "look", "text": f"24 小時內家裡有 {len({h['src'] for h in day})} 台裝置想連封鎖清單上的位址，已經擋下"})
        touched = [d for d in ins["devices"] if now - d["last"] < 86400 and not d["quiet"]]
        if touched:
            alerts.insert(0, {"tab": "inside", "need": "do", "text": f"{'、'.join(d['name'] for d in touched[:3])}{' 等' if len(touched) > 3 else ''} 碰了家裡的誘餌"})
        odd = [e for e in self.habits.s["events"] if not e.get("ok") and now - e["t"] < 7 * 86400]
        if odd:
            alerts.insert(0, {"tab": "inside", "need": "do", "text": f"{'、'.join(dict.fromkeys(n for e in odd for n in e['names'][:2]))[:60]} 有不尋常的連線"})
        todo = [i for i in self.kev.status(now)["gear"] if i["model"] and not i["done"]]
        if todo:
            alerts.insert(0, {"tab": "inside", "need": "do", "text": f"你家的 {todo[0]['model']} 有正在被攻擊的漏洞"})
        if va["alarm"] and not va["alarm"].get("seen") and now - va["alarm"]["t"] < 7 * 86400:
            alerts.insert(0, {"tab": "vault", "need": "do", "text": f"NAS 上的證據被動過：{va['alarm']['name']}"})
        try:
            todo = [m for m in self.stories(now) if m["open"]]
            alerts = [a for a in alerts if a["tab"] != "inside" or "漏洞" in a["text"]]  # 裝置的事都在事件裡：在那裡結案了，這裡就不再提
        except (BridgeError, ValueError):
            todo = []
        if todo:
            alerts[:0] = [{"tab": "story", "need": m["need"], "text": f"{m['who']}：{m['title']}", "word": m["risk"]["word"], "level": m["level"], "why": (m["risk"]["why"] or [{}])[0].get("text"), "key": m["key"]} for m in todo[:4]]
        if who.get("agent") or who.get("hybrid"):
            alerts.append({"tab": "intel", "need": "look", "text": f"有 {who.get('agent', 0) + who.get('hybrid', 0)} 個來源像 AI agent"})
        if who.get("person"):
            alerts.append({"tab": "intel", "need": "look", "text": f"有 {who['person']} 個來源像真人在操作"})
        if last and last.get("notify") and now - last["t"] < 86400:
            alerts.append({"tab": "intel", "need": "look", "text": last["notify_text"]})
        alerts.sort(key=lambda a: a["need"] != "do")  # 要處理的排前面（同一級照原本的順序）
        return {"now": round(now), "parts": parts, "alerts": alerts, "ips": st["ips"], "decoy_ips": st["decoy_ips"], "logins": st["logins"], "shells": st["shells"], "commands": st["commands"][:5],
                "who": who, "blocked": None if fw["counts"] is None else fw["counts"].get("block_in", 0) + fw["counts"].get("block_out", 0), "last": {"t": last["t"], "summary": last["summary"]} if last else None}

    # ---- 排程 ----
    async def tick(self, now: float, at: dict[str, float]) -> None:
        """每分鐘一次；每一項各自到時間才做，一項失敗不影響其他的。"""
        async def step(name: str, every: float, fn: Callable[[], Any]) -> None:
            if now - at.get(name, 0) < every:
                return
            at[name] = now
            try:
                got = fn()
                if asyncio.iscoroutine(got):
                    await got
            except BridgeError as err:
                _LOGGER.info("%s：%s", name, err)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("%s 失敗：%s", name, err)

        async def knocks() -> None:
            rows = intelmod.parse_knocks(await self.run_cmd(intelmod.KNOCK_CMD, timeout=60))
            await asyncio.to_thread(self.intel.add_knocks, rows, now)

        async def abuse() -> None:
            key = self.abuse_key()
            if key:
                fam, ours = self.family(), self.ours()
                await asyncio.to_thread(self.intel.abuse_report, key, now, None, lambda ip: routerfwmod.can_block(ip, fam, ours))

        async def weekly() -> None:
            if self.ctx.get("ai") and self.report_due(now):
                self.intel.s["report_try"] = now
                await self.report(now)

        async def ai() -> None:
            if self.ctx.get("ai") and now - (self.intel.s.get("ai_at") or 0) >= intelmod.AI_EVERY:
                await self.analyze(now)
        await step("家裡的狀況", 60, lambda: asyncio.to_thread(self.bridge.refresh, now))
        await step("補送通知", 60, lambda: asyncio.to_thread(self.bridge.flush))
        if self.router:
            await step("整段封鎖", 60, lambda: asyncio.to_thread(self.tell_new24))
        await step("誘餌", 300, lambda: asyncio.to_thread(self.intel.ingest_decoy))
        if self._todo and self.router:  # 剛剛路由器連不上的，再試一次
            self._start_apply()
        if self.router:
            await step("擋下的連線", 60, lambda: self.fw_watch_once(now))
            await step("擋下幾次", 600, lambda: self.fw_count(now))
            await step("敲門紀錄", intelmod.KNOCK_EVERY, knocks)
            await step("機器連到哪裡", 300, lambda: self.habits_flows(now))
            await step("機器查的網址", 600, lambda: self.habits_sites(now))
            if now - (self.fw.s.get("pushed_at") or 0) >= FW_EVERY:
                await step("封鎖清單", 1800, self.fw_push)
        await step("證據", 600, lambda: asyncio.to_thread(self.vault_run))
        if time.localtime(now).tm_hour == 5:  # 每天清晨 5 點多驗一次
            await step("驗證據", 7200, lambda: asyncio.to_thread(self.vault_check))
        if now - self.kev.s["at"] >= kevmod.EVERY:
            await step("正在被攻擊的漏洞", 3600, lambda: self.kev_update(now))
        await step("路由器和 NAS 的版本", vermod.EVERY, lambda: self.versions_update(now))
        if self.kev.want_fix(now):
            await step("哪一版修好", 3600, lambda: self.kev_fixes(now))
        await step("對誘餌", 600, lambda: asyncio.to_thread(self.explain_decoy, now))
        await step("電腦回報", 300, lambda: asyncio.to_thread(self.machine_silent, now))
        last = self.drill.s["runs"][-1]["t"] if self.drill.s["runs"] else None
        if drillmod.due(last, now):
            await step("演習", 6 * 3600, lambda: self.run_drill(now))
        await step("清舊證據", 86400, lambda: asyncio.to_thread(self.vault.prune, now))
        await step("AbuseIPDB", 3600, abuse)
        await step("清舊資料", 86400, lambda: asyncio.to_thread(self.intel.prune, now))
        await step("即時分析", 600, ai)
        await step("週報", 600, weekly)

    async def loop(self) -> None:
        at: dict[str, float] = {}
        side = [asyncio.create_task(self.inside_loop()), asyncio.create_task(self.warm_loop())]
        try:
            await self._ticks(at)
        finally:
            for t in side:
                t.cancel()

    async def warm_loop(self) -> None:
        """自己一條：上面的排程裡有要等很久的（路由器、NAS、Claude），不能讓畫面的資料跟著等。"""
        self._loop = asyncio.get_running_loop()
        await asyncio.sleep(6)
        while True:
            self._poke.clear()
            try:
                await asyncio.to_thread(self.warm, time.time())
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("預先整理失敗：%s", err)
            with contextlib.suppress(asyncio.TimeoutError):
                await asyncio.wait_for(self._poke.wait(), 60)
            await asyncio.sleep(0.3)  # 連按好幾下：併成一次

    async def _ticks(self, at: dict[str, float]) -> None:
        await asyncio.sleep(5)
        while True:
            await self.tick(time.time(), at)
            await asyncio.sleep(60)
