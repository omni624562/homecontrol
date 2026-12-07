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
