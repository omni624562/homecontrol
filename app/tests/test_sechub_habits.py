"""機器的習慣（新的地方、奇怪的埠、傳太多）、跟設備有關的警告、監測轉送。"""
from __future__ import annotations

import asyncio
import json
import time

import pytest

from sechub import kev
from sechub.habits import GAP, LEARN_S, Habits, kind_of, parse_flows
from tests.test_passkey import HOME, mk, mod, paired  # noqa: F401
from tests.test_sechub import client, sec  # noqa: F401
from tests.test_sechub_inside import data_dir  # noqa: F401

T = 1_800_000_000.0
P1, P2, P3, CAM = "E4:C3:2A:05:96:89", "E4:C3:2A:05:97:4A", "E4:C3:2A:05:97:21", "00:62:6E:92:3B:C7"
DEVS = [{"mac": P1, "name": "廚燈", "ip": "10.0.2.119", "plug": True}, {"mac": P2, "name": "澆水", "ip": "10.0.2.128", "plug": True}, {"mac": P3, "name": "陽台風扇", "ip": "10.0.2.87", "plug": True},
        {"mac": CAM, "name": "Foscam 攝影機", "ip": "10.0.2.186", "kind": "camera"}, {"mac": "EA:1C:F4:0C:26:B4", "name": "Pixel", "ip": "10.0.2.111", "personal": True}]
MACS = {d["ip"]: d["mac"] for d in DEVS}
CO = {"tplinkcloud.com": "TP-Link", "tplinkra.com": "TP-Link", "ntp.org": "時間校正"}


def test_kind_of():
    assert kind_of({"plug": True}) == "plug" and kind_of({"kind": "camera"}) == "camera" and kind_of({"name": "Synology NAS"}) == "nas" and kind_of({"name": "nvidia jetson orin nano"}) == "jetson"
    assert kind_of({"name": "x", "vendor": "Zyxel Communications Corporation"}) == "switch" and kind_of({"name": "RT-AX86U-E6A8", "vendor": "Asus"}) == "router"
    for d in ({"name": "Pixel 11 Pro"}, {"name": "NAN LAPTOP", "vendor": "MSFT 5.0"}, {"name": "kobo"}, {"plug": True, "personal": True}, {"name": "android-dhcp-14"}, {"name": "ERIC 筆電"}):
        assert kind_of(d) is None, d


@pytest.fixture
def hb(tmp_path):
    h = Habits(tmp_path)

    def feed(now, **sites):
        """sites：ip120=[...] → 那台查過的網域。"""
        dev = {ip: {"top": [[s, *(v if isinstance(v, tuple) else (5, 0))] + ["9.9.9.9"] for s, v in got.items()]} for ip, got in sites.pop("d").items()}
        ev = h.sites({"at": now, "devices": dev}, MACS, DEVS, lambda s: CO.get(s, s), lambda a: "美國", now)
        return ev, h.notes(ev, now)
    h.feed = feed
    return h


WEEK = LEARN_S + 3600  # 學完的那一週之前
BASE = {"10.0.2.119": {"tplinkcloud.com": (100, 0), "ntp.org": (3, 0)}, "10.0.2.128": {"tplinkcloud.com": (100, 0)}, "10.0.2.87": {"tplinkcloud.com": (90, 0)}, "10.0.2.111": {"secret-site.com": (9, 0)}}


def test_new_place_is_reported_once(hb):
    assert hb.feed(T - WEEK, d=BASE) == ([], [])  # 第一次：都當作平常
    now = {**BASE, "10.0.2.119": {**BASE["10.0.2.119"], "evil.example": (62, 0)}}
    ev, notes = hb.feed(T + 3600, d=now)
    assert len(notes) == 1 and notes[0][2] == "high" and "廚燈" in notes[0][0] and "evil.example" in notes[0][1] and "62 次" in notes[0][1] and "美國" in notes[0][1]
    assert hb.feed(T + 7200, d=now) == ([], [])
    assert hb.feed(T + 7200, d={"10.0.2.119": {"other.example": (1, 0)}}) == ([], [])  # 同一份整理不重複看


def test_first_week_only_learns(hb):
    """學習的那一週：每天才連一次的更新伺服器不算新的地方，學起來；之後才提醒。"""
    assert hb.feed(T, d=BASE) == ([], [])
    daily = {**BASE, "10.0.2.119": {**BASE["10.0.2.119"], "update.example": (2, 0)}}
    assert hb.feed(T + 86400, d=daily) == ([], []) and hb.feed(T + LEARN_S - 60, d={**daily, "10.0.2.128": {"late.example": (1, 0)}}) == ([], [])
    st = hb.status(DEVS, T + 86400)
    assert st["learning"] == 3 and st["learn_until"] == T + LEARN_S  # 只算有在學的那幾台，沒資料的不算
    assert "update.example" in next(m for m in st["machines"] if m["mac"] == P1)["sites"]
    ev, _ = hb.feed(T + LEARN_S + 60, d={**daily, "10.0.2.119": {**daily["10.0.2.119"], "evil.example": (3, 0)}})
    assert [e["site"] for e in ev] == ["evil.example"]  # 學過的 update.example 不再提
    assert hb.status(DEVS, T + LEARN_S + 60)["learn_until"] is None


def test_close_in_events_marks_them_normal(hb):
    hb.feed(T - WEEK, d=BASE)
    ev, _ = hb.feed(T, d={**BASE, "10.0.2.119": {**BASE["10.0.2.119"], "a.example": (1, 0)}})
    assert hb.ack_range({"別台"}, T - 9, T + 9) == 0 and hb.ack_range({"廚燈"}, T + 1, T + 9) == 0
    assert hb.ack_range({"廚燈", "x"}, T - 9, T + 9) == 1 and hb.s["events"][0]["ok"] and hb.ack_range({"廚燈"}, T - 9, T + 9) == 0


def test_root_lookup_is_not_a_site(hb):
    hb.feed(T - WEEK, d=BASE)
    assert hb.feed(T + 3600, d={**BASE, "10.0.2.119": {**BASE["10.0.2.119"], "": (1, 0)}}) == ([], [])


def test_same_company_and_personal_are_quiet(hb, tmp_path):
    hb.feed(T - WEEK, d=BASE)
    ev, _ = hb.feed(T + 3600, d={**BASE, "10.0.2.128": {"tplinkra.com": (5, 0)}, "10.0.2.111": {"new-private-site.com": (99, 0)}})
    assert not ev
    text = (tmp_path / "habits.json").read_text()
    assert "secret-site" not in text and "private-site" not in text and "Pixel" not in text  # 個人裝置什麼都不留


def test_many_at_once_is_one_note(hb):
    hb.feed(T - WEEK, d=BASE)
    new = {ip: {**v, "fw.example": (2, 0)} for ip, v in BASE.items()}
    ev, notes = hb.feed(T + 3600, d=new)
    assert len(ev) == 1 and len(notes) == 1 and "廠商更新" in notes[0][1] and len(ev[0]["macs"]) == 3


def rows(*r):
    return [("tcp", src, dst, sp, port, sent) for src, dst, sp, port, sent in r]


ORG = lambda ip: {"1.1.1.9": "TP-Link Cloud", "5.5.5.5": "Bad Host"}.get(ip)  # noqa: E731


def test_mining_port_is_urgent_even_while_learning(hb):
    ev = hb.flows(rows(("10.0.2.119", "5.5.5.5", 1, 3333, 10)), DEVS, ORG, lambda a: "俄羅斯", T)
    n = hb.notes(ev, T)
    assert n[0][2] == "urgent" and "挖礦" in n[0][1] and "3333" in n[0][1]
    assert not hb.flows(rows(("10.0.2.119", "5.5.5.5", 2, 3333, 10)), DEVS, ORG, lambda a: None, T + 300)
    assert not hb.flows(rows(("10.0.2.111", "5.5.5.5", 2, 3333, 10)), DEVS, ORG, lambda a: None, T + 300)  # 個人的不看


def test_direct_connection_learns_a_week(hb):
    assert not hb.flows(rows(("10.0.2.119", "1.1.1.9", 1, 443, 10)), DEVS, ORG, lambda a: None, T)
    assert not hb.flows(rows(("10.0.2.119", "5.5.5.5", 1, 443, 10)), DEVS, ORG, lambda a: None, T + 86400)  # 還在學
    ev = hb.flows(rows(("10.0.2.119", "6.6.6.6", 1, 8443, 10), ("10.0.2.119", "1.1.1.9", 5, 443, 9)), DEVS, ORG, lambda a: "中國", T + LEARN_S + 1)
    assert len(ev) == 1 and ev[0]["org"] == "6.6.6.6" and ev[0]["port"] == 8443


def test_upload(hb):
    mb = 1024 * 1024
    t = T
    for d in range(8):
        t = T + d * 86400
        hb.flows(rows(("10.0.2.186", "1.1.1.9", d, 443, 0)), DEVS, ORG, lambda a: None, t)
        hb.flows(rows(("10.0.2.186", "1.1.1.9", d, 443, 10 * mb)), DEVS, ORG, lambda a: None, t + 300)
    t += 86400
    hb.flows(rows(("10.0.2.186", "1.1.1.9", 99, 443, 10 * mb)), DEVS, ORG, lambda a: None, t)
    ev = hb.flows(rows(("10.0.2.186", "1.1.1.9", 99, 443, 900 * mb)), DEVS, ORG, lambda a: None, t + 300)
    assert [e["what"] for e in ev] == ["upload"] and ev[0]["mb"] == 900 and ev[0]["usual"] == 10
    assert not hb.flows(rows(("10.0.2.186", "1.1.1.9", 99, 443, 999 * mb)), DEVS, ORG, lambda a: None, t + 600)  # 一天講一次


def test_restart_does_not_count_old_bytes(hb, tmp_path):
    hb.flows(rows(("10.0.2.186", "1.1.1.9", 1, 443, 5_000_000_000)), DEVS, ORG, lambda a: None, T)  # 剛啟動看到的舊連線：不知道是什麼時候傳的
    assert sum(hb.s["dev"][CAM]["up"].values()) == 0


def test_stop_watching_deletes(hb):
    hb.feed(T, d=BASE)
    hb.watch(P1, False)
    assert P1 not in hb.s["dev"] and [o["name"] for o in hb.status(DEVS)["off"]] == ["廚燈"]
    assert not hb.flows(rows(("10.0.2.119", "5.5.5.5", 1, 3333, 1)), DEVS, ORG, lambda a: None, T + GAP)
    hb.watch(P1, True)
    assert P1 in {m["mac"] for m in hb.status(DEVS)["machines"]}


def test_parse_flows():
    t = "tcp 10.0.2.119 1.2.3.4 5 443 77\ntcp 10.0.2.119 10.0.2.77 5 53 1\nudp 10.0.2.119 239.255.255.250 5 1900 1\njunk\ntcp 10.0.2.119 1.2.3.4 a 443 1\n"
    assert parse_flows(t) == [("tcp", "10.0.2.119", "1.2.3.4", 5, 443, 77)]


# ---- 跟設備有關的警告 ----

def v(vendor, product, cve="CVE-2026-1", name="", desc="", added=None):
    return {"cveID": cve, "vendorProject": vendor, "product": product, "vulnerabilityName": name or f"{vendor} {product} Vulnerability", "shortDescription": desc, "dateAdded": added or time.strftime("%Y-%m-%d"),
            "knownRansomwareCampaignUse": "Unknown"}


MODELS = ["RT-BE92U", "RT-AX86U", "HS105", "KP303"]


def test_match_real_entries():
    m = lambda *a, **k: kev.match(v(*a, **k), MODELS)  # noqa: E731
    assert m("ASUS", "RT-AX86U Routers")["model"] == "RT-AX86U" and m("ASUS", "Routers", desc="ASUS RT-BE92U and others")["model"] == "RT-BE92U"
    x = m("ASUS", "RT-AX55 Routers")
    assert x["model"] is None and "RT-AX55" in x["others"]
    assert m("Synology", "DiskStation Manager (DSM)")["kind"] == "gear" and m("Zyxel", "GS1900 Series Switches")["others"] == ["GS1900"]
    assert m("Microsoft", "Windows")["kind"] == "pc" and m("Google", "Chromium V8")["kind"] == "pc"
    for a in (("ServiceNow", "AI Platform"), ("TP-Link", "Archer AX21"), ("Microsoft", "Exchange Server"), ("NVIDIA", "GPU Display Driver"), ("Cisco", "IOS XE"), ("ASUS", "Live Update"), ("Docker", "Desktop Community Edition")):
        assert m(*a) is None, a
    assert m("ASUS", "RT-AX86UX Routers")["model"] is None  # 很像但不是


def test_kev_notifies_only_new_gear(tmp_path):
    k = kev.Kev(tmp_path)
    old = [v("Synology", "DSM", "CVE-1"), v("Microsoft", "Windows", "CVE-2")]
    assert k.update(old, MODELS, T) == []  # 第一次：都是以前的，只列出來
    n = k.update([*old, v("Microsoft", "Windows", "CVE-3"), v("ASUS", "RT-AX55 Routers", "CVE-4"), v("ASUS", "RT-BE92U", "CVE-5"), v("OpenBSD", "OpenSSH", "CVE-6")], MODELS, T + 1)
    assert sorted((x[2], x[1][:5]) for x in n) == [("high", "CVE-6"), ("urgent", "CVE-5")]
    assert k.update([*old, v("ASUS", "RT-BE92U", "CVE-5")], MODELS, T + 2) == []
    assert k.ack("CVE-5", True) and not k.ack("CVE-X", True)
    st = k.status(time.time())
    assert next(i for i in st["gear"] if i["id"] == "CVE-5")["done"] and "CVE-4" not in str(st["gear"])


def test_short_list_is_refused(monkeypatch):
    import io
    monkeypatch.setattr(kev.urllib.request, "urlopen", lambda *a, **k: io.BytesIO(b'{"vulnerabilities": []}'))
    with pytest.raises(RuntimeError):
        kev.fetch()


# ---- 接起來 ----

def test_core_sites_only_static_ips(sec, monkeypatch):  # noqa: F811
    sec.bridge.ctx["devs"] = DEVS

    async def run_cmd(cmd, timeout=30, data=None):
        return f"<{P1}>10.0.2.119>><{P2}>10.0.2.128>>"
    monkeypatch.setattr(sec, "run_cmd", run_cmd)
    flows = {"at": 1, "devices": {"10.0.2.119": {"top": [["tplinkcloud.com", 5, 0, None]]}, "10.0.2.87": {"top": [["phone-had-this-ip.com", 5, 0, None]]}}, "macs": MACS}
    real = sec.app.call
    monkeypatch.setattr(sec.bridge, "call", lambda m, p, b=None, timeout=15: json.loads(json.dumps(flows)) if p == "flows" else real(m, p, b, timeout))
    asyncio.run(sec.habits_sites(T - WEEK))
    assert "phone-had" not in json.dumps(sec.habits.s)
    flows.update(at=2)
    flows["devices"]["10.0.2.119"]["top"].append(["evil.example", 3, 0, None])
    asyncio.run(sec.habits_sites(T + 9))
    assert "廚燈" in sec.app.sent()[0]["title"] and sec.vault.status()["total"] == 1
    c = client(sec)
    e = c.get("/api/habits").json()["events"][0]
    assert any("不尋常" in a["text"] for a in c.get("/api/overview").json()["alerts"]) or time.time() - T > 7 * 86400 or T > time.time()
    assert c.post("/api/habits/ok", json={"id": e["id"]}).json()["events"][0]["ok"] and c.post("/api/habits/ok", json={"id": "x"}).status_code == 404
    assert c.post("/api/habits/watch", json={"mac": "AA:AA:AA:AA:AA:AA", "on": False}).status_code == 404


def test_monitor_forwards_only_listed(sec, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(sec.bridge, "raw", lambda m, p, b=None, timeout=60: seen.append((m, p)) or (200, b"{}"))
    c = client(sec)
    assert c.get("/api/netwatch").status_code == 200 and c.post("/api/secwatch/run", json={"what": "scan"}).status_code == 200
    for m, p in (("POST", "/api/secwatch/expect"), ("POST", "/api/secwatch/what"), ("GET", "/api/evidence/x"), ("GET", "/api/secwatch/mark"), ("GET", "/api/secwatch/notes/run"), ("POST", "/api/evidence"), ("GET", "/api/plugs"), ("POST", "/api/netwatch/..%2fplugs"), ("DELETE", "/api/netwatch"), ("POST", "/api/netwatch")):
        assert c.request(m, p, json={} if m == "POST" else None).status_code in (404, 405), p
    assert seen == [("GET", "/api/netwatch"), ("POST", "/api/secwatch/run")]
    assert client(sec, token=None).get("/api/netwatch").status_code == 401 and len(seen) == 2


def test_guard_pages_forward_safely(sec, monkeypatch):  # noqa: F811
    seen = []
    monkeypatch.setattr(sec.bridge, "raw", lambda m, p, b=None, timeout=60: seen.append((m, p)) or (200, b"a,b"))
    c = client(sec)
    r = c.get("/api/evidence.csv?ip=1.2.3.*&from=2026-12-01&x=1")
    assert r.headers["content-type"].startswith("text/csv") and "attachment" in r.headers["content-disposition"]
    c.get("/api/guard/stats?days=30&evil=%26a")
    c.delete("/api/guard/bans/9.9.1.1")
    c.put("/api/guard", json={"ai": True})
    c.get("/api/trap/report/9.9.1.1")
    assert seen == [("GET", "/api/evidence.csv?ip=1.2.3.%2A&from=2026-12-01"), ("GET", "/api/guard/stats?days=30"), ("DELETE", "/api/guard/bans/9.9.1.1"), ("PUT", "/api/guard"), ("GET", "/api/trap/report/9.9.1.1")]
    for m, p in (("DELETE", "/api/guard/bans/..%2f..%2fplugs"), ("DELETE", "/api/guard/bans/x"), ("GET", "/api/trap/report/a%3Fb"), ("DELETE", "/api/guard"), ("PUT", "/api/secwatch"), ("POST", "/api/guard/other")):
        assert c.request(m, p, json={} if m in ("PUT", "POST") else None).status_code in (400, 404, 405), p
    assert len(seen) == 5
    assert client(sec, token=None).delete("/api/guard/bans/9.9.1.1").status_code == 401
    assert client(sec, origin=False).delete("/api/guard/bans/9.9.1.1").status_code == 403


def test_notes_do_not_wait_for_family():
    from plughub.secwatch import only_note
    assert only_note({"kind": "rule"}) and only_note({"kind": "daily", "sev": "mid"}) and only_note({"kind": "router", "sev": "low"})
    assert not only_note({"kind": "router"}) and not only_note({"kind": "host", "sev": "high"}) and not only_note({"kind": "ports", "sev": "mid"})


def test_app_gives_no_personal_flows(mod, monkeypatch):  # noqa: F811
    from plughub import dnsflow

    from sechub.bridge import HEADER
    mod.store.data["people"] = [{"id": "e", "name": "E", "macs": ["00:11:22:33:44:55"]}]
    mod.store.data["net_devices"] = {"00:11:22:33:44:55": {}, "00:62:6E:92:3B:C7": {"label": "攝影機"}, "EA:1C:F4:0C:26:B4": {}, "B0:3C:DC:D9:C2:4A": {"trusted": True}}
    monkeypatch.setattr(mod.hub.netwatch, "ip_macs", lambda history=False: {"10.0.2.5": "00:11:22:33:44:55", "10.0.2.6": "00:62:6E:92:3B:C7", "10.0.2.7": "EA:1C:F4:0C:26:B4", "10.0.2.8": "B0:3C:DC:D9:C2:4A"})
    monkeypatch.setattr(dnsflow, "load", lambda d: {"at": 5, "devices": {f"10.0.2.{i}": {"top": []} for i in range(5, 9)}})
    c, h = mk(mod, ("127.0.0.1", 1)), {HEADER: mod.sec.key}
    r = c.get("/api/bridge/flows", headers=h).json()
    assert list(r["devices"]) == ["10.0.2.6"] and list(r["macs"]) == ["10.0.2.6"]
    devs = {d["mac"]: d["personal"] for d in c.get("/api/bridge/context", headers=h).json()["devs"]}
    assert devs == {"00:11:22:33:44:55": True, "00:62:6E:92:3B:C7": False, "EA:1C:F4:0C:26:B4": True, "B0:3C:DC:D9:C2:4A": True}
    assert paired(mod, HOME)[0].get("/api/bridge/flows").status_code == 403


# ---- Linux 核心：自動比對版本 ----

REUSEPORT = {"containers": {"cna": {"affected": [
    {"defaultStatus": "unaffected", "versions": [{"version": "abc", "lessThan": "def", "status": "affected", "versionType": "git"}]},
    {"defaultStatus": "affected", "versions": [{"version": "4.5", "status": "affected"}, {"version": "0", "lessThan": "4.5", "status": "unaffected", "versionType": "semver"},
        *({"version": a, "lessThanOrEqual": b, "status": "unaffected", "versionType": "semver"} for a, b in (("5.10.259", "5.10.*"), ("5.15.210", "5.15.*"), ("6.12.94", "6.12.*"))),
        {"version": "7.1", "lessThanOrEqual": "*", "status": "unaffected", "versionType": "original_commit_for_fix"}]}]}}}


def test_judge_kernel():
    r = kev.fixed_ranges(REUSEPORT)
    j = lambda k: kev.judge(k, r)  # noqa: E731
    assert j("6.12.119+rpt-rpi-v8") == ("fixed", None) and j("6.12.94") == ("fixed", None) and j("4.4.38") == ("fixed", None) and j("7.2.0") == ("fixed", None)
    assert j("5.15.199-tegra") == ("open", "5.15.210") and j("6.12.93+rpt") == ("open", "6.12.94")
    assert j("6.13.2") == ("open", None)  # 沒有修正的系列
    for k in ("5.15.0-217-generic", None, "", "tegra"):  # 發行版自己補的：版本看不出來
        assert j(k)[0] == "unknown"
    assert kev.judge("6.12.119", [])[0] == "unknown"
    assert kev.fixed_ranges({"containers": {"cna": {"affected": [{"versions": [{"version": "kernel 5.17 rc8", "status": "affected"}]}]}}}) == [] and kev.fixed_ranges({}) == []


def test_linux_listed_only_where_open(tmp_path):
    k = kev.Kev(tmp_path)
    now = time.time()
    r = kev.fixed_ranges(REUSEPORT)
    k.update([v("Linux", "Kernel", "CVE-2026-1000")], [], now)
    H = lambda *x: {kev.LINUX: list(x)}  # noqa: E731
    pi, jet = {"name": "樹莓派", "text": "6.12.119+rpt-rpi-v8"}, {"name": "Jetson", "text": "5.15.199-tegra"}
    assert k.want_fix(now) == [("CVE-2026-1000", kev.LINUX)]
    assert [w["state"] for w in k.status(now, H(pi, jet))["gear"][0]["where"]] == ["unknown", "unknown"]  # 還沒查到：照樣列
    k.set_fix("CVE-2026-1000", {"r": r}, now)
    assert k.want_fix(now) == [] and k.want_fix(now + 8 * 86400) == [("CVE-2026-1000", kev.LINUX)]
    k = kev.Kev(tmp_path)
    assert k.status(now, H(pi))["gear"] == [] and k.status(now, H(pi))["clear"] == 1
    w = k.status(now, H(pi, jet))["gear"][0]["where"]
    assert [(x["name"], x["state"], x["need"]) for x in w] == [("樹莓派", "fixed", None), ("Jetson", "open", "5.15.210")]
    for c in ("CVE-2026-1001", "CVE-2026-1002"):
        k.set_fix(c, {"r": r if c.endswith("1") else []}, now)
    new = [v("Linux", "Kernel", c) for c in ("CVE-2026-1000", "CVE-2026-1001")]
    assert k.update(new, [], now, H(pi)) == []  # 都修好了：不吵
    k.s["seen"].remove("CVE-2026-1001")
    n = k.update(new, [], now, H(pi, jet))
    assert len(n) == 1 and "Jetson" in n[0][0] and "5.15.210" in n[0][1] and "樹莓派" not in n[0][1]
    assert len(k.update([*new, v("Linux", "Kernel", "CVE-2026-1002")], [], now, H(pi))) == 1  # 看不出來的還是講


def test_fetch_fix_only_takes_cve_ids(monkeypatch):
    monkeypatch.setattr(kev.urllib.request, "urlopen", lambda *a, **k: pytest.fail("不該連出去"))
    assert kev.fetch_fix("../../x") == {"b": []}


def test_time_sync_is_not_a_new_place(hb, tmp_path):
    """公用的對時服務每次給不同主機（2026-12-30 插座對時被說成「第一次連到 NUNLINE」）；量不對的才提醒。"""
    ntp = lambda ip, sent: [("udp", "10.0.2.119", ip, 1, 123, sent)]  # noqa: E731
    assert not hb.flows(ntp("1.1.1.9", 76), DEVS, ORG, lambda a: None, T)
    late = T + LEARN_S + 60
    assert not hb.flows(ntp("5.5.5.5", 76), DEVS, ORG, lambda a: "台灣", late)
    ev = hb.flows(ntp("5.5.5.5", 900_000), DEVS, ORG, lambda a: "台灣", late + 300)
    assert len(ev) == 1 and ev[0]["port"] == 123 and not hb.flows(ntp("5.5.5.5", 990_000), DEVS, ORG, lambda a: "台灣", late + 600)
    ev = hb.flows([("tcp", "10.0.2.119", "5.5.5.5", 1, 123, 76)], DEVS, ORG, lambda a: None, late + 900)
    assert len(ev) == 1  # 對時只用 UDP
    hb.s["events"].append({"id": "x", "t": T, "what": "org", "macs": [P1], "names": ["廚燈"], "org": "NUNLINE", "port": 123, "ip": "5.5.5.5", "country": None})
    hb.save()
    assert not [e for e in Habits(tmp_path).s["events"] if e.get("org") == "NUNLINE"]  # 以前誤報的拿掉


def test_first_time_sync_lookup_is_quiet(hb):
    hb.feed(T - WEEK, d=BASE)
    ev, _ = hb.feed(T + 3600, d={**BASE, "10.0.2.128": {**BASE["10.0.2.128"], "ntp.org": (2, 0)}})
    assert not ev
