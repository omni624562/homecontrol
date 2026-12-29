"""資安中心：誰能用、跟家庭中控的連線、第一次搬資料、搬過去的工作（封鎖清單、通知、分析）。"""
from __future__ import annotations

import asyncio
import json
import time

import pytest

pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from sechub import server as sv  # noqa: E402
from sechub.bridge import HEADER, Bridge, BridgeError  # noqa: E402
from sechub.core import Core, import_old  # noqa: E402
from tests.test_passkey import HOME, OUT, mk, mod, paired  # noqa: E402,F401

KEY = "k" * 64
CTX = {"family": ["1.160.5.5"], "attack": ["45.61.187.99"], "mine": [], "home": ["122.116.1.1"], "wan_ip": "122.116.1.1", "macs": {"B0:4F:13:D5:04:97": "ERIC 筆電"},
       "ips": {"10.0.2.60": "Jetson"}, "router": {"host": "10.0.2.1", "user": "x", "port": 22}, "ai": True, "names": ["home.example.net"]}


class App:
    """假的家庭中控。"""

    def __init__(self) -> None:
        self.up = True
        self.calls: list[tuple[str, str, object]] = []
        self.tokens = {"good": "Pixel"}
        self.claude: dict = {}

    def call(self, method, path, body=None, timeout=15):
        if not self.up:
            raise BridgeError("連不上家庭中控")
        self.calls.append((method, path, body))
        if path == "context":
            return CTX
        if path == "check":
            n = self.tokens.get(body["token"])
            return {"ok": True, "name": n} if n else {"ok": False}
        if path == "claude":
            return self.claude
        return {"ok": True}

    def sent(self):
        return [b for _m, p, b in self.calls if p == "notify"]


@pytest.fixture
def sec(tmp_path, monkeypatch):
    (tmp_path / "data").mkdir()
    (tmp_path / "key").write_text(KEY)
    (tmp_path / "router").write_text("x")
    br = Bridge("http://x", tmp_path / "key", tmp_path / "data")
    fake = App()
    monkeypatch.setattr(br, "call", fake.call)
    from sechub import kev, versions

    def offline(*a, **k):
        raise OSError("測試不連出去")
    for m, f in ((kev, "fetch"), (kev, "fetch_fix"), (versions, "find_nas"), (versions, "fetch_log")):
        monkeypatch.setattr(m, f, offline)
    core = Core(tmp_path / "data", br, tmp_path, tmp_path / "events.jsonl", str(tmp_path / "router"))
    core.keep = 0  # 測試裡資料一直在變：統計每次都重算（留著不重算的行為另外測）
    core.cmds = []

    async def run_cmd(cmd, timeout=30, data=None):
        core.cmds.append((cmd, data))
        return ""
    monkeypatch.setattr(core, "run_cmd", run_cmd)
    br.refresh(force=True)
    core.app, core.web = fake, sv.create_app(core, start=False)
    return core


def client(core, ip="10.0.2.50", host="10.0.2.77:8444", token="good", origin=True):
    async def app(scope, receive, send):
        await core.web({**scope, "client": (ip, 5555)}, receive, send)
    c = TestClient(app, base_url=f"https://{host}", headers={"Origin": f"https://{host}"} if origin else {})
    if token:
        c.cookies.set("plughub_token", token)
    return c


# ---- 誰能用 ----

def test_only_known_devices_at_home(sec):
    assert client(sec).get("/api/overview").status_code == 200
    assert client(sec, token=None).get("/api/overview").status_code == 401
    assert client(sec, token="stolen").get("/api/intel").status_code == 401
    assert client(sec, token=None).get("/api/auth").json()["paired"] is False
    for ip in ("8.8.8.8", "1.160.5.5", "2001:4860:4860::8888"):  # 外面的：就算有通行證也不給
        for path in ("/api/overview", "/api/auth", "/", "/assets/x.js"):
            assert client(sec, ip=ip).get(path).status_code == 403, (ip, path)
    assert client(sec, ip="10.16.0.2").get("/api/overview").status_code == 200  # VPN


def test_other_sites_cannot_press_buttons(sec):
    ok = client(sec)
    assert ok.post("/api/routerfw/block", json={"net": "43.224.224.0/22"}).status_code == 200
    for bad in ({"Origin": "https://evil.example"}, {"Origin": "https://10.0.2.77:8443"}, {"Origin": "null"}):  # 同一台的別的埠也不行
        assert ok.post("/api/routerfw/block", json={"net": "44.0.0.0/22"}, headers=bad).status_code == 403
    assert client(sec, origin=False).post("/api/routerfw/push").status_code == 403
    assert client(sec, host="evil.example").get("/api/overview").status_code == 421  # 別的網域指到這裡
    assert client(sec, host="home.example.net:8444").get("/api/overview").status_code == 200
    r = ok.get("/api/overview")
    assert r.headers["x-frame-options"] == "DENY" and "frame-ancestors 'none'" in r.headers["content-security-policy"]


def test_bridge_key_only_from_localhost(sec):
    h = {HEADER: KEY}
    assert client(sec, ip="127.0.0.1", token=None).get("/api/bridge/fw", headers=h).status_code == 200
    assert client(sec, ip="127.0.0.1", token=None).get("/api/bridge/fw", headers={HEADER: "wrong"}).status_code == 401
    assert client(sec, ip="10.0.2.50", token=None).get("/api/bridge/fw", headers=h).status_code == 401  # 金鑰外流也不能從別台用
    assert client(sec).get("/api/bridge/fw").status_code == 403
    assert client(sec).post("/api/bridge/ai-block", json={"ip": "9.9.1.1"}).status_code == 403


def test_empty_key_never_matches(sec, tmp_path):
    (tmp_path / "key").write_text("")
    assert client(sec, ip="127.0.0.1", token=None).get("/api/bridge/fw", headers={HEADER: ""}).status_code == 401


def test_app_down_keeps_known_devices(sec):
    gate = sec.web.state.gate
    assert gate.check("10.0.2.50", "good", 1000.0)
    sec.app.up = False
    assert gate.check("10.0.2.50", "good", 1000.0 + 3600)  # 剛確認過的照樣能看
    assert not gate.check("10.0.2.51", "good", 1000.0 + 3600)  # 沒確認過的不行
    assert not gate.check("10.0.2.50", "good", 1000.0 + 2 * 86400)
    sec.app.up = True
    sec.app.tokens.clear()  # 家庭中控移除了這台：一分鐘內失效，之後停掉也不行
    assert not gate.check("10.0.2.50", "good", 1000.0 + 7200)
    sec.app.up = False
    assert not gate.check("10.0.2.50", "good", 1000.0 + 7300)


# ---- 通知、家裡的狀況 ----

def test_notify_waits_until_app_is_back(sec, tmp_path):
    sec.app.up = False
    sec.bridge.notify("A", "a", "high")
    sec.bridge.notify("B", "b")
    assert len(Bridge("http://x", tmp_path / "key", tmp_path / "data").pending) == 2  # 存起來了，重開也還在
    sec.app.up = True
    assert sec.bridge.flush() == 2 and [n["title"] for n in sec.app.sent()] == ["A", "B"] and not sec.bridge.pending


def test_context_survives_app_down(sec, tmp_path):
    sec.app.up = False
    assert sec.bridge.refresh(time.time() + 9999)["family"] == ["1.160.5.5"]
    assert Bridge("http://x", tmp_path / "key", tmp_path / "data").ctx["wan_ip"] == "122.116.1.1"


def test_refresh_right_after_restart(sec, tmp_path, monkeypatch):
    b = Bridge("http://x", tmp_path / "key", tmp_path / "data")  # 重開：手上有剛存的
    monkeypatch.setattr(b, "call", sec.app.call)
    n = len(sec.app.calls)
    b.refresh()
    b.refresh()
    assert [c[1] for c in sec.app.calls[n:]] == ["context"]


# ---- 封鎖清單 ----

def test_block_rules_and_unblock(sec):
    c = client(sec)
    assert c.post("/api/routerfw/block", json={"net": "10.0.0.0/8"}).status_code == 400
    assert c.post("/api/routerfw/block", json={"net": "1.160.5.0/24"}).status_code == 400  # 家人用過的
    assert c.post("/api/routerfw/block", json={"net": "122.116.1.1"}).status_code == 400  # 家裡自己的
    d = c.post("/api/routerfw/block", json={"net": "43.224.224.214/22", "why": "攻擊台灣網站"}).json()
    assert d["manual"][0]["net"] == "43.224.224.0/22" and "add hc_block 43.224.224.0/22" in sec.cmds[-1][0]
    assert c.post("/api/routerfw/unblock", json={"net": "43.224.224.0/22"}).json()["manual"] == [] and "del hc_block" in sec.cmds[-1][0]
    assert c.post("/api/routerfw/unblock", json={"net": "43.224.224.0/22"}).status_code == 404


def test_ai_block_and_unblock(sec):
    app = client(sec, ip="127.0.0.1", token=None)
    h = {HEADER: KEY}
    assert app.post("/api/bridge/ai-block", json={"ip": "45.61.187.99", "why": "攻擊"}, headers=h).json()["block"]["days"] == 30
    for ip in ("1.160.5.9", "122.116.1.1", "8.8.8.8", "10.0.2.5"):
        assert app.post("/api/bridge/ai-block", json={"ip": ip, "why": "x"}, headers=h).json()["block"] is None, ip
    c = client(sec)
    assert c.post("/api/routerfw/unblock", json={"ip": "8.8.8.8"}).status_code == 404
    d = c.post("/api/routerfw/unblock", json={"ip": "45.61.187.99"}).json()
    assert d["ai_block"] == [] and d["ai_allow"] == ["45.61.187.99"]
    assert ("POST", "unblocked", {"ip": "45.61.187.99"}) in sec.app.calls
    assert app.post("/api/bridge/ai-block", json={"ip": "45.61.187.99", "why": "又來"}, headers=h).json()["block"] is None


def test_allow_can_be_taken_back(sec):
    """「不要封」按錯可以收回：它還在哪一份清單上就馬上封回去；不在清單上的只是忘掉，不會因此被封。"""
    c = client(sec)
    sec.fw.s["feeds"] = {"ipsum": {"ips": ["45.9.9.9"], "at": 1}}
    d = c.post("/api/routerfw/allow", json={"ip": "45.9.9.9"}).json()
    assert d["ai_allow"] == ["45.9.9.9"] and "del hc_block 45.9.9.9" in sec.cmds[-1][0]
    assert sec.blocked_fn()("45.9.9.9") is None
    d = c.post("/api/routerfw/allow", json={"ip": "45.9.9.9", "on": False}).json()
    assert d["ai_allow"] == [] and "add hc_block 45.9.9.9" in sec.cmds[-1][0]
    assert sec.blocked_fn()("45.9.9.9")
    c.post("/api/routerfw/allow", json={"ip": "45.8.8.8"})
    n = len(sec.cmds)
    assert c.post("/api/routerfw/allow", json={"ip": "45.8.8.8", "on": False}).json()["ai_allow"] == [] and len(sec.cmds) == n
    assert c.post("/api/routerfw/allow", json={"ip": "45.7.7.7", "on": False}).status_code == 200 and len(sec.cmds) == n  # 沒說過「不要封」的：收回什麼都不做


def test_hits_say_which_device_and_why(sec):
    """擋下的連線每一筆都講是家裡哪一台、為什麼被擋；在你自己封鎖的那一段裡的要標出來（按「不要封」對它沒有用）。"""
    from plughub.routerfw import FEEDS

    now = time.time()
    sec.ctx["ips"] = {"10.0.2.119": "廚燈"}
    sec.fw.s["manual"] = {"43.224.224.0/22": {"t": 1, "why": "x"}, "45.6.6.6": {"t": 1, "why": "x"}}
    sec.fw.s["feeds"] = {"ipsum": {"ips": ["45.9.9.9"], "at": 1}}
    sec.fw.s["hits"] = [{"t": now - 30, "what": "out", "src": "10.0.2.119", "dst": "43.224.225.7", "port": 443, "proto": "TCP"},
                        {"t": now - 20, "what": "out", "src": "10.0.2.50", "dst": "45.9.9.9", "port": 80, "proto": "TCP"},
                        {"t": now - 10, "what": "jet", "src": "10.0.2.88", "dst": "10.0.2.1", "port": 22, "proto": "TCP"}]
    jet, feed, mine = sec.fw_status()["hits"]
    assert mine["name"] == "廚燈" and mine["manual"] == "43.224.224.0/22" and mine["why"] == "你自己封鎖的網段"
    assert feed["name"] == "10.0.2.50" and feed["manual"] is None and feed["why"] == FEEDS["ipsum"][1]
    assert jet["why"] is None and jet["manual"] is None  # 不是封鎖清單擋的
    assert sec.fw.which("45.6.6.6") == "你自己封鎖的" and sec.fw.manual_of("45.6.6.6") == "45.6.6.6" and sec.fw.manual_of("x") is None


def test_push_needs_family_list(sec, monkeypatch):
    monkeypatch.setattr(sec.fw, "fetch", lambda now: None)
    asyncio.run(sec.fw_push())
    assert sec.fw.s["n_attack"] == 1 and b"45.61.187.99" in sec.cmds[-1][1]
    n = len(sec.cmds)
    sec.bridge.ctx_at, sec.app.up = 0, False
    asyncio.run(sec.fw_push())  # 從來沒問到家人用過哪些 IP：不能推，會把家人擋在外面
    assert len(sec.cmds) == n and "家人" in sec.fw.s["error"]


def test_block_counts_are_read_all_day_not_only_after_push(sec, monkeypatch):
    """擋下幾次：每 10 分鐘讀一次、推清單前後各讀一次。以前只在推完（規則剛重建、累計數剛歸零）那一刻讀，畫面永遠是 0。"""
    from plughub import routerfw

    monkeypatch.setattr(sec.fw, "fetch", lambda now: None)
    ok = "".join(f"{c}|ok|\n" for c in routerfw.COUNT_CHAINS)
    line = lambda n: f"HC_IN|{n}|  {n}  99 DROP  all  --  ppp0  *  0.0.0.0/0  0.0.0.0/0  match-set hc_block src\n" + ok  # noqa: E731
    outs: list[str] = []

    async def run_cmd(cmd, timeout=30, data=None):
        sec.cmds.append((cmd, data))
        return outs.pop(0)
    monkeypatch.setattr(sec, "run_cmd", run_cmd)
    now = time.time()
    c = client(sec)
    assert c.get("/api/routerfw").json()["counts"] is None  # 還沒讀過：不是 0
    outs[:] = [line(100)]
    asyncio.run(sec.fw_count(now - 1200))  # 起點
    outs[:] = [line(130)]
    asyncio.run(sec.fw_count(now - 600))
    assert c.get("/api/routerfw").json()["counts"]["block_in"] == 30
    outs[:] = [line(150) + routerfw.COUNT_MARK + "\n" + line(0)]  # 推清單：重建前 150（又多 20），重建後歸零
    asyncio.run(sec.fw_push())
    cmd = sec.cmds[-1][0]
    assert cmd.count("HC_FWD HC_IN") == 2 and cmd.index("HC_FWD HC_IN") < cmd.index(routerfw.COUNT_MARK) < cmd.index("tw.txt")
    assert sec.fw.s["error"] is None and sec.fw.s["count_last"]["block_in"] == 0 and c.get("/api/routerfw").json()["counts"]["block_in"] == 50
    outs[:] = [line(7)]
    asyncio.run(sec.fw_count(now))
    outs[:] = [""]  # 路由器沒回東西：不動
    asyncio.run(sec.fw_count(now))
    outs[:] = ["HC_IN|9|  9  99 DROP  all  --  ppp0  *  0.0.0.0/0  0.0.0.0/0  match-set hc_block src\nHC_IN|ok|\n"]  # 只讀到一條鏈：也不動
    asyncio.run(sec.fw_count(now))
    d = c.get("/api/routerfw").json()
    assert d["counts"] == {"block_in": 57, "block_out": 0, "geo": 0, "jetson": 0} and d["counts_since"] == round(now - 1200)
    got = client(sec, ip="127.0.0.1", token=None).get("/api/bridge/fw", headers={HEADER: KEY}).json()
    assert got["counts"]["block_in"] == 57 and got["counts_hours"] == 0.3
    sec.fw.s["count_at"] = now - 3 * 3600  # 好幾個小時沒讀到路由器：給「不知道」，不是舊的數字
    assert c.get("/api/routerfw").json()["counts"] is None


def test_block_count_read_and_push_do_not_interleave(sec, monkeypatch):
    """每 10 分鐘那次讀數還沒回來，剛好按了「現在更新」：兩邊的結果先後顛倒的話，同一段會被算兩次。一次只能做一個。"""
    from plughub import routerfw

    monkeypatch.setattr(sec.fw, "fetch", lambda now: None)
    ok = "".join(f"{c}|ok|\n" for c in routerfw.COUNT_CHAINS)
    line = lambda n: f"HC_IN|{n}|  {n}  99 DROP  all  --  ppp0  *  0.0.0.0/0  0.0.0.0/0  match-set hc_block src\n" + ok  # noqa: E731
    now = time.time()
    routerfw.count_add(sec.fw.s, {"block_in": 100}, now - 600)
    order: list[str] = []

    async def scenario():
        gate = asyncio.Event()

        async def run_cmd(cmd, timeout=30, data=None):
            if data is None:
                order.append("read>")
                await gate.wait()
                order.append("read<")
                return line(130)
            order.append("push")
            return line(150) + routerfw.COUNT_MARK + "\n" + line(0)
        monkeypatch.setattr(sec, "run_cmd", run_cmd)
        a = asyncio.create_task(sec.fw_count(now))
        await asyncio.sleep(0.01)
        b = asyncio.create_task(sec.fw_push())
        await asyncio.sleep(0.3)
        assert order == ["read>"]  # 推清單在等，沒有插進來
        gate.set()
        await asyncio.gather(a, b)
    asyncio.run(scenario())
    assert order == ["read>", "read<", "push"] and sec.fw.s["error"] is None
    assert routerfw.count_sum(sec.fw.s, time.time())["block_in"] == 50  # 100→130→150：一共多 50，不是 180


def test_outbound_hit_notifies_device(sec, monkeypatch):
    now = time.mktime((2026, 12, 21, 12, 0, 0, 0, 0, -1))
    ln = "Dec 21 {} kernel: {} IN=br0 OUT=ppp0 MAC=60:cf:84:41:27:d0:{}:08:00 SRC={} DST=6.6.6.6 LEN=60 PROTO={} SPT=1 DPT={} W"
    log: list[str] = []

    async def run_cmd(cmd, timeout=30, data=None):
        return "\n".join(log)
    monkeypatch.setattr(sec, "run_cmd", run_cmd)
    asyncio.run(sec.fw_watch_once(now - 60))
    assert not sec.app.sent()
    log += [ln.format("11:59:30", "HC_OUT", "b0:4f:13:d5:04:97", "10.0.2.50", "TCP", 443), ln.format("11:59:31", "HC_JET", "3c:6d:66:1e:b0:55", "10.0.2.60", "UDP", 123)]
    asyncio.run(sec.fw_watch_once(now))
    s = sec.app.sent()
    assert len(s) == 1 and s[0]["title"] == "家裡有裝置想連壞位址：ERIC 筆電" and s[0]["level"] == "high" and "6.6.6.6" in s[0]["text"]  # 對時被擋不通知


# ---- 攻擊情報 ----

def test_intel_api_and_abuse_key(sec, monkeypatch, tmp_path):
    c = client(sec)
    d = c.get("/api/intel?days=7").json()
    assert d["days"] == 7 and "who" in d["stats"] and d["abuse_on"] is False
    assert c.get("/api/intel/map").json()["points"] == []

    def bad(*a):
        raise RuntimeError("401")
    monkeypatch.setattr(sv.intelmod, "_abuse_get", bad)
    assert c.put("/api/intel/abuseipdb", json={"key": "nope"}).status_code == 400
    monkeypatch.setattr(sv.intelmod, "_abuse_get", lambda *a: {"data": {}})
    assert c.put("/api/intel/abuseipdb", json={"key": "good"}).json()["abuse_on"] is True
    assert (tmp_path / "data" / "secrets.json").stat().st_mode & 0o077 == 0
    assert c.put("/api/intel/abuseipdb", json={"key": ""}).json()["abuse_on"] is False


def test_analyze_notifies_only_home_and_retries(sec, monkeypatch):
    item = {"key": "p:/asus/cgi", "what": "網址", "svc": "http", "path": "/asus/cgi", "n": 2, "ips": 1}
    monkeypatch.setattr(sec.intel, "novel", lambda since: [item])
    sec.app.claude = {"summary": "有人試 ASUS", "items": [{"key": "p:/asus/cgi", "meaning": "ASUS 漏洞", "severity": "home"}], "notify": True, "notify_text": "確認韌體"}
    sec.app.up = False
    with pytest.raises(BridgeError):
        asyncio.run(sec.analyze(1000.0))
    assert not sec.intel.s.get("ai_at")  # 沒問成：這批下次還會再問，不會漏掉
    sec.app.up = True
    rec = asyncio.run(sec.analyze(2000.0))
    assert rec["items"][0]["severity"] == "home" and "確認韌體" in sec.app.sent()[0]["text"] and "p:/asus/cgi" in sec.intel.s["ai_seen"]
    monkeypatch.setattr(sec.intel, "novel", lambda since: [])
    n = len(sec.app.calls)
    assert asyncio.run(sec.analyze(3000.0)) is None and len(sec.app.calls) == n


def test_weekly_report_small_enough(sec):
    sec.app.claude = {"headline": "平常", "points": ["a"], "advice": "不用", "twcert": ""}
    rep = asyncio.run(sec.report(time.time()))
    assert rep["headline"] == "平常" and sec.intel.s["reports"][-1] == rep
    body = next(b for _m, p, b in sec.app.calls if p == "claude")
    assert body["what"] == "weekly" and "notable" in json.loads(body["data"])["who"]


def test_overview_says_what_is_wrong(sec):
    o = client(sec).get("/api/overview").json()
    assert {p["key"]: p["ok"] for p in o["parts"]} == {"decoy": False, "inside": False, "knock": False, "fw": False, "vault": False, "app": True} and o["who"]["agent"] == 0


def test_tick_one_failure_does_not_stop_others(sec, monkeypatch):
    done = []

    async def boom(now):
        raise RuntimeError("路由器沒有回應")
    monkeypatch.setattr(sec, "fw_watch_once", boom)
    monkeypatch.setattr(sec, "fw_push", lambda: done.append("fw"))
    monkeypatch.setattr(sec.intel, "ingest_decoy", lambda: done.append("decoy"))
    monkeypatch.setattr(sec, "analyze", lambda now: done.append("ai"))
    at: dict = {}
    asyncio.run(sec.tick(time.time(), at))
    assert set(done) == {"fw", "decoy", "ai"}
    done.clear()
    asyncio.run(sec.tick(time.time() + 5, at))
    assert not done  # 時間還沒到


# ---- 家庭中控那邊 ----

def test_export_then_import_once(mod, tmp_path):
    from plughub.intel import Intel

    d = mod.DATA_DIR
    it = Intel(d)
    it.add_knocks([("9.9.9.9", "tcp", 22, 3)], time.time())
    (d / "routerfw.json").write_text(json.dumps({"manual": {"43.224.224.0/22": {"t": 1, "why": "x"}}, "pushed_at": 5}))
    (d / "secrets.json").write_text(json.dumps({"anthropic_api_key": "SECRET", "abuseipdb_key": "ab"}))
    assert mod.sec.export(d) and not mod.sec.export(d)
    assert "SECRET" not in (mod.sec.dir / "import" / "secrets.json").read_text()
    new = tmp_path / "secdata"
    new.mkdir()
    assert import_old(new, mod.sec.dir, wait=0)
    assert Intel(new).status()["knock_rows"] == 1 and "43.224.224.0/22" in (new / "routerfw.json").read_text()
    assert not import_old(new, mod.sec.dir, wait=0)  # 有自己的資料了：不會被舊的蓋掉
    empty = tmp_path / "e"
    empty.mkdir()
    assert not import_old(empty, tmp_path / "nothing", wait=0)


def test_app_bridge_endpoints(mod, monkeypatch):
    h = {HEADER: mod.sec.key}
    local = mk(mod, ("127.0.0.1", 1))
    home, token, _dev = paired(mod, HOME)
    for c, hd in ((local, {}), (local, {HEADER: "x"}), (home, h)):  # 金鑰不對、不是本機：都不行
        for m, p in (("GET", "context"), ("GET", "cert"), ("POST", "check"), ("POST", "notify"), ("POST", "claude"), ("POST", "unblocked")):
            assert c.request(m, f"/api/bridge/{p}", json={} if m == "POST" else None, headers=hd).status_code == 403, p
    assert mk(mod, OUT).get("/api/bridge/context", headers=h).status_code in (401, 403)
    ctx = local.get("/api/bridge/context", headers=h).json()
    assert {"family", "attack", "mine", "home", "macs", "ips", "router", "names"} <= set(ctx) and "password" not in json.dumps(ctx).lower()
    ask = lambda ip, t: local.post("/api/bridge/check", json={"ip": ip, "token": t}, headers=h).json()["ok"]  # noqa: E731
    assert ask(HOME[0], token) and not ask(HOME[0], "bad") and not ask(HOME[0], None) and not ask(OUT[0], token) and not ask("", token)
    assert local.post("/api/bridge/notify", json={"title": "T", "text": "x"}, headers=h).json()["ok"] and "T" in mod.sent


def test_old_page_goes_through(mod, monkeypatch):
    home, _t, _d = paired(mod, HOME)
    assert home.get("/api/intel?days=7").status_code == 503  # 資安中心沒在跑：說清楚，不會壞掉
    seen = []

    def call(method, path, body=None, timeout=30):
        seen.append((method, path, body))
        return 400, b'{"detail":"x"}'
    monkeypatch.setattr(mod.sec, "call", call)
    r = home.post("/api/routerfw/block", json={"net": "1"})
    assert r.status_code == 400 and r.json()["detail"] == "x" and seen[0][:2] == ("POST", "/api/routerfw/block")
    home.get("/api/intel/map?days=30")
    assert seen[-1][:2] == ("GET", "/api/intel/map?days=30")
    n = len(seen)
    out = mk(mod, OUT)
    assert out.get("/api/intel").status_code in (401, 403) and out.post("/api/routerfw/push").status_code in (401, 403) and len(seen) == n


def test_real_attack_asks_sechub(mod, monkeypatch):
    got = []
    monkeypatch.setattr(mod.sec, "json", lambda m, p, b=None, timeout=30: got.append((p, b)) or {"block": {"ip": b["ip"], "days": 30}})
    f = {"kind": "trap", "src": "45.61.187.99", "title": "攻擊"}
    assert asyncio.run(mod._ai_real(f))["days"] == 30 and got[0][1]["ip"] == "45.61.187.99"
    assert asyncio.run(mod._ai_real({**f, "src": "10.0.2.5"})) is None and len(got) == 1

    def down(*a, **k):
        raise mod.secbridgemod.SecDown("x")
    monkeypatch.setattr(mod.sec, "json", down)
    assert asyncio.run(mod._ai_real(f)) is None  # 沒封到就不能說封了


def test_backup_includes_sechub(tmp_path, monkeypatch):
    import sqlite3
    import tarfile

    from plughub import backup

    d, s = tmp_path / "data", tmp_path / "sec"
    d.mkdir(), s.mkdir()
    (d / "store.json").write_text("{}")
    sqlite3.connect(s / "intel.db").close()
    (s / "intel.db").write_bytes(b"") if not (s / "intel.db").exists() else None
    (s / "routerfw.json").write_text("{}")
    monkeypatch.setenv("PLUGHUB_SECDATA", str(s))
    f = backup.make_backup(d, tmp_path / "out")
    assert {"secdata/intel.db", "secdata/routerfw.json"} <= set(tarfile.open(f).getnames())
    backup.verify(f)


def test_open_is_instant_stats_are_kept_and_warmed(sec, monkeypatch):
    """2026-12-28：打開畫面要等一到三秒。統計算一次留著，背景每分鐘把快過期的重算，打開的人拿現成的。"""
    calls = []
    real = sec.intel.stats
    monkeypatch.setattr(sec.intel, "stats", lambda *a, **k: calls.append(a[0]) or real(*a, **k))
    sec.keep = 300
    a = sec.stats(1)
    assert sec.stats(1) is a and len(calls) == 1  # 第二次是現成的
    sec.stats(7, now=time.time())
    assert len(calls) == 2 and 7 not in sec._stats  # 指定時間的（週報）不留、也不拿留著的
    now = time.time()
    sec.warm(now)  # 剛算的 24 小時不用重算；7 天、30 天的還沒有，補上
    assert len(calls) == 4 and 7 in sec._stats and 30 in sec._stats and 30 in sec._ans
    sec.warm(now + 250)  # 再 60 秒就會過期：先重算（30 天的留半小時，不用）
    assert len(calls) == 6 and sec.stats(1) is not a
