"""資安中心：按下去馬上回、真的套用到路由器才說好了；背景整理不會把剛按過的蓋回去。"""
import asyncio
import json
import time

from sechub.server import Gate
from sechub.bridge import BridgeError
from tests.test_sechub import client, sec  # noqa: F401


def test_slow_router_answers_at_once_and_ends_right(sec, monkeypatch):  # noqa: F811
    """路由器很慢：一秒內先回「正在套用」。封了又馬上解除，最後照最後一次的。"""
    monkeypatch.setattr("sechub.core.APPLY_WAIT", 0.05)
    done = []

    async def go():
        async def run_cmd(cmd, timeout=30, data=None):
            await asyncio.sleep(0.2)
            done.append(cmd)
            return ""
        monkeypatch.setattr(sec, "run_cmd", run_cmd)
        t = time.time()
        assert await sec.block("45.9.9.9", "x") is False
        assert sec.fw_status()["pending"] == ["45.9.9.9"] and time.time() - t < 1
        await sec.unblock_net("45.9.9.9")
        await sec._worker
    asyncio.run(go())
    assert not sec.fw_status()["pending"] and "del hc_block 45.9.9.9" in done[-1]


def test_router_down_is_told_and_retried(sec, monkeypatch):  # noqa: F811
    up = []

    async def run_cmd(cmd, timeout=30, data=None):
        if not up:
            raise RuntimeError("路由器沒有回應")
        up.append(cmd)
        return ""
    monkeypatch.setattr(sec, "run_cmd", run_cmd)
    d = client(sec).post("/api/routerfw/block", json={"net": "45.9.9.9"}).json()
    assert d["pending"] == ["45.9.9.9"] and "沒有回應" in d["apply_error"]
    assert sec.fw.s["todo"] == ["45.9.9.9"]  # 重開也記得還沒套用
    up.append("")

    async def again():
        sec._start_apply()
        await sec._worker
    asyncio.run(again())
    d = client(sec).get("/api/routerfw").json()
    assert d["pending"] == [] and d["apply_error"] is None and "add hc_block 45.9.9.9" in up[-1]


def test_push_covers_what_was_waiting(sec, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sec.fw, "fetch", lambda now: None)
    sec.fw.manual_add("45.9.9.9", "x", time.time())
    sec._todo["45.9.9.9"] = 1
    asyncio.run(sec.fw_push())
    assert not sec._todo and b"45.9.9.9" in sec.cmds[-1][1] and not sec._fwl.locked()


def test_background_result_does_not_bring_back_what_was_closed(sec, monkeypatch):  # noqa: F811
    """背景整理到一半，有人按了「處理好了」：那一份舊的不能留下來。"""
    import sechub.story as st
    real = st.build

    def slow(*a):
        got = real(*a)
        sec._stale()  # 整理的時候有人結案
        return got
    monkeypatch.setattr(st, "build", slow)
    sec.stories(time.time(), fresh=True)
    assert sec._story == (0.0, [])


def test_every_write_refreshes(sec):  # noqa: F811
    g = sec._gen
    client(sec).get("/api/overview")
    assert sec._gen == g
    client(sec).post("/api/drill/lesson", json={"id": "x", "on": True})
    assert sec._gen > g


def test_hub_down_does_not_make_everyone_wait():
    calls = []

    class B:
        up = True

        def call(self, m, p, body, timeout=15):
            calls.append(timeout)
            if not self.up:
                raise BridgeError("連不上")
            return {"ok": True}
    b = B()
    g = Gate(b)
    assert g.check("10.0.2.5", "t", 1000)
    b.up = False
    assert g.check("10.0.2.5", "t", 1100) and g.check("10.0.2.5", "t", 1110)
    assert calls == [5, 1.0]  # 第二次不用再等
    assert g.check("10.0.2.6", "new", 1112) is None  # 沒看過的不給
    b.up = True
    assert g.check("10.0.2.5", "t", 1200) and len(calls) == 4


def test_vault_verify_in_parts_and_alarm_seen(sec):  # noqa: F811
    sec.vault.add([{"t": i, "src": "x"} for i in range(4100)])
    assert sec.vault.verify() == {"ok": True, "n": sec.vault.status()["total"], "bad": None}
    sec.vault.db.execute("UPDATE rec SET row='{}' WHERE id=3000")
    assert sec.vault.verify()["bad"] == 3000
    sec.vault.put("alarm", {"t": round(time.time()), "name": "a.jsonl", "why": "x"})
    c = client(sec)
    assert any("被動過" in a["text"] for a in c.get("/api/overview").json()["alerts"])
    assert c.post("/api/vault/seen").json()["alarm"]["seen"]
    assert not any("被動過" in a["text"] for a in c.get("/api/overview").json()["alerts"])


def test_old_key_and_real_door_link_back_to_who_got_it(sec):  # noqa: F811
    """假密碼 20 天前給了 A，今天 B 拿來用、C 拿到真的入口用：都要連回 A。"""
    now, tok = time.time(), "hp7" + "a" * 16
    ins = "INSERT INTO decoy (t, ip, svc, kind, body) VALUES (?,?,?,?,?)"
    sec.intel.db.execute(ins, (now - 20 * 86400, "45.1.1.1", "http", "bait", tok))
    sec.intel.db.execute(ins, (now - 60, "45.2.2.2", "ssh", "canary", tok))
    sec.vault.add([{"src": "入口", "t": now - 30, "ip": "45.3.3.3", "kind": "canary", "path": "/", "extra": json.dumps({"canary": [{"from": "45.1.1.1"}]})}])
    sec._stale()
    m = [m for m in sec.stories(now, fresh=True) if "45.2.2.2" in m.get("all_ips", ())]
    assert m and {"45.1.1.1", "45.2.2.2", "45.3.3.3"} <= set(m[0]["all_ips"])
