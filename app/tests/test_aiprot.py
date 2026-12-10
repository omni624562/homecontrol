import asyncio
from types import SimpleNamespace

from plughub import secwatch as sw

OUT = """1796800000|2|A8:E2:91:D9:A6:F3|A8:E2:91:D9:A6:F3|donate.ssl.xmrig.com|82|||
1796800100|2|A8:E2:91:D9:A6:F3|A8:E2:91:D9:A6:F3|donate.v2.xmrig.com|82|||
1796800200|2|00:15:5D:02:89:03|00:15:5D:02:89:03|fozekikikiminu.com|79|||
1796800300|2|00:15:5D:02:89:03|00:15:5D:02:89:03|cdn.fozekikikiminu.com|79|||
1796800400|3|3C:6D:66:1E:B0:55|36.229.186.236|10.0.2.99|1133255|2|16|H
garbage
"""


def test_parse_and_group():
    rows = sw.parse_aip(OUT)
    assert len(rows) == 5 and rows[0]["mac"] == "a8:e2:91:d9:a6:f3"
    g = {x["what"]: x for x in sw.aip_groups(rows)}
    assert g["miner"]["n"] == 2 and set(g["miner"]["dsts"]) == {"donate.ssl.xmrig.com", "donate.v2.xmrig.com"}
    assert g["site"]["n"] == 2 and g["ips"]["src"] == "36.229.186.236" and g["ips"]["dst"] == "10.0.2.99"


class FakeRouter:
    configured = True

    def __init__(self):
        self.out, self.cmds = "", []

    async def run_cmd(self, cmd, timeout=30):
        self.cmds.append(cmd)
        return self.out

    def canon(self, mac):
        return mac

    def name_of(self, mac):
        return {"a8:e2:91:d9:a6:f3": "Jetson"}.get(mac, "")


def _sw(tmp_path):
    hub = SimpleNamespace(store=SimpleNamespace(dir=tmp_path, data={}), notifier=None, router=FakeRouter(), plugs={},
                          netwatch=SimpleNamespace(ip_names=lambda: {"10.0.2.99": "Jetson"}), name=lambda p: "")
    w = sw.SecWatch(hub, tmp_path)
    w.where = lambda k: None
    return w


def test_first_run_is_baseline_then_records(tmp_path):
    w = _sw(tmp_path)
    w.hub.router.out = OUT
    asyncio.run(w._aiprot())
    assert w.s["findings"] == [] and w.s["aip"]["last"] == 1796800400  # 第一次只當統計
    assert w._aip_stats()["total"] == 5
    w.hub.router.out = OUT.replace("17968", "17969")
    asyncio.run(w._aiprot())
    assert "timestamp > 1796800400" in w.hub.router.cmds[-1]
    f = {x["title"]: x for x in w.s["findings"]}
    miner = next(x for t, x in f.items() if "挖礦" in t)
    assert miner["sev"] == "high" and "xmrig" in miner["detail"] and "Jetson" in miner["title"]
    ips = next(x for t, x in f.items() if "外面打" in t)
    assert "36.229.186.236" in ips["detail"] and "Jetson" in ips["title"]
    site = next(x for t, x in f.items() if "危險網站" in t)
    assert site["sev"] == "mid" and "fozekikikiminu.com" in site["detail"]
    # 同一天再讀一次：不重複
    n = len(w.s["findings"])
    asyncio.run(w._aiprot())
    assert len(w.s["findings"]) == n


def test_router_error_kept(tmp_path):
    w = _sw(tmp_path)

    async def boom(cmd, timeout=30):
        raise RuntimeError("連不上路由器")
    w.hub.router.run_cmd = boom
    asyncio.run(w._aiprot())
    assert w.aip_error == "連不上路由器" and w.s["aip"]["last"] == 0
