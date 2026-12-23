"""家裡的誘餌（誰碰了、要不要通知）、證據保險箱（封條、NAS 上被動過）、假 NAS 本身。"""
from __future__ import annotations

import importlib.util
import json
import sys
import time
import types
from pathlib import Path

import pytest

from sechub.bridge import HEADER, BridgeError
from sechub.inside import GAP, LEARN_S, Inside
from sechub.vault import KEEP_DAYS, Vault
from tests.test_passkey import mk, mod  # noqa: F401
from tests.test_sechub import client, sec  # noqa: F401

T = 1_800_000_000.0


@pytest.fixture
def data_dir(tmp_path):
    """家庭中控的資料夾：跟資安中心的分開。"""
    d = tmp_path / "appdata"
    d.mkdir()
    return d


MAC = "B0:4F:13:D5:04:97"


def ev(t, port, kind="connect", ip="10.0.2.50", mac=MAC, **kw):
    return {"t": t, "ip": ip, "mac": mac, "port": port, "kind": kind, **kw}


@pytest.fixture
def ins(tmp_path):
    i = Inside(tmp_path, tmp_path)
    i.s["since"] = T - 2 * LEARN_S

    def feed(now, *evs):
        with open(i.file, "a") as f:
            f.writelines(json.dumps(e) + "\n" for e in evs)
        return i.poll(now, lambda e: "筆電")[1]
    i.feed = feed
    return i


def test_touch_scan_login(ins):
    n = ins.feed(T, ev(T, 445))
    assert len(n) == 1 and n[0][2] == "high" and "筆電" in n[0][0] and "網路芳鄰（445）" in n[0][1]
    assert not ins.feed(T + 60, ev(T + 60, 445))  # 同一台不一直吵
    n = ins.feed(T + 90, ev(T + 90, 22), ev(T + 91, 80))  # 變嚴重了：馬上再通知一次
    assert len(n) == 1 and n[0][2] == "urgent"
    assert not ins.feed(T + 100, ev(T + 100, 5000, "login", user="admin", pw=True))
    n = ins.feed(T + GAP + 200, ev(T + GAP + 200, 5000, "login", user="admin", pw=True))
    assert n[0][2] == "urgent" and "想登入" in n[0][1] and "admin" in n[0][1]


def test_first_day_only_strong(ins):
    ins.s["since"] = T - 100
    assert not ins.feed(T, ev(T, 80))
    assert ins.feed(T + 1, ev(T + 1, 22, "login", user="root", pw=True))[0][2] == "urgent"
    assert ins.status(T)["learning"]


def test_quiet_still_reports_login(ins):
    ins.feed(T, ev(T, 80))
    assert ins.set_quiet(MAC, True) and not ins.set_quiet("沒看過", True)
    assert not ins.feed(T + GAP + 1, *(ev(T + GAP + 1, p) for p in (21, 22, 80, 445)))
    assert ins.feed(T + 2 * GAP, ev(T + 2 * GAP, 5000, "login", user="a", pw=False))
    assert ins.set_quiet(MAC, False) and ins.status(T)["devices"][0]["quiet"] is False


def test_same_device_new_ip_and_old_events(ins):
    ins.feed(T, ev(T, 80, ip="10.0.2.50"))
    ins.feed(T + 5, ev(T + 5, 80, ip="10.0.2.99"))  # 換了 IP 還是同一台（MAC）
    assert len(ins.status(T)["devices"]) == 1
    assert not ins.feed(T + 9999, ev(T - 5000, 22, "login", mac="AA:AA:AA:AA:AA:AA"))  # 補讀到很久以前的：只記，不當成剛發生
    with open(ins.file, "a") as f:
        f.write('garbage\n{"t":1}\n{"half')
    assert ins.poll(T, lambda e: "x") == ([], [])


# ---- 保險箱 ----

def rows(n, a=0):
    return [{"src": "入口", "t": a + i, "ip": f"9.9.9.{i % 250}"} for i in range(n)]


def test_seal_catches_edit_delete_insert(tmp_path):
    for sql in ("UPDATE rec SET row=replace(row,'9.9.9.3','1.1.1.1') WHERE id=4", "DELETE FROM rec WHERE id=4", "DELETE FROM rec WHERE id=1",
                "UPDATE rec SET seal=(SELECT seal FROM rec WHERE id=5) WHERE id=4"):
        d = tmp_path / str(abs(hash(sql)))
        d.mkdir()
        v = Vault(d)
        v.add(rows(10))
        assert v.verify() == {"ok": True, "n": 10, "bad": None}
        v.db.execute(sql)
        assert not v.verify()["ok"], sql
    assert (d / "vault.key").stat().st_mode & 0o077 == 0


def test_mark_and_restart_and_prune(tmp_path, monkeypatch):
    v = Vault(tmp_path)
    monkeypatch.setattr(time, "strftime", lambda f, *a: "2026-01-01" if not a else "2026-06-01")
    v.add(rows(5), {"app_seen": {"visit": 5}})
    v = Vault(tmp_path)
    assert v.get("app_seen") == {"visit": 5}
    assert v.prune(T) == 0  # 還沒到 NAS 的不能刪
    p = v.next_part("2026-01-01")
    v.written("2026-01-01", p)
    monkeypatch.setattr(time, "strftime", lambda f, *a: "2026-06-01")
    v.add(rows(3))
    assert v.prune(T) == 5 and v.verify() == {"ok": True, "n": 8, "bad": None} and KEEP_DAYS >= 30
    v.add(rows(1))
    assert Vault(tmp_path).verify()["n"] == 9


@pytest.fixture
def nas(sec, mod, tmp_path, monkeypatch):  # noqa: F811
    """資安中心＋真的家庭中控寫 NAS 的程式＋假的 NAS 資料夾。"""
    root = tmp_path / "nas"
    (root / "homecontrol-backup").mkdir(parents=True)
    monkeypatch.setattr(sys.modules["plughub.backup"], "target_dir", lambda: root / "homecontrol-backup")
    real, fake = mod.secbridgemod.nas_vault, sec.app.call
    sec.visits = [{"t": 1, "ip": "9.9.9.9", "kind": "trap"}]

    def call(method, path, body=None, timeout=15):
        if path == "vault":
            if not sec.app.up:
                raise BridgeError("連不上")
            sec.app.calls.append((method, path, body))
            return real(body)
        if path == "evidence":
            new = sec.visits[body["visit"]:]
            return {"visits": new, "visit": len(sec.visits), "findings": [], "finding": 0}
        return fake(method, path, body, timeout)
    monkeypatch.setattr(sec.bridge, "call", call)
    sec.root = root / "homecontrol-evidence"
    return sec


def the_file(nas, n=0):
    return sorted(nas.root.rglob("*.jsonl"))[n]


def test_copy_only_new_and_check(nas):
    nas.vault_run()
    f = the_file(nas)
    assert json.loads(f.read_text().splitlines()[0])["rec"]["ip"] == "9.9.9.9"
    before = f.read_bytes()
    nas.visits += [{"t": 2, "ip": "8.8.4.9", "kind": "trap"}] * 3
    nas.vault_run()
    nas.vault_run()
    assert f.read_bytes().startswith(before) and len(f.read_text().splitlines()) == 4
    assert nas.vault_check()["ok"] and not nas.app.sent()


@pytest.mark.parametrize("how", ["edit", "delete", "cut", "add"])
def test_tampering_on_nas_alarms_and_rewrites(nas, how):
    nas.visits *= 5
    nas.vault_run()
    f = the_file(nas)
    good = f.read_bytes()
    {"edit": lambda: f.write_bytes(good.replace(b"9.9.9.9", b"1.1.1.1", 1)), "delete": f.unlink, "cut": lambda: f.write_bytes(good[:200]), "add": lambda: f.write_bytes(good + b"x")}[how]()
    res = nas.vault_check()
    assert not res["ok"] and [n["level"] for n in nas.app.sent()] == ["urgent"] and "被動過" in nas.app.sent()[0]["title"]
    new = nas.root / nas.vault.name(time.strftime("%Y-%m-%d"), 2)
    assert new.read_bytes().startswith(good)  # 完整的另外一份；被動過的留著
    assert nas.vault_check()["ok"] and len(nas.app.sent()) == 1


def test_crash_in_middle_of_write_is_not_tampering(nas):
    nas.vault_run()
    f, day = the_file(nas), time.strftime("%Y-%m-%d")
    nas.visits += [{"t": 3, "ip": "7.7.7.7", "kind": "trap"}] * 4
    nas.vault_collect()
    part = nas.vault.next_part(day)
    for cut in (30, len(part["data"].encode())):  # 只寫了一半；寫完了但沒收到回覆
        f.write_bytes(f.read_bytes()[:part["at"]] + part["data"].encode()[:cut])
        nas.vault_run()
        assert not nas.app.sent() and nas.vault_check()["ok"]
        nas.vault.db.execute("UPDATE file SET size=?, last=1", (part["at"],))


def test_nas_or_app_down_waits(nas):
    nas.app.up = False
    with pytest.raises(BridgeError):
        nas.vault_run()
    assert nas.vault.status()["nas_error"] and nas.vault.status()["wait"] == 1
    nas.app.up = True
    nas.vault_run()
    assert nas.vault.status()["nas_error"] is None and the_file(nas).exists()


def test_nas_writer_refuses_other_paths(mod, tmp_path, monkeypatch):
    (tmp_path / "b").mkdir()
    monkeypatch.setattr(sys.modules["plughub.backup"], "target_dir", lambda: tmp_path / "b")
    w = mod.secbridgemod.nas_vault
    for name in ("../x", "2026-12/../../x", "/etc/passwd", "2026-12/evidence-2026-12-23.jsonl/../x", "", "2026-12/evidence-2026-12-23.jsonl\n"):
        with pytest.raises(ValueError):
            w({"do": "append", "name": name, "at": 0, "data": "x"})
    with pytest.raises(ValueError):
        w({"do": "delete", "name": "2026-12/evidence-2026-12-23.jsonl"})
    c = mk(mod, ("127.0.0.1", 1))
    b = {"do": "append", "name": "2026-12/evidence-2026-12-23.jsonl", "at": 0, "data": "a\n"}
    assert c.post("/api/bridge/vault", json=b).status_code == 403
    assert c.post("/api/bridge/vault", json=b, headers={HEADER: mod.sec.key}).json() == {"ok": True, "size": 2}
    mod.evidence.add("9.9.9.9", "trap", "/x")
    r = c.post("/api/bridge/evidence", json={"visit": 0, "finding": 0}, headers={HEADER: mod.sec.key}).json()
    assert r["visits"][0]["ip"] == "9.9.9.9" and c.post("/api/bridge/evidence", json={"visit": r["visit"]}, headers={HEADER: mod.sec.key}).json()["visits"] == []


def test_api_and_overview(sec):  # noqa: F811
    c = client(sec)
    assert c.get("/api/inside").json()["devices"] == [] and c.get("/api/vault").json()["total"] == 0
    assert c.post("/api/inside/quiet", json={"who": "x"}).status_code == 404
    assert client(sec, token=None).get("/api/vault").status_code == 401
    assert {"inside", "vault"} <= {p["key"] for p in c.get("/api/overview").json()["parts"]}
    c.post("/api/routerfw/block", json={"net": "43.224.224.0/22"})
    assert sec.vault.status()["total"] == 1  # 自己做的事也收進去


# ---- 假 NAS ----

@pytest.fixture
def lure(tmp_path, monkeypatch):
    monkeypatch.setitem(sys.modules, "asyncssh", types.SimpleNamespace(SSHServer=object, SSHServerConnection=object))
    monkeypatch.setenv("LURE_OUT", str(tmp_path))
    spec = importlib.util.spec_from_file_location("lure_t", Path(__file__).resolve().parents[1] / "lure" / "lure.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_lure_never_keeps_passwords(lure, tmp_path):
    import asyncio

    class W:
        out = b""

        def write(self, b):
            self.out += b

        async def drain(self):
            pass

    async def go(raw):
        r, w = asyncio.StreamReader(), W()
        r.feed_data(raw)
        r.feed_eof()
        await lure.web("10.0.2.50", 5000, r, w)
        return w.out
    body = b"user=mom&pw=MyRealPassw0rd%21"
    out = asyncio.run(go(b"POST /login HTTP/1.1\r\nHost: x\r\nContent-Length: %d\r\n\r\n%s" % (len(body), body)))
    assert b"200 OK" in out and b"NAS-BACKUP" in out
    asyncio.run(go(b"GET /login?pw=MyRealPassw0rd HTTP/1.1\r\n\r\n"))
    text = (tmp_path / "events.jsonl").read_text()
    assert "MyRealPassw0rd" not in text and json.loads(text.splitlines()[0])["pw"] is True and "mom" in text
    assert "密碼一律不記" in lure.__doc__ and "password" not in [ln for ln in Path(lure.__file__).read_text().splitlines() if "log(" in ln and "pw=password" in ln]
    lure.log("10.0.2.50", 445, "connect")
    lure.log("10.0.2.50", 445, "connect")
    assert (tmp_path / "events.jsonl").read_text().count("connect") == 1
    assert lure.what(b"\x00\x00\x00\x2f\xffSMBr") == "SMB1" and lure.what(b"\x16\x03\x01") == "TLS" and lure.what(b"GET / HTTP/1.1\r\n") == "HTTP GET / HTTP/1.1"
