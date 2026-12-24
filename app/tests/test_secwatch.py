from datetime import datetime

import numpy as np

from plughub import secwatch as sw

XML = """<?xml version="1.0"?><nmaprun><host><status state="up"/>
<address addr="10.0.2.99" addrtype="ipv4"/><address addr="AA:BB:CC:DD:EE:FF" addrtype="mac" vendor="Nvidia"/>
<ports><port protocol="tcp" portid="22"><state state="open"/><service name="ssh"/></port>
<port protocol="tcp" portid="5901"><state state="open"/><service name="vnc-1"/></port>
<port protocol="tcp" portid="80"><state state="closed"/></port></ports></host>
<host><address addr="10.0.2.5" addrtype="ipv4"/><ports/></host></nmaprun>"""

PC = """Chain PControls (15 references)
    pkts      bytes target     prot opt in     out     source               destination
   22776  1059200 TCPMSS     tcp  --  *      *       0.0.0.0/0            0.0.0.0/0            tcpflags: 0x06/0x02 TCPMSS clamp to PMTU
    7132   370864 DROP       all  --  br0    *       0.0.0.0/0            0.0.0.0/0            MAC 00:62:6E:92:3B:C7
    1877    83168 DROP       all  --  br0    *       10.0.2.197           0.0.0.0/0
       0        0 DROP       all  --  br0    *       10.0.2.87            0.0.0.0/0
"""


def ts(s: str) -> float:
    return datetime.strptime(s, "%Y-%m-%d %H:%M").timestamp()


def test_parse_nmap_and_diff():
    h = sw.parse_nmap(XML)
    assert h["10.0.2.99"]["mac"] == "aa:bb:cc:dd:ee:ff"
    assert h["10.0.2.99"]["ports"] == [[22, "tcp", "ssh"], [5901, "tcp", "vnc-1"]]
    assert h["10.0.2.5"]["ports"] == []
    hosts = {"aa": h["10.0.2.99"]}
    new, risky = sw.port_diff({}, hosts)
    assert new == [] and risky == [("aa", [[5901, "tcp", "vnc-1"]])]
    new, risky = sw.port_diff({"aa": ["22/tcp"]}, hosts)
    assert new == [("aa", [[5901, "tcp", "vnc-1"]])] and risky == []
    assert "VNC" in sw.port_text([[5901, "tcp", "vnc-1"]])


def test_pcontrols_counts_and_spikes():
    c = sw.parse_pcontrols(PC)
    assert c == {"00:62:6e:92:3b:c7": 7132, "10.0.2.197": 1877, "10.0.2.87": 0}
    s: dict = {}
    sw.pc_add(s, {"a": 100}, "2026-12-01")  # 第一次只記起點
    assert s["days"]["2026-12-01"]["a"] == 0
    sw.pc_add(s, {"a": 150}, "2026-12-01")
    assert s["days"]["2026-12-01"]["a"] == 50
    sw.pc_add(s, {"a": 20}, "2026-12-01")  # 路由器重開防火牆：歸零
    assert s["days"]["2026-12-01"]["a"] == 70
    days = {"2026-12-01": {"a": 40}, "2026-12-02": {"a": 50}, "2026-12-03": {"a": 60}, "2026-12-04": {"a": 900, "b": 100}}
    assert sw.pc_spikes(days, "2026-12-04") == [("a", 900, 50)]
    assert sw.pc_spikes({"2026-12-03": {"a": 1}, "2026-12-04": {"a": 900}}, "2026-12-04") == []  # 紀錄不夠
    days = {"2026-12-01": {"a": 40}, "2026-12-02": {"a": 50}, "2026-12-03": {"a": 60, "c": 0}, "2026-12-04": {"a": 55, "b": 5000, "c": 5000}}
    assert sw.pc_spikes(days, "2026-12-04") == []  # b 今天才加進名單、c 自己只有 1 天的紀錄：還不知道平常多少，不是「平常 0 次」
    days = {"2026-12-01": {"c": 0}, "2026-12-02": {"c": 0}, "2026-12-03": {"c": 0}, "2026-12-04": {"c": 370}}
    assert sw.pc_spikes(days, "2026-12-04") == [("c", 370, 0)]  # 自己有 3 天都是 0，今天 370：這才是真的變多


def test_pcontrols_same_device_by_ip_or_mac():
    """路由器重開防火牆後，同一台從 IP 的規則換成 MAC 的規則：要算在同一台，不是一台「平常 0 次」的新裝置。"""
    ident = lambda k: {"10.0.2.88": "68:ff:7b:91:ca:b6"}.get(k, k)  # noqa: E731
    s: dict = {}
    sw.pc_add(s, {"10.0.2.88": 1000}, "2026-12-01", ident)
    sw.pc_add(s, {"10.0.2.88": 1500}, "2026-12-01", ident)
    assert s["days"]["2026-12-01"] == {"68:ff:7b:91:ca:b6": 500}
    sw.pc_add(s, {"68:ff:7b:91:ca:b6": 120}, "2026-12-01", ident)  # 換成 MAC 的規則：新規則從 0 數起，120 全算
    assert s["days"]["2026-12-01"] == {"68:ff:7b:91:ca:b6": 620} and "10.0.2.88" not in s["last"]
    sw.pc_add(s, {"10.0.2.88": 2000}, "2026-12-01", ident)  # 又換回 IP：舊的累計數不能拿來減
    assert s["days"]["2026-12-01"]["68:ff:7b:91:ca:b6"] == 2620
    sw.pc_add(s, {}, "2026-12-01", ident)  # 沒讀到東西：什麼都不動
    assert s["last"] == {"10.0.2.88": 2000}
    sw.pc_add(s, {"10.0.2.88": 2100, "10.0.2.9": 7000}, "2026-12-01", ident)  # 真的第一次看到的：只記起點
    assert s["days"]["2026-12-01"] == {"68:ff:7b:91:ca:b6": 2720, "10.0.2.9": 0}
    old = {"days": {f"2026-12-{d:02d}": {"10.0.2.88": 4500} for d in range(10, 17)}}
    old["days"]["2026-12-16"]["68:ff:7b:91:ca:b6"] = 150
    old["days"]["2026-12-17"] = {"10.0.2.88": 0, "68:ff:7b:91:ca:b6": 370}
    assert sw.pc_spikes(old["days"], "2026-12-17") == []  # 還沒合併：MAC 那一條自己只有 1 天的紀錄，不能說它平常 0 次
    assert sw.pc_rekey(old, ident) and not sw.pc_rekey(old, ident)
    assert old["days"]["2026-12-16"] == {"68:ff:7b:91:ca:b6": 4650} and sw.pc_spikes(old["days"], "2026-12-17") == []


def test_pcontrols_recheck_fixes_old_false_alarm(tmp_path):
    """合併以後回頭看：那天其實沒變多的「一直想上網」改成誤報、每天總結加更正並重做；真的變多的、家人標過的不動。"""
    import time
    from datetime import date, timedelta
    from types import SimpleNamespace

    mac = "68:ff:7b:91:ca:b6"
    plug = SimpleNamespace(host="10.0.2.88", device_key=mac.upper())
    (tmp_path / "dnsflows.json").write_text('{"devices": {"10.0.2.88": {"top": [["tplinkcloud.com", 9, 9, null], ["ntp.org", 2, 0, "1.2.3.4"]]}}}', "utf-8")

    class Router:
        configured, clients = True, {}
        out = ""

        async def run_cmd(self, cmd):
            return self.out

        def canon(self, m):
            return m.upper()

        def name_of(self, m):
            return "TP-LINK"

    hub = SimpleNamespace(store=SimpleNamespace(dir=tmp_path, data={}, save=lambda: None), notifier=None, router=Router(), plugs={"p": plug},
                          netwatch=SimpleNamespace(ip_names=lambda: {}, ip_macs=lambda history=False: {}), name=lambda p: "桌上插座")
    w = sw.SecWatch(hub, tmp_path)
    w.where = lambda k: None
    assert w._dev_name(mac) == "桌上插座" and w._dev_name("10.0.2.88") == "桌上插座" and w._pc_ident("10.0.2.88") == mac
    today = date.today()
    day = lambda n: (today - timedelta(days=n)).isoformat()  # noqa: E731
    w.s["pc"] = {"last": {"10.0.2.88": 100, mac: 370}, "days": {**{day(n): {"10.0.2.88": 4500} for n in range(1, 9)}, day(0): {"10.0.2.88": 0, mac: 370}}}
    now = round(time.time())
    w.s["findings"] = [{"t": now, "kind": "callout", "title": "TP-LINK 今天一直想上網", "detail": "被路由器擋掉 370 次，平常一天大約 0 次。"},
                       {"t": now, "kind": "callout", "title": "X 今天一直想上網", "detail": "家人看過", "mark": {"v": "real", "by": "user", "t": now}},
                       {"t": now, "kind": "daily", "title": "每天總結：有不尋常的地方", "detail": "家裡的裝置被擋了 370 次"}]
    w.s["daily"] = {"day": day(0), "at": now, "unusual": True, "text": "家裡的裝置被擋了 370 次"}
    hub.router.out = "    200    9000 DROP       all  --  br0    *       10.0.2.88            0.0.0.0/0\n"
    import asyncio
    asyncio.run(w._pcontrols())
    a, b, c = w.s["findings"][:3]
    assert a["title"] == "誤報：TP-LINK 今天一直想上網" and a["mark"] == {"v": "false", "by": "auto", "t": a["mark"]["t"]} and a["bg"] and "跟平常一樣" in a["detail"]
    assert b["title"] == "X 今天一直想上網" and b["mark"]["v"] == "real"
    assert c["detail"].endswith(sw.PC_FALSE_DAILY) and w.s["daily"]["day"] is None and w.s["daily"]["unusual"] is False
    assert w.s["pc"]["days"][day(0)] == {mac: 470} and w.s["pc"]["last"] == {"10.0.2.88": 200} and len(w.s["findings"]) == 3
    asyncio.run(w._pcontrols())  # 再跑一次：不會重複更正
    assert c["detail"].count("更正") == 1
    # 真的變多：記一筆，寫出它在找什麼
    hub.router.out = "  30000  999000 DROP       all  --  br0    *       10.0.2.88            0.0.0.0/0\n"
    asyncio.run(w._pcontrols())
    f = w.s["findings"][-1]
    assert f["title"] == "桌上插座 今天一直想上網" and "tplinkcloud.com、ntp.org" in f["detail"] and "平常一天大約 4500 次" in f["detail"]
    asyncio.run(w._pcontrols())
    assert not w.s["findings"][-1]["title"].startswith("誤報")  # 真的那一筆不會被改掉


def test_night_entries():
    t = ts("2026-12-07 02:10")
    now = t + 3600
    log = [{"t": t, "door": "in", "k": 1, "why": "大門口", "cam": "outdoor"}]
    assert [e["t"] for e in sw.night_entries(log, [], now, set())] == [t]
    assert sw.night_entries(log, [], t + 60, set()) == []  # 還要等手機
    assert sw.night_entries(log, [], now, {t}) == []  # 判斷過了
    assert sw.night_entries(log + [{"t": t - 600, "door": "out"}], [], now, set()) == []  # 剛出去又回來
    assert sw.night_entries(log + [{"t": t + 120, "name": "May", "home": True}], [], now, set()) == []  # 手機回家
    assert sw.night_entries(log, [{"t": t + 30, "kind": "family"}], now, set()) == []  # 認出家人
    day = ts("2026-12-07 14:00")
    assert sw.night_entries([{"t": day, "door": "in"}], [], day + 3600, set()) == []  # 白天不管


def test_night_groups():
    a, b = np.array([1.0, 0.0]), np.array([0.0, 1.0])
    now = ts("2026-12-07 12:00")
    v = [{"id": "1", "t": ts("2026-12-05 23:30"), "emb": a.tolist()},
         {"id": "2", "t": ts("2026-12-06 01:30"), "emb": a.tolist()},  # 同一個晚上
         {"id": "3", "t": ts("2026-12-06 14:00"), "emb": a.tolist()},  # 白天不算
         {"id": "4", "t": ts("2026-12-07 02:00"), "emb": b.tolist()}]
    assert sw.night_groups(v, 0.8, now) == []
    v.append({"id": "5", "t": ts("2026-12-06 23:00"), "emb": a.tolist()})
    g = sw.night_groups(v, 0.8, now)
    assert [x["id"] for x in g[0]] == ["1", "2", "5"]
    assert sw.night_of(ts("2026-12-06 01:30")) == "2026-12-05"


def test_geo_points_and_months():
    from datetime import date

    from plughub import geoip

    class FakeGeo:
        def lookup(self, ip):
            return {"1.1.1.1": {"lat": 35.68, "lon": 139.69, "city": "Tokyo", "country": "JP"},
                    "1.1.1.2": {"lat": 35.69, "lon": 139.7, "city": "Tokyo", "country": "JP"}}.get(ip)

    src = [{"org": "A", "ips": ["1.1.1.1", "1.1.1.2"], "n": 10, "tag": "scan"},
           {"org": "Me", "ips": ["1.1.1.1"], "n": 50, "tag": "mine"},  # 家人不畫
           {"org": "B", "ips": ["9.9.9.9"], "n": 3, "tag": "cloud"}]  # 查不到
    src[0].update(paths=["/a", "/b"], c={"ai": 3}, banned=2)
    pts = geoip.points(src, FakeGeo(), {"1.1.1.1": {"days": {"2026-12-08": 3}, "last": 50}, "1.1.1.2": {"days": {"2026-12-08": 1, "2026-12-09": 2}, "last": 90}})
    assert len(pts) == 1 and pts[0]["n"] == 10 and pts[0]["ips"] == 2 and pts[0]["orgs"] == ["A"]
    # 足跡地圖的詳情：代表 IP、試過的網址、做的事、封鎖次數（單位的資料一個點只算一次）、每天幾次、最後一次
    assert pts[0]["ip_list"] == ["1.1.1.1", "1.1.1.2"] and pts[0]["paths"] == ["/a", "/b"] and pts[0]["cats"] == ["ai"] and pts[0]["banned"] == 2
    assert pts[0]["days"] == {"2026-12-08": 4, "2026-12-09": 2} and pts[0]["last"] == 90
    assert geoip.points(src, FakeGeo())[0]["days"] == {}
    assert geoip.months_back(date(2026, 1, 3)) == ["2026-01", "2025-12"]


def test_where_text():
    from types import SimpleNamespace

    router = SimpleNamespace(
        canon=lambda m: m.upper(),
        clients={"AA:BB": {"ip": "10.0.2.5", "node": "N1", "wired": False, "band": "5G", "rssi": -61},
                 "CC:DD": {"ip": "10.0.2.6", "node": "N1", "wired": True}},
        nodes=[{"mac": "N1", "model": "RT-BE92U", "main": True}])
    fp = {"rooms": [{"name": "客廳", "pts": [[0, 0], [100, 0], [100, 100], [0, 100]]}, {"name": "主臥", "pts": [[200, 0], [300, 0], [300, 100], [200, 100]]}],
          "aps": [{"id": "a1", "name": "主路由器", "node": "N1"}],
          "items": {"ap:a1": {"x": 50, "y": 50}, "CC:DD": {"x": 250, "y": 50}}}
    hub = SimpleNamespace(router=router, store=SimpleNamespace(data={"floorplan": fp}))
    w = sw.SecWatch.where(SimpleNamespace(hub=hub), "aa:bb")
    assert w == "連主路由器（客廳）・5G Wi-Fi 訊號 -61"
    assert sw.SecWatch.where(SimpleNamespace(hub=hub), "10.0.2.6") == "地圖上放在主臥"
    assert sw.SecWatch.where(SimpleNamespace(hub=hub), "10.0.2.99") is None
