"""資安中心「事件」：紀錄怎麼串成一件、哪些自動結案、家裡的裝置連到攻擊者。"""
from __future__ import annotations

import json
import time

import pytest

pytest.importorskip("fastapi")

from sechub import story as st  # noqa: E402
from sechub.bridge import HEADER  # noqa: E402
from tests.test_passkey import HOME, mk, mod, paired  # noqa: E402,F401
from tests.test_sechub import client, sec  # noqa: E402,F401

NOW = time.mktime((2026, 12, 23, 15, 0, 0, 0, 0, -1))
BAD, BAD2 = "79.124.49.134", "79.124.49.135"
IPS = "路由器擋下外面對樹莓派的攻擊"


def visitor(first, last, **kw):
    return {"first": first, "last": last, "logins": 0, "shells": 0, "cmds": 0, "relays": 0, "reqs": 0, "mcp": 0, "in": None, **kw}


def ips(ip=BAD, t=NOW - 3600, **kw):
    return {"t": t, "kind": "router", "sev": "mid", "title": IPS, "detail": f"外面的 {ip} 對樹莓派（10.0.2.77）發動 8 次攻擊", **kw}


def src(**kw):
    return {"findings": [], "decoy": {}, "door": {}, "knock": {}, "blocks": [], "inside": [], "links": [], "names": [], **kw}


def day(t):
    return time.strftime("%Y-%m-%d", time.localtime(t))


def test_only_decoy_closes_itself():
    s = src(findings=[ips()], decoy={BAD: visitor(NOW - 3700, NOW - 3500, logins=8, shells=1, **{"in": NOW - 3600})})
    m, = st.build(s, [], NOW)
    assert not m["open"] and "只碰到誘餌" in m["result"] and {x["by"] for x in m["steps"]} == {"誘餌", "安全巡查"}


def test_unexplained_attack_stays_open():
    m, = st.build(src(findings=[ips()]), [], NOW)
    assert m["open"] and m["level"] == "mid"
    assert m["need"] == "look" and "看一下經過就好" in m["result"]  # 沒有進來、也不是打你家有的設備：看一眼就好，不用動手
    old = src(findings=[ips()], decoy={BAD: visitor(NOW - 9 * 86400, NOW - 8 * 86400, logins=9)})  # 誘餌是上星期的事：不算同一次
    assert st.aimed_at_decoy(old["findings"][0], old) is None


def test_knock_shows_what_was_aimed_at():
    f = ips()
    k = lambda ports: {BAD: {"days": {day(f["t"]): ports}, "ports": len(ports), "first": NOW - 5000}}  # noqa: E731
    assert st.aimed_at_decoy(f, src(knock=k({18080}))) == BAD
    assert st.aimed_at_decoy(f, src(knock=k({18080, 9443}))) is None  # 也敲了 App：不能當成只打誘餌
    assert st.aimed_at_decoy(f, src(knock=k({18080}), door={BAD: {}})) is None
    assert st.aimed_at_decoy({**f, "title": "路由器擋下外面對NAS的攻擊"}, src(knock=k({18080}))) is None


def test_same_neighbourhood_is_one_and_far_apart_is_two():
    v = lambda t: visitor(t, t + 60, logins=5, shells=1, cmds=2, **{"in": t})  # noqa: E731
    assert len(st.build(src(decoy={BAD: v(NOW - 9000), BAD2: v(NOW - 5000)}), [], NOW)) == 1
    m, = st.build(src(decoy={BAD: v(NOW - 9000), BAD2: v(NOW - 5000)}), [], NOW)
    assert "2 個 IP" in m["who"]
    m, = st.build(src(findings=[ips(t=NOW - 10 * 86400), ips(t=NOW - 3600)]), [], NOW)  # 同一個來源隔很久又來：還是同一件，看得到前後
    assert len(m["steps"]) == 2


def test_plain_scans_are_left_out():
    s = src(decoy={BAD: visitor(NOW - 100, NOW - 50, logins=500)}, knock={BAD2: {"days": {day(NOW): {22, 23, 80}}, "ports": 3, "first": NOW}})
    assert st.build(s, [], NOW) == []


def test_marks_and_background():
    host = {"t": NOW - 100, "kind": "host", "title": "App 的容器裡有檔案被改了", "detail": "A /x"}
    m, = st.build(src(findings=[host]), [], NOW)
    assert (m["open"], m["level"], m["who"]) == (True, "high", "樹莓派")
    for v in ("drill", "mine", "false"):
        assert not st.build(src(findings=[{**host, "mark": {"v": v}}]), [], NOW)[0]["open"]
    assert st.build(src(findings=[{**host, "bg": True}]), [], NOW) == []


def test_marked_real_stays_todo_until_closed(tmp_path):
    """2027-01-02：按了「不是我，真的有事」，畫面卻寫「不用處理」。真的有事才要處理，處理好了才收起來。"""
    f = {"t": NOW - 100, "kind": "host", "sev": "high", "title": "樹莓派多開了埠", "detail": "udp 1", "mark": {"v": "real", "by": "user"}}
    m, = st.build(src(findings=[f]), [], NOW)
    assert (m["open"], m["level"], m["need"]) == (True, "high", "do") and "要處理" in m["result"] and "你標成真的" in m["title"]
    low, = st.build(src(findings=[{**f, "sev": "low"}]), [], NOW)
    assert low["open"] and low["need"] == "do"
    s = st.Story(tmp_path)
    s.close(m, True, NOW)
    m2, = st.build(src(findings=[f]), s.s["closed"], NOW)
    assert not m2["open"] and m2["need"] == "none"


def test_close_survives_aging_and_reopens_on_news(tmp_path):
    s = st.Story(tmp_path)
    a, b = st._step(NOW - 5000, "路由器", "甲", "mid"), st._step(NOW - 1000, "路由器", "乙", "mid")
    m, = st.build(src(inside=[("插座", a), ("插座", b)]), s.s["closed"], NOW)
    s.close(m, True, NOW)
    s = st.Story(tmp_path)  # 重開
    m2, = st.build(src(inside=[("插座", b)]), s.s["closed"], NOW)  # 舊的那步過期了，代號變了，還是結案的
    assert m2["key"] != m["key"] and not m2["open"] and m2["closed"]
    m3, = st.build(src(inside=[("插座", b), ("插座", st._step(NOW - 10, "路由器", "丙", "mid"))]), s.s["closed"], NOW)
    assert m3["open"]
    s.close(m, False, NOW)
    assert st.build(src(inside=[("插座", a)]), s.s["closed"], NOW)[0]["open"]


def test_link_only_keeps_matches(tmp_path):
    s = st.Story(tmp_path)
    devs = [{"mac": "AA", "name": "ERIC的手機", "ip": "10.0.2.5"}]
    rows = [("tcp", "10.0.2.5", "1.1.1.1", 5000, 443, 1), ("udp", "10.0.2.5", BAD, 5000, 6881, 1), ("tcp", "10.0.2.77", BAD, 12222, 40000, 1), ("tcp", "10.0.2.5", BAD, 5001, 443, 1)]
    pi = {"10.0.2.77"}
    x, = s.link(rows, {BAD: "猜過密碼"}, devs, NOW, pi)
    assert (x["name"], x["ip"], x["port"]) == ("ERIC的手機", BAD, 443)
    assert not s.link(rows, {BAD: "猜過密碼"}, devs, NOW + 600, pi)  # 同一對一星期講一次
    assert "1.1.1.1" not in (tmp_path / "story.json").read_text()
    assert s.link([("tcp", "10.0.2.77", BAD, 50000, 4444, 1)], {BAD: "x"}, devs, NOW, pi)  # 樹莓派自己往外連：要算
    # 別台裝置故意用誘餌的埠號當來源埠：不能因此躲掉（只有樹莓派從那幾個埠出去才是誘餌在回應）
    y, = s.link([("tcp", "10.0.2.9", BAD, 12222, 443, 1)], {BAD: "x"}, devs, NOW, pi)
    assert y["name"] == "10.0.2.9"
    ms = st.build(src(links=s.s["links"], decoy={BAD: visitor(NOW - 100, NOW - 50, logins=9)}), [], NOW)
    assert ms[0]["open"] and ms[0]["level"] == "high" and {m["side"] for m in ms} == {"in", "out"}


@pytest.fixture
def live(sec, monkeypatch):  # noqa: F811
    now = time.time()
    f = [ips(t=round(now - 600))]
    sec.posted = []
    monkeypatch.setattr(sec.bridge, "raw", lambda m, p, b=None, timeout=60: (200, json.dumps({"findings": f, "background": []}).encode()))
    call = sec.bridge.call
    monkeypatch.setattr(sec.bridge, "call", lambda m, p, b=None, timeout=15: sec.posted.append(b) or {"ok": True} if p == "explained" else call(m, p, b, timeout))
    return sec


def test_api_and_close(live):
    c = client(live)
    m, = c.get("/api/stories").json()["stories"]
    assert m["open"]
    ov = c.get("/api/overview").json()
    assert ov["alerts"][0]["tab"] == "story"
    assert c.post("/api/stories/close", json={"key": "out:x:1"}).status_code == 404
    m, = c.post("/api/stories/close", json={"key": m["key"], "on": True}).json()["stories"]
    assert not m["open"] and m["closed"]
    assert client(live, token=None).get("/api/stories").status_code == 401


def test_explain_tells_the_app_once(live):
    now = time.time()
    assert live.explain_decoy(now) == 0
    with live.intel._lock:
        live.intel.db.execute("INSERT INTO knock (day, ip, port) VALUES (?, ?, 18080)", (day(now - 600), BAD))
    later = now + 400  # 整理好的資料會留幾分鐘：過了才看得到新的敲門紀錄
    assert live.explain_decoy(later) == 1 and live.posted[0]["title"] == IPS and "誘餌" in live.posted[0]["text"]


async def _flows(core, text):
    async def run(cmd, timeout=30, data=None):
        return text
    core.run_cmd = run
    await core.habits_flows(time.time())


def test_flow_to_attacker_notifies(live):
    import asyncio
    live.ctx["devs"] = [{"mac": "AA:BB:CC:00:11:22", "name": "客廳平板", "ip": "10.0.2.5", "personal": True}]
    asyncio.run(_flows(live, "tcp 10.0.2.5 45.61.187.99 5000 443 10\ntcp 10.0.2.5 1.1.1.1 5000 443 10\n"))
    n = [b for b in live.app.sent() if "攻擊過你家" in json.dumps(b, ensure_ascii=False)]
    assert len(n) == 1 and "客廳平板" in json.dumps(n[0], ensure_ascii=False)
    assert any(m["open"] and m["who"] == "客廳平板" for m in live.stories(fresh=True))


def test_app_accepts_explanation_only_from_bridge(mod):  # noqa: F811
    c, h = mk(mod, ("127.0.0.1", 1)), {HEADER: mod.sec.key}
    f = ips(t=123)
    mine = {**ips(t=124), "mark": {"v": "real", "by": "user"}}
    host = {"t": 125, "kind": "host", "title": "x", "detail": "y"}
    mod.hub.secwatch.s["findings"] = [f, mine, host]
    ask = lambda x, **kw: c.post("/api/bridge/explained", json={"t": x["t"], "title": x["title"], "text": "打的是誘餌"}, **kw)  # noqa: E731
    assert ask(f).status_code in (401, 403) and not f.get("bg")
    assert paired(mod, HOME)[0].post("/api/bridge/explained", json={"t": 123, "title": IPS}).status_code == 403
    assert ask(f, headers=h).json()["ok"] and f["bg"] and "打的是誘餌" in f["detail"]
    assert not ask(mine, headers=h).json()["ok"] and not ask(host, headers=h).json()["ok"]  # 家人標過的、主機被改的：不能被蓋掉


def test_own_mounts_are_not_tampering():
    from plughub import secwatch
    base = {"container": []}
    d = json.dumps(secwatch.host_diff(base, {"container": ["A /bridge", "A /secdata"]}, set()), ensure_ascii=False)
    assert "容器" not in d
    assert "容器" in json.dumps(secwatch.host_diff(base, {"container": ["A /bridge/evil.sh"]}, set()), ensure_ascii=False)


def test_overview_is_quiet_after_closing(live):
    now = time.time()
    live.habits.s["events"] = [{"id": "a", "t": round(now - 100), "what": "site", "names": ["NAS"], "macs": ["x"], "site": "ntp.org"}]
    c = client(live)
    al = c.get("/api/overview").json()["alerts"]
    assert al and all(a["need"] in ("do", "look") for a in al)  # 每一則都標三級說法的其中一級
    assert [a["need"] for a in al] == sorted((a["need"] for a in al), key=lambda n: n != "do")  # 要處理的排前面
    for m in c.get("/api/stories").json()["stories"]:
        if m["open"]:
            c.post("/api/stories/close", json={"key": m["key"], "on": True})
    assert not [a for a in c.get("/api/overview").json()["alerts"] if a["tab"] in ("inside", "story")]


def test_same_machine_two_names():
    f = {"t": NOW - 5000, "kind": "ports", "sev": "mid", "title": "NAN LAPTOP 多開了埠", "detail": "x"}
    s = src(findings=[f], names=["NAN LAPTOP"], alias={"NAN LAPTOP": "ERIC筆電"}, inside=[("ERIC筆電", st._step(NOW - 100, "電腦回報", "多了", "mid"))])
    m, = st.build(s, [], NOW)
    assert m["who"] == "ERIC筆電" and [x["text"] for x in m["steps"]] == ["ERIC筆電 多開了埠", "多了"]
    assert m["steps"][0]["ref"]["title"] == "NAN LAPTOP 多開了埠"  # 回去標的時候要用原本的
    assert not st.build(s, [["in:NAN LAPTOP", NOW - 5000, NOW - 100]], NOW)[0]["open"]


def test_closing_clears_the_devices_page_too(live):
    """在「事件」結案：機器的習慣那一筆也記成正常（家庭中控的名字和回報的名字不一樣也認得）。"""
    now = time.time()
    live.habits.s["events"] = [{"id": "a", "t": round(now - 100), "what": "site", "names": ["nvidia jetson"], "macs": ["x"], "site": "github.com"},
                               {"id": "b", "t": round(now - 100), "what": "site", "names": ["別台"], "macs": ["y"], "site": "x.example"}]
    live.machines.alias = lambda: {"nvidia jetson": "Jetson"}
    c = client(live)
    m = next(m for m in c.get("/api/stories").json()["stories"] if m["who"] == "Jetson")
    assert m["open"]
    c.post("/api/stories/close", json={"key": m["key"], "on": True})
    assert [e.get("ok") for e in live.habits.s["events"]] == [True, None]
