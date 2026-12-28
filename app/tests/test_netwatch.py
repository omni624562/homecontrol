"""網路監測：判斷、測速解析、AdGuard 暴增、通知（只在連續兩次不對時通知一次、恢復再通知）。"""
from __future__ import annotations

import json
import time

import pytest
from datetime import date, timedelta
from types import SimpleNamespace

from plughub import netwatch as nw

NOW = 1_800_000_000.0

ROUTER_OK = {
    "upnp_enable": "0", "wps_enable": "0", "hapd_wps": "0", "misc_http_x": "0", "sshd_enable": "2", "sshd_pass": "0",
    "fw_enable_x": "1", "vpn_serverx_start": "2,", "vpnrun": "2,", "dhcp_dns1_x": "10.0.2.77", "dhcp_dns2_x": "8.8.8.8",
    "dnsfilter_enable_x": "1", "dnsfilter_mode": "0", "buildno": "102.9", "extendno": "0",
    "fwd": "1 <Pi>9443>10.0.2.77>8443>TCP>",
}
HOST_OK = {
    "at": NOW,
    "pi": {"ssh_password": "no", "ssh_root": "no", "homefw": "active", "homefw_drop": True, "homefw_hash": "abc",
           "adguard": "active", "wireguard": "disabled", "failed": [], "disk": 60, "temp": 50, "reboot": False},
    "jetson": {"ok": True, "ssh_password": "no", "ssh_root": "no", "failed": ["n8n.service"], "disk": 30, "temp": 55, "reboot": False},
}


def run(router=ROUTER_OK, node=None, host=HOST_OK, baseline=None, **kw):
    args = dict(router=router, node=node, host=host, now=NOW, wan_down=False, adguard_dns=True, certs={},
                speed=None, baseline=baseline if baseline is not None else {}, ag_flags=[])
    args.update(kw)
    return {c["id"]: c for c in nw.evaluate(**args)}


def test_all_ok_first_time():
    cs = run()
    bad = [c for c in cs.values() if c["status"] != "ok"]
    assert bad == []
    assert cs["fwd"]["detail"] == "外面 9443 → 10.0.2.77:8443"


def test_security_settings_flip_to_bad():
    r = {**ROUTER_OK, "upnp_enable": "1", "hapd_wps": "2", "vpnrun": ""}
    cs = run(router=r)
    assert cs["upnp"]["status"] == "bad"
    assert cs["wps"]["status"] == "bad"
    assert cs["vpn"]["status"] == "bad" and "2" in cs["vpn"]["detail"]


def test_node_wps_counts():
    cs = run(node={"wps_enable": "0", "hapd_wps": "1", "buildno": "1", "extendno": "0"})
    assert cs["wps"]["status"] == "bad" and "節點" in cs["wps"]["detail"]


def test_drift_against_baseline():
    base = {"fwd": "1 <Pi>9443>10.0.2.77>8443>TCP>"}
    r = {**ROUTER_OK, "fwd": "1 <Pi>9443>10.0.2.77>8443>TCP><cam>554>10.0.2.50>554>TCP>"}
    cs = run(router=r, baseline=base)
    assert cs["fwd"]["status"] == "drift"
    assert "554" in cs["fwd"]["detail"]


def test_firmware_change_is_info():
    cs = run(baseline={"firmware": "102.8.0"})
    assert cs["firmware"]["status"] == "info"


def test_host_stale_and_new_failed_units():
    cs = run(host={**HOST_OK, "at": NOW - 3600})
    assert cs["hoststatus"]["status"] == "bad"
    h = json.loads(json.dumps(HOST_OK))
    h["jetson"]["failed"] = ["n8n.service", "recorder.service"]
    cs = run(host=h, baseline={"jetson_failed": ["n8n.service"]})
    assert cs["jetson_failed"]["status"] == "bad" and "recorder" in cs["jetson_failed"]["detail"]
    assert "n8n" not in cs["jetson_failed"]["detail"].split("新失敗")[-1]


def test_pi_password_login_and_firewall_down():
    h = json.loads(json.dumps(HOST_OK))
    h["pi"]["ssh_password"] = "yes"
    h["pi"]["homefw"] = "inactive"
    cs = run(host=h)
    assert cs["pi_ssh"]["status"] == "bad"
    assert cs["pi_fw"]["status"] == "bad"


def test_disk_temp_levels_and_cert():
    h = json.loads(json.dumps(HOST_OK))
    h["pi"]["disk"] = 90
    h["pi"]["temp"] = 90
    cs = run(host=h, certs={"家裡": NOW + 3 * 86400})
    assert cs["pi_disk"]["status"] == "warn"
    assert cs["pi_temp"]["status"] == "bad"
    assert cs["cert_家裡"]["status"] == "bad"


def test_parse_speed():
    txt = '{"type":"log"}\n' + json.dumps({"type": "result", "ping": {"latency": 1.33}, "download": {"bandwidth": 117307705},
                                           "upload": {"bandwidth": 79104381}, "packetLoss": 0,
                                           "server": {"name": "Chief Telecom", "location": "New Taipei"}})
    r = nw.parse_speed(txt)
    assert r == {"down": 938, "up": 633, "ping": 1.3, "loss": 0, "server": "Chief Telecom New Taipei"}
    assert nw.parse_speed("garbage") is None


def test_ag_flags():
    today = date(2026, 12, 10)
    days = {f"2026-12-0{i}": {"10.0.2.5": [800, 10], "10.0.2.6": [3000, 0]} for i in range(2, 10)}
    days["2026-12-09"] = {"10.0.2.5": [5000, 10], "10.0.2.6": [3100, 0]}
    f = nw.ag_flags(days, {"10.0.2.5": "客廳插座"}, today)
    assert [x["ip"] for x in f] == ["10.0.2.5"]
    assert f[0]["name"] == "客廳插座" and f[0]["usual"] == 790  # 被擋的不算
    assert nw.ag_flags({"2026-12-09": days["2026-12-09"]}, {}, today) == []  # 歷史不夠
    c = run(ag_flags=f)["ag_10.0.2.5"]  # 畫面上那一句：日期不寫年份、數字加千分位
    assert c["label"] == "DNS 查詢暴增：客廳插座" and c["detail"] == "12/9 查了 4,990 次網址，平常一天大約 790 次"
    # 新裝置、偶爾才在家的電腦：自己的紀錄不到 3 天，不能說它「平常 0 次」
    days["2026-12-09"]["10.0.2.9"] = [6000, 0]
    days["2026-12-08"]["10.0.2.9"] = [5000, 0]
    assert [x["ip"] for x in nw.ag_flags(days, {}, today)] == ["10.0.2.5"]
    for i in (3, 5, 7):  # 一週在家 3 天、每次都查這麼多：這就是它平常的量
        days[f"2026-12-0{i}"]["10.0.2.8"] = [5000, 0]
    days["2026-12-09"]["10.0.2.8"] = [5200, 0]
    assert [x["ip"] for x in nw.ag_flags(days, {}, today)] == ["10.0.2.5"]
    days["2026-12-09"]["10.0.2.8"] = [30000, 0]
    assert [x["ip"] for x in nw.ag_flags(days, {}, today)] == ["10.0.2.8", "10.0.2.5"]
    # 還不知道平常多少的新裝置：普通的量不講；誇張到比家裡任何一台平常的 4 倍還多，第一天就講（不然三天後那個量就變成它的「平常」）
    days["2026-12-09"]["10.0.2.8"] = [5200, 0]
    days["2026-12-09"]["10.0.2.9"] = [80000, 0]
    del days["2026-12-08"]["10.0.2.9"]
    f = nw.ag_flags(days, {}, today)
    assert [(x["ip"], x["usual"]) for x in f] == [("10.0.2.9", None), ("10.0.2.5", 790)]
    txt = nw.evaluate(router=None, node=None, host=None, now=0, wan_down=False, adguard_dns=None, certs={}, speed=None, baseline={}, ag_flags=f)
    assert any("還沒有它平常的紀錄" in c["detail"] for c in txt if c["id"] == "ag_10.0.2.9")


def test_ag_flags_device_home_two_days_a_week():
    """一星期只在家兩天的電腦：最近 7 天裡它自己只有 2 天的紀錄，但留著的 21 天裡有 6 天，看得出它平常多少。"""
    today = date(2026, 12, 22)
    days = {(today - timedelta(days=i)).isoformat(): {"10.0.2.5": [800, 0]} for i in range(1, 22)}
    for i in (2, 3, 9, 10, 16, 17):
        days[(today - timedelta(days=i)).isoformat()]["10.0.2.30"] = [300, 0]
    days[(today - timedelta(days=1)).isoformat()]["10.0.2.30"] = [60000, 0]
    assert [(x["ip"], x["usual"]) for x in nw.ag_flags(days, {}, today)] == [("10.0.2.30", 300)]


def test_ag_flags_vpn_device_follows_connection_time():
    """從外面用 VPN 連回家的手機：那天查幾次看的是連了多久。以前都只連一下（幾百次），有一天連了一整天（兩千多次），不是暴增。
    2026-12-24 真的發生過：手機 08:15 連到 17:58，查了 2349 次，被說成「平常 174 次」的暴增。"""
    today = date(2026, 12, 25)
    days = {(today - timedelta(days=i)).isoformat(): {"10.0.2.5": [5800, 0], "10.16.0.2": [5800, 300]} for i in range(1, 22)}
    for i, q in ((21, 3), (20, 1), (15, 31), (13, 431), (12, 183), (11, 383), (3, 953)):
        days[(today - timedelta(days=i)).isoformat()]["10.16.0.3"] = [q, 0]
    y = (today - timedelta(days=1)).isoformat()
    days[y]["10.16.0.3"] = [2524, 175]
    assert nw.ag_flags(days, {}, today) == []
    days[y]["10.16.0.3"] = [26000, 0]  # 真的很誇張還是要講，名字看得出是 VPN 進來的
    f = nw.ag_flags(days, {}, today)
    assert [(x["ip"], x["usual"]) for x in f] == [("10.16.0.3", 183)] and f[0]["name"] == "VPN 連進來的裝置（10.16.0.3）"
    days[y]["10.16.0.3"] = [2524, 175]
    days[y]["10.16.0.2"] = [30000, 300]  # 一直連著的那台（公司的電腦）：照它自己平常的量比
    assert [(x["ip"], x["usual"]) for x in nw.ag_flags(days, {"10.16.0.2": "公司的電腦"}, today)] == [("10.16.0.2", 5500)]
    days[y]["10.0.2.5"] = [26000, 0]  # 家裡的裝置：規則沒有變
    assert "10.0.2.5" in [x["ip"] for x in nw.ag_flags(days, {}, today)]
    days[y]["10.0.2.5"], days[y]["10.0.2.7"] = [5800, 0], [2500, 0]
    for i in range(2, 9):
        days[(today - timedelta(days=i)).isoformat()]["10.0.2.7"] = [60, 0]
    assert [x["ip"] for x in nw.ag_flags(days, {}, today)] == ["10.16.0.2", "10.0.2.7"]  # 家裡的插座從 60 次變 2500 次：照舊要講


def test_ag_flags_rules():
    today = date(2026, 12, 10)
    def mk(last3):
        days = {f"2026-12-0{i}": {"10.0.2.5": [300, 0], "10.0.2.6": [300, 0], "10.0.2.7": [100, 0]} for i in range(2, 10)}
        for d, v in zip(("2026-12-07", "2026-12-08", "2026-12-09"), last3):
            days[d] = dict(v)
        return days
    # 被封鎖的插座一直重試：幾乎全被擋，不算暴增
    blocked = {"10.0.2.5": [300, 0], "10.0.2.6": [300, 0], "10.0.2.7": [2500, 2400]}
    assert nw.ag_flags(mk([blocked] * 3), {}, today) == []
    # 同一台電腦用兩個 IP：照裝置算
    moved = {"10.0.2.5": [0, 0], "10.0.2.6": [2100, 0], "10.0.2.7": [100, 0]}
    macs = {"10.0.2.5": "aa", "10.0.2.6": "aa"}
    days = mk([{}, {}, moved])
    assert [x["ip"] for x in nw.ag_flags(days, {}, today)] == ["10.0.2.6"]
    assert nw.ag_flags(days, {}, today, macs) == []
    # 連 3 天都高：新的正常；只有 2 天還會講
    hi = {"10.0.2.5": [300, 0], "10.0.2.6": [300, 0], "10.0.2.7": [3000, 0]}
    lo = {"10.0.2.5": [300, 0], "10.0.2.6": [300, 0], "10.0.2.7": [100, 0]}
    assert nw.ag_flags(mk([hi, hi, hi]), {}, today) == []
    f = nw.ag_flags(mk([lo, hi, hi]), {"10.0.2.7": "電腦"}, today)
    assert [(x["ip"], x["name"]) for x in f] == [("10.0.2.7", "電腦")]


def test_bucket():
    b = nw.bucket([(1.0, [5.0, None, 9.0]), (3.0, [7.0, 8.0, 6.0])], 100)
    assert b == {"t": 100, "gw": 2.0, "wan": 5.5, "loss": round(1 / 6, 3)}


def test_dns_packet_shape():
    p = nw.dns_query_packet("example.com")
    assert p[:2] == b"\x50\x48" and b"\x07example\x03com\x00" in p


def _watch(tmp_path):
    sent = []
    hub = SimpleNamespace(notifier=SimpleNamespace(send=lambda t, m, p="default": sent.append(t), sec=lambda t, m, p="default", tab="": sent.append(t)))
    return nw.NetWatch(hub, tmp_path), sent


def test_notify_after_two_and_recover(tmp_path):
    w, sent = _watch(tmp_path)
    bad = [nw._c("upnp", "wan", "UPnP", "bad", "被打開了")]
    w._notify(bad)
    assert sent == []
    w._notify(bad)
    assert sent == ["網路監測：UPnP"]
    w._notify(bad)
    assert len(sent) == 1  # 只通知一次
    w._notify([nw._c("upnp", "wan", "UPnP", "ok", "關著")])
    assert sent[-1] == "恢復正常：UPnP"


def test_warn_never_notifies_and_info_adopts(tmp_path):
    w, sent = _watch(tmp_path)
    for _ in range(3):
        w._notify([nw._c("pi_disk", "pi", "硬碟", "warn", "用了 90%")])
    assert sent == []
    w._notify([nw._c("firmware", "wan", "路由器韌體", "info", "原本 1，現在 2", "drift", "2")])
    assert sent == ["路由器韌體更新了"] and w.s["baseline"]["firmware"] == "2"


def test_accept_sets_baseline(tmp_path):
    w, _ = _watch(tmp_path)
    w.checks = [nw._c("fwd", "wan", "連接埠轉送", "drift", "x", "drift", "1 <new>")]
    w.s["notified"]["fwd"] = time.time()
    w.accept("fwd")
    assert w.s["baseline"]["fwd"] == "1 <new>" and "fwd" not in w.s["notified"]
    assert json.loads((tmp_path / "netwatch.json").read_text())["baseline"]["fwd"] == "1 <new>"


def test_dhcp_loops():
    from datetime import datetime

    now = datetime(2026, 12, 19, 8, 56, 30).timestamp()
    v = ("Dec_19_08:56/b0:3c:dc:d9:c2:4a/6,Dec_19_08:55/b0:3c:dc:d9:c2:4a/6,Dec_19_08:54/b0:3c:dc:d9:c2:4a/6,"
         "Dec_19_08:53/b0:3c:dc:d9:c2:4a/6,"
         "Dec_19_08:56/e4:c3:2a:05:d0:20/1,"  # 插座重連一次：正常
         "Dec_19_07:00/aa:bb:cc:dd:ee:ff/90,"  # 半小時以前的不算
         "Dec_19_08:56/no-address/50,junk,")
    assert nw.dhcp_loops(v, now) == {"b0:3c:dc:d9:c2:4a": 24}
    assert nw.dhcp_loops("", now) == {} and nw.dhcp_loops(None, now) == {}
    # 跨年：1 月 1 日看到 12/31 的紀錄
    ny = datetime(2027, 1, 1, 0, 5).timestamp()
    assert nw.dhcp_loops("Dec_31_23:59/b0:3c:dc:d9:c2:4a/30", ny) == {"b0:3c:dc:d9:c2:4a": 30}


def test_dhcp_loop_check_is_warn_only():
    cs = run(dhcp=[{"mac": "B0:3C:DC:D9:C2:4A", "n": 180, "name": "NAN LAPTOP"}])
    c = cs["dhcploop_B0:3C:DC:D9:C2:4A"]
    assert c["status"] == "warn" and c["kind"] == "dhcp" and "NAN LAPTOP" in c["label"] and "180 次" in c["detail"]
    assert "Default Switch" in c["detail"]
    assert not any(k.startswith("dhcploop_") for k in run())  # 沒事就不出現


def test_qbucket_takes_best_path_and_jitter():
    w1 = [5.0, 6.0, 5.0, None, 5.0]  # 1.1.1.1 掉一個
    w2 = [6.0, 6.0, 6.0, 6.0, 6.0]
    b = nw.qbucket([([1.0] * 5, [w1, w2]), ([1.0, None, 1.0, 1.0, 1.0], [w1, w2])])
    assert b["ploss"] == 0.0  # 有一條完全沒掉：外面線路沒問題
    assert b["gloss"] == 0.1
    assert b["rtt"] == 6.0 and b["jit"] == 0.0
    assert nw.qbucket([]) == {}


def test_jitter_ignores_rare_spike():
    xs = [5.0] * 20 + [400.0] + [5.0] * 20
    assert nw._jitter(xs) < 15


def _lat(n, **kw):
    base = {"gw": 1.0, "wan": 5.0, "loss": 0.0, "ploss": 0.0, "gloss": 0.0, "jit": 1.0, "rtt": 5.0}
    return [{**base, **kw, "t": NOW - 300 * i} for i in range(n)]


def test_quality_levels_and_cause():
    assert nw.quality(_lat(1), NOW) is None  # 資料不夠
    ok = nw.quality(_lat(3), NOW)
    assert ok["status"] == "ok" and "掉包 0%" in ok["detail"]
    lossy = nw.quality(_lat(3, ploss=0.08), NOW)
    assert lossy["status"] == "bad" and "外面的線路" in lossy["detail"]
    home = nw.quality(_lat(3, ploss=0.08, gloss=0.08), NOW)
    assert "路由器" in home["detail"] and "重開" in home["detail"]
    slow = nw.quality(_lat(3, jit=30.0), NOW)
    assert slow["status"] == "warn" and "大量上傳" in slow["detail"]
    assert nw.quality(_lat(3, rtt=200.0), NOW)["status"] == "bad"
    old = [{"t": NOW - 300 * i, "gw": 1.0, "wan": 5.0, "loss": 0.0} for i in range(5)]
    assert nw.quality(old, NOW) is None  # 以前的資料沒有 UDP 量測


def test_quality_check_hidden_when_wan_down():
    q = nw.quality(_lat(3, ploss=0.5), NOW)
    assert "net_quality" in run(quality=q)
    assert "net_quality" not in run(quality=q, wan_down=True)


def test_quality_bad_notifies_after_two(tmp_path):
    sent = []
    hub = SimpleNamespace(notifier=SimpleNamespace(send=lambda *a: sent.append(a), sec=lambda *a, **k: sent.append(a)))
    w = nw.NetWatch(hub, tmp_path)
    bad = nw.quality(_lat(3, ploss=0.1), NOW)
    w._notify([bad])
    assert not sent
    w._notify([bad])
    assert len(sent) == 1 and "連線品質" in sent[0][0]
    w._notify([nw.quality(_lat(3), NOW)])
    assert "恢復正常" in sent[-1][0]


def test_exposure_checks():
    e = {"ports": [8443], "vulns": [], "hostnames": [], "t": NOW, "ip": "1.2.3.4"}
    c = run(exposure=e)
    assert c["exposed_ports"]["status"] == "ok" and "8443" in c["exposed_ports"]["detail"]
    assert c["exposed_vulns"]["status"] == "ok"
    c = run(exposure={**e, "ports": [22, 8443], "vulns": ["CVE-2024-1"]}, baseline={"exposed_ports": "8443"})
    assert c["exposed_ports"]["status"] == "drift" and "22" in c["exposed_ports"]["detail"]
    assert c["exposed_vulns"]["status"] == "bad" and "CVE-2024-1" in c["exposed_vulns"]["detail"]
    c = run(exposure={**e, "ports": []}, baseline={"exposed_ports": "8443"})
    assert c["exposed_ports"]["value"] == "-" and "沒看到" in c["exposed_ports"]["detail"]
    assert nw.parse_exposure(None) == {"ports": [], "vulns": [], "hostnames": []}
    assert nw.parse_exposure({"ports": [443, 22], "vulns": ["b", "a"]})["ports"] == [22, 443]


def test_exposure_fetch_weekly(tmp_path, monkeypatch):
    import asyncio
    calls = []
    monkeypatch.setattr(nw, "fetch_exposure", lambda ip: calls.append(ip) or {"ports": [8443], "vulns": [], "hostnames": []})
    w = nw.NetWatch(SimpleNamespace(), tmp_path)
    w.router_raw = {"wan_ip": "10.0.0.1"}
    asyncio.run(w._exposure(NOW))
    assert not calls  # 不是公開 IP
    w.router_raw = {"wan_ip": "1.2.3.4"}
    asyncio.run(w._exposure(NOW))
    asyncio.run(w._exposure(NOW + 86400))
    assert calls == ["1.2.3.4"] and w.s["exposure"]["ports"] == [8443]
    w.router_raw = {"wan_ip": "5.6.7.8"}
    asyncio.run(w._exposure(NOW + 2 * 86400))
    assert calls == ["1.2.3.4", "5.6.7.8"]  # IP 換了馬上重查


def test_reboot_from_the_notice(tmp_path, monkeypatch):
    """2026-12-28：提醒說「要重新開機才會生效」，旁邊就要能按；按了之後那幾分鐘連不上不通知。"""
    import asyncio

    w, sent = _watch(tmp_path)
    go = lambda who: asyncio.run(w.reboot(who))  # noqa: E731
    with pytest.raises(ValueError, match="現在不需要"):
        go("jetson")
    w.checks = [nw._c("jetson_reboot", "jetson", "重新開機", "warn", "裝了更新，要重新開機才會生效"), nw._c("pi_reboot", "pi", "重新開機", "warn", "x")]
    with pytest.raises(ValueError, match="只能幫 Jetson"):
        go("pi")
    monkeypatch.setattr(nw, "JETSON_KEY", str(tmp_path / "none"))
    with pytest.raises(ValueError, match="還沒設定好"):
        go("jetson")
    by = {c["id"]: c for c in w.shown_checks()}
    assert by["jetson_reboot"].get("can") == "reboot" and "can" not in by["pi_reboot"]  # 樹莓派重開的話 App 自己會停：不給按
    w.s["reboot_at"] = time.time()
    by = {c["id"]: c for c in w.shown_checks()}
    assert by["jetson_reboot"].get("busy") and "can" not in by["jetson_reboot"] and "重新開機中" in by["jetson_reboot"]["detail"]
    with pytest.raises(ValueError, match="已經在重新開機"):
        go("jetson")
    down = [nw._c("jetson", "jetson", "連線", "bad", "連不上 Jetson"), nw._c("upnp", "wan", "UPnP", "bad", "被打開了")]
    w._notify(down)
    w._notify(down)
    assert sent == ["網路監測：UPnP"]  # Jetson 這幾分鐘連不上是正常的；別的照樣通知
    w.s["reboot_at"] = time.time() - nw.REBOOT_QUIET - 1
    w._notify(down)
    w._notify(down)
    assert "網路監測：連線" in sent  # 過了還連不上：通知
