"""資安中心和家庭中控的通知分得開：標題、圖示、分類、點了開哪裡。"""
from __future__ import annotations

import time

import pytest

pytest.importorskip("fastapi")

from plughub import notify  # noqa: E402
from sechub.bridge import HEADER  # noqa: E402
from tests.test_passkey import mk, mod  # noqa: E402,F401


@pytest.fixture
def real(mod, monkeypatch):  # noqa: F811
    n = mod.hub.notifier
    monkeypatch.setattr(n, "send", notify.Notifier.send.__get__(n))  # 測試工具平常把通知關掉


@pytest.fixture
def phones(mod, monkeypatch, real):  # noqa: F811
    sent = []
    monkeypatch.setattr(mod, "_push_one", lambda d, p, ttl: sent.append((d["name"], {**p, "ttl": ttl})))
    monkeypatch.setattr(mod.auth, "devices", [{"id": n, "name": n, "hash": n, "push": {"x": 1}, "push_cats": c, "push_split": True} for n, c in (("爸爸", ["urgent", "other", "sec"]), ("媽媽", ["urgent", "other"]), ("平板", ["family"]))])

    def got():
        time.sleep(0.2)
        out = sorted(sent, key=lambda x: x[0])
        sent.clear()
        return out
    return got


def test_security_is_its_own_kind(mod, phones):  # noqa: F811
    mod.hub.notifier.sec("家裡有裝置在找目標：插座", "x", "high")
    (who, p), = phones()
    assert who == "爸爸" and p["title"] == notify.SEC + "家裡有裝置在找目標：插座" and "資安中心" in p["title"]
    assert p["sec"] == "#story" and p["url"] == "/#security" and p["actions"][0]["title"] == "打開資安中心" and p["tag"].startswith("sec:")
    mod.hub.notifier.send("垃圾車快到了", "x")
    r = phones()
    assert [w for w, _ in r] == ["媽媽", "爸爸"] and all("sec" not in p and "資安中心" not in p["title"] for _, p in r)  # 上一則的標記不會留到下一則


def test_urgent_security_reaches_urgent_phones(mod, phones):  # noqa: F811
    mod.hub.notifier.sec("電腦有挖礦程式", "x", "urgent", "inside")
    r = phones()
    assert [w for w, _ in r] == ["媽媽", "爸爸"] and all(p["sec"] == "#inside" and p["title"].startswith(notify.SEC) for _, p in r)


def test_line_shows_who_sent_it(mod, monkeypatch, real):  # noqa: F811
    line = []
    n = mod.hub.notifier
    monkeypatch.setattr(n, "_token", lambda: "t")
    monkeypatch.setattr(n, "_push", lambda t, m, p: line.append(t))
    n.sec("封條對不起來", "x")
    time.sleep(0.1)
    n.send("這週的家", "x")
    time.sleep(0.2)
    assert line == [notify.SEC + "封條對不起來", "這週的家"]


def test_bridge_notifications_are_marked(mod, phones):  # noqa: F811
    c = mk(mod, ("127.0.0.1", 1))
    h = {HEADER: mod.sec.key}
    c.post("/api/bridge/notify", headers=h, json={"title": "證據", "text": "x", "level": "high", "tab": "vault"})
    assert phones()[0][1]["sec"] == "#vault"
    c.post("/api/bridge/notify", headers=h, json={"title": "證據", "text": "x", "level": "high", "tab": "//evil.example"})
    assert phones()[0][1]["sec"] == "#story"


def test_split_keeps_what_people_got(mod, monkeypatch):  # noqa: F811
    ds = [{"push_cats": ["urgent", "other"]}, {"push_cats": ["family"]}, {"push_cats": ["other"], "push_split": True}, {}]
    monkeypatch.setattr(mod.auth, "devices", ds)
    monkeypatch.setattr(mod.auth, "save", lambda: None)
    mod._split_sec()
    mod._split_sec()
    assert [d.get("push_cats") for d in ds] == [["urgent", "other", "sec"], ["family"], ["other"], None]


def test_important_ones_wait_for_the_phone(mod, phones):  # noqa: F811
    n = mod.hub.notifier
    n.sec("x", "x")
    n.send("⚠️ 關不掉！", "x", "urgent")
    assert {p["ttl"] for _, p in phones()} == {86400}
    n.send("垃圾車快到了", "x")
    r = phones()
    assert {p["ttl"] for _, p in r} == {7200} and abs(r[0][1]["t"] / 1000 - time.time()) < 5


def test_codes_still_expire_quickly(tmp_path):
    from plughub import push as pm
    from tests.test_push import Browser
    p, sub = pm.Push(tmp_path), Browser().sub
    assert p.request(sub, {}).get_header("Ttl") == "600" and p.request(sub, {}, 86400).get_header("Ttl") == "86400"
