import asyncio
import json
from types import SimpleNamespace

from plughub import attacknotes as an


ROWS = [
    {"t": 1796800000, "ip": "5.5.5.1", "kind": "trap", "path": "/.env", "ua": "evil-scanner/1.0", "fp": "aaaa1111", "extra": {"cred": ["admin:123"]}},
    {"t": 1796803600, "ip": "5.5.5.2", "kind": "trap", "path": "/.git/config", "ua": "evil-scanner/1.0", "fp": "aaaa1111", "extra": {"urls": ["http://bad.example/x.sh"]}},
    {"t": 1796900000, "ip": "6.6.6.6", "kind": "probe", "path": "/cgi-bin/luci", "ua": None, "fp": None},
]
INFO = {"5.5.5.1": {"org": "Evil Hosting"}, "5.5.5.2": {"org": "Evil Hosting"}, "6.6.6.6": {"org": "Palo Alto Networks"}}


def test_summarize_groups_by_tool():
    g = an.summarize(ROWS, INFO.get, lambda i: "research" if "Palo" in (i or {}).get("org", "") else "scan")
    assert g[0]["fp"] == "aaaa1111" and g[0]["ips"] == 2 and g[0]["orgs"] == ["Evil Hosting"] and g[0]["tried_users"] == ["admin"]
    assert g[0]["download_urls"] == ["http://bad.example/x.sh"] and set(g[0]["paths"]) == {"/.env", "/.git/config"}
    assert g[1]["type"] == "research" and "fp" not in g[1]


def test_clean_limits_and_validates():
    old = [{"id": "envhunt", "first": 1, "seen": 2, "match": {"fps": ["oldfp"]}}]
    got = [{"id": "EnvHunt!", "name": "找 .env" * 20, "what": "x", "status": "weird", "affects_home": "yes", "advice": "a",
            "match": {"fps": ["aaaa1111", "made-up", "oldfp"], "orgs": ["Evil Hosting"]}},
           {"id": "envhunt", "name": "dup", "what": "y", "status": "new", "affects_home": "no", "advice": ""},
           "junk", {"id": "", "name": "no id"}]
    c = an.clean(got, old, {"aaaa1111"}, 100)
    assert len(c) == 1 and c[0]["id"] == "envhunt" and len(c[0]["name"]) == 40 and c[0]["status"] == "ongoing"
    assert c[0]["match"]["fps"] == ["aaaa1111", "oldfp"] and c[0]["first"] == 1 and c[0]["seen"] == 100


class FakeClient:
    seen: list = []
    reply: dict = {}

    def __init__(self, **kw):
        self.messages = self

    async def create(self, **kw):
        FakeClient.seen.append(kw)
        usage = SimpleNamespace(input_tokens=1000, output_tokens=200, cache_creation_input_tokens=0, cache_read_input_tokens=0)
        return SimpleNamespace(usage=usage, content=[SimpleNamespace(type="tool_use", name="notebook", input=FakeClient.reply)])


def _assistant(cap=0, used=0):
    return SimpleNamespace(status=lambda: {"cap": cap, "month_usd": used, "model": "m"}, _secrets=lambda: {"anthropic_api_key": "k"}, _track=lambda m, u: 0.01)


def test_run_updates_and_alerts_new_home_targets(tmp_path, monkeypatch):
    monkeypatch.setattr(an.anthropic, "AsyncAnthropic", FakeClient)
    n = an.AttackNotes(tmp_path, _assistant(), clock=lambda: 1797000000)
    assert n.due()
    FakeClient.reply = {"week_summary": "有一夥人在找設定檔", "campaigns": [
        {"id": "envhunt", "name": "找設定檔", "what": "偷 .env", "status": "new", "affects_home": "no", "advice": "不用處理", "match": {"fps": ["aaaa1111"]}},
        {"id": "dsm", "name": "打 DSM", "what": "DSM 漏洞", "status": "new", "affects_home": "yes", "advice": "更新 DSM", "match": {"orgs": ["Bad ISP"]}}]}
    groups = an.summarize(ROWS, INFO.get, lambda i: "scan")
    alerts = asyncio.run(n.run(groups, ["Synology DS220+ DSM 7.1"], lambda t: t.replace("Evil", "家裡")))
    assert [c["id"] for c in alerts] == ["dsm"] and not n.due()
    ask = FakeClient.seen[-1]["messages"][0]["content"]
    assert "<week>" in ask and "家裡 Hosting" in ask and "DSM 7.1" in ask and FakeClient.seen[-1]["tool_choice"]["name"] == "notebook"
    again = an.AttackNotes(tmp_path, _assistant())
    assert again.status()["summary"] == "有一夥人在找設定檔" and again.status()["campaigns"][0]["id"] == "dsm"  # 會中的排前面
    assert [c["id"] for c in again.match({"aaaa1111"}, set(), set())] == ["envhunt"]
    assert [c["id"] for c in again.match(set(), {"Bad ISP"}, set())] == ["dsm"]
    # 第二週：同一個行動還是 yes → 不再記一筆
    n.clock = lambda: 1797000000 + an.EVERY
    assert asyncio.run(n.run(groups, [], lambda t: t)) == []


def test_run_respects_cap_and_retries_later(tmp_path, monkeypatch):
    n = an.AttackNotes(tmp_path, _assistant(cap=5, used=5), clock=lambda: 1797000000)
    try:
        asyncio.run(n.run([{"fp": "aa", "ips": 1}], [], lambda t: t))
        raise AssertionError
    except RuntimeError:
        pass
    monkeypatch.setattr(an.anthropic, "AsyncAnthropic", FakeClient)
    FakeClient.reply = {"oops": 1}
    n.assistant = _assistant()
    try:
        asyncio.run(n.run([{"fp": "aa", "ips": 1}], [], lambda t: t))
        raise AssertionError
    except ValueError:  # 筆記格式不對
        pass
    assert n.s["error"] and not n.due()  # 失敗：6 小時後再試
    n.clock = lambda: 1797000000 + 6 * 3600 + 1
    assert n.due()


def test_rules_and_baits_flow(tmp_path, monkeypatch):
    """Claude 提的規則、假頁面：只收看過的指紋／業者、合法網址、已有範本；建議中只數不記；開了才記、才上線；關掉就停。"""
    monkeypatch.setattr(an.anthropic, "AsyncAnthropic", FakeClient)
    n = an.AttackNotes(tmp_path, _assistant(), clock=lambda: 1797000000)
    n.taken = lambda p: p in ("/.env", "/api/x")
    FakeClient.reply = {"week_summary": "s", "campaigns": [], "rule_ideas": [
        {"type": "fp", "value": "aaaa1111", "why": "一直回來"}, {"type": "fp", "value": "notseen", "why": "x"},
        {"type": "org", "value": "Evil Hosting", "why": "在找密碼"}, {"type": "path", "value": "/WP-Login.php", "why": "找 WordPress"},
        {"type": "path", "value": "nope", "why": "x"}, {"type": "evil", "value": "/x", "why": "x"}],
        "bait_ideas": [{"path": "/wp-login.php?x=1", "page": "login", "why": "常被找"}, {"path": "/.env", "page": "env", "why": "已經有"},
                       {"path": "/api/x", "page": "login", "why": "App 的"}, {"path": "/y", "page": "html", "why": "沒有這種範本"}]}
    asyncio.run(n.run(an.summarize(ROWS, INFO.get, lambda i: "scan"), [], lambda t: t))
    assert [(r["type"], r["value"], r["state"]) for r in n.s["rules"]] == [("fp", "aaaa1111", "proposed"), ("org", "Evil Hosting", "proposed"), ("path", "/wp-login.php", "proposed")]
    assert [(b["path"], b["page"]) for b in n.s["baits"]] == [("/wp-login.php", "login")]
    # 建議中：只數，不記、不上線
    assert n.check("5.5.5.9", "aaaa1111", "/", None) == [] and n.s["rules"][0]["hits"] == 1
    assert n.bait("/wp-login.php") is None and n.s["baits"][0]["hits"] == 1
    fp_rule = n.s["rules"][0]["id"]
    n.set_state(fp_rule, "on")
    n.set_state(n.s["baits"][0]["id"], "on")
    assert [r["id"] for r in n.check("5.5.5.9", "aaaa1111", "/WP-LOGIN.php?a", "Other")] == [fp_rule]  # 網址規則還在建議中
    assert n.bait("/wp-login.php?a=1") == "login"
    n.flush()
    again = an.AttackNotes(tmp_path, _assistant())
    assert again.s["rules"][0]["hits"] == 2 and again.s["rules"][2]["hits"] == 1
    n.set_state(fp_rule, "off")
    assert n.check("5.5.5.9", "aaaa1111", "/", None) == []
    try:
        n.set_state(fp_rule, "maybe")
        raise AssertionError
    except ValueError:
        pass
    # 下一週 Claude 又提一樣的：不重複
    n.clock = lambda: 1797000000 + an.EVERY
    asyncio.run(n.run(an.summarize(ROWS, INFO.get, lambda i: "scan"), [], lambda t: t))
    assert len(n.s["rules"]) == 3 and len(n.s["baits"]) == 1
    assert "<rules>" in FakeClient.seen[-1]["messages"][0]["content"]


def test_trap_uses_bait_page():
    from plughub import honeypot as hp
    t = hp.Trap.__new__(hp.Trap)
    t.extra_page = lambda p: "env" if p == "/wp-config.php.bak" else None
    assert (t.extra_page("/wp-config.php.bak") or hp.page_for("GET", "/wp-config.php.bak")) == "env"
    assert hp.page_for("GET", "/wp-config.php.bak") == "slow"


def test_api_bait_page_and_rule_record(app_module, monkeypatch):
    """從外面直接敲 IP：家人開過的假頁面會用上；符合開著的規則 → 安全巡查記一筆（rule）。"""
    from starlette.testclient import TestClient
    m = app_module
    out_ip = ("203.0.113.9", 5555)
    monkeypatch.setattr(m.remotemod, "is_outside", lambda h, *a: h == out_ip[0])
    monkeypatch.setattr(m.remote, "sync_host", lambda: "home.example.org")
    monkeypatch.setattr(m.guardmod, "lookup", lambda ip, *a: {"country": "ZZ"})
    added = []
    monkeypatch.setattr(m.hub.secwatch, "add", lambda *a, **k: added.append(a) or True)
    monkeypatch.setattr(m.notes, "save", lambda: None)
    monkeypatch.setitem(m.notes.s, "baits", [{"id": "b1", "path": "/wp-config.php.bak", "page": "env", "why": "x", "state": "on", "at": 1, "hits": 0}])
    monkeypatch.setitem(m.notes.s, "rules", [{"id": "r1", "type": "path", "value": "/wp-config", "why": "在找設定檔", "state": "on", "at": 1, "hits": 0}])

    async def app(scope, receive, send):
        await m.app({**scope, "client": out_ip}, receive, send)
    c = TestClient(app, base_url="https://198.51.100.1:9443")  # 直接敲 IP → 陷阱
    r = c.get("/wp-config.php.bak")
    assert r.status_code == 200 and "=" in r.text  # 假的設定檔（裡面是假密碼）
    assert any(a[0] == "rule" and "/wp-config.php.bak" in a[3] and "在找設定檔" in a[3] for a in added)
    assert m.notes.s["baits"][0]["hits"] == 1


def test_notes_run_hides_home_ip(app_module, monkeypatch):
    """送給 Claude 之前：家裡的對外 IP（對方敲的位址、陷阱記到的）和網址都遮掉。"""
    m = app_module
    home_ip = "198.51.100.7"
    rows = [{"t": 1797000000, "ip": "203.0.113.9", "kind": "trap", "path": "/", "ua": "x", "fp": "f1", "host": home_ip,
             "extra": {"urls": [f"https://{home_ip}:9443/"]}}]
    monkeypatch.setattr(m.evidence, "query", lambda **k: rows)
    monkeypatch.setattr(m.remotemod, "is_outside", lambda h, *a: h == "203.0.113.9")
    monkeypatch.setattr(m.hub.secwatch, "ai_home", lambda: {"home.example.org"})
    seen = {}

    async def fake_run(groups, models, redact):
        seen["text"] = redact(json.dumps(groups, ensure_ascii=False))
        return []
    monkeypatch.setattr(m.notes, "run", fake_run)
    asyncio.run(m._notes_run())
    assert home_ip not in seen["text"] and "家裡" in seen["text"]


def test_empty_week_skips_claude(tmp_path):
    """這週沒有人來：不問 Claude，舊的行動改成安靜。"""
    import asyncio
    n = an.AttackNotes(tmp_path, _assistant(cap=5, used=5), clock=lambda: 1797000000)  # 到上限也沒關係：根本不會問
    n.s["campaigns"] = [{"id": "a", "name": "A", "status": "ongoing"}]
    assert asyncio.run(n.run([], [], lambda t: t)) == []
    assert n.s["campaigns"][0]["status"] == "quiet" and n.s["at"] == 1797000000 and n.s["error"] is None
    assert n.s["runs"][-1]["usd"] == 0
