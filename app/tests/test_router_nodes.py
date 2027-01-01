"""主路由器和 AiMesh 節點用一樣的方式讀：訊號、用量、登入紀錄。"""

import asyncio
import time
from datetime import date
from types import SimpleNamespace

import pytest

from plughub import router as router_mod
from plughub import secwatch as sw
from plughub.router import NODE_SCRIPT, SCRIPT, Router

BE, AX = "60:CF:84:41:27:D0", "FC:34:97:8A:E6:A8"
NODES = [{"mac": AX, "model": "RT-AX86U", "ip": "10.0.2.184", "main": False}, {"mac": BE, "model": "RT-BE92U", "ip": "10.0.2.1", "main": True}]
WATCH = "82:1F:81:D6:A6:6F"


def make():
    r = Router(lambda: {"host": "10.0.2.1", "user": "x"}, "/dev/null", lambda _: None)
    r.nodes = [dict(n) for n in NODES]
    return r


def run_session(monkeypatch, r, lines, *args):
    seen = {}

    async def go():
        out, err = asyncio.StreamReader(), asyncio.StreamReader()
        out.feed_data("".join(x + "\n" for x in lines).encode())
        out.feed_eof()
        err.feed_eof()

        async def spawn(*a, **k):
            seen["args"] = a
            return SimpleNamespace(stdout=out, stderr=err, returncode=0)

        monkeypatch.setattr(router_mod.asyncio, "create_subprocess_exec", spawn)
        with pytest.raises(RuntimeError, match="連線結束"):
            await r._session(*args)

    asyncio.run(go())
    return seen["args"]


def test_node_script_only_reads_live():
    assert NODE_SCRIPT != SCRIPT and "\nFULL=0\n" in NODE_SCRIPT and "\nFULL=1\n" not in NODE_SCRIPT
    for s in (SCRIPT, NODE_SCRIPT):
        assert s.splitlines()[1].startswith("IFS_=")  # 收掉上一支的那段靠第二行認


def test_node_session(monkeypatch):
    r = make()
    r.ifaces = {"wl0.1": {"band": "6G", "ssid": "main"}}
    args = run_session(monkeypatch, r, ["I wl0.1 2 castle", "@T 1", f"R wl0.1 {WATCH} -64", f"T {WATCH} 1000", "@E"], "10.0.2.184", AX)
    assert args[-2:] == ("x@10.0.2.184", NODE_SCRIPT)
    c = r.clients[WATCH]
    assert (c["node"], c["band"], c["ssid"], c["rssi"]) == (AX, "2.4G", "castle", -64)
    assert r.ifaces["wl0.1"]["ssid"] == "main"  # 介面同名，不能蓋掉主路由器的
    assert r.traffic == {f"{WATCH}@{AX}": 1000}
    assert r.fed(AX) and not r.fed(BE) and not r.ok  # 節點連上不代表主路由器連上


def test_roaming_does_not_flap():
    r = make()
    for _ in range(2):
        r._apply_live({WATCH: ("wl1", -70)})
        r._apply_live({}, AX, {})
    assert r.clients[WATCH]["node"] == BE
    for _ in range(3):  # 換到節點，主路由器那邊還多留著它
        r._apply_live({WATCH: ("wl1", -80)})
        r._apply_live({WATCH: ("wl0.1", -50)}, AX, {})
        assert (r.clients[WATCH]["node"], r.clients[WATCH]["rssi"]) == (AX, -50)
    r.clients[WATCH]["live"] -= 60  # 節點那條斷了：主路由器說了算
    r._apply_live({WATCH: ("wl1", -80)})
    assert r.clients[WATCH]["node"] == BE


def test_old_list_does_not_override_live():
    r = make()
    old_on_node = {AX: {"2G": {WATCH: {"ip": "10.0.2.147", "rssi": "-90"}}}}
    r._apply_live({WATCH: ("wl1", -60)})
    r._fed[AX] = time.time()
    r._read_list(old_on_node)
    assert r.clients[WATCH]["node"] == BE  # 節點有直接送資料，清單是舊的
    r._fed.clear()
    r._read_list(old_on_node)
    assert r.clients[WATCH]["node"] == AX  # 節點沒有直接送：照以前信清單


def test_nodes_run_and_retry(monkeypatch):
    r, calls = make(), []
    monkeypatch.setattr(Router, "configured", property(lambda self: True))

    async def session(ip=None, node=None):
        calls.append((ip, node))
        raise RuntimeError("沒有回應")

    monkeypatch.setattr(r, "_session", session)

    async def go():
        t = asyncio.create_task(r.run_nodes())
        await asyncio.sleep(0.05)
        t.cancel()
        await asyncio.gather(t, return_exceptions=True)
        await asyncio.sleep(0)

    asyncio.run(go())
    assert calls == [("10.0.2.184", AX)]


def test_usage_kept_apart_per_router(app_module):
    h = app_module.hub
    h.store.data["net_usage"], h._traffic_last = {}, {}
    for main, node in ((1000, 50), (1500, 80), (1500, 200)):
        h.router.traffic = {WATCH: main, f"{WATCH}@{AX}": node}
        h._router_traffic()
    assert h.store.data["net_usage"][date.today().isoformat()] == {WATCH: 500 + 150}


def test_node_logins(monkeypatch):
    t = time.time() - 60
    stamp = time.strftime("%b %d %H:%M:%S", time.localtime(t))
    logs = {None: "", "10.0.2.184": f"{stamp} dropbear[1]: Bad password attempt for 'admin' from 10.0.2.99:5555\n"
                                    f"{stamp} dropbear[2]: Pubkey auth succeeded for 'nan' with ssh-ed25519 key from 10.0.2.77:1\n"}

    async def run_cmd(cmd, host=None, timeout=30):
        if logs[host] is None:
            raise RuntimeError("連不上")
        return logs[host]

    w = sw.SecWatch.__new__(sw.SecWatch)
    w.s, got = {}, []
    w.hub = SimpleNamespace(router=SimpleNamespace(configured=True, nodes=NODES, run_cmd=run_cmd))
    w.add = lambda kind, key, title, detail, **k: got.append((key, title, k["sev"])) or True
    w.save, w.hub_ips, w._dev_name, w.where = (lambda: None), (lambda: ["10.0.2.77"]), (lambda ip: ip), (lambda ip: None)
    asyncio.run(w._router_logins())
    assert got == []  # 第一次只記讀到哪裡
    w.s["rlog_nodes"][AX]["last"] = int(t) - 100
    logs[None] = None  # 主路由器讀不到，節點照讀
    asyncio.run(w._router_logins())
    assert len(got) == 1 and got[0][1:] == ("有人在試節點 RT-AX86U SSH的密碼", "high") and "10.0.2.184" in got[0][0]
