"""通知：LINE 這個月則數用完就先不送，只靠推播；下個月自動恢復。"""
from __future__ import annotations

import json

from plughub import notify


def _n(tmp_path, monkeypatch, fail):
    (tmp_path / "secrets.json").write_text(json.dumps({"line_token": "t"}))
    n = notify.Notifier(tmp_path / "secrets.json")
    calls, fanned = [], []
    n.listeners.append(lambda title, *a: fanned.append(title))

    def fake_line(token, path, body=None):
        calls.append(path)
        if fail[0]:
            raise fail[0]
        return {}

    monkeypatch.setattr(notify, "_line", fake_line)
    return n, calls, fanned


def test_quota_pauses_line_until_next_month(tmp_path, monkeypatch):
    fail = [notify.LineQuota("用完了")]
    n, calls, fanned = _n(tmp_path, monkeypatch, fail)
    month = ["2026-12"]
    monkeypatch.setattr(notify.time, "strftime", lambda fmt, *a: month[0])
    n.send_sync("垃圾車快到了", "剩 3 站")
    assert calls == ["message/broadcast"] and n.status()["paused"] and "推播" in n.status()["error"]
    n.send_sync("天氣", "下雨")
    assert calls == ["message/broadcast"]  # 這個月不再去問 LINE
    assert fanned == ["垃圾車快到了", "天氣"]  # 推播照送
    month[0], fail[0] = "2027-01", None  # 下個月：恢復
    n.send_sync("天氣", "晴")
    assert calls == ["message/broadcast"] * 2 and not n.status()["paused"]


def test_other_line_errors_do_not_pause(tmp_path, monkeypatch):
    fail = [notify.LineError("連不上 LINE")]
    n, calls, _ = _n(tmp_path, monkeypatch, fail)
    n.send_sync("a", "b")
    n.send_sync("a", "b")
    assert calls == ["message/broadcast"] * 2 and not n.status()["paused"]
