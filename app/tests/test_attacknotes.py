import asyncio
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
        asyncio.run(n.run([], [], lambda t: t))
        raise AssertionError
    except RuntimeError:
        pass
    monkeypatch.setattr(an.anthropic, "AsyncAnthropic", FakeClient)
    FakeClient.reply = {"oops": 1}
    n.assistant = _assistant()
    try:
        asyncio.run(n.run([], [], lambda t: t))
        raise AssertionError
    except ValueError:  # 筆記格式不對
        pass
    assert n.s["error"] and not n.due()  # 失敗：6 小時後再試
    n.clock = lambda: 1797000000 + 6 * 3600 + 1
    assert n.due()
