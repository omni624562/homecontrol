"""資安中心：路由器和 NAS 的版本，跟「哪一版修好」比對。"""
from __future__ import annotations

import asyncio
import time

import pytest

pytest.importorskip("fastapi")

from sechub import kev  # noqa: E402
from sechub import versions as vs  # noqa: E402
from tests.test_passkey import mod  # noqa: E402,F401
from tests.test_sechub import client, sec  # noqa: E402,F401
from tests.test_sechub_habits import v  # noqa: E402

NOW = time.time()
MERLIN = """productid=RT-BE92U
firmver=3.0.0.6
buildno=102.9
extendno=0
webs_state_flag=1
webs_state_info=3006_102_10_0
cfg_device_list=<RT-AX86U>10.0.2.184>FC:34:97:8A:E6:A8>0<RT-BE92U>10.0.2.1>60:CF:84:41:27:D0>1
Linux RT-BE92U 4.19.294 aarch64 ASUSWRT-Merlin
"""
LOG = """<p>3006.102.11 (xx-xxx-xxxx)
  - FIXED: CVE-2099-1111
</p>
3006.102.10 (16-Dec-2026)
  - FIXED: CVE-2026-107159 in miniupnpd.
  - FIXED: Various issues, and CVE-2021-31879,
           CVE-2026-58469/58470/58471
3006.102.9 (23-Sept-2026)
  - NEW: x
3006.102.8 (8-July-2026)
  - FIXED: CVE-2026-28387
"""
DSM_CVE = {"containers": {"cna": {"affected": [{"product": "DiskStation Manager (DSM)", "versions": [
    {"version": "7.2.2", "status": "affected", "lessThan": "7.2.2-72806-1"}, {"version": "7.2.1", "status": "affected", "lessThan": "7.2.1-69057-6"},
    {"version": "7.2", "status": "affected", "lessThan": "7.2-64570-4"}, {"version": "0", "status": "unknown", "lessThan": "7.0"}]},
    {"product": "BeeStation OS (BSM)", "versions": [{"version": "1.0", "status": "affected", "lessThan": "9.9-99999"}]}]}}}


def test_parse_dsm():
    assert vs.parse_dsm("DSM 6.2.4-25556 Update 9") == [6, 2, 4, 25556, 9] == vs.parse_dsm("6.2.4-25556-9")
    assert vs.parse_dsm("7.2-64570") == [7, 2, 0, 64570, 0] and vs.dsm_text([7, 2, 0, 64570, 4]) == "DSM 7.2-64570 Update 4"
    for bad in ("", "DSM", "7.2", "<b>", "10.0.2.42"):
        assert vs.parse_dsm(bad) is None


def test_nas_answer():
    f = lambda t, b: bytes([t, len(b)]) + b  # noqa: E731
    d = vs.MAGIC + f(0x11, b"HomeStorage") + f(0xC0, b"SERIAL123") + f(0x49, (90080).to_bytes(4, "little")) + f(0x77, b"7.4.1") + f(0x90, (2).to_bytes(4, "little")) + f(0x78, b"DS720+<x>")
    assert vs.read_answer(d) == {"model": "DS720+x", "v": [7, 4, 1, 90080, 2]}  # 序號不留
    assert vs.read_answer(b"junk") is None and vs.read_answer(vs.MAGIC + b"\x77\xff") is None and vs.read_answer(vs.ASK) is None


def test_judge_dsm():
    b, u = vs.dsm_ranges(DSM_CVE)
    j = lambda t: vs.judge_dsm(vs.parse_dsm(t), b, u)  # noqa: E731
    assert len(b) == 3
    assert j("7.4.1-90080-2") == ("fixed", None) and j("7.2.2-72806-1") == ("fixed", None)
    assert j("7.2.1-69057-5") == ("open", "7.2.1-69057 Update 6") and j("7.2-64570") == ("open", "7.2-64570 Update 4")
    assert j("7.2.1-69057-6") == ("fixed", None) and j("7.2.1-69057-7") == ("fixed", None)
    assert j("7.1.1-42962-7")[0] == "unknown"  # 公告沒講的系列：不猜
    assert j("6.2.4-25556-9")[0] == "unknown" and vs.judge_dsm(None, b, u)[0] == "unknown" and vs.judge_dsm([7, 4, 1, 1, 1], [], [])[0] == "unknown"


def test_merlin_router():
    r = vs.parse_router(MERLIN)
    assert (r["kind"], r["v"], r["new"], r["nodes"], r["text"]) == ("merlin", [3006, 102, 9, 0], [3006, 102, 10, 0], ["10.0.2.184"], "Merlin 3006.102.9")
    assert vs.parse_router(MERLIN.replace("flag=1", "flag=0"))["new"] is None and vs.parse_router(MERLIN.replace("102_10_0", "102_9_0"))["new"] is None and vs.parse_router("") is None
    log = vs.parse_log(LOG)
    assert [e["v"] for e in log] == [[3006, 102, 10, 0], [3006, 102, 9, 0], [3006, 102, 8, 0]]  # 還沒出的不算
    assert "CVE-2026-58470" in log[0]["cves"] and len(log[0]["cves"]) == 5
    h = {**r, "log": log}
    assert vs.judge_router(h, "CVE-2026-28387", {}) == ("fixed", None) and vs.judge_router(h, "CVE-2026-107159", {}) == ("open", "3006.102.10")
    assert vs.judge_router(h, "CVE-2020-1", {"rt-be92u": [[[0], [9]]]})[0] == "unknown"  # 原廠的號碼不能拿來比


def test_stock_router():
    r = vs.parse_router("productid=RT-AX55\nfirmver=3.0.0.4\nbuildno=386\nextendno=51598-gabc\nwebs_state_flag=1\nwebs_state_info=3004_386_52041\nLinux x\n")
    assert r["kind"] == "asus" and r["v"] == [3, 0, 0, 4, 386, 51598] and r["newer"] == "3004_386_52041"
    nvd = {"vulnerabilities": [{"cve": {"configurations": [{"nodes": [{"cpeMatch": [
        {"vulnerable": True, "criteria": "cpe:2.3:o:asus:rt-ax55_firmware:3.0.0.4.386.51598:*:*"}, {"vulnerable": True, "criteria": "cpe:2.3:o:asus:gt-ac2900_firmware:*:*", "versionEndExcluding": "3.0.0.4.386.42643"},
        {"vulnerable": False, "criteria": "cpe:2.3:h:asus:rt-ax55:-:*"}, {"vulnerable": True, "criteria": "cpe:2.3:o:netapp:x_firmware:-:*"}]}]}]}}]}
    b = vs.nvd_ranges(nvd, "asus")
    assert set(b) == {"rt-ax55", "gt-ac2900"} and vs.judge_router(r, "C", b)[0] == "open"
    assert vs.judge_router({**r, "v": [3, 0, 0, 4, 386, 52041]}, "C", b)[0] == "fixed"
    assert vs.judge_router({**r, "model": "RT-BE92U"}, "C", b)[0] == "other" and vs.judge_router(r, "C", {})[0] == "unknown"


def test_new_firmware_told_once(tmp_path):
    x = vs.Versions(tmp_path)
    r = vs.parse_router(MERLIN)
    x.s.update(routers=[r], logs={"3006": vs.parse_log(LOG)})
    assert x.newer(r)["text"] == "3006.102.10" and len(x.newer(r)["cves"]) == 5
    assert x.notes() == []  # 第一次只記下來
    r["new"] = [3006, 102, 11, 0]
    n = x.notes()
    assert len(n) == 1 and "RT-BE92U" in n[0][0] and x.notes() == []


def test_old_linux_uses_nvd():
    bad = [[[5, 8], [5, 10, 106]], [[5, 11], [5, 15, 29]]]
    assert kev.judge_nvd("6.12.119+rpt", bad) == ("fixed", None) and kev.judge_nvd("5.15.199-tegra", bad) == ("fixed", None)
    assert kev.judge_nvd("5.15.10", bad) == ("open", "5.15.29") and kev.judge_nvd("5.15.0-217", bad)[0] == "unknown" and kev.judge_nvd("6.1.1", [])[0] == "unknown"


DEVS = [{"name": "Synology NAS", "mac": "00:11:32:F9:30:EF", "ip": "10.0.2.42", "vendor": "Synology"}, {"name": "舊 NAS", "mac": "00:11:32:10:0D:FF", "ip": "10.0.2.158", "vendor": "Synology"},
        {"name": "NAS-BACKUP NAS", "mac": "00:11:32:4B:7E:19", "ip": "10.0.2.43", "vendor": "Synology"}]


def test_end_to_end(sec, monkeypatch):  # noqa: F811
    sec.ctx["devs"] = DEVS
    asked = []
    monkeypatch.setattr(vs, "find_nas", lambda ips: asked.append(ips) or {"10.0.2.42": {"model": "DS720+", "v": [7, 4, 1, 90080, 2]}})
    monkeypatch.setattr(vs, "fetch_log", lambda s: vs.parse_log(LOG))

    async def run(cmd, timeout=30, data=None, host=None):
        if host:
            raise RuntimeError("連不上")
        return MERLIN
    monkeypatch.setattr(sec, "run_cmd", run)
    asyncio.run(sec.versions_update(NOW))
    assert asked == [["10.0.2.42", "10.0.2.158"]]  # 誘餌不問
    sec.kev.update([v("Synology", "DiskStation Manager (DSM)", "CVE-2024-10441")], [], NOW, sec.gear_hosts())
    b, u = vs.dsm_ranges(DSM_CVE)
    sec.kev.set_fix("CVE-2024-10441", {"b": b, "u": u}, NOW)
    c = client(sec)
    d = c.get("/api/kev").json()
    assert [(w["name"], w["state"]) for w in d["gear"][0]["where"]] == [("Synology NAS", "fixed"), ("舊 NAS", "unknown")]
    hs = {h["name"]: h for h in d["hosts"]}
    assert hs["RT-BE92U"]["new"] == {"text": "3006.102.10", "n": 5, "hot": []} and hs["Synology NAS"]["model"] == "DS720+" and hs["舊 NAS"]["text"] is None
    mac = "00:11:32:10:0D:FF"
    assert c.post("/api/kev/version", json={"mac": mac, "text": "不知道"}).status_code == 400
    assert c.post("/api/kev/version", json={"mac": "x", "text": "7.4.1-90080"}).status_code == 404
    d = c.post("/api/kev/version", json={"mac": mac, "text": "DSM 7.2.1-69057 Update 5"}).json()
    assert d["gear"][0]["where"][1]["state"] == "open"
    d = c.post("/api/kev/version", json={"mac": mac, "text": "DSM 7.4.1-90080"}).json()
    assert d["gear"] == [] and d["clear"] == 1
