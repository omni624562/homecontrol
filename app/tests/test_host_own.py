import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace

from plughub import secwatch as sw


def _sw(tmp_path):
    hub = SimpleNamespace(store=SimpleNamespace(dir=tmp_path), notifier=None)
    return sw.SecWatch(hub, tmp_path)


BASE = {"keys": {"/home/nan/.ssh/authorized_keys": ["me abc"]}, "users": ["nan", "root"], "sudo": {"/etc/sudoers": "1"},
        "ports": ["tcp 22"], "cron": {}, "units": {"a.service": "1"}, "container": [], "self": "s1"}


def _feed(w, tmp_path, at, tw):
    (tmp_path / "hoststatus.json").write_text(json.dumps({"at": at, "tripwire": tw}))
    w._host()


def test_host_own_changes_and_wording(tmp_path):
    """看得出是誰改的 → 收起來（自己的改動）；預告過 → 收起來；其他：金鑰、帳號、sudo、對外的埠很嚴肅，本機埠、排程、服務請人查。"""
    w = _sw(tmp_path)
    _feed(w, tmp_path, 100, BASE)
    cur = dict(BASE, units={"a.service": "2"}, self="s2", ports=["tcp 22", "tcp 4173 本機", "tcp 5000 本機"],
               keys={"/home/nan/.ssh/authorized_keys": ["me abc", "evil def"]}, cron={"/var/spool/cron/crontabs/nan": "x"},
               why={"a.service": "系統自動更新（systemd）", "self": "跟著 App 更新（版本 abc123）", "tcp 4173 本機": "Claude 的工作階段開的",
                    "evil def": "假的原因（金鑰不能被解釋掉）"})
    _feed(w, tmp_path, 200, cur)
    f = {x["title"]: x for x in w.s["findings"]}
    assert f["自己的改動：樹莓派的系統服務被改了"]["bg"] and "系統自動更新" in f["自己的改動：樹莓派的系統服務被改了"]["detail"]
    assert f["自己的改動：檢查樹莓派的那支程式被改了"]["bg"]
    key = f["樹莓派多了一把 SSH 金鑰"]
    assert not key.get("bg") and key["sev"] == "high" and "闖進來" in key["detail"] and "不用理" not in key["detail"]
    port = f["樹莓派多開了埠"]  # 5000 沒有原因 → 整筆照常記
    assert not port.get("bg") and port["sev"] == "mid" and "要查是誰加的" in port["detail"]
    assert f["樹莓派多了排程"]["sev"] == "mid"
    assert all("不用理" not in x["detail"] for x in w.s["findings"])


def test_host_expected_still_works(tmp_path):
    w = _sw(tmp_path)
    _feed(w, tmp_path, 100, BASE)
    w.s["expect"] = [{"what": "port", "value": "4173", "why": "預覽", "at": 150, "until": 300}]
    _feed(w, tmp_path, 200, dict(BASE, ports=["tcp 22", "tcp 4173 本機"]))
    assert [(x["title"], x.get("bg")) for x in w.s["findings"]] == [("預告過：樹莓派多開了埠", True)]


def test_drill_mark(tmp_path):
    """演習：收起來、不算待處理、不算進準不準。"""
    w = _sw(tmp_path)
    w.add("host", "k1", "樹莓派多了排程", "x", sev="mid")
    w.add("host", "k2", "樹莓派多了系統服務", "y")
    t = w.s["findings"][0]["t"]
    w.mark(t, "樹莓派多了排程", "drill")
    w.mark(t, "樹莓派多了系統服務", "false")
    assert sw.folded(w.s["findings"][0])
    assert sw.accuracy(w.s["findings"], "host") == {"marked": 1, "false": 1, "advice": "wait"}
    try:
        w.mark(t, "樹莓派多了排程", "maybe")
        raise AssertionError
    except ValueError:
        pass


def _hs():
    spec = importlib.util.spec_from_file_location("hoststatus", Path(__file__).parent.parent / "hosttools" / "hoststatus.py")
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def test_dpkg_recent(tmp_path):
    m = _hs()
    log = tmp_path / "dpkg.log"
    log.write_text("""2026-12-10 06:14:01 upgrade dbus:arm64 1.14.10-1~deb12u1 1.14.10-1~deb12u2
2026-12-10 06:14:02 status installed dbus:arm64 1.14.10-1~deb12u2
2026-12-10 08:43:11 trigproc libc-bin:arm64 2.36 <none>
2026-12-10 08:43:12 status installed sgml-base:all 1.31
2026-12-09 01:00:00 status installed old-pkg:all 1
broken line
""")
    since = m.datetime(2026, 12, 10, 6, 0).timestamp()
    assert m.dpkg_recent(since, log) == {"dbus", "sgml-base"}
    assert m.dpkg_recent(m.datetime(2026, 12, 10, 8, 0).timestamp(), log) == {"sgml-base"}
    assert m.dpkg_recent(0, tmp_path / "missing.log") == set()


def test_ide_port_needs_matching_lock(tmp_path):
    """VS Code 裡 Claude Code 開的本機埠：要有它自己的 lock 檔，而且寫的程式真的是在聽的程式（或上層）。"""
    spec = importlib.util.spec_from_file_location("hoststatus", Path(__file__).parent.parent / "hosttools" / "hoststatus.py")
    hs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hs)
    home = tmp_path / "nan"
    (home / ".claude" / "ide").mkdir(parents=True)
    (home / ".claude" / "ide" / "10871.lock").write_text(json.dumps({"pid": 500, "ideName": "Visual Studio Code"}))
    tree = {700: 600, 600: 500, 500: 2, 900: 2}
    up = lambda p: tree.get(p, 0)  # noqa: E731
    assert hs.ide_port("10871", 700, [home], parent=up)  # 上層是 lock 裡寫的程式
    assert hs.ide_port("10871", 500, [home], parent=up)
    assert not hs.ide_port("10871", 900, [home], parent=up)  # 別的程式佔了同一個埠號
    assert not hs.ide_port("10872", 700, [home], parent=up)  # 沒有這個埠的 lock
    (home / ".claude" / "ide" / "10873.lock").write_text("not json")
    assert not hs.ide_port("10873", 700, [home], parent=up)
    (home / ".claude" / "ide" / "10874.lock").symlink_to(home / ".claude" / "ide" / "10871.lock")
    assert not hs.ide_port("10874", 700, [home], parent=up)  # 連結不算


def test_own_nas_version_check_is_not_news():
    """2027-01-02 03:57：資安中心問 NAS 版本時開了幾秒 udp 9999，被說成有人闖進來。別的埠照樣報。"""
    from plughub import secwatch as sw

    known = set(sw.DECOY_PORTS)
    assert sw.host_diff({"ports": []}, {"ports": ["udp 9999"]}, known) == []
    assert [x[0] for x in sw.host_diff({"ports": []}, {"ports": ["udp 9999", "udp 9998"]}, known)] == ["樹莓派多開了埠"]
