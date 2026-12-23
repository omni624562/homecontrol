"""資安中心：電腦自己回報（簽名、比對）、每月演習、小課。"""
from __future__ import annotations

import asyncio
import importlib.util
import json
import re
import time
from types import SimpleNamespace

import pytest

pytest.importorskip("fastapi")

from sechub import drill as dr  # noqa: E402
from sechub.inside import Inside  # noqa: E402
from sechub.machines import Machines, sign  # noqa: E402
from tests.test_passkey import mod  # noqa: E402,F401
from tests.test_sechub import client, sec  # noqa: E402,F401

T = 1_800_000_000.0
BASE = {"ports": ["tcp 22"], "users": ["root", "nan"], "admins": ["nan（sudo）"], "keys": ["SHA256:a pi"], "auto": ["ssh.service"], "containers": ["vision"], "logins": ["nan 10.0.2.77"],
        "miners": [], "busy": [["root", "python3", 107.0]], "updates": {"pending": 0, "security": 0, "reboot": False}}


def put(m, i, secret, facts, now=T):
    nonce = "ab" * 16
    h = m.hello(i, nonce, now)
    assert h["proof"] == sign(secret, "hello", nonce)
    body = json.dumps(facts, ensure_ascii=False)
    return m.report(i, h["once"], sign(secret, "report", h["once"], body), body, now)


@pytest.fixture
def jet(tmp_path):
    m = Machines(tmp_path)
    got = m.add("Jetson", "linux", ["https://10.0.2.77:8444"], T)
    secret = m.s["m"][got["id"]]["secret"]
    assert put(m, got["id"], secret, BASE) == ("Jetson", [])  # 第一次＝平常的樣子
    return m, got["id"], secret


def test_script_is_filled_and_private(tmp_path):
    m = Machines(tmp_path)
    for os_, name in (("linux", "a"), ("windows", "b")):
        g = m.add(name, os_, ["https://10.0.2.77:8444"], T)
        assert "@ID@" not in g["text"] and "@SECRET@" not in g["text"] and "@URL@" not in g["text"] and m.s["m"][g["id"]]["secret"] in g["text"]
        assert g["text"].startswith("﻿") == (os_ == "windows")
    assert "secret" not in json.dumps(m.status(T))
    assert (tmp_path / "machines.json").stat().st_mode & 0o077 == 0
    for bad in (("a", "linux"), ("", "linux"), ("c", "mac")):
        with pytest.raises(ValueError):
            m.add(*bad, [], T)


def test_only_signed_once(jet):
    m, i, secret = jet
    body = json.dumps(BASE)
    once = m.hello(i, "ab" * 16, T)["once"]
    assert m.report(i, once, "0" * 64, body, T) is None
    good = sign(secret, "report", once, body)
    assert m.report(i, once, good, body + " ", T) is None  # 內容被改
    assert m.report(i, once, good, body, T + 999) is None  # 放太久
    once = m.hello(i, "ab" * 16, T)["once"]
    good = sign(secret, "report", once, body)
    assert m.report(i, once, good, body, T) is not None
    assert m.report(i, once, good, body, T) is None  # 重送
    assert m.hello("nobody", "ab" * 16, T) is None and m.hello(i, "x|y", T) is None


def test_one_machine_cannot_use_anothers_number(jet):
    m, i, _ = jet
    g = m.add("別台", "linux", [], T)
    s2 = m.s["m"][g["id"]]["secret"]
    once = m.hello(i, "ab" * 16, T)["once"]
    assert m.report(g["id"], once, sign(s2, "report", once, "{}"), "{}", T) is None
    for _ in range(50):
        m.hello(g["id"], "ab" * 16, T)
    assert once in m.once or len(m.once) <= 10


def test_new_things_are_events_once(jet):
    m, i, secret = jet
    f = {**BASE, "keys": [*BASE["keys"], "SHA256:evil x"], "ports": ["tcp 22", "tcp 4444"], "logins": [*BASE["logins"], "nan 45.61.187.99"]}
    _, ev = put(m, i, secret, f)
    assert {(e["what"], e["level"]) for e in ev} == {("keys", "high"), ("ports", "mid"), ("logins", "high")}
    assert put(m, i, secret, f)[1] == [] and put(m, i, secret, BASE)[1] == [] and put(m, i, secret, f)[1] == []
    assert put(m, i, secret, {**BASE, "keys": None, "ports": "x"})[1] == []  # 沒讀到不算變了
    assert put(m, i, secret, BASE)[1] == []


def test_miner_and_busy(jet):
    m, i, secret = jet
    assert [e["level"] for e in put(m, i, secret, {**BASE, "miners": ["xmrig"]})[1]] == ["high"]
    assert put(m, i, secret, {**BASE, "miners": ["xmrig"]})[1] == []
    f = {**BASE, "busy": [*BASE["busy"], ["nan", "kworkerd", 390.0]]}
    later = T + 2 * 86400
    got = [put(m, i, secret, f, later + n)[1] for n in range(4)]
    assert [len(g) for g in got] == [0, 0, 1, 0] and "kworkerd" in got[2][0]["text"]


def test_silent_then_back(jet):
    m, i, secret = jet
    assert m.silent(T + 600) == []
    assert len(m.silent(T + 7200)) == 1 and m.silent(T + 7300) == [] and m.status(T + 7300)[0]["late"]
    put(m, i, secret, BASE, T + 7400)
    assert not any(m.is_open(e) for e in m.status(T + 7400)[0]["events"])


def test_security_updates_wait_a_week(jet):
    m, i, secret = jet
    f = {**BASE, "updates": {"pending": 5, "security": 3}}
    assert put(m, i, secret, f)[1] == [] and [e["what"] for e in put(m, i, secret, f, T + 8 * 86400)[1]] == ["secup"]
    put(m, i, secret, BASE, T + 8 * 86400 + 1)
    assert put(m, i, secret, f, T + 9 * 86400)[1] == []  # 裝好又有新的：重新算


def test_windows(tmp_path):
    m = Machines(tmp_path)
    i = m.add("筆電", "windows", [], T)["id"]
    s = m.s["m"][i]["secret"]
    ok = {"av": {"on": True, "name": "Defender", "age": 0}, "fw": {"off": []}, "rdp": False, "updates": {"last": T - 86400}, "auto": ["run:a"], "ports": ["tcp 445"], "admins": ["PC\\E"], "threats": [["old", "Old"]]}
    put(m, i, s, ok)
    bad = {**ok, "av": {"on": False}, "fw": {"off": ["Public"]}, "auto": ["run:a", "run:b"], "admins": ["PC\\E", "PC\\X"], "threats": [["1", "Trojan:Win32/X"]]}
    ev = {e["what"]: e["level"] for e in put(m, i, s, bad)[1]}
    assert ev == {"av_off": "high", "fw_off": "high", "auto": "low", "admins": "high", "threat": "high"}
    assert put(m, i, s, bad)[1] == []
    put(m, i, s, {**bad, "av": None, "fw": None})  # 沒讀到：不能當成好了
    assert sum(m.is_open(e) for e in m.status(T)[0]["events"]) >= 4
    put(m, i, s, ok)
    assert {e["what"] for e in m.status(T)[0]["events"] if e.get("gone")} == {"av_off", "fw_off"}
    assert [e["what"] for e in put(m, i, s, ok, T + 60 * 86400)[1]] == ["updates"]
    assert m.silent(T + 90 * 86400) == []  # 電腦會睡覺


def test_junk_is_cut(jet):
    m, i, secret = jet
    put(m, i, secret, {"ver": "x" * 9999 + "\n", "ports": ["tcp 1"] * 9999, "deep": [[[[[1]]]]], "logins": [{"a": 1}, 5]})
    assert len(json.dumps(m.s)) < 60000
    assert put(m, i, secret, ["not a dict"]) is None


def test_api(sec):  # noqa: F811
    assert client(sec, token=None).get("/api/machines").status_code == 401
    assert client(sec, token=None).post("/api/machines/add", json={"name": "x", "os": "linux"}).status_code == 401
    c = client(sec)
    g = c.post("/api/machines/add", json={"name": "Jetson", "os": "linux"}).json()
    assert "https://10.0.2.77:8444" in g["text"]
    secret = sec.machines.s["m"][g["id"]]["secret"]
    a = client(sec, token=None, origin=False)  # 沒有通行證、不是瀏覽器

    def send(facts, who=a):
        h = who.post("/api/agent/hello", json={"id": g["id"], "nonce": "cd" * 16})
        if h.status_code != 200:
            return h.status_code
        body = json.dumps(facts)
        return who.post("/api/agent/report", json={"id": g["id"], "once": h.json()["once"], "sig": sign(secret, "report", h.json()["once"], body), "body": body}).status_code
    assert send(BASE) == 200 and send({**BASE, "keys": ["SHA256:evil"]}) == 200
    assert send(BASE, client(sec, ip="8.8.8.8", token=None, origin=False)) == 403
    assert a.post("/api/agent/hello", json={"id": "zz", "nonce": "cd" * 16}).status_code == 401
    assert a.post("/api/agent/report", content=b"x" * 500_000).status_code == 413
    assert a.get("/api/agent/hello").status_code == 401 and a.post("/api/agent/other", json={}).status_code == 403
    assert any("SHA256:evil" in json.dumps(n) and n["level"] == "urgent" for n in sec.app.sent())
    m = c.get("/api/machines").json()["machines"][0]
    assert "secret" not in m
    e = m["events"][0]
    assert c.post("/api/machines/ok", json={"id": m["id"], "event": e["id"]}).json()["machines"][0]["events"][0]["ok"]
    assert "Jetson" in c.get("/api/overview").text
    assert c.post("/api/machines/remove", json={"id": m["id"]}).json()["machines"] == [] and send(BASE) == 401


def test_story_close_closes_machine_event(sec, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sec.bridge, "raw", lambda *a, **k: (200, b"{}"))
    now = time.time()
    i = sec.machines.add("Jetson", "linux", [], now)["id"]
    s = sec.machines.s["m"][i]["secret"]
    put(sec.machines, i, s, BASE, now)
    sec.machine_events(*put(sec.machines, i, s, {**BASE, "ports": ["tcp 4444"]}, now))
    c = client(sec)
    m = next(m for m in c.get("/api/stories").json()["stories"] if m["who"] == "Jetson")
    assert m["open"] and "4444" in m["title"]
    c.post("/api/stories/close", json={"key": m["key"], "on": True})
    assert not any(Machines.is_open(e) for e in c.get("/api/machines").json()["machines"][0]["events"])


def test_agent_talks_to_server(sec, monkeypatch, tmp_path):  # noqa: F811
    """真的跑一次 Linux 的回報程式；對面不知道密碼就不送。"""
    g = client(sec).post("/api/machines/add", json={"name": "J", "os": "linux"}).json()
    p = tmp_path / "homesec.py"
    p.write_text(g["text"])
    spec = importlib.util.spec_from_file_location("homesec_t", p)
    a = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(a)
    c = client(sec, token=None, origin=False)
    monkeypatch.setattr(a, "collect", lambda: BASE)
    sent = []
    monkeypatch.setattr(a, "post", lambda url, d: sent.append(url) or c.post(re.sub(r"^https://[^/]+", "", url), json=d).json())
    a.send()
    assert sec.machines.status(time.time())[0]["at"]
    sent.clear()
    monkeypatch.setattr(a, "post", lambda url, d: sent.append(url) or {"proof": "0" * 64, "once": "x"})
    with pytest.raises(SystemExit):
        a.send()
    assert not any("report" in u for u in sent)


# ---- 演習 ----

def test_due():
    at = lambda *a: time.mktime((*a, 0, 0, 0, 0, -1))  # noqa: E731
    assert not dr.due(None, at(2027, 1, 1, 19)) and dr.due(None, at(2027, 1, 1, 20)) and not dr.due(None, at(2027, 1, 2, 12)) and not dr.due(at(2026, 12, 1, 20), at(2027, 1, 2, 3))
    assert not dr.due(at(2027, 1, 1, 20), at(2027, 1, 20, 12)) and dr.due(at(2026, 12, 23, 15), at(2027, 1, 5, 12))


def test_drill_touch_is_not_an_event(tmp_path):
    ins = Inside(tmp_path, tmp_path)
    now = time.time()
    ins.s["since"] = now - 9 * 86400
    ins.drill = {"ip": "10.0.2.1", "until": now + 30, "hit": 0}
    row = lambda ip, kind="touch": json.dumps({"t": now, "ip": ip, "port": 80, "kind": kind}) + "\n"  # noqa: E731
    (tmp_path / "events.jsonl").write_text(row("10.0.2.1"))
    assert ins.poll(now, lambda e: "x") == ([], []) and ins.drill["hit"] == 1 and not ins.s["events"]
    with open(tmp_path / "events.jsonl", "a") as f:
        f.write(row("10.0.2.9") + row("10.0.2.1", "login"))
    new, notes = ins.poll(now, lambda e: e["ip"])
    assert {e["ip"] for e in new} == {"10.0.2.9", "10.0.2.1"} and notes  # 別台、想登入的照樣算


def test_drill_reports_each_part(sec, monkeypatch):  # noqa: F811
    d = sec.drill

    async def good(core):
        return True, "好"

    async def boom(core):
        raise RuntimeError("壞了")
    for k in ("_lure", "_decoy", "_router", "_link", "_vault"):
        monkeypatch.setattr(d, k, good)
    monkeypatch.setattr(d, "_decoy", boom)
    c = client(sec)
    r = c.post("/api/drill/run").json()["runs"][0]
    ok = {x["key"]: x["ok"] for x in r["rows"]}
    assert ok["decoy"] is False and ok["lure"] and ok["machines"] is None and ok["notify"] and not d.busy
    titles = [n["title"] for n in sec.app.sent()]
    assert "演習：這是測試通知" in titles and "演習有沒過的" in titles
    assert c.post("/api/drill/seen", json={"t": r["t"], "ok": True}).json()["runs"][0]["seen"] is True
    assert c.post("/api/drill/seen", json={"t": 1, "ok": True}).status_code == 404
    assert "phish" in c.post("/api/drill/lesson", json={"id": "phish"}).json()["lessons"]


def test_router_drill_needs_rule_and_list(sec):  # noqa: F811
    out = ["-A HC_FWD -i ppp0 -m set --match-set hc_block src -j DROP\nNumber of entries: 43759"]

    async def run(cmd, timeout=30, data=None):
        return out[0]
    core = SimpleNamespace(router=True, run_cmd=run)
    go = lambda: asyncio.run(sec.drill._router(core))[0]  # noqa: E731
    assert go() is True
    out[0] = out[0].replace("43759", "0")
    assert go() is False
    out[0] = "Number of entries: 43759"
    assert go() is False


def test_drill_knock_is_not_in_attack_numbers(sec):  # noqa: F811
    f = sec.intel.decoy_file
    f.write_text("".join(json.dumps({"t": time.time(), "ip": ip, "svc": "http", "kind": "request", "path": "/drill-1"}) + "\n" for ip in ("172.18.0.1", "9.9.1.1")))
    assert [e["ip"] for e in sec.intel.ingest_decoy()] == ["9.9.1.1"]  # 外面的人學這個網址也藏不掉


def test_linux_agent_works_from_cron(monkeypatch):
    """排程的環境沒有 XDG_RUNTIME_DIR：要自己補，不然 systemctl --user 讀不到。"""
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("homesec_c", Path(dr.__file__).parent / "agents" / "linux.py")
    a = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(a)
    monkeypatch.delenv("XDG_RUNTIME_DIR", raising=False)
    assert a.run("sh", "-c", "echo $XDG_RUNTIME_DIR").strip().startswith("/run/user/")


def test_knows_its_other_names(tmp_path):
    m = Machines(tmp_path)
    i = m.add("ERIC筆電", "windows", [], T)["id"]
    s = m.s["m"][i]["secret"]
    put(m, i, s, {"admins": ["LAPTOP-NAN\\nan", "x y\\z"], "auto": []})
    devs = [{"name": "NAN LAPTOP"}, {"name": "LAPTOP-NAN"}, {"name": "NAS"}]
    m.came_from(i, "10.0.2.138", devs, {"10.0.2.138": "NAN LAPTOP", "10.0.2.42": "NAS"})
    assert m.alias() == {"NAN LAPTOP": "ERIC筆電", "LAPTOP-NAN": "ERIC筆電"}
    put(m, i, s, {"auto": ["task:ActionCenterDeferralTask-*", "task:SoftLandingX_Task-*"]})
    assert not m.status(T)[0]["events"]
    m.s["m"][i]["facts"] = {}
    m.came_from(i, "10.16.0.9", devs, {})  # VPN：認不出來就留著
    assert "NAN LAPTOP" in m.alias()


def test_rename_keeps_history_together(sec):  # noqa: F811
    c = client(sec)
    i = c.post("/api/machines/add", json={"name": "ERIC筆電", "os": "windows"}).json()["id"]
    c.post("/api/machines/add", json={"name": "Jetson", "os": "linux"})
    s = sec.machines.s["m"][i]["secret"]
    sec.machines.s["m"][i]["aka"] = ["LAPTOP-NAN", "NAN LAPTOP"]
    assert c.post("/api/machines/rename", json={"id": i, "name": "Jetson"}).status_code == 400
    assert c.post("/api/machines/rename", json={"id": i, "name": " "}).status_code == 400
    assert c.post("/api/machines/rename", json={"id": "x", "name": "y"}).status_code == 404
    assert "NAN LAPTOP" in [m["name"] for m in c.post("/api/machines/rename", json={"id": i, "name": "NAN LAPTOP"}).json()["machines"]]
    assert sec.machines.alias() == {"ERIC筆電": "NAN LAPTOP", "LAPTOP-NAN": "NAN LAPTOP"}
    assert put(sec.machines, i, s, BASE, time.time())[0] == "NAN LAPTOP"  # 那台不用重裝
    c.post("/api/machines/rename", json={"id": i, "name": "ERIC筆電"})
    assert sec.machines.alias() == {"NAN LAPTOP": "ERIC筆電", "LAPTOP-NAN": "ERIC筆電"}  # 改回來也不會繞圈
