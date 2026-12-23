"""資安中心：電腦的健檢。"""
from __future__ import annotations

import json
import socket

import pytest

pytest.importorskip("fastapi")

from sechub import checkup as ck  # noqa: E402
from sechub.machines import Machines  # noqa: E402
from tests.test_passkey import mod  # noqa: E402,F401
from tests.test_sechub import client, sec  # noqa: E402,F401
from tests.test_sechub_machines import BASE, T, put  # noqa: E402

PC = {"ports": ["tcp 135", "tcp 445", "tcp 5985", "tcp 3389"], "rdp": False, "users": ["may", "nan"], "admins": ["PC\\Administrator", "PC\\may", "PC\\nan"],
      "auto": ["service:TeamViewer", "run:LINE"], "av": {"on": True}, "fw": {"off": []}}
ids = lambda items: [x["id"] for x in items]  # noqa: E731


def test_windows_rules():
    assert ids(ck.look("windows", PC, None)) == ["winrm", "remote", "admins", "smb"]
    assert ids(ck.look("windows", PC, {135: True, 445: False, 5985: False, 3389: False})) == ["remote", "admins"]  # 防火牆擋住的不提
    assert "rdp" in ids(ck.look("windows", {**PC, "rdp": True}, {3389: True})) and "rdp" not in ids(ck.look("windows", {**PC, "rdp": True}, {3389: False}))
    assert ck.look("windows", {"ports": None, "auto": None}, None) == []


def test_linux_rules():
    f = {**BASE, "ports": ["tcp 22", "tcp 5901", "tcp 8001", "tcp 2375"], "users": ["root", "nan", "old"], "admins": ["nan（sudo）", "nan（docker）", "old（docker）"]}
    got = ck.look("linux", f, None)
    assert ids(got) == ["docker", "vnc", "users", "dockergrp", "other"] and "8001" in got[-1]["title"]


def test_commands_never_carry_reported_text():
    evil = "x; rm -rf /"
    f = {"ports": ["tcp 22"], "users": ["root", "nan", evil], "admins": [f"{evil}（docker）"], "auto": [f"service:TeamViewer {evil}"]}
    for os_ in ("linux", "windows"):
        assert not any(evil in (x["cmd"] or "") + x["how"] for x in ck.look(os_, f, None))
    assert ck.ports({"ports": ["tcp 99999", "tcp 1;x", 5, "udp 5"]}) == set()


def test_probe_real_sockets(monkeypatch):
    s = socket.create_server(("127.0.0.1", 0))
    up = s.getsockname()[1]
    t = socket.create_server(("127.0.0.1", 0))
    down = t.getsockname()[1]
    t.close()
    assert ck.probe("127.0.0.1", {up, down}) == {up: True, down: False}
    s.close()

    def dead(*a, **k):
        raise TimeoutError
    monkeypatch.setattr(ck.socket, "create_connection", dead)
    assert ck.probe("10.0.2.9", {5985}) is None  # 睡著了：不能當成關掉了


def test_first_is_listed_later_is_event(tmp_path):
    m = Machines(tmp_path)
    i = m.add("筆電", "windows", [], T)["id"]
    s = m.s["m"][i]["secret"]
    put(m, i, s, PC)
    assert m.checked(i, m.probe_want(i, T), {135: True, 445: True, 5985: True, 3389: False}, T) == ("筆電", [])
    assert m.probe_want(i, T + 600) is None and m.probe_want(i, T + 7 * 3600)
    m = Machines(tmp_path)  # 重開還記得
    assert ids(m.status(T)[0]["checkup"]) == ["winrm", "remote", "admins", "smb"]
    assert m.keep(i, "remote", True, T) and not m.keep(i, "nope", True, T)
    assert [x["keep"] for x in m.status(T)[0]["checkup"]] == [False, True, False, False]
    put(m, i, s, {**PC, "ports": [*PC["ports"], "tcp 23"]})
    _, ev = m.checked(i, m.probe_want(i, T), {135: True, 445: True, 5985: False, 23: True}, T)
    assert len(ev) == 1 and "Telnet" in ev[0]["text"]
    assert ids(m.status(T)[0]["checkup"]) == ["telnet", "remote", "admins", "smb"]  # 關掉的自己消失
    assert m.checked(i, None, None, T)[1] == []


def test_api(sec, monkeypatch):  # noqa: F811
    c = client(sec)
    i = c.post("/api/machines/add", json={"name": "筆電", "os": "windows"}).json()["id"]
    seen, answer = [], [{135: True, 445: True, 5985: True, 3389: False}]
    monkeypatch.setattr(ck, "probe", lambda ip, want, timeout=1.5: seen.append(ip) or answer[0])
    from sechub.machines import sign
    a = client(sec, ip="10.0.2.145", token=None, origin=False)
    h = a.post("/api/agent/hello", json={"id": i, "nonce": "ab" * 16}).json()
    body = json.dumps(PC)
    assert a.post("/api/agent/report", json={"id": i, "once": h["once"], "sig": sign(sec.machines.s["m"][i]["secret"], "report", h["once"], body), "body": body}).status_code == 200
    assert seen == ["10.0.2.145"]  # 只連回報的那台自己
    assert ids(c.get("/api/machines").json()["machines"][0]["checkup"])[0] == "winrm"
    assert "健檢有 4 件" in c.get("/api/overview").text
    answer[0] = None
    assert c.post("/api/machines/recheck", json={"id": i}).status_code == 409
    assert ids(c.get("/api/machines").json()["machines"][0]["checkup"])[0] == "winrm"
    answer[0] = {135: True, 445: True, 5985: False, 3389: False}
    assert "winrm" not in ids(c.post("/api/machines/recheck", json={"id": i}).json()["machines"][0]["checkup"])
    assert c.post("/api/machines/keep", json={"id": i, "item": "smb", "on": True}).json()["machines"][0]["checkup"][-1]["keep"]
    assert c.post("/api/machines/recheck", json={"id": "x"}).status_code == 404
    assert client(sec, token=None).post("/api/machines/recheck", json={"id": i}).status_code == 401
