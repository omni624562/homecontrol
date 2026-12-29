"""家庭中控：整批動作要講哪一顆沒成功、要等很久的工作馬上回答。"""

import asyncio
import sys
import threading
import time
from datetime import date
from pathlib import Path

import pytest

from test_hub_safety import add_plug, hub, run  # noqa: F401

VISION = Path(__file__).resolve().parents[1] / "vision"


# ---- 整批動作 ----

def test_batch_names_what_failed(hub):
    add_plug(hub, "a", "立燈", on=True)
    add_plug(hub, "b", "電扇", on=True).broken = True
    add_plug(hub, "c", "魚缸", on=True)
    hub.store.meta("c").protect = "lock"
    done = run(hub.turn_off(remember="undo"))
    assert done == ["a"] and done.failed == ["b"]  # 鎖定的本來就不動，不算失敗
    assert hub.store.data["remembered"]["undo"] == ["a"]


def test_scene_says_which_plugs_were_unreachable(hub):
    """早就連不上、最後看到是開著的：不能說「插座本來就是這樣」。"""
    add_plug(hub, "a", "立燈", on=True)
    add_plug(hub, "b", "電扇", on=False)
    add_plug(hub, "c", "魚缸", on=True)
    hub.store.meta("c").keep_on = True
    for p in hub.plugs.values():
        p.online = False
    hub.store.data["scenes"] = [{"id": "s1", "name": "睡覺", "actions": {}, "others": "off"}]
    done = run(hub.run_scene("s1"))
    assert done == [] and done.failed == [] and done.away == ["a"]  # 本來就關著的、常開的不算
    assert run(hub.turn_off()).away == ["a"]


def test_recheck_error_is_reported(app_module, hub, monkeypatch):
    async def boom():
        raise RuntimeError("存不進去")

    monkeypatch.setattr(hub.netwatch, "check", boom)

    async def go():
        await app_module.netwatch_check()
        await asyncio.sleep(0.05)
        return hub.netwatch.status()

    st = run(go())
    assert st["check_busy"] is False and st["check_err"] == "存不進去"


def test_restore_keeps_what_failed_for_retry(hub):
    a, b = add_plug(hub, "a", "立燈", on=True), add_plug(hub, "b", "電扇", on=True)
    run(hub.turn_off(remember="undo"))
    b.broken = True
    r = run(hub.restore("undo"))
    assert r == ["a"] and r.failed == ["b"]
    b.broken = False
    assert run(hub.restore("undo")) == ["b"]
    assert a.calls == ["off", "on"] and b.calls == ["off", "on"]
    assert "undo" not in hub.store.data["remembered"]


def test_scene_reports_failed_names_over_api(app_module, hub):
    from fastapi.testclient import TestClient

    add_plug(hub, "a", "立燈", on=True)
    add_plug(hub, "b", "電扇", on=True).broken = True
    c = TestClient(app_module.app, base_url="http://hub:8100")
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    c.cookies.set("plughub_token", token)
    assert c.post("/api/off", json={}).json() == {"ok": True, "count": 1, "failed": ["電扇"], "away": []}
    assert c.post("/api/restore").json() == {"ok": True, "count": 1, "failed": [], "away": []}


def test_power_shows_before_the_reread(hub):
    """插座答應之後馬上推給畫面，不等重讀（重讀最久要 4 秒）。"""
    dev = add_plug(hub, "a", "立燈")
    seen = []

    async def slow():
        seen.append((hub.plugs["a"].is_on, hub.version))
        raise RuntimeError("沒讀到")

    dev.update = slow
    v = hub.version
    run(hub.set_power("a", True))
    assert seen == [(True, v + 1)]


def test_schedule_restore_owes_offline_plug(hub):
    add_plug(hub, "a", "立燈")
    add_plug(hub, "b", "電扇")
    hub.plugs["b"].online = False
    hub.store.data["remembered"]["sched:s1"] = ["a", "b"]
    run(hub._restore_sched("s1"))
    assert hub.plugs["a"].is_on and hub.store.data["owed"]["b"]["on"] is True
    assert "sched:s1" not in hub.store.data["remembered"] and hub.notes


# ---- 要等很久的工作 ----

def test_long_jobs_answer_at_once(app_module, hub, monkeypatch):
    async def go():
        gate = asyncio.Event()

        async def speed():
            hub.netwatch.speed_busy = True
            try:
                await gate.wait()
                raise RuntimeError("路由器測速沒有結果")
            finally:
                hub.netwatch.speed_busy = False

        async def check():
            await gate.wait()

        monkeypatch.setattr(hub.netwatch, "speedtest", speed)
        monkeypatch.setattr(hub.netwatch, "check", check)
        t = time.monotonic()
        assert (await app_module.netwatch_speedtest())["speed_busy"] is True
        assert (await app_module.netwatch_check())["check_busy"] is True
        assert time.monotonic() - t < 1
        with pytest.raises(app_module.HTTPException):
            await app_module.netwatch_speedtest()
        gate.set()
        await asyncio.sleep(0.05)
        s = hub.netwatch.status()
        assert not s["speed_busy"] and not s["check_busy"] and s["speed_err"] == "路由器測速沒有結果"

    asyncio.run(go())


# ---- 找錄影（Jetson）----

@pytest.fixture
def index(monkeypatch, tmp_path):
    np = pytest.importorskip("numpy")
    monkeypatch.syspath_prepend(str(VISION))
    for m in ("index", "ghost"):
        sys.modules.pop(m, None)
    import index as mod

    monkeypatch.setattr(mod, "OUT", tmp_path)
    x = object.__new__(mod.Index)
    x.text, x.text_used, x.lock, x._small, x._words = None, 0.0, threading.Lock(), {}, {}
    x.calls = 0

    def emb(_q):
        x.calls += 1
        v = np.zeros(768, np.float32)
        v[0] = 1
        return v

    monkeypatch.setattr(x, "_txt_emb", emb)
    yield x, tmp_path, np
    for m in ("index", "ghost"):
        sys.modules.pop(m, None)


def save_day(np, out, cam, rows, day=None):
    (out / cam).mkdir(exist_ok=True)
    e = np.zeros((len(rows), 768), np.float16)
    for i, r in enumerate(rows):
        e[i, 0] = r[2]
    np.savez_compressed(out / cam / f"{day or date.today():%Y%m%d}.npz", t=np.array([r[0] for r in rows], np.float64),
                        cls=np.array([r[1] for r in rows], "U16"), score=np.ones(len(rows), np.float32), box=np.zeros((len(rows), 4), np.float32), emb=e)


def test_search_ranks_and_merges(index):
    x, out, np = index
    save_day(np, out, "door", [(1000, "person", 0.5), (1010, "person", 0.9), (2000, "person", 0.7), (3000, "dog", 1.0)])
    save_day(np, out, "room", [(1005, "person", 0.8)])
    hits = x.search("紅衣服的人", 7)["hits"]
    assert [(h["cam"], h["t"]) for h in hits] == [("door", 1010.0), ("room", 1005.0), ("door", 2000.0)]
    assert [h["t"] for h in x.search("狗", 7)["hits"]] == [3000.0]
    x.search("狗", 7)
    assert x.calls == 2  # 找過的字不用再算
    assert "狗" not in (out / ".words.json").read_text()


def test_search_sees_a_day_analysed_again(index):
    import os

    x, out, np = index
    save_day(np, out, "door", [(1000, "person", 0.5)])
    assert len(x.search("人", 7)["hits"]) == 1
    save_day(np, out, "door", [(1000, "person", 0.5), (5000, "person", 0.6)])
    f = next((out / "door").glob("*.npz"))
    os.utime(f, (time.time() + 5, time.time() + 5))
    assert [h["t"] for h in x.search("人", 7)["hits"]] == [5000.0, 1000.0]


def test_search_shortcut_matches_the_full_scan(index, monkeypatch):
    """先用縮小的挑、再算準：結果要跟整份都算的一模一樣（很多筆擠在同一段時間也是）。"""
    x, out, np = index
    rng = np.random.default_rng(1)
    n = 6000
    base = rng.normal(size=(40, 768))
    e = base[rng.integers(0, 40, n)] + rng.normal(size=(n, 768)) * 0.3
    e = (e / np.linalg.norm(e, axis=1, keepdims=True)).astype(np.float16)
    t = np.sort(rng.uniform(0, 3000, n)) + 1000
    cls = np.where(rng.random(n) < 0.8, "person", "dog").astype("U16")
    (out / "door").mkdir()
    np.savez_compressed(out / "door" / f"{date.today():%Y%m%d}.npz", t=t, cls=cls, score=np.ones(n, np.float32), box=np.zeros((n, 4), np.float32), emb=e)
    z, side = x._day("door", date.today())
    mod = sys.modules["index"]
    for want in ([], ["person"], ["dog"]):
        for k in range(5):
            q = (base[k] + rng.normal(size=768)).astype(np.float32)
            q /= np.linalg.norm(q)
            idx = np.nonzero(np.isin(cls, want))[0] if want else np.arange(n)
            full = e[idx].astype(np.float32) @ q
            exp = [float(t[idx[j]]) for j in mod._spread(full, t[idx], mod.PER_DAY)]
            assert [h[2] for h in x._best("door", z, side, want, q)] == exp
