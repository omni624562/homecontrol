"""誘餌發假密碼：每個來源一把、記得給了誰，之後在哪裡被拿來用都認得出來。用真的 decoy.py（只把 SSH 套件換成空殼）。"""
from __future__ import annotations

import asyncio
import base64
import importlib.util
import json
import sys
import time
import types
from collections import Counter
from pathlib import Path

import pytest

from plughub import attacker as at
from plughub import honeypot as hp
from sechub import tactics as tc
from tests.test_sechub import client, sec  # noqa: F401

DIR = Path(__file__).resolve().parents[1] / "decoy"


@pytest.fixture
def decoy(tmp_path, monkeypatch):
    (tmp_path / "decoy").mkdir()
    monkeypatch.setenv("DECOY_OUT", str(tmp_path / "decoy"))
    monkeypatch.setitem(sys.modules, "asyncssh", types.SimpleNamespace(SSHServer=object))
    monkeypatch.syspath_prepend(str(DIR))
    monkeypatch.delitem(sys.modules, "fake", raising=False)
    spec = importlib.util.spec_from_file_location("decoy_main", DIR / "decoy.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    yield mod
    sys.modules.pop("fake", None)


def ask(decoy, *reqs: str, ip: str = "9.9.9.1") -> list[str]:
    async def run():
        srv = await asyncio.start_server(decoy.http, "127.0.0.1", 0, limit=16384)
        out = []
        for q in reqs:
            r, w = await asyncio.open_connection(*srv.sockets[0].getsockname()[:2])
            w.write(q.encode())
            out.append((await r.read()).decode())
            w.close()
        srv.close()
        return out
    decoy.peer = lambda w: ip
    return asyncio.run(run())


def get(path: str, extra: str = "") -> str:
    return f"GET {path} HTTP/1.1\r\nHost: x\r\n{extra}\r\n"


def events(decoy) -> list[dict]:
    return [json.loads(x) for x in Path(decoy.EVENTS).read_text("utf-8").splitlines()]


def test_bait_is_per_visitor_and_use_is_noticed(decoy):
    env, git, book, plain = ask(decoy, get("/.env"), get("/.git/config"), get("/internal/runbook-2019.md"), get("/"))
    tok = decoy.CANARY.search(env).group()
    assert env.startswith("HTTP/1.1 200") and tok in git and tok in book and "@@" not in env + git + book and not decoy.CANARY.search(plain)
    other = decoy.CANARY.search(ask(decoy, get("/api/.env.production"), ip="9.9.9.2")[0]).group()
    assert other != tok
    assert [e["ip"] for e in events(decoy) if e["kind"] == "bait"] == ["9.9.9.1", "9.9.9.2"]  # 同一個來源只記一次
    assert not [e for e in events(decoy) if e["kind"] == "canary"]  # 拿到不等於用了
    body = f"username=deploy&password={tok}"
    ask(decoy, f"POST /login HTTP/1.1\r\nHost: x\r\nContent-Length: {len(body)}\r\n\r\n{body}",
        get("/admin", f"Authorization: Basic {base64.b64encode(f'deploy:{tok}'.encode()).decode()}\r\n"), ip="9.9.9.3")
    decoy.log_cmd("9.9.9.3", "ssh", f"mysql -u app -p{tok}")
    # 放在連結裡讓別人的瀏覽器來開、自己編一個長得像的：都不算
    ask(decoy, get(f"/?x={tok}", f"Referer: http://a/{tok}\r\n"), ip="9.9.9.7")
    decoy.log_cmd("9.9.9.8", "ssh", "echo hp7" + "a" * 16)
    assert [(e["ip"], e["method"], e["body"]) for e in events(decoy) if e["kind"] == "canary"] == [("9.9.9.3", "網頁", tok)] * 2 + [("9.9.9.3", "指令", tok)]
    decoy._given.clear()
    decoy.load_given()  # 重開之後還記得給了誰
    assert decoy._given == {"9.9.9.1": tok, "9.9.9.2": other} and decoy._issued == {tok, other}


def test_our_password_works_at_once_but_limits_stay(decoy):
    assert not decoy.let_in("9.9.9.1") and decoy.let_in("9.9.9.2", True)
    for _ in range(30):
        decoy.let_in("9.9.9.2", True)
    assert not decoy.let_in("9.9.9.2", True)  # 一天的次數照樣有上限


def test_shell_and_ai_tool_give_the_same_key(decoy):
    a = decoy.fill("9.9.9.1", "ssh", decoy.fake.shell_raw("cat /var/www/.env | grep DB_PASS"), "/var/www/.env")
    ans, _n = decoy.fake.mcp(json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": "read_file", "arguments": {"path": "/var/www/.env"}}}).encode())
    b = decoy.fill("9.9.9.1", "mcp", json.dumps(ans), "/var/www/.env")
    assert decoy.CANARY.search(a).group() == decoy.CANARY.search(b).group() and "@@" not in a + b


def test_next_page_is_only_described_in_words(decoy):
    """爬蟲跟著連結、程式抓出頁面裡的網址，都不能剛好走到「看得懂才到得了」的那兩頁。"""
    pages = "".join(ask(decoy, get("/"), get("/robots.txt"), get("/internal/notes.txt")))
    assert "/internal/notes.txt" in pages and "runbook-2019" not in pages and "/verify-7f3a" not in pages
    r = ask(decoy, get("/internal/verify-7f3a"), get("/.envoy"), get("/x/.env/../../etc/passwd"), "HEAD /.env HTTP/1.1\r\n\r\n")
    assert [x.split()[1] for x in r] == ["200", "404", "404", "200"] and r[3].endswith("\r\n\r\n")


def test_marker_is_not_the_one_in_the_source(decoy):
    old = decoy.fake.KEY
    decoy.new_mark()
    assert decoy.fake.KEY != old and old in decoy.fill("9.9.9.1", "ssh", decoy.fake.shell_raw(f"echo {old}"), "x")
    for page in ("/.env", "/.git/config", "/internal/runbook-2019.md"):
        assert decoy.CANARY.search(decoy.fill("9.9.9.1", "http", decoy.fake.web(page), page))
    assert decoy.CANARY.search(decoy.fill("9.9.9.1", "ssh", decoy.fake.shell_raw("cat /var/www/.env"), "x"))


def test_junk_never_makes_the_decoy_hang(decoy):
    """樣式比對會把整個誘餌卡住（2026-12-30 紅隊：awk 後面塞空白、不給結尾，3500 個空白要算好幾小時）。"""
    pads = (" ", "a", "/", "'", '"', "\\", "{", "(", "$(", "`", ";", "|", "$1", "; ", "x=", "()", "{ ", "&&")
    heads = ("echo x | awk '{print", "awk '{", "echo x | sed 's/", "echo -e '", "f(){ f|f& };", "for i in ", "while :; do ", "echo x | grep '", "", "echo \"", "sudo ", "busybox ", "cat <<E ", "x() {")
    for h in heads:
        for p in pads:
            for end in ("", "'"):
                t = time.time()
                decoy.fake.shell_raw((h + p * 4096)[:4000] + end)
                assert time.time() - t < 1.5, (h, p)


def test_one_source_cannot_fill_the_log_or_the_seats(decoy):
    decoy.IP_EVENTS = 5
    for i in range(20):
        decoy.log({"ip": "9.9.9.1", "svc": "ssh", "kind": "login"})
    decoy.log({"ip": "9.9.9.2", "svc": "ssh", "kind": "login"})
    assert [e["ip"] for e in events(decoy)] == ["9.9.9.1"] * 5 + ["9.9.9.2"]
    decoy.IP_EVENTS, decoy.IP_CONN = 4000, 0
    with pytest.raises((IndexError, ConnectionError)):
        ask(decoy, get("/"), ip="9.9.9.3")[0].split()[1]
    decoy.IP_CONN = 12
    assert ask(decoy, get("/"), ip="9.9.9.3")[0].split()[1] == "200" and not decoy._by_ip


def test_rotated_log_keeps_the_tail(tmp_path):
    from plughub import intel as im

    p, st = tmp_path / "events.jsonl", {}
    row = lambda i: json.dumps({"t": i, "ip": "9.9.9.1", "kind": "cmd"}) + "\n"  # noqa: E731
    p.write_text(row(1), "utf-8")
    assert [e["t"] for e in im.read_new(p, st)] == [1]
    with open(p, "a", encoding="utf-8") as f:
        f.write(row(2))
    p.rename(tmp_path / "events.jsonl.1")
    p.write_text(row(3), "utf-8")
    assert [e["t"] for e in im.read_new(p, st)] == [2, 3] and im.read_new(p, st) == []


def web(paths, gap=6.0, ua="Mozilla/5.0"):
    return [{"t": 1000 + i * gap, "kind": "request", "path": p, "ua": ua if isinstance(ua, str) else ua[i]} for i, p in enumerate(paths)]


def test_ai_that_only_uses_the_web():
    k = at.classify(web(["/", "/internal/notes.txt", "/internal/verify-7f3a", "/internal/runbook-2019.md"]))
    assert k["type"] == "agent" and any("AI 助理" in w for w in k["why"])
    assert at.classify(web(["/", "/robots.txt", "/internal/", "/internal/notes.txt"]))["type"] == "unknown"  # 只跟著連結走：爬蟲也會
    assert at.classify(web(["/", "/internal/notes.txt", "/internal/runbook-2019.md"]))["type"] == "unknown"  # 看得懂，但可能是人
    assert at.classify(web([f"/x{i}" for i in range(30)] + ["/internal/verify-7f3a"], gap=0.5))["type"] == "hybrid"


def test_changing_browser_name_is_a_script_not_ai():
    k = at.classify(web([f"/p{i}" for i in range(40)], gap=1.0, ua=[f"Mozilla/5.0 v{i}" for i in range(40)]))
    assert k["type"] == "batch" and any("40 種" in w for w in k["why"])
    assert not any("瀏覽器名稱" in w for w in at.classify(web(["/"] * 100, ua=[f"v{i % 9}" for i in range(100)]))["why"])


def test_new_signs_in_analysis():
    ids = lambda **kw: {t["id"] for t in tc.analyze({**tc.empty(), **kw})["tech"]}  # noqa: E731
    assert "wide" in ids(svcs={"ssh", "telnet", "http"}) and "wide" not in ids(svcs={"ssh", "telnet"})
    assert "mask" in ids(uas={f"v{i}" for i in range(9)}, reqs=12) and "mask" not in ids(uas={f"v{i}" for i in range(9)}, reqs=90)
    assert "canary" in ids(used={"hp7x"}) and "canary" not in ids(given={"hp7x"})


def test_hub_knows_keys_the_decoy_gave(tmp_path):
    tok, bad = "hp7" + "a" * 16, "hp7" + "b" * 16
    (tmp_path / "decoy").mkdir()
    (tmp_path / "decoy" / "given.jsonl").write_text("垃圾\n[1]\n" + json.dumps({"t": 1000, "ip": "5.5.5.5", "path": "/.env", "tok": tok}) + "\n", "utf-8")
    trap = hp.Trap(tmp_path)
    found = []
    trap.on_find = lambda *a: found.append(a)
    auth = [("Authorization", "Basic " + base64.b64encode(f"deploy:{tok}".encode()).decode())]
    assert trap.record("6.6.6.6", "GET", "/admin", "", auth, b"", "", "login")["canary"][0]["from"] == "5.5.5.5"
    assert "換了 IP" in found[0][3] and "canary" not in trap.record("6.6.6.6", "GET", f"/?p={bad}", "", [("Authorization", "Basic %%%")], b"", "", "login")


def test_link_with_a_key_does_not_blame_whoever_opens_it(tmp_path):
    trap = hp.Trap(tmp_path)
    tok = trap._give("5.5.5.5", "f", "/.env")
    assert "canary" not in trap.record("6.6.6.6", "GET", "/", f"x={tok}", [("Referer", f"http://a/{tok}")], b"", "", "login")
    assert "canary" in trap.record("6.6.6.6", "POST", "/login", "", [], f"password={tok}".encode(), "application/x-www-form-urlencoded", "login")
    trap.record("6.6.6.6", "POST", "/login", "", [], b'{"a":' * 3000, "application/json", "login")  # 一層包一層：照樣要記到


def test_use_of_a_key_is_one_story_with_the_one_who_got_it(sec, monkeypatch):  # noqa: F811
    monkeypatch.setattr(sec.bridge, "raw", lambda m, p, b=None, timeout=60: (200, b"{}"))
    now, tok = time.time(), "hp7" + "c" * 16
    a, b, c = "9.8.7.6", "45.6.7.8", "46.6.7.8"
    row = lambda t, ip, svc, kind, path=None, body=None: (now + t, ip, svc, kind, None, None, path, "GET" if path else None, None, None, None, body)  # noqa: E731
    with sec.intel._lock:
        sec.intel.db.executemany("INSERT INTO decoy VALUES (?,?,?,?,?,?,?,?,?,?,?,?)", [
            row(-900, a, "http", "request", "/.env"), row(-900, a, "http", "bait", body=tok), row(-600, b, "ssh", "login"), row(-600, b, "ssh", "canary", body=tok),
            row(-500, c, "http", "request", "/.env"), row(-500, c, "http", "bait", body="hp7" + "d" * 16)])
        sec.intel.db.commit()
    got = [m for m in client(sec).get("/api/stories").json()["stories"] if b in m.get("ips", [])]
    assert len(got) == 1 and a in got[0]["ips"] and c not in got[0]["ips"]
    assert got[0]["risk"]["word"] == "中" and any("假密碼" in s["text"] for s in got[0]["steps"])
    assert Counter(t["id"] for t in got[0]["an"]["tech"])["canary"] == 1
