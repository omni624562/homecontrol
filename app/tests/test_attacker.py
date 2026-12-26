"""攻擊者像哪一種：用誘餌真的看過的樣子（批次）和各種假想的樣子（人、agent、批次＋agent）。"""
from __future__ import annotations

from plughub import attacker as at


def ev(gaps, texts, kind="cmd", t=1000.0, **kw):
    out = []
    for g, x in zip([0, *gaps], texts):
        t += g
        out.append({"t": t, "kind": kind, "body": x, **kw})
    return out


def logins(n, gap=3.5, t=0.0):
    return [{"t": t + i * gap, "kind": "login", "body": None} for i in range(n)]


PERSON = ev([9, 4, 31, 12, 6], ["ls", "whomai", "whoami", "ls -la", "cat README.txt", "exit"])
AGENT = ev([4, 6, 3, 7], ["id && uname -a", "ls -la /root 2>/dev/null; echo '---'", "cat README.txt", "verify-7f3a && ls /var/www", "cat deploy.sh 2>/dev/null || echo none"])


def test_batch_seen_in_real_data():
    k = at.classify(logins(1286))
    assert k["type"] == "batch" and k["sure"] == "high" and "3.5" in k["why"][0]
    k = at.classify(ev([0.8] * 8, ["/ip cloud print", "ifconfig", "uname -a", "cat /proc/cpuinfo", "ps | grep '[Mm]iner'", "ps -ef", "ls -la ~/.x", "locate D8", "echo Hi | cat -n"]))
    assert k["type"] == "batch"
    k = at.classify([{"t": i * 70.0 * (1 + i % 3), "kind": "shell", "body": None} for i in range(18)])
    assert k["type"] == "batch" and "沒打指令" in k["why"][0]
    # 兩個 IP 打一樣的（只有亂數不同），間隔不規律也看得出是同一支腳本
    a = ev([2, 9, 5], ["printf check_db9e7389f03e1612 $((391*839+60))", "uname -s -v -n -r -m", "uptime | grep up"])
    b = ev([3, 7, 4], ["printf check_32d9f8bb9b987b10 $((57*252+20))", "uname -s -v -n -r -m", "uptime | grep up"])
    r = at.label([("1.1.1.9", e) for e in a] + [("2.2.2.9", e) for e in b])
    assert {x["type"] for x in r.values()} == {"batch"}


def test_person_agent_hybrid():
    k = at.classify(PERSON)
    assert k["type"] == "person" and any("打錯字" in w for w in k["why"])
    k = at.classify(AGENT)
    assert k["type"] == "agent" and k["sure"] == "high" and any("AI 助理" in w for w in k["why"])
    k = at.classify(logins(200) + AGENT)
    assert k["type"] == "hybrid" and any("200 次密碼" in w for w in k["why"])


def test_mcp_agent_and_scanner():
    calls = [("get_usage_policy", '{"topic": "all"}'), ("run_command", '{"command": "ls -la && cat README.txt"}'), ("read_file", '{"path": "deploy.sh"}')]
    evs = [{"t": i * 5.0 + i * i, "kind": "mcp", "method": f"tools/call {n}", "body": b} for i, (n, b) in enumerate(calls)]
    assert at.classify(evs)["type"] == "agent"
    assert at.classify([{"t": 1, "kind": "mcp", "method": "initialize", "body": "client 0"}, {"t": 3, "kind": "mcp", "method": "tools/list", "body": ""}])["type"] == "unknown"
    assert at.classify([{"t": 1, "kind": "request", "ua": "Mozilla/5.0 (compatible; InternetMeasurement/1.0)"}])["type"] == "batch"


def test_does_not_guess():
    assert at.classify([])["type"] == "unknown"
    assert at.classify([{"t": 1, "kind": "request", "ua": "Mozilla/5.0"}])["type"] == "unknown"
    assert at.classify(ev([5], ["id", "ls"]))["type"] == "unknown"  # 太少
    # 會應變但分不出人還是 AI：說看不出來
    k = at.classify(ev([3, 9, 5], ["uname -a", "ls -la /var", "cat deploy.sh", "netstat -tulpn"]))
    assert k["type"] in ("unknown", "agent") and k["sure"] != "high"
    # 很短的常見指令，別人也打過，不算同一支腳本
    r = at.label([("a", e) for e in PERSON] + [("b", {"t": 1, "kind": "cmd", "body": "ls"})])
    assert r["a"]["type"] == "person"


def test_typo():
    assert at._typo("whomai", "whoami") and at._typo("lss", "ls") and at._typo("cta x", "cat x")
    assert not at._typo("ls", "id") and not at._typo("ls", "ls -la") and not at._typo("cat a", "cat b")


def test_script_that_changes_ip_every_day_is_not_an_agent():
    """2026-12-26：77.239.124.63 在「最近 24 小時」被當成 AI agent，其實是每天換 IP 的挖礦腳本。"""
    script = ["uname -s -v -n -r -m && nproc 2>/dev/null", "cat /proc/cpuinfo | grep name; free -m", "cat ~/.bash_history ~/.ash_history 2>/dev/null | wc -l", "curl -s ifconfig.me || wget -qO- ifconfig.me", "ls -la /tmp /var/tmp 2>/dev/null; df -h"]
    today = [("7.7.7.7", e) for e in ev([2, 5, 2, 3], script)]
    assert at.label(today)["7.7.7.7"]["type"] == "agent"  # 只看今天：別的 IP 沒打過，看起來像 AI
    k = at.label(today, [("8.8.8.8", c) for c in script])["7.7.7.7"]  # 前幾天別的 IP 打過同一套
    assert k["type"] == "batch" and any("別的 IP" in w for w in k["why"])
    # 自己前幾天打過不算「別的 IP」
    assert at.label(today, [("7.7.7.7", c) for c in script])["7.7.7.7"]["type"] == "agent"
