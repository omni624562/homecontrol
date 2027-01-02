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
    ips = next(x for t, x in f.items() if "擋下外面" in t)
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


def test_ips_on_pi_is_expected_not_port_forward_mistake():
    from plughub import secwatch as sw
    w = sw.SecWatch.__new__(sw.SecWatch)
    got = []
    w.add = lambda kind, key, title, detail, **k: got.append((detail, k.get("sev"))) or True
    w._dev_name = lambda k: "樹莓派自己"
    w.where = lambda k: None
    w.hub_ips = lambda: ["10.0.2.77"]
    g = {"what": "ips", "src": "45.61.187.99", "dst": "10.0.2.77", "day": "2026-12-12", "n": 7, "ids": {"1059905"}, "dsts": {"10.0.2.77": 7},
         "first": 1797000000, "last": 1797000100, "mac": ""}
    w._aip_record(g)
    assert got and "不需要改連接埠轉送" in got[0][0] and "對樹莓派（10.0.2.77）發動 7 次攻擊" in got[0][0] and got[0][1] == "mid"
    got.clear()
    w.hub_ips = lambda: []
    w._aip_record({**g, "dst": "10.0.2.99"})
    assert "檢查路由器的連接埠轉送" in got[0][0]


ARK = """ark|1796800200|1|00:15:5D:02:89:03||40|fozekikikiminu.com
ark|1796800300|2|00:15:5D:02:89:03||0|ads.example
ark|1796800400|1|A8:E2:91:D9:A6:F3||40|donate.v2.xmrig.com
ark|1796800500|4|2C:CF:67:26:F7:22|79.124.49.134|7|
ark|1796800600|4|2C:CF:67:26:F7:22|10.0.2.77|7|45.61.187.99
ark|x|1
"""


def test_new_engine_format():
    rows = sw.parse_aip(ARK)
    assert [(r["type"], r["src"], r["dst"]) for r in rows] == [("2", "", "fozekikikiminu.com"), ("2", "", "donate.v2.xmrig.com"), ("3", "79.124.49.134", ""), ("3", "45.61.187.99", "10.0.2.77")]
    assert {g["what"] for g in sw.aip_groups(rows)} == {"site", "miner", "ips"}  # 危險網站不能變成「受感染」


def test_new_engine_finds_device_ip(tmp_path):
    w = _sw(tmp_path)
    w.hub.netwatch.ip_macs = lambda: {"10.0.2.99": "3C:6D:66:1E:B0:55"}
    w.s["aip"]["last"] = 1
    w.hub.router.out = "ark|1796800500|4|3C:6D:66:1E:B0:55|79.124.49.134|7|\n"
    asyncio.run(w._aiprot())
    f, = w.s["findings"]
    assert "Jetson" in f["title"] and "10.0.2.99" in f["detail"] and "79.124.49.134" in f["detail"] and w.aip_error is None


def test_reads_whichever_database_exists():
    c = sw.aip_cmd(5)
    assert c.startswith(f"if [ -f {sw.ARK_DB} ]") and sw.AIP_DB in c and c.count("timestamp > 5") == 2


OWN = "ark|1798737032|4|1a:c1:d4:bf:1e:38|10.0.2.140|44|-\n"


def test_device_own_connection_is_not_an_outside_attack(tmp_path):
    """2027-01-01：Pixel-9 自己連廣告網址被標記，卻寫成「外面的 10.0.2.140 對 Pixel-9 發動攻擊」。"""
    w = _sw(tmp_path)
    w.s["aip"]["last"] = 1
    w.hub.router.out = OWN
    asyncio.run(w._aiprot())
    f, = w.s["findings"]
    assert sw.OWN_TITLE in f["title"] and "不是外面打進來" in f["detail"] and "外面的" not in f["detail"] and f["sev"] == "low" and not f.get("src")
    g, = sw.aip_groups(sw.parse_aip(OWN * sw.OWN_MANY))
    assert g["n"] == sw.OWN_MANY


def test_old_wrong_wording_is_corrected():
    old = {"t": 1, "kind": "router", "title": "路由器擋下外面對Pixel-9的攻擊", "src": "10.0.2.140", "ai": {"v": "unsure"},
           "detail": "外面的 10.0.2.140 在 01/01 01:10 對Pixel-9（10.0.2.140）發動 1 次攻擊，路由器的雙向 IPS 全部擋下了（特徵編號 44）。這台裝置不應該從外面連得到，請檢查路由器的連接埠轉送"}
    real = {"t": 2, "kind": "router", "title": "路由器擋下外面對Jetson的攻擊", "src": "79.124.49.134",
            "detail": "外面的 79.124.49.134 在 01/01 01:10 對Jetson（10.0.2.99）發動 1 次攻擊，路由器的雙向 IPS 全部擋下了（特徵編號 7）。"}
    fs = [dict(old), dict(real)]
    assert sw.tidy(fs) and not sw.tidy(fs)
    assert fs[0]["title"] == f"Pixel-9 {sw.OWN_TITLE}" and "01/01 01:10" in fs[0]["detail"] and fs[0]["sev"] == "low" and "src" not in fs[0]
    assert fs[1] == real
