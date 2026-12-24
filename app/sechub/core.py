"""資安中心的工作：收集誘餌和敲門紀錄、更新路由器的封鎖清單、請 Claude 分析（透過家庭中控）。

2026-12-23 從 plughub/main.py 搬過來；判斷的程式（plughub/intel.py、routerfw.py、attacker.py、geoip.py）兩邊共用。
"""
from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import os
import platform
import shutil
import threading
import time
from collections import Counter
from pathlib import Path
from typing import Any, Callable

from plughub import intel as intelmod
from plughub import routerfw as routerfwmod
from plughub.dnsflow import COUNTRY, classify
from plughub.geoip import Asn, Geo

from . import habits as habitsmod
from . import kev as kevmod
from .bridge import Bridge, BridgeError
from . import checkup
from . import versions as vermod
from . import story as storymod
from . import drill as drillmod
from .inside import MANY_PORTS, PORTS, Inside
from .machines import Machines
from .vault import Vault

_LOGGER = logging.getLogger(__name__)

FW_EVERY = 6 * 3600
INTEL_WEEKDAY, INTEL_HOUR = 0, 9  # 每週一早上 9 點多寫週報
JET_QUIET = {("UDP", 123)}  # Jetson 對時被擋是正常的（DNS 已經導到樹莓派），不通知
MOVE = ("intel.db", "intel.json", "routerfw.json", "router_known_hosts", "secrets.json")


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

    async def _quick(self, cmd: str) -> None:
        """馬上改路由器上的清單；失敗也沒關係：已經記下來，下次更新清單會帶上。"""
        if self.router:
            try:
                await self.run_cmd(cmd)
            except Exception as err:  # noqa: BLE001
                _LOGGER.info("路由器的封鎖清單等下次更新：%s", err)

    # ---- 路由器防火牆 ----
    def fw_status(self) -> dict[str, Any]:
        return {**self.fw.status(), "n_tw": self.fw.s.get("n_tw"), "n_block": self.fw.s.get("n_block"), "n_attack": self.fw.s.get("n_attack")}

    async def fw_push(self) -> None:
        if not self.router or self.fw.busy:
            return
        self.fw.busy = True
        try:
            now = time.time()
            await asyncio.to_thread(self.bridge.refresh, now, True)
            if not self.bridge.ctx_at:
                raise RuntimeError("還不知道家人用過哪些 IP，先不更新（怕把家人擋在外面）")
            await asyncio.to_thread(self.fw.fetch, now)
            attack = [ip for ip in self.ctx.get("attack") or [] if ip not in self.ours()]
            tw, block = await asyncio.to_thread(self.fw.lists, self.family(), attack)
            out = await self.run_cmd(routerfwmod.PUSH_CMD + routerfwmod.COUNT_CMD, timeout=90, data=self.fw.push_input(tw, block))
            self.fw.s.update(pushed_at=round(now), error=None, counts=routerfwmod.parse_counts(out), n_tw=len(tw), n_block=len(block), n_attack=len(attack))
        except Exception as err:  # noqa: BLE001
            self.fw.s["error"] = str(err)[:200]
            _LOGGER.warning("更新路由器防禦清單失敗：%s", err)
        finally:
            self.fw.busy = False
            self.fw.save()

    async def block(self, net: str, why: str) -> None:
        net = routerfwmod.check_net(net, self.family(), self.ours())
        self.fw.manual_add(net, why or "自己加的", time.time())
        self.note("封鎖", net=net, why=why)
        await self._quick(routerfwmod.quick_net_cmd(net, True))

    async def unblock_net(self, net: str) -> bool:
        if not self.fw.manual_del(net):
            return False
        self.note("解除封鎖", net=net)
        await self._quick(routerfwmod.quick_net_cmd(net, False))
        return True

    async def allow(self, ip: str) -> None:
        self.fw.ai_del(ip, time.time())
        self.note("不要封", net=ip)
        await self._quick(routerfwmod.quick_cmd(ip, False))

    async def ai_block(self, ip: str, why: str) -> dict[str, Any] | None:
        """家庭中控的 Claude 判定是真的攻擊：封 30 天。家人用過的、家裡自己的、公共 DNS 不封。"""
        now = time.time()
        await asyncio.to_thread(self.bridge.refresh, now, True)
        if not self.router or not routerfwmod.can_block(ip, self.family(), self.ours()) or not self.fw.ai_add(ip, why, now):
            return None
        self.note("Claude 判定後自動封鎖", net=ip, why=why)
        await self._quick(routerfwmod.quick_cmd(ip, True))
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
        for x in self.story.link(rows, bad, devs, now):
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
        self.note("演習", ok=not bad, bad=bad)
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

    # ---- 事件（串起來看）----
    def attackers(self, now: float, days: int = storymod.DAYS) -> dict[str, str]:
        """真的動手過的外面 IP → 做了什麼（只是敲門、看一眼的不算：雲端主機的 IP 常換人用）。"""
        out = {}
        for ip, d in self._decoy_by_ip(now - days * 86400).items():
            if d["logins"] >= 3 or d["shells"]:
                out[ip] = f"在誘餌猜過 {d['logins']} 次密碼" + (f"、進過假系統 {d['shells']} 次" if d["shells"] else "")
        for ip in self.ctx.get("attack") or []:
            out.setdefault(ip, "對家裡的 App 發動過攻擊")
        return {ip: t for ip, t in out.items() if ip not in self.skip()}

    def _decoy_by_ip(self, since: float) -> dict[str, dict[str, Any]]:
        with self.intel._lock:
            rows = self.intel.db.execute("""SELECT ip, MIN(t), MAX(t), SUM(kind='login'), SUM(kind='shell'), SUM(kind='cmd'), SUM(kind='relay'), SUM(kind IN ('request','raw')),
                SUM(kind='mcp' AND method LIKE 'tools/call%'), MIN(CASE WHEN kind IN ('shell','cmd') THEN t END) FROM decoy WHERE t >= ? GROUP BY ip""", (since,)).fetchall()
        return {r[0]: dict(zip(("first", "last", "logins", "shells", "cmds", "relays", "reqs", "mcp", "in"), r[1:])) for r in rows}

    def story_sources(self, now: float) -> dict[str, Any]:
        since = now - storymod.DAYS * 86400
        with self.intel._lock:
            kn = self.intel.db.execute("SELECT DISTINCT ip, day, port FROM knock WHERE day >= ?", (time.strftime("%Y-%m-%d", time.localtime(since)),)).fetchall()
        knock: dict[str, dict[str, Any]] = {}
        for ip, day, port in kn:
            knock.setdefault(ip, {"days": {}})["days"].setdefault(day, set()).add(port)
        for k in knock.values():
            k["ports"], k["first"] = len(set().union(*k["days"].values())), time.mktime(time.strptime(min(k["days"]), "%Y-%m-%d"))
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
            d = door.setdefault(r["ip"], {"first": r["t"], "last": r["t"], "kinds": Counter(), "paths": []})
            d["first"], d["last"] = min(d["first"], r["t"]), max(d["last"], r["t"])
            d["kinds"][r["kind"]] += 1
            if r.get("path") and len(d["paths"]) < 8 and r["path"] not in d["paths"]:
                d["paths"].append(r["path"])
        inside: list[tuple[str, dict[str, Any]]] = []
        st = storymod._step
        for d in self.inside.status(now)["devices"]:
            what = f"想登入假的 NAS {d['logins']} 次" if d["logins"] else f"碰了假的 NAS（{'、'.join(PORTS.get(p['port'], str(p['port'])) for p in d['ports'][:4])}）"
            inside.append((d["name"], st(d["first"], "家裡的誘餌", what, "high" if d["logins"] or len(d["ports"]) >= MANY_PORTS else "mid", done=d["quiet"] and not d["logins"], end=d["last"])))
        for e in self.habits.s["events"]:
            text = {"site": f"第一次連到 {e.get('site')}", "org": f"第一次連到 {e.get('org')}（{e.get('port')} 埠）", "port": f"往外連 {e.get('ip')} 的 {e.get('port')} 埠：{e.get('why')}",
                    "upload": f"一天往外傳了 {e.get('mb')} MB，平常最多 {e.get('usual')} MB"}[e["what"]]
            for n in e["names"][:5]:
                inside.append((n, st(e["t"], "機器的習慣", text, "high" if e["what"] == "port" else "mid", done=bool(e.get("ok")))))
        allow = set(self.fw.s.get("ai_allow") or {})
        hits: dict[tuple[str, str], list[dict[str, Any]]] = {}
        for h in self.fw.s.get("hits") or []:
            hits.setdefault((self._hit_name(h), h["what"]), []).append(h)
        for (n, what), hs in hits.items():
            dst = "、".join(dict.fromkeys(h["dst"] for h in hs))[:60]
            inside.append((n, st(min(h["t"] for h in hs), "路由器", f"想連{'封鎖清單裡的' if what == 'out' else '不准的埠：'} {dst}，擋下 {len(hs)} 次", "mid", done=all(h["dst"] in allow for h in hs), end=max(h["t"] for h in hs))))
        for n, e in self.machines.events(since):
            inside.append((n, st(e["t"], "電腦回報", e["text"] + ("（已經好了）" if e.get("gone") else ""), e["level"], done=bool(e.get("ok") or e.get("gone")))))
        code, raw = self.bridge.raw("GET", "/api/secwatch", None, 30)
        sw = json.loads(raw) if code == 200 else {}
        return {"alias": self.machines.alias(), "findings": [*(sw.get("findings") or []), *(sw.get("background") or [])], "decoy": {ip: d for ip, d in self._decoy_by_ip(since).items() if ip not in skip}, "door": door,
                "knock": {ip: k for ip, k in knock.items() if ip not in skip}, "blocks": blocks, "inside": inside, "links": self.story.s["links"],
                "names": sorted({d["name"] for d in self.ctx.get("devs") or [] if d.get("name")}, key=len, reverse=True)}

    def stories(self, now: float | None = None, fresh: bool = False) -> list[dict[str, Any]]:
        now = now or time.time()
        if fresh or now - self._story[0] > 60:
            self._story = (now, storymod.build(self.story_sources(now), self.story.s["closed"], now))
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

    def stats(self, days: float, now: float | None = None) -> dict[str, Any]:
        now = now or time.time()
        self._fresh_geo()
        return self.intel.stats(now - days * 86400, now, self.geo.lookup, self.asn.lookup, self._tags(), self.skip())

    def map(self, days: int) -> dict[str, Any]:
        now = time.time()
        self._fresh_geo()
        ready = self.geo.ready
        pts, hidden = self.intel.map_points(now - days * 86400, now, self.geo.lookup, self.asn.lookup, self.skip()) if ready else ([], 0)
        return {"ready": ready, "busy": False, "error": None, "points": pts, "hidden": hidden}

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
        st = self.stats(1, now)
        s, fw = self.intel.status(), self.fw_status()
        who = {w["type"]: w["ips"] for w in st["who"]}
        last = s["analyses"][0] if s["analyses"] else None
        parts = [
            {"key": "decoy", "label": "誘餌", "ok": s["decoy_live"], "text": f"24 小時內 {st['decoy_ips']} 個 IP 碰過" if s["decoy_live"] else "24 小時沒有紀錄：可能停了"},
            {"key": "knock", "label": "敲門紀錄", "ok": bool(s["knock_at"]) and now - s["knock_at"] < 2 * 3600, "text": f"{st['knock_ips']} 個 IP 敲過路由器", "at": s["knock_at"]},
            {"key": "fw", "label": "路由器封鎖清單", "ok": not fw["error"] and bool(fw["pushed_at"]) and now - fw["pushed_at"] < 2 * FW_EVERY,
             "text": fw["error"] or f"{fw['n_block'] or 0} 筆", "at": fw["pushed_at"]},
            {"key": "app", "label": "跟家庭中控的連線", "ok": now - self.bridge.ctx_at < 900,
             "text": f"有 {len(self.bridge.pending)} 則通知還沒送出去" if self.bridge.pending else "正常" if now - self.bridge.ctx_at < 900 else "連不上：照樣收集和擋，通知先記著", "at": self.bridge.ctx_at or None},
        ]
        ins, va = self.inside.status(now), self.vault.status()
        late = va["nas_error"] and now - va["nas_error"]["t"] > 3 * 3600
        parts[1:1] = [{"key": "inside", "label": "家裡的誘餌", "ok": ins["alive"], "text": ("第一天先認識家裡的裝置，只有很可疑的才通知" if ins["learning"] else "有人碰就通知") if ins["alive"] else "沒有回應：可能停了", "at": None}]
        parts.insert(-1, {"key": "vault", "label": "證據複製到 NAS", "ok": bool(va["nas_at"]) and not late and (va["checked"] or {"ok": True})["ok"],
                          "text": f"寫不進 NAS：{va['nas_error']['why']}（先存在樹莓派，恢復再補）" if va["nas_error"] else f"{va['total']} 筆", "at": va["nas_at"]})
        ms = self.machines.status(now)
        if ms:
            quiet = [m["name"] for m in ms if m["late"]]
            tips = sum(not x["keep"] for m in ms for x in m["checkup"])
            parts.insert(2, {"key": "machines", "label": "電腦和 Jetson", "ok": not quiet, "text": f"{'、'.join(quiet)} 超過一小時沒回報" if quiet else f"{sum(bool(m['at']) for m in ms)} 台在回報" + (f"，健檢有 {tips} 件可以改" if tips else ""),
                             "at": max((m["at"] or 0 for m in ms), default=0) or None})
        day = [h for h in fw["hits"] if now - h["t"] < 86400]
        alerts = []
        if day:
            alerts.append({"tab": "fw", "text": f"24 小時內家裡有 {len({h['src'] for h in day})} 台裝置想連壞位址，已經擋下"})
        touched = [d for d in ins["devices"] if now - d["last"] < 86400 and not d["quiet"]]
        if touched:
            alerts.insert(0, {"tab": "inside", "text": f"{'、'.join(d['name'] for d in touched[:3])}{' 等' if len(touched) > 3 else ''} 碰了家裡的誘餌"})
        odd = [e for e in self.habits.s["events"] if not e.get("ok") and now - e["t"] < 7 * 86400]
        if odd:
            alerts.insert(0, {"tab": "inside", "text": f"{'、'.join(dict.fromkeys(n for e in odd for n in e['names'][:2]))[:60]} 有不尋常的連線"})
        todo = [i for i in self.kev.status(now)["gear"] if i["model"] and not i["done"]]
        if todo:
            alerts.insert(0, {"tab": "inside", "text": f"你家的 {todo[0]['model']} 有正在被攻擊的漏洞"})
        if va["alarm"] and now - va["alarm"]["t"] < 7 * 86400:
            alerts.insert(0, {"tab": "vault", "text": f"NAS 上的證據被動過：{va['alarm']['name']}"})
        try:
            todo = [m for m in self.stories(now) if m["open"]]
            alerts = [a for a in alerts if a["tab"] != "inside" or "漏洞" in a["text"]]  # 裝置的事都在事件裡：在那裡結案了，這裡就不再提
        except (BridgeError, ValueError):
            todo = []
        if todo:
            alerts[:0] = [{"tab": "story", "text": f"{m['who']}：{m['title']}"} for m in todo[:4]]
        if who.get("agent") or who.get("hybrid"):
            alerts.append({"tab": "intel", "text": f"有 {who.get('agent', 0) + who.get('hybrid', 0)} 個來源像 AI agent"})
        if who.get("person"):
            alerts.append({"tab": "intel", "text": f"有 {who['person']} 個來源像真人在操作"})
        if last and last.get("notify") and now - last["t"] < 86400:
            alerts.append({"tab": "intel", "text": last["notify_text"]})
        return {"now": round(now), "parts": parts, "alerts": alerts, "ips": st["ips"], "decoy_ips": st["decoy_ips"], "logins": st["logins"], "shells": st["shells"], "commands": st["commands"][:5],
                "who": who, "blocked": (fw["counts"] or {}).get("block_in", 0) + (fw["counts"] or {}).get("block_out", 0), "last": {"t": last["t"], "summary": last["summary"]} if last else None}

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
        await step("誘餌", 300, lambda: asyncio.to_thread(self.intel.ingest_decoy))
        if self.router:
            await step("擋下的連線", 60, lambda: self.fw_watch_once(now))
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
        inside = asyncio.create_task(self.inside_loop())
        try:
            await self._ticks(at)
        finally:
            inside.cancel()

    async def _ticks(self, at: dict[str, float]) -> None:
        await asyncio.sleep(5)
        while True:
            await self.tick(time.time(), at)
            await asyncio.sleep(60)
