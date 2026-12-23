"""每月演習：真的去碰一下每個偵測器，看它有沒有反應；再發一則通知，確認手機收得到。

- 只碰自己家的東西：假 NAS、誘餌、路由器、樹莓派自己；外面只連一次 1.1.1.1（公共 DNS），不碰攻擊者
- 演習碰出來的紀錄不算事件、不進攻擊統計
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import secrets
import socket
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import TYPE_CHECKING, Any

from . import habits as habitsmod
from . import story as storymod

if TYPE_CHECKING:
    from .core import Core

LURE = "10.0.2.43"
SAFE = "1.1.1.1"
DECOY = "http://127.0.0.1:18080"
HOUR = 20  # 每個月第一天晚上 8 點以後
WAIT = 20.0


def due(last: float | None, now: float) -> bool:
    """這個月還沒做過，而且已經過了 1 號晚上 8 點（那時沒開機，晚一點補做）。半夜不發通知。"""
    n = time.localtime(now)
    if not 9 <= n.tm_hour < 22 or (n.tm_mday == 1 and n.tm_hour < HOUR):
        return False
    if not last:
        return n.tm_mday == 1  # 剛裝好不要突然發通知：等下個月 1 號，或自己按
    return time.strftime("%Y-%m", time.localtime(last)) != time.strftime("%Y-%m", n)


class Drill:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "drill.json"
        self.s: dict[str, Any] = {"runs": [], "lessons": {}}
        self.busy = False
        try:
            self.s.update(json.loads(self.path.read_text("utf-8")))
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, ensure_ascii=False), "utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    def seen(self, t: int, ok: bool) -> bool:
        """通知有沒有到手機，只有人知道。"""
        r = next((r for r in self.s["runs"] if r["t"] == t), None)
        if not r:
            return False
        r["seen"] = ok
        self.save()
        return True

    def lesson(self, i: str, on: bool, now: float) -> None:
        if on and len(self.s["lessons"]) < 100:
            self.s["lessons"][i[:30]] = round(now)
        elif not on:
            self.s["lessons"].pop(i, None)
        self.save()

    def status(self, now: float) -> dict[str, Any]:
        return {"busy": self.busy, "runs": self.s["runs"][::-1], "lessons": self.s["lessons"]}

    # ---- 一項一項試 ----
    async def _lure(self, core: Core) -> tuple[bool | None, str]:
        if not core.router:
            return None, "沒有設定路由器，試不了"
        if not core.inside.alive():
            return False, "假 NAS 沒有在跑"
        ip = str((core.ctx.get("router") or {}).get("host"))
        core.inside.drill = {"ip": ip, "until": time.time() + WAIT + 15, "hit": 0}
        t0 = time.time()
        try:
            await core.run_cmd(f"nc -w 3 {LURE} 80 </dev/null >/dev/null 2>&1; true", timeout=15)
            while time.time() - t0 < WAIT:
                if core.inside.drill["hit"]:
                    return True, f"從路由器碰了一下，{max(1, round(time.time() - t0))} 秒就發現了"
                await asyncio.sleep(1)
            return False, "從路由器碰了一下，沒有發現"
        finally:
            core.inside.drill = {**core.inside.drill, "until": time.time() + 10}  # 晚一點才寫進來的也算演習

    async def _decoy(self, core: Core) -> tuple[bool | None, str]:
        mark = f"/drill-{secrets.token_hex(6)}"

        def knock() -> None:
            try:
                urllib.request.urlopen(DECOY + mark, timeout=8).read(100)
            except urllib.error.HTTPError:
                pass  # 誘餌回 404 也算有開

        def found() -> bool:
            f = core.intel.decoy_file
            with open(f, "rb") as h:
                h.seek(max(0, f.stat().st_size - 300_000))
                return mark.encode() in h.read()
        try:
            await asyncio.to_thread(knock)
        except OSError:
            return False, "誘餌連不上"
        for _ in range(10):
            if await asyncio.to_thread(found):
                return True, "敲了誘餌的假網頁，有記到"
            await asyncio.sleep(1)
        return False, "敲了誘餌的假網頁，沒有記到"

    async def _router(self, core: Core) -> tuple[bool | None, str]:
        if not core.router:
            return None, "沒有設定路由器，試不了"
        out = await core.run_cmd("iptables -S HC_FWD; ipset list -t hc_block")
        n = re.search(r"entries: (\d+)", out)
        if "--match-set hc_block src -j DROP" not in out or not n or int(n.group(1)) < 1000:
            return False, "路由器上的封鎖規則不見了，或清單是空的"
        return True, f"規則在，清單有 {int(n.group(1)):,} 筆"

    async def _link(self, core: Core) -> tuple[bool | None, str]:
        """樹莓派連一次 1.1.1.1，假裝它是攻擊者：看路由器的連線表抓不抓得到。"""
        if not core.router:
            return None, "沒有設定路由器，試不了"

        def dial() -> socket.socket:
            return socket.create_connection((SAFE, 443), timeout=8)
        s = await asyncio.to_thread(dial)
        try:
            me, port = s.getsockname()[:2]
            rows = [r for r in habitsmod.parse_flows(await core.run_cmd(habitsmod.FLOW_CMD)) if r[1] == me and r[2] == SAFE and r[3] == port]
        finally:
            s.close()
        with tempfile.TemporaryDirectory() as d:  # 用另一份，不記到真的事件裡
            hit = storymod.Story(Path(d)).link(rows, {SAFE: "演習"}, core.ctx.get("devs") or [], time.time())
        return (True, "假裝 1.1.1.1 是攻擊者，樹莓派一連就抓到") if hit else (False, "連了假裝的攻擊者，沒有抓到")

    async def _vault(self, core: Core) -> tuple[bool | None, str]:
        r = await asyncio.to_thread(core.vault_check)
        return (True, f"封條沒被動過，跟 NAS 上最近 {r['days']} 天的一樣") if r["ok"] else (False, "證據對不起來，到「證據保險箱」看")

    async def _machines(self, core: Core) -> tuple[bool | None, str]:
        ms = core.machines.status(time.time())
        if not ms:
            return None, "還沒加任何電腦"
        never, late = [m["name"] for m in ms if not m["at"]], [m["name"] for m in ms if m["late"]]
        if never or late:
            return False, "、".join([f"{n} 還沒回報過" for n in never] + [f"{n} 超過一小時沒回報" for n in late])
        return True, f"{len(ms)} 台都有回報"

    async def _notify(self, core: Core) -> tuple[bool | None, str]:
        await asyncio.to_thread(core.bridge.notify, "演習：這是測試通知", "資安中心每月演習。看到這則就代表警告到得了你的手機，到資安中心「練習」按「有收到」。不用做別的。", "high", "drill")
        return (False, "送不出去，先記著") if core.bridge.pending else (True, "送出去了")

    async def run(self, core: Core, now: float) -> dict[str, Any]:
        if self.busy:
            raise ValueError("正在演習，等一下")
        self.busy = True
        try:
            rows = []
            for key, label, fn in (("lure", "家裡的假 NAS", self._lure), ("decoy", "外面的誘餌", self._decoy), ("router", "路由器的封鎖清單", self._router),
                                   ("link", "家裡的裝置連到攻擊者", self._link), ("vault", "證據保險箱", self._vault), ("machines", "電腦和 Jetson 的回報", self._machines),
                                   ("notify", "通知到手機", self._notify)):
                try:
                    ok, text = await fn(core)
                except Exception as err:  # noqa: BLE001
                    ok, text = False, f"試的時候出錯：{str(err)[:120]}"
                rows.append({"key": key, "label": label, "ok": ok, "text": text})
            r = {"t": round(now), "rows": rows, "seen": None}
            self.s["runs"] = [*self.s["runs"], r][-12:]
            self.save()
            return r
        finally:
            self.busy = False
