"""Claude 判定是真的 → 叫主程式封鎖來源；家人標誤報 → 解除；每天總結。"""

import asyncio
import importlib
from datetime import date
from types import SimpleNamespace

from plughub import secai
from plughub import secwatch as sw


def _sw(tmp_path, monkeypatch, verdict="real"):
    sent = []
    hub = SimpleNamespace(store=SimpleNamespace(dir=tmp_path, data={}, save=lambda: None), plugs={}, name=lambda p: "",
                          notifier=SimpleNamespace(send=lambda *a: sent.append(a), mark=lambda *a: None),
                          netwatch=SimpleNamespace(ip_names=lambda: {}), assistant=SimpleNamespace(configured=True))
    w = sw.SecWatch(hub, tmp_path)
    w.s["ai"] = {"on": True, "since": 0}
    w.sent = sent

    async def judge(*a, **k):
        return {"v": verdict, "text": "同一個來源一直試"}, 0.0003

    # conftest 會把 plughub 從 sys.modules 清掉重載：現在真的會被 import 到的那一份也要換
    for m in (secai, importlib.import_module("plughub.secai")):
        monkeypatch.setattr(m, "judge", judge)
    return w


def test_real_verdict_blocks_recorded_source_only(tmp_path, monkeypatch):
    w = _sw(tmp_path, monkeypatch)
    asked = []

    async def on_real(f):
        asked.append(f["src"])
        return {"ip": f["src"], "t": 1, "days": 30}

    w.on_real = on_real
    # 內容裡有攻擊者寫的另一個 IP：不能拿來封
    w.add("trap", "k1", "有人拿誘餌裡的假密碼回來用", "45.61.187.99 叫了 /x?ip=8.8.8.8", src="45.61.187.99")
    w.add("host", "k2", "樹莓派多開了埠", "tcp 1234，跟 9.9.9.9 無關")  # 沒有來源：不會叫
    asyncio.run(w._ai())
    asyncio.run(w._ai())
    assert asked == ["45.61.187.99"]
    f = w.s["findings"][0]
    assert f["block"]["ip"] == "45.61.187.99" and "block" not in w.s["findings"][1]
    # 家人標成誤報 → 解除
    off = []
    w.on_unblock = off.append
    w.mark(f["t"], f["title"], "false")
    assert off == ["45.61.187.99"] and f["block"]["off"]


def test_not_real_does_not_block(tmp_path, monkeypatch):
    w = _sw(tmp_path, monkeypatch, verdict="unsure")
    asked = []

    async def on_real(f):
        asked.append(f)

    w.on_real = on_real
    w.add("trap", "k1", "t", "d", src="45.61.187.99")
    asyncio.run(w._ai())
    assert asked == [] and w.s["findings"][0]["ai"]["v"] == "unsure"


def test_daily_only_records_when_unusual(tmp_path, monkeypatch):
    w = _sw(tmp_path, monkeypatch)
    got = {"unusual": False, "text": "今天跟平常一樣"}

    async def fn():
        return dict(got)

    w.daily_fn = fn
    asyncio.run(w._daily())
    assert w.s["daily"]["day"] == date.today().isoformat() and w.s["daily"]["text"] == "今天跟平常一樣"
    assert not w.s["findings"] and not w.sent
    got.update(unusual=True, text="同一夥人換了 5 個台灣的 IP 一直試登入")
    asyncio.run(w._daily())
    assert w.s["findings"][-1]["kind"] == "daily" and len(w.sent) == 1  # 這一類預設會通知
    assert w.s["daily"]["unusual"] is True

    async def bad():
        raise RuntimeError("沒網路")

    w.daily_fn = bad
    asyncio.run(w._daily())
    assert w.s["daily"]["error"] == "沒網路" and w.s["daily"]["text"]  # 上次的還留著


def test_daily_skips_records_family_already_cleared(tmp_path, monkeypatch):
    w = _sw(tmp_path, monkeypatch)
    w.add("host", "p1", "樹莓派多開了埠", "tcp 10871 本機")
    w.add("trap", "t1", "有人進了 App 的誘餌", "試了 /admin", src="45.61.187.99")
    w.add("host", "p2", "樹莓派多開了埠", "tcp 4173 本機")
    w.s["findings"][0]["mark"] = {"v": "false", "by": "user", "t": 1}
    w.s["findings"][1]["mark"] = {"v": "real", "by": "user", "t": 1}
    w.s["findings"][2]["mark"] = {"v": "drill", "by": "user", "t": 1}
    got = w.daily_records(__import__("time").time())
    assert [r["title"] for r in got] == ["有人進了 App 的誘餌"] and got[0]["family_says"] == "real"
    assert "家人標成誤報或演練的已經先拿掉" in secai.DAILY_SYSTEM
    assert __import__("re").fullmatch(r"\d\d/\d\d \d\d:\d\d", got[0]["when"])  # 跨兩天：要有日期
    assert "寫出日期和時間" in secai.DAILY_SYSTEM


def test_api_run_daily_now(app_module, monkeypatch):
    """早上的每天總結失敗了（例如金鑰失效）：可以現在重跑一次。"""
    import asyncio

    from fastapi.testclient import TestClient

    hub, sw = app_module.hub, app_module.hub.secwatch
    c = TestClient(app_module.app, base_url="http://hub:8100")
    token, _ = app_module.auth.pair(app_module.auth.new_code())
    c.cookies.set("plughub_token", token)
    monkeypatch.setattr(type(app_module.assistant), "configured", property(lambda self: False))
    assert c.post("/api/secwatch/run", json={"what": "daily"}).status_code == 400  # 沒有金鑰
    monkeypatch.setattr(type(app_module.assistant), "configured", property(lambda self: True))

    async def fn():
        return {"unusual": False, "text": "外面很安靜"}

    sw.daily_fn = fn
    sw.s["daily"] = {"day": "x", "error": "invalid x-api-key"}
    spawned = []
    monkeypatch.setattr(hub, "_spawn", spawned.append)
    assert c.post("/api/secwatch/run", json={"what": "daily"}).status_code == 200
    asyncio.run(spawned.pop())  # 背景工作：請求回來之後才跑
    assert sw.s["daily"]["text"] == "外面很安靜" and "error" not in sw.s["daily"] and sw.daily_busy is False
    sw.daily_busy = True
    assert c.post("/api/secwatch/run", json={"what": "daily"}).status_code == 409
