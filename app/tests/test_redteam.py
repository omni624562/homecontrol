"""紅隊審查（2026-12-25）確認的錯誤，各留一個測試，免得改回去。"""

import asyncio
import time
import types
from pathlib import Path

import pytest

from plughub import evidence as ev
from plughub import routine
from test_hub_safety import add_plug, everyone_out, hub, hubmod, run  # noqa: F401

ROOT = Path(__file__).resolve().parents[1]


# ---- Matterbridge 管理頁的閘門：來的人自己寫的 X-Forwarded-For 不能算數 ----

def test_gate_ignores_forwarded_headers():
    docker = (ROOT / "Dockerfile").read_text("utf-8")
    assert '"--no-proxy-headers"' in docker and '"--proxy-headers"' not in docker
    assert "proxy_headers=True" not in (ROOT / "plughub" / "main.py").read_text("utf-8")
    conf = (ROOT / "matter" / "nginx.conf").read_text("utf-8")
    auth = conf[conf.index("location = /_plughub_auth"):]
    auth = auth[:auth.index("}")]
    assert 'proxy_set_header X-Forwarded-For "";' in auth


def test_matterbridge_auth_from_pi_with_spoofed_header(app_module):
    """就算帶了外面的 X-Forwarded-For，沒有通行證就是 401，不會被送進陷阱拿到 200。"""
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    async def local(scope, receive, send):
        await app_module.app({**scope, "client": ("127.0.0.1", 5555)}, receive, send)

    c = TestClient(local, base_url="http://127.0.0.1:8100")
    r = c.get("/api/matterbridge/auth", headers={"X-Forwarded-For": "8.8.8.8"})
    assert r.status_code in (401, 403)


# ---- 別的網站借瀏覽器按開關：Origin: null 也要擋 ----

def test_origin_null_is_refused(app_module):
    pytest.importorskip("fastapi")
    from fastapi.testclient import TestClient

    c = TestClient(app_module.app)
    assert c.post("/api/off", headers={"Origin": "null"}).status_code == 403
    assert c.post("/api/off", headers={"Origin": "https://evil.example"}).status_code == 403


def test_camera_host_must_be_lan_ip(app_module):
    ok = app_module._lan_ip
    assert ok("10.0.2.50") and ok("192.168.1.9")
    for bad in ("127.0.0.1", "169.254.1.1", "8.8.8.8", "evil.example/x?", "10.0.2.50/x", "0.0.0.0", ""):
        assert not ok(bad), bad
    with pytest.raises(Exception):
        app_module._lan_url("http://127.0.0.1:8100")
    assert app_module._lan_url("http://10.0.2.99:8200/") == "http://10.0.2.99:8200"


# ---- 停電、斷線回來：會自己關的（澆水）不要再開一次 ----

def _restore_hub(app_module, monkeypatch):
    h = app_module.hub
    plug = types.SimpleNamespace(id="w", online=True, is_on=False, offline_since=time.time() - 60, kasa_name="澆水")
    h.plugs["w"] = plug
    calls = []

    async def fake_power(p, on, force=False):
        calls.append((p, on))

    async def no_sleep(_):
        return None

    monkeypatch.setattr(h, "set_power", fake_power)
    monkeypatch.setattr(h, "_spawn", lambda coro: asyncio.run(coro))
    monkeypatch.setattr(asyncio, "sleep", no_sleep)
    monkeypatch.setattr(h.notifier, "send", lambda *a, **k: None)
    return h, plug, calls


def test_power_restore_skips_plugs_that_switch_themselves_off(app_module, monkeypatch):
    h, plug, calls = _restore_hub(app_module, monkeypatch)
    h.store.meta("w").max_on_s = 600
    h._before["w"] = True
    h._maybe_restore(plug, False)  # 有最長開啟時間：不再打開
    h.store.meta("w").max_on_s = None
    h.store.data["timers"]["w"] = time.time() - 5
    h._before["w"] = True
    h._maybe_restore(plug, False)  # 有定時：不再打開
    assert calls == []
    h.store.data["timers"].pop("w")
    h._before["w"] = True
    h._maybe_restore(plug, False)  # 一般的照舊開回來
    assert calls == [("w", True)]


# ---- 常開、「出門」留著的：自動化不能關 ----

def test_risky_kept_by_away_scene_is_left_alone(hub, monkeypatch):
    heater = add_plug(hub, "h", "電暖器", on=True)
    hub.store.meta("h").risky = True
    sc = hub.store.save_scene(None, "出門", "mdi:door", {"h": "keep"}, "off")
    hub.store.data["settings"]["presence"] = {"away_scene": sc["id"], "left_on": "none"}
    everyone_out(hub, monkeypatch)
    hub._check_left_on(time.time())
    assert heater.calls == [] and hub.notes == []


def test_risky_locked_plug_is_reported_not_silent(hub, monkeypatch):
    heater = add_plug(hub, "h", "電暖器", on=True)
    hub.store.meta("h").risky = True
    hub.store.meta("h").protect = "lock"
    hub.store.data["settings"]["presence"] = {"left_on": "none"}
    everyone_out(hub, monkeypatch)
    hub._check_left_on(time.time())
    assert heater.calls == []
    assert hub.notes == [("⚠️ 沒人在家，高風險電器還開著", "urgent")]


def test_owed_off_is_dropped_when_plug_became_keep_on(hub):
    dev = add_plug(hub, "a", "魚缸", on=True)
    hub.plugs["a"].online = False
    run(hub.switch_all({"a": False}, "晚安檢查"))
    assert "a" in hub.store.data["owed"]
    hub.store.meta("a").keep_on = True
    hub.plugs["a"].online = True
    run(hub._owed_tick())
    assert dev.calls == [] and not hub.store.data["owed"]


# ---- 復原 ----

def test_empty_batch_does_not_overwrite_undo(hub):
    add_plug(hub, "a", "立燈", on=True)
    run(hub.turn_off(remember="undo"))
    assert hub.store.data["remembered"]["undo"] == ["a"]
    run(hub.turn_off(remember="undo"))  # 這次什麼都沒關到
    assert hub.store.data["remembered"]["undo"] == ["a"]


def test_restore_reports_only_what_really_changed(hub):
    a, b = add_plug(hub, "a", "立燈", on=True), add_plug(hub, "b", "電扇", on=True)
    run(hub.turn_off(remember="undo"))
    b.broken = True
    assert run(hub.restore("undo")) == ["a"]
    assert a.calls == ["off", "on"]


# ---- 其他 ----

def test_long_outage_is_not_called_flaky():
    now = 100 * 86400.0
    drops: dict = {}
    routine.add_drop(drops, "long", now - 90000, now - 90000 + 40 * 60)
    routine.add_drop(drops, "far", now - 50000, now - 50000 + 40 * 60)
    plugs = [{"id": "long", "name": "L", "rssi": -50}, {"id": "far", "name": "F", "rssi": -80},
             *({"id": x, "name": x, "rssi": -50} for x in ("q1", "q2", "q3", "q4"))]
    out = {h["id"]: h for h in routine.plug_health(drops, plugs, now)}
    assert out["long"]["level"] == "bad" and "一斷就很久" in out["long"]["tip"] and "常斷" not in out["long"]["tip"]
    assert out["far"]["level"] == "bad" and "訊號也偏弱" in out["far"]["tip"]


def test_evidence_csv_has_no_live_formulas(tmp_path):
    e = ev.Evidence(tmp_path, clock=lambda: 1_800_000_000.0)
    e.add("203.0.113.9", "probe", "/x", '=HYPERLINK("http://evil","click")')
    e.add("203.0.113.9", "probe", "@SUM(1)", "-1+1")
    text = e.csv()
    assert "'=HYPERLINK" in text and "'@SUM(1)" in text and "'-1+1" in text
    assert ",=HYPERLINK" not in text and '"=HYPERLINK' not in text
    assert e.query("203.0.113.9")[0]["path"] in ("/x", "@SUM(1)")  # 存的資料不變


def test_bridge_notify_is_serialised(tmp_path, monkeypatch):
    """兩條線同時送通知：每一則剛好送一次。"""
    import threading

    from sechub import bridge as br

    key = tmp_path / "key"
    key.write_text("k" * 32)
    b = br.Bridge("http://127.0.0.1:1", key, tmp_path)
    got: list[str] = []

    def call(method, path, body=None, timeout=15):
        time.sleep(0.01)
        got.append(body["title"])

    monkeypatch.setattr(b, "call", call)
    ts = [threading.Thread(target=b.notify, args=(f"n{i}", "x")) for i in range(12)]
    for t in ts:
        t.start()
    for t in ts:
        t.join()
    assert sorted(got) == sorted(f"n{i}" for i in range(12)) and b.pending == []


# ---- 你決定要做的（2026-12-25）----

def test_backup_leaves_out_keys(data_dir, tmp_path):
    import tarfile
    from datetime import date

    from plughub import backup

    (data_dir / "store.json").write_text('{"rooms": []}', "utf-8")
    for name in ("secrets.json", "push.json", "auth.json"):
        (data_dir / name).write_text("{}", "utf-8")
    (data_dir / "tls").mkdir()
    for name in ("ca.key", "server.key", "public.key", "ca.crt"):
        (data_dir / "tls" / name).write_text("x", "utf-8")
    out = backup.make_backup(data_dir, tmp_path / "nas", date(2026, 12, 25))
    with tarfile.open(out) as tar:
        names = set(tar.getnames())
    assert {"store.json", "auth.json", "tls/ca.crt"} <= names
    assert not names & {"secrets.json", "push.json", "tls/ca.key", "tls/server.key", "tls/public.key"}


def test_new_blocked_range_is_announced_once(tmp_path):
    from plughub import routerfw as fw

    r = fw.RouterFw(tmp_path)
    r.lists([], ["9.9.1.1", "9.9.1.2", "9.9.1.3"])
    assert r.new24 == []  # 第一次：原本就封著的不講
    r.lists([], ["9.9.1.1", "9.9.1.2", "9.9.1.3", "9.9.2.1", "9.9.2.2", "9.9.2.3"])
    r.lists([], ["9.9.1.1", "9.9.1.2", "9.9.1.3", "9.9.2.1", "9.9.2.2", "9.9.2.3"])
    assert r.new24 == ["9.9.2.0/24"]
    r.new24 = []
    r.lists([], ["9.9.1.1", "9.9.1.2", "9.9.1.3", "9.9.2.1", "9.9.2.2", "9.9.2.3"])
    assert r.new24 == []


def test_keep_on_plug_gets_no_anomaly_notice(hub, monkeypatch):
    from datetime import datetime

    add_plug(hub, "f", "冰箱", on=True)
    add_plug(hub, "t", "電視", on=True)
    hub.store.meta("f").keep_on = True
    monkeypatch.setattr(hub, "find_anomalies", lambda: [{"plug": "f", "kind": "rise", "text": "冰箱變耗電"}, {"plug": "t", "kind": "rise", "text": "電視變耗電"}])
    sent: list = []
    monkeypatch.setattr(hub.notifier, "send", lambda title, msg, priority="default": sent.append(msg))

    class Nine(datetime):
        @classmethod
        def now(cls, tz=None):
            return datetime(2026, 12, 25, 9, 30)

    monkeypatch.setattr(hubmod(), "datetime", Nine)
    hub._check_anomalies(time.time(), {})
    assert sent == ["電視變耗電"]


def test_outside_cannot_change_family_or_notify_settings(app_module):
    w = app_module.admin_write
    for m, p in [("POST", "/api/people"), ("PUT", "/api/people/p0"), ("DELETE", "/api/people/p0"), ("PUT", "/api/notify"),
                 ("PATCH", "/api/auth/devices/x"), ("DELETE", "/api/auth/devices/x")]:
        assert w(m, p), (m, p)
    for m, p in [("GET", "/api/people"), ("POST", "/api/people/p0/presence"), ("GET", "/api/notify/usage"), ("PUT", "/api/settings"),
                 ("GET", "/api/auth/devices"), ("POST", "/api/presence/away-now")]:
        assert not w(m, p), (m, p)


# ---- 剩下三個低嚴重度的 ----

def test_schedule_before_midnight_is_caught_up_after_midnight(hub):
    from datetime import datetime, timedelta

    now = datetime(2026, 12, 26, 0, 3, 0)
    yday = now.date() - timedelta(days=1)
    assert hub._due("s1", "23:58:00", now) is False  # 只看今天：以前就這樣漏掉
    assert hub._due("s1", "23:58:00", now, yday) is False  # 沒有停機：那時候做過了，不補
    hub._down = (datetime(2026, 12, 25, 23, 55).timestamp(), datetime(2026, 12, 26, 0, 2).timestamp())
    assert hub._due("s1", "23:58:00", now, yday) is True
    assert hub._due("s1", "23:58:00", now, yday) is False  # 只補一次
    assert hub._due("s2", "23:40:00", now, yday) is False  # 超過 15 分鐘：不補
    # 23:59:55 的排程、00:00:03 才輪到：算準時
    hub._down = None
    assert hub._due("s3", "23:59:55", datetime(2026, 12, 26, 0, 0, 3), yday) is True


def test_restart_remembers_motion_rule_and_empty_off(hub, data_dir):
    import json

    now = time.time()
    hub._mrule["r1"] = {"own": True, "last": now - 30, "busy": True, "fired": None, "muted": False}
    hub.cameras.state["cam1"] = {"seen": now - 4000, "empty": {"done": True, "pending": None}}
    (data_dir / "runtime.json").write_text(json.dumps(hub._runtime(), default=str), "utf-8")
    hub.cameras.state.clear()
    h2 = hubmod().Hub(hub.store, hub.notifier)
    assert h2._mrule["r1"]["own"] is True and h2._mrule["r1"]["busy"] is False and h2._mrule["r1"]["last"] == now - 30
    assert h2.cameras.state["cam1"]["empty"]["done"] is True and h2.cameras.state["cam1"]["seen"] == now - 4000


# ---- 剩下的小項目 ----

def test_no_countdown_on_locked_plug_that_is_on(hub):
    dev = add_plug(hub, "p1", "魚缸", on=True)
    hub.store.meta("p1").protect = "lock"
    with pytest.raises(hubmod().Locked):
        run(hub.set_timer("p1", 60))
    assert "p1" not in hub.store.data["timers"] and dev.calls == []
    hub.store.meta("p1").protect = None
    run(hub.set_timer("p1", 60))
    assert "p1" in hub.store.data["timers"]


def test_vault_key_moves_out_of_shared_folder(tmp_path):
    from sechub.vault import Vault

    data, key = tmp_path / "data", tmp_path / "key"
    data.mkdir()
    key.mkdir()
    v1 = Vault(data)  # 以前：金鑰跟資料放一起
    old = v1.key
    seal = v1.seal("0" * 32, 1, "row") if hasattr(v1, "seal") else None
    v1.db.close()
    v2 = Vault(data, key)
    assert v2.key == old and not (data / "vault.key").exists() and (key / "vault.key").exists()
    assert (key / "vault.key").stat().st_mode & 0o777 == 0o600
    if seal is not None:
        assert v2.seal("0" * 32, 1, "row") == seal
    v2.db.close()
    assert Vault(data, key).key == old  # 再開一次還是同一把
