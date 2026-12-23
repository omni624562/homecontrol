import asyncio

import pytest

from plughub import nasver as nv

D = "An insufficient entropy vulnerability in login logic in Synology DiskStation Manager (DSM) before 7.2.1-69057-12, 7.2.2-72806-9, 7.3.2-86009-4 and 7.4-90075 allows remote attackers to x."


def test_parse_and_affected():
    assert nv.parse_ver("DSM 7.2.2-72806 Update 3") == (7, 2, 2, 72806, 3)
    assert nv.parse_ver("7.4-90075") == (7, 4, 0, 90075, 0) and nv.parse_ver("沒有") is None
    assert nv.ver_text((7, 2, 2, 72806, 3)) == "7.2.2-72806-3" and nv.ver_text((7, 4, 0, 90075, 0)) == "7.4-90075"
    assert nv.affected(D, (7, 2, 2, 72806, 3)) is True       # 同分支，更新 3 < 9
    assert nv.affected(D, (7, 2, 2, 72806, 9)) is False      # 剛好是修補版
    assert nv.affected(D, (7, 4, 1, 90080, 1)) is False      # 比全部修補版都新的分支
    assert nv.affected(D, (7, 1, 1, 42962, 6)) is True       # 沒列的舊分支
    assert nv.affected(D, (7, 3, 0, 81168, 0)) is True       # 沒列、比最新修補版舊
    assert nv.affected("A vulnerability in DSM allows remote attackers to x.", (7, 2, 2, 72806, 3)) is None
    assert nv.affected("… before 7.2.2-72806-5 and 7.3.1-86003-1 allows …", (7, 2, 2, 72806, 5)) is False


def test_clean_url_only_lan():
    assert nv.clean_url("10.0.2.42:5001") == "https://10.0.2.42:5001"
    assert nv.clean_url("http://192.168.1.5:5000/webman/") == "http://192.168.1.5:5000"
    for bad in ("https://example.com", "https://8.8.8.8:5001", "ftp://10.0.0.1", "https://127.0.0.1:8443", ""):
        with pytest.raises(ValueError):
            nv.clean_url(bad)


def test_dsm_info_login_read_logout(monkeypatch):
    calls = []

    def fake(url, path, params, timeout=15):
        calls.append((path, params["method"], "passwd" in params))
        if params["method"] == "login":
            return {"success": True, "data": {"sid": "S"}} if params["passwd"] == "ok" else {"success": False, "error": {"code": 403}}
        if params["method"] == "getinfo":
            return {"success": True, "data": {"model": "DS218+", "version_string": "DSM 7.2.2-72806 Update 3"}}
        return {"success": True}
    monkeypatch.setattr(nv, "_call", fake)
    assert nv.dsm_info("https://10.0.2.42:5001", "u", "ok") == {"model": "DS218+", "version": "7.2.2-72806-3", "ver": [7, 2, 2, 72806, 3]}
    assert [c[1] for c in calls] == ["login", "getinfo", "logout"]
    with pytest.raises(RuntimeError, match="兩步驟"):
        nv.dsm_info("https://10.0.2.42:5001", "u", "bad")


def test_nas_flow_in_secwatch(app_module, monkeypatch, tmp_path):
    """加一台 NAS：登入成功才存；密碼只在 secrets.json、不出現在狀態裡；會中的漏洞記一筆，補好的不記；拿掉時密碼也刪。"""
    w = app_module.hub.secwatch
    monkeypatch.setattr(w, "save", lambda: None)
    monkeypatch.setattr(w, "_secret_file", lambda: tmp_path / "secrets.json")
    monkeypatch.setitem(w.s, "nas", [])
    monkeypatch.setitem(w.s, "findings", [])
    monkeypatch.setitem(w.s, "keys", [])
    monkeypatch.setitem(w.s, "cve", {"items": [{"id": "CVE-1", "score": 9.8, "model": "DiskStation Manager", "desc": D},
                                               {"id": "CVE-2", "score": 8.0, "model": "DiskStation Manager", "desc": "… before 7.2.2-72806-1 allows …"},
                                               {"id": "CVE-3", "score": 9.0, "model": "GS1200", "desc": D}]})
    import importlib
    monkeypatch.setattr(importlib.import_module("plughub.nasver"), "dsm_info", lambda url, user, pw: (_ for _ in ()).throw(RuntimeError("帳號或密碼不對")) if pw != "ok" else {"model": "DS218+", "version": "7.2.2-72806-3", "ver": [7, 2, 2, 72806, 3]})
    with pytest.raises(RuntimeError):
        asyncio.run(w.nas_set("10.0.2.42:5001", "u", "bad"))
    assert w.s["nas"] == [] and not (tmp_path / "secrets.json").exists()
    asyncio.run(w.nas_set("10.0.2.42:5001", "u", "ok"))
    st = w.status()
    assert st["nas"][0]["version"] == "7.2.2-72806-3" and st["nas"][0]["hits"] == 1 and "ok" not in str(st["nas"])
    assert [c.get("mine") for c in w.s["cve"]["items"]] == ["hit", "fixed", None]
    f = [f for f in w.s["findings"] if f["kind"] == "cve"]
    assert len(f) == 1 and "1 個還沒補" in f[0]["title"] and "CVE-1" in f[0]["detail"] and "CVE-2" not in f[0]["detail"]
    assert w._nas_pw() == {"https://10.0.2.42:5001": "ok"} and oct((tmp_path / "secrets.json").stat().st_mode)[-3:] == "600"
    w.nas_del("https://10.0.2.42:5001")
    assert w.s["nas"] == [] and w._nas_pw() == {} and "mine" not in w.s["cve"]["items"][0]


def test_unmentioned_major_is_unknown():
    assert nv.affected("in DSM before 7.1.1-42962-10 and 7.4.1-90080-2 allows x", (6, 2, 4, 25556, 9)) is None
