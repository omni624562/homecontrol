"""讀 ASUS 路由器（AiMesh）的連線裝置清單：誰連在哪一台、哪個頻段、訊號多強。

用 SSH 金鑰登入路由器，開一條一直連著的連線，路由器那邊跑一個小迴圈：
- 每 4 秒：每個 Wi-Fi 裝置的即時訊號強度（wl assoclist / rssi）；每分鐘：累計用量
  主路由器和 AiMesh 節點各開一條，讀法一樣。節點那條斷了就退回下面這份清單
- 每 12 秒（下面這些只有主路由器有）：/tmp/clientlist.json（主路由器＋節點的所有裝置，節點的資料大約 10～20 秒更新一次）
- 每 2 分鐘：裝置名稱、廠商（/jffs/nmp_cl_json.js）、AiMesh 節點清單、在路由器上自訂的名稱、DDNS 名稱和連接埠轉送規則（給「在外面用」看）

只讀，不會改路由器任何設定。資料只留在樹莓派上。
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import time
from typing import Any, Callable

_LOGGER = logging.getLogger(__name__)

KEY = os.environ.get("PLUGHUB_ROUTER_KEY", "/keys/router")
LIVE_EVERY = 4  # 秒
LIVE_OK = 15  # 秒內有讀數就算即時

# 在路由器上跑的迴圈（BusyBox sh）
# 這支腳本在路由器上一直跑。連線斷了它不一定會跟著停（dropbear 不保證），以前每次重啟家庭中控就多留一支，
# 積了幾百支把路由器拖垮過。所以：開頭先收掉上一支（認第二行的 IFS_= 才殺，不會誤殺別的），每一輪再看連線的那一端還在不在。
SCRIPT = r"""
IFS_=""
FULL=1
P=/tmp/.homehub.pid
if [ -r $P ]; then
  read o < $P
  if [ -n "$o" ] && [ "$o" != "$$" ] && [ -r /proc/$o/cmdline ]; then
    { read -r l1; read -r l2; } < /proc/$o/cmdline 2>/dev/null
    case "$l2" in IFS_=*) kill $o 2>/dev/null; sleep 1; kill -9 $o 2>/dev/null;; esac
  fi
fi
echo $$ > $P
for b in 0 1 2 3; do
  nb=$(nvram get wl${b}_nband); nb=${nb:-0}
  for i in $(nvram get wl${b}_vifs) wl$b; do
    wl -i $i ssid >/dev/null 2>&1 || continue
    s=$(nvram get ${i}_ssid)
    IFS_="$IFS_ $i"
    echo "I $i $nb $s"
  done
done
n=0
while true; do
  [ -d /proc/$PPID ] || exit 0
  echo "@T $(date +%s)" || exit 0
  for i in $IFS_; do
    for m in $(wl -i $i assoclist 2>/dev/null | awk '{print $2}'); do
      echo "R $i $m $(wl -i $i rssi $m 2>/dev/null)"
    done
  done
  if [ $FULL = 1 ] && [ $((n % 3)) -eq 0 ]; then echo "@M $(tr -d '\n' < /tmp/allwclientlist.json 2>/dev/null)"; echo "@L $(tr -d '\n' < /tmp/clientlist.json)"; fi
  if [ $((n % 15)) -eq 0 ]; then
    for i in $IFS_; do
      for m in $(wl -i $i assoclist 2>/dev/null | awk '{print $2}'); do
        echo "T $m $(wl -i $i sta_info $m 2>/dev/null | awk '/tx total bytes|rx data bytes/{s+=$NF} END{printf "%.0f", s}')"
      done
    done
  fi
  if [ $FULL = 1 ] && [ $((n % 30)) -eq 0 ]; then
    echo "@N $(tr -d '\n' < /jffs/nmp_cl_json.js)"
    echo "@D $(nvram get cfg_device_list)"
    echo "@C $(nvram get custom_clientlist)"
    echo "@W $(nvram get ddns_enable_x) $(nvram get ddns_hostname_x)"
    echo "@V $(nvram get vts_enable_x) $(nvram get vts_rulelist)"
  fi
  echo "@E"
  n=$((n + 1))
  sleep 4
done
"""


NODE_SCRIPT = SCRIPT.replace("\nFULL=1\n", "\nFULL=0\n", 1)  # 節點：只讀訊號和用量，名稱和清單以主路由器的為準
NBAND = {"2": "2.4G", "1": "5G", "4": "6G"}  # 路由器的 wlX_nband；不能用 wl 編號猜（RT-BE92U 的 wl2 是 6 GHz）


def band_name(key: str) -> str:
    """clientlist.json 的頻段名稱：2G、5G_1、6G…"""
    k = key.upper()
    if k.startswith("2G"):
        return "2.4G"
    if k.startswith("5G"):
        return "5G"
    if k.startswith("6G"):
        return "6G"
    return ""


def mlo_links(mac: str, info: dict[str, Any]) -> set[str]:
    """nmp_cl_json 裡 Wi-Fi 7 裝置各頻段的 link MAC（mlo_2G_mac、mlo_5G_mac、mlo_6G_mac…）。

    mlo_all_mac 不用：路由器常把別台的 MAC 留在裡面（例如虛擬機的那筆列著筆電的 MAC）。
    """
    main = norm(mac)
    links = {norm(str(v)) for k, v in info.items()
             if k.startswith("mlo_") and k.endswith("_mac") and k != "mlo_all_mac" and v and str(v).count(":") == 5}
    links.discard(main)
    return links


def read_forwards(raw: str) -> list[dict[str, Any]]:
    """虛擬伺服器（連接埠轉送）規則：<名稱>外部埠>內部IP>內部埠>協定>…"""
    out = []
    for part in raw.split("<"):
        f = part.split(">")
        if len(f) >= 5 and f[1] and f[2]:
            out.append({"name": f[0], "ext": f[1], "ip": f[2], "port": f[3] or f[1], "proto": f[4]})
    return out


def norm(mac: str) -> str:
    return mac.strip().upper()


class Router:
    def __init__(self, cfg: Callable[[], dict[str, Any]], known_hosts: str, on_update: Callable[[str], None]) -> None:
        self._cfg = cfg
        self._known_hosts = known_hosts
        self._on_update = on_update
        self.ok = False
        self.error: str | None = None
        self.updated = 0.0
        self.nodes: list[dict[str, Any]] = []  # [{mac, model, ip, main}]
        self.wan: dict[str, Any] = {}  # {ddns: 名稱或 None, forwards: [{name, ext, ip, port, proto}]}（只讀）
        self.clients: dict[str, dict[str, Any]] = {}  # MAC → {mac, node, band, ssid, rssi, ip, wired, seen}
        self.names: dict[str, dict[str, Any]] = {}  # MAC → {name, vendor, custom}
        # Wi-Fi 7（MLO）的手機：每個頻段的連線用另一個 MAC（link），路由器管理頁顯示的是主 MAC（MLD）。
        # 即時資料只看得到 link MAC，這裡記 link → 主 MAC，全部算到主 MAC 上。
        self.alias: dict[str, str] = {}
        self._conflicts: dict[str, list[str]] = {}
        self._claimed: dict[str, str] = {}  # 名稱檔裡沒有衝突的對照
        # 即時清單直接寫的 link → 主 MAC（mld_mac）：連線當下的事實，比名稱檔裡可能過期的紀錄可靠。會存起來，重開還記得
        self.mld: dict[str, str] = {}
        self.ifaces: dict[str, dict[str, str]] = {}  # wl0.1 → {band, ssid}
        # MAC（節點量的是「MAC@節點」，兩台的計數器是分開的）→ 累計位元組（下載＋上傳），每分鐘讀一次；hub 讀完會清掉
        self.traffic: dict[str, int] = {}
        self._procs: dict[str | None, asyncio.subprocess.Process] = {}  # None 是主路由器，其他用節點的 IP
        self._fed: dict[str | None, float] = {}  # 每一台最後一次送來即時資料的時間
        self._prev: dict[str | None, set[str]] = {}  # 每一台上一輪看到的裝置

    @property
    def configured(self) -> bool:
        c = self._cfg()
        return bool(c.get("host") and c.get("user")) and os.path.exists(KEY)

    def main_mac(self) -> str | None:
        return next((n["mac"] for n in self.nodes if n["main"]), None)

    async def run(self) -> None:
        delay = 5
        while True:
            if not self.configured:
                self.ok = False
                self.error = "還沒設定" if os.path.exists(KEY) else "找不到登入路由器的金鑰"
                await asyncio.sleep(30)
                continue
            started = time.monotonic()
            try:
                await self._session()
            except asyncio.CancelledError:
                await self._kill()
                raise
            except Exception as err:  # noqa: BLE001
                self.error = str(err)[:200]
                _LOGGER.warning("路由器連線中斷：%s", err)
            self.ok = False
            self._tell("status")
            await self._kill()
            delay = 5 if time.monotonic() - started > 120 else min(300, delay * 2)
            await asyncio.sleep(delay)

    async def run_nodes(self) -> None:
        """每個節點各開一條一樣的連線。讀不到不影響主路由器。"""
        tasks: dict[tuple[str, str], asyncio.Task[None]] = {}
        try:
            while True:
                want = {(n["ip"], n["mac"]) for n in self.nodes if not n.get("main") and n.get("ip")} if self.configured else set()
                for key in [k for k in tasks if k not in want or tasks[k].done()]:
                    tasks.pop(key).cancel()
                for key in want - set(tasks):
                    tasks[key] = asyncio.create_task(self._run_node(*key))
                await asyncio.sleep(10)
        finally:
            for t in tasks.values():
                t.cancel()

    async def _run_node(self, ip: str, mac: str) -> None:
        delay = 5
        try:
            while True:
                started = time.monotonic()
                try:
                    await self._session(ip, mac)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("節點 %s 連線中斷：%s", ip, str(err)[:200])
                self._fed.pop(mac, None)
                await self._kill(ip)
                delay = 5 if time.monotonic() - started > 120 else min(300, delay * 2)
                await asyncio.sleep(delay)
        finally:
            self._fed.pop(mac, None)
            await self._kill(ip)

    def fed(self, mac: str | None) -> bool:
        """這一台（主路由器或節點）現在有直接送即時資料。"""
        return time.time() - self._fed.get(mac, 0) < LIVE_OK

    async def _kill(self, ip: str | None = None) -> None:
        p = self._procs.pop(ip, None)
        if p and p.returncode is None:
            p.kill()
            try:
                await p.wait()
            except Exception:  # noqa: BLE001
                pass

    async def _session(self, ip: str | None = None, node: str | None = None) -> None:
        """一條連線。ip、node 是節點的位址和 MAC；不給就是主路由器。"""
        c = self._cfg()
        proc = self._procs[ip] = await asyncio.create_subprocess_exec(
            "ssh", "-T", "-i", KEY, "-p", str(int(c.get("port") or 22)),
            "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=10",
            "-o", "ServerAliveInterval=15", "-o", "ServerAliveCountMax=3",
            "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={self._known_hosts}",
            f"{c['user']}@{ip or c['host']}", NODE_SCRIPT if node else SCRIPT,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            limit=8 * 1024 * 1024,
        )
        out = proc.stdout
        assert out is not None
        live: dict[str, tuple[str, int]] = {}
        ifaces: dict[str, dict[str, str]] = {} if node else self.ifaces  # 兩台的介面名稱一樣（wl0.1），要分開記
        self._prev.pop(node, None)
        while True:
            try:
                raw = await asyncio.wait_for(out.readline(), 60)
            except asyncio.TimeoutError as err:
                raise RuntimeError("路由器超過 60 秒沒有回應") from err
            if not raw:
                err = (await proc.stderr.read()).decode(errors="replace").strip() if proc.stderr else ""
                if "Permission denied" in err:
                    raise RuntimeError("路由器不接受金鑰（帳號名稱或授權金鑰不對）")
                raise RuntimeError(err.splitlines()[-1] if err else "連線結束")
            line = raw.decode(errors="replace").rstrip("\n")
            tick = False
            tag, _, rest = line.partition(" ")
            try:
                if tag == "I":
                    i, b, *s = rest.split(" ")
                    ifaces[i] = {"band": NBAND.get(b, ""), "ssid": " ".join(s)}
                elif tag == "@T":
                    live = {}
                elif tag == "R":
                    i, mac, rssi = rest.split(" ")
                    live[self.canon(mac)] = (i, int(rssi))
                elif tag == "T":
                    mac, total = rest.split(" ")
                    if total.isdigit():
                        self.traffic[self.canon(mac) + (f"@{node}" if node else "")] = int(total)
                elif tag == "@M":  # 只有這個檔案寫著 mld_mac（clientlist.json 沒有）
                    self._read_mld(json.loads(rest or "{}"))
                elif tag == "@L":
                    self._read_list(json.loads(rest or "{}"))
                elif tag == "@N":
                    self._read_names(json.loads(rest or "{}"))
                elif tag == "@D":
                    self._read_nodes(rest)
                elif tag == "@C":
                    self._read_custom(rest)
                elif tag == "@W":
                    on, _, host = rest.partition(" ")
                    self.wan["ddns"] = host.strip() if on == "1" and host.strip() else None
                elif tag == "@V":
                    on, _, rules = rest.partition(" ")
                    self.wan["forwards"] = read_forwards(rules) if on == "1" else []
                elif tag == "@E":
                    self._apply_live(live, node, ifaces)
                    if node:
                        if not self.fed(node):
                            _LOGGER.info("已連上節點 %s", ip)
                        self._fed[node] = time.time()
                        continue  # 主路由器那條每 4 秒會通知畫面
                    self._fed[self.main_mac()] = time.time()
                    if not self.ok:
                        self.ok, self.error = True, None
                        _LOGGER.info("已連上路由器")
                    self.updated = time.time()
                    tick = True
            except (ValueError, KeyError) as err:
                _LOGGER.debug("看不懂路由器的這行：%s（%s）", line[:80], err)
            if tick:
                self._tell("tick")

    def _tell(self, what: str) -> None:
        """通知家庭中控有新資料。那邊出錯要看得到，也不能讓路由器這條線斷掉。"""
        try:
            self._on_update(what)
        except Exception:  # noqa: BLE001
            _LOGGER.exception("處理路由器資料（%s）的時候出錯", what)

    def _apply_live(self, live: dict[str, tuple[str, int]], node: str | None = None, ifaces: dict[str, dict[str, str]] | None = None) -> None:
        now = time.time()
        main = node or self.main_mac()
        prev = self._prev.get(node)
        self._prev[node] = {self.canon(m) for m in live}
        for mac, (i, rssi) in live.items():
            mac = self.canon(mac)  # 剛連上時對照表比即時資料晚到
            c = self.clients.setdefault(mac, {"mac": mac})
            # 裝置換基地台時，舊的那台會多留它一陣子：兩台都說有的時候，剛連上的那台才對，不然每 4 秒跳來跳去
            if c.get("node") not in (None, main) and now - c.get("live", 0) < LIVE_OK and (prev is None or mac in prev):
                c["seen"] = now
                continue
            info = (self.ifaces if ifaces is None else ifaces).get(i, {})
            c.update(node=main or c.get("node"), band=info.get("band", ""), ssid=info.get("ssid") or None,
                     wired=False, seen=now, wifi_at=now)
            if rssi < 0:
                c["rssi"] = rssi
                c["live"] = now

    def _read_list(self, data: dict[str, Any]) -> None:
        now = time.time()
        main = self.main_mac()
        # 節點用網路線接回主路由器時，連節點 Wi-Fi 的裝置也會出現在主路由器的「有線」清單裡（從網路線那頭過來）。
        # 同一份清單裡只要在哪個 Wi-Fi 頻段看到，就以 Wi-Fi 為準；主路由器 Wi-Fi 的即時資料也算。
        wireless = {self.canon(mac) for bands in data.values() for bkey, members in (bands or {}).items()
                    if not bkey.startswith("wired") for mac in (members or {})}
        for node, bands in data.items():
            node = norm(node)
            for bkey, members in (bands or {}).items():
                wired = bkey.startswith("wired")
                for mac, info in (members or {}).items():
                    mac = self.canon(mac)
                    if wired and mac in wireless:
                        continue
                    c = self.clients.setdefault(mac, {"mac": mac})
                    # 只在有線清單裡、但 10 分鐘內在 Wi-Fi 上看過：還是連著（節點那邊這一輪沒列到），維持 Wi-Fi
                    if wired and now - c.get("wifi_at", 0) < 600:
                        c["seen"] = now
                        continue
                    if not wired:
                        c["wifi_at"] = now
                    # 有即時資料（每 4 秒）的，不要被比較舊的清單蓋掉。清單說在另一台、那一台又沒有直接送資料時，才信清單
                    if not wired and now - c.get("live", 0) < LIVE_OK and (node in (c.get("node"), main) or self.fed(node)):
                        c["seen"] = now
                        continue
                    if node != c.get("node") or wired != c.get("wired"):
                        c["ssid"] = None
                    c.update(node=node, band="" if wired else band_name(bkey), wired=wired, seen=now)
                    if info.get("ip"):
                        c["ip"] = info["ip"]
                    try:
                        r = int(info.get("rssi"))
                        if r < 0:
                            c["rssi"] = r
                            c["list"] = now
                    except (TypeError, ValueError):
                        pass

    def canon(self, mac: str) -> str:
        m = norm(mac)
        return self.alias.get(m, m)

    def _read_names(self, data: dict[str, Any]) -> None:
        claims: dict[str, set[str]] = {}
        for mac, info in data.items():
            if not isinstance(info, dict):
                continue
            n = self.names.setdefault(norm(mac), {})
            n["name"] = info.get("name") or None
            n["vendor"] = info.get("vendor") or None
            for link in mlo_links(mac, info):
                claims.setdefault(link, set()).add(norm(mac))
        # 只接受「只有一台說是它的」、而且自己不是另一台裝置的 link MAC
        keys = {norm(m) for m in data}
        alias, conflicts = {}, {}
        for link, mains in claims.items():
            if len(mains) == 1 and link not in keys:
                alias[link] = next(iter(mains))
            else:
                conflicts[link] = sorted(mains)
        for link, mains in conflicts.items():
            if self._conflicts.get(link) != mains and link not in self.mld:
                _LOGGER.info("Wi-Fi 7 對照有衝突，不合併：%s 被 %s 認領", link, "、".join(mains))
        self._conflicts = conflicts
        self._claimed = alias
        self._set_alias()

    def _read_mld(self, data: dict[str, Any]) -> None:
        found = {norm(mac): norm(str(info["mld_mac"])) for bands in data.values() for members in (bands or {}).values()
                 for mac, info in (members or {}).items()
                 if isinstance(info, dict) and str(info.get("mld_mac") or "").count(":") == 5}
        found = {link: m for link, m in found.items() if link != m and m != "00:00:00:00:00:00"}
        if any(self.mld.get(link) != m for link, m in found.items()):
            self.mld.update(found)
            self._set_alias()

    def _set_alias(self) -> None:
        """更新 link → 主 MAC 的對照，已經分開記的合併到主 MAC。即時清單說的優先。"""
        alias = {**self._claimed, **self.mld}
        self.alias = {link: main for link, main in alias.items() if main not in alias}  # 主 MAC 不能又是別人的 link
        for link, main in self.alias.items():
            old = self.clients.pop(link, None)
            if old:
                c = self.clients.setdefault(main, {"mac": main})
                if old.get("seen", 0) > c.get("seen", 0):
                    c.update({k: v for k, v in old.items() if k not in ("mac", "ip")})
            if link in self.traffic:
                self.traffic.setdefault(main, self.traffic.pop(link))

    async def read_files(self, paths: list[str], timeout: float = 20) -> list[str]:
        """用同一把金鑰讀路由器上的幾個檔案（只讀，不改任何東西）。讀不到的是空字串。"""
        import shlex

        c = self._cfg()
        sep = "@@PLUGHUB-EOF@@"
        cmd = "; ".join(f"cat {shlex.quote(x)} 2>/dev/null; echo; echo {sep}" for x in paths)
        proc = await asyncio.create_subprocess_exec(
            "ssh", "-T", "-i", KEY, "-p", str(int(c.get("port") or 22)),
            "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=10",
            "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={self._known_hosts}",
            f"{c['user']}@{c['host']}", cmd,
            stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        )
        try:
            out, _ = await asyncio.wait_for(proc.communicate(), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise RuntimeError("路由器沒有回應")
        parts = out.decode(errors="replace").split(sep + "\n")
        return [x.strip() for x in parts[:len(paths)]] + [""] * (len(paths) - len(parts[:len(paths)]))

    async def run_cmd(self, cmd: str, host: str | None = None, timeout: float = 30, data: bytes | None = None) -> str:
        """用同一把金鑰在路由器（或 AiMesh 節點）上跑一段只讀的指令，回傳輸出（網路監測讀設定、測速用）。"""
        c = self._cfg()
        proc = await asyncio.create_subprocess_exec(
            "ssh", "-T", "-i", KEY, "-p", str(int(c.get("port") or 22)),
            "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes", "-o", "ConnectTimeout=10",
            "-o", "StrictHostKeyChecking=accept-new", "-o", f"UserKnownHostsFile={self._known_hosts}",
            f"{c['user']}@{host or c['host']}", cmd,
            stdin=asyncio.subprocess.DEVNULL if data is None else asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        try:
            out, err = await asyncio.wait_for(proc.communicate(data), timeout)
        except asyncio.TimeoutError:
            proc.kill()
            raise RuntimeError("路由器沒有回應")
        if proc.returncode == 255:
            raise RuntimeError(err.decode(errors="replace").strip().splitlines()[-1:][0] if err.strip() else "連不上路由器")
        return out.decode(errors="replace")

    def _read_nodes(self, raw: str) -> None:
        nodes = []
        host = self._cfg().get("host")
        for part in raw.split("<"):
            f = part.split(">")
            if len(f) >= 3 and f[2]:
                nodes.append({"mac": norm(f[2]), "model": f[0], "ip": f[1], "main": f[1] == host})
        if nodes:
            self.nodes = nodes

    def _read_custom(self, raw: str) -> None:
        for part in raw.split("<"):
            f = part.split(">")
            if len(f) >= 2 and f[0] and f[1]:
                self.names.setdefault(norm(f[1]), {})["custom"] = f[0]

    def name_of(self, mac: str) -> str:
        n = self.names.get(mac, {})
        return n.get("custom") or n.get("name") or mac

    def online(self, mac: str, within: float = 90) -> bool:
        c = self.clients.get(mac)
        return bool(c and time.time() - c.get("seen", 0) < within)
