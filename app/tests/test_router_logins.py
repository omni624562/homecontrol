"""路由器的登入紀錄（管理頁、SSH）→ 安全巡查。"""

import time
from types import SimpleNamespace

from plughub import secwatch as sw

LOG = """Dec 12 15:00:17 HTTPD: [LOGIN][https][Web] successful (10.0.2.138)
Dec 12 15:01:02 HTTPD: [LOGIN][https][Web] failed (10.0.2.99)
Dec 12 15:01:09 HTTPD: [LOGIN][https][Web] captcha error (10.0.2.99)
Dec 12 15:33:04 dropbear[17547]: Pubkey auth succeeded for 'nan' with ssh-ed25519 key SHA256:abc from 10.0.2.77:38080
Dec 12 15:34:00 dropbear[17600]: Bad password attempt for 'admin' from 10.0.2.99:5555
Dec 12 15:35:00 dropbear[17601]: Login attempt for nonexistent user from 10.16.0.6:4444
Dec 12 15:36:00 dropbear[17602]: Password auth succeeded for 'nan' from 10.0.2.99:5556
Dec 12 15:36:01 kernel: something else"""


def test_parse():
    now = time.mktime((2026, 12, 12, 16, 0, 0, 0, 0, -1))
    rows = sw.parse_router_logins(LOG, now)
    assert [(r["what"], r["ip"]) for r in rows] == [
        ("web_ok", "10.0.2.138"), ("web_fail", "10.0.2.99"), ("web_fail", "10.0.2.99"), ("ssh_ok", "10.0.2.77"),
        ("ssh_fail", "10.0.2.99"), ("ssh_fail", "10.16.0.6"), ("ssh_ok", "10.0.2.99")]
    assert time.localtime(rows[0]["t"]).tm_year == 2026


def test_year_rollover():
    now = time.mktime((2027, 1, 1, 0, 5, 0, 0, 0, -1))
    rows = sw.parse_router_logins("Dec 31 23:59:00 HTTPD: [LOGIN][https][Web] successful (10.0.2.138)", now)
    assert time.localtime(rows[0]["t"]).tm_year == 2026


def test_records(tmp_path):
    w = sw.SecWatch.__new__(sw.SecWatch)
    w.s = {"keys": [], "findings": []}
    got = []
    w.add = lambda kind, key, title, detail, **k: got.append((key.split("-")[1], title, k.get("sev"))) or True
    w._dev_name = lambda ip: "LAPTOP" if ip == "10.0.2.138" else ip
    w.where = lambda ip: None
    now = time.mktime((2026, 12, 12, 16, 0, 0, 0, 0, -1))
    for x in sw.parse_router_logins(LOG, now):
        w._router_login_record(x, {"10.0.2.77"})
    kinds = [g[0] for g in got]
    assert kinds.count("web") == 1 and kinds.count("ssh") == 1 and kinds.count("fail") == 4  # 樹莓派自己的 SSH 不算
    assert ("ssh", "有人用 SSH 登入路由器", "high") in got
    assert any(t == "有人登入路由器的管理頁" and s == "mid" for _, t, s in got)


def test_typo_then_login_is_one_record():
    f = lambda t, what, ip="10.0.2.138": {"t": t, "what": what, "ip": ip}  # noqa: E731
    got = sw.typos([f(1, "web_fail"), f(12, "web_ok")])
    assert [(x["what"], x.get("typo")) for x in got] == [("web_ok", 1)]
    assert len(sw.typos([f(i, "web_fail") for i in range(4)] + [f(12, "web_ok")])) == 5  # 試了 4 次以上：照樣提醒
    assert len(sw.typos([f(1, "web_fail"), f(900, "web_ok")])) == 2 and len(sw.typos([f(1, "web_fail", "10.0.2.9"), f(5, "web_ok")])) == 2
    assert len(sw.typos([f(1, "ssh_fail"), f(5, "web_ok")])) == 2
