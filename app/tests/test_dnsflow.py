import base64
import json
from datetime import datetime

from plughub import dnsflow as df


def test_classify_and_grade():
    assert df.classify("netflix.com") == ("Netflix", "串流影音") and df.classify("nobody.example") == ("nobody.example", "其他")
    assert df.grade(10, 0, 1, 1) == ("?", 0)
    assert df.grade(1000, 0, 2, 5)[0] == "A"
    assert df.grade(1000, 150, 5, 5)[0] == "C"          # 追蹤 15%、5 國
    assert df.grade(1000, 400, 9, 41)[0] == "E"


def test_build_labels_and_links():
    raw = {"at": 1, "since": "2026-12-03", "days": 7, "devices": {
        "10.0.2.5": {"n": 700, "blocked": 300, "sites": 4, "rest": [10, 4],
                     "top": [["netflix.com", 300, 0, "1.1.1.1"], ["ads.example", 300, 300, None], ["nobody.example", 90, 0, "2.2.2.2"], ["nas.local", 10, 0, "10.0.2.42"]]},
        "10.0.2.9": {"n": 5, "blocked": 0, "sites": 1, "rest": [0, 0], "top": [["line.me", 5, 0, "3.3.3.3"], ["g" + "o" * 58 + "gle.com", 2, 0, None]]},
        "127.0.0.1": {"n": 99, "blocked": 0, "sites": 1, "rest": [0, 0], "top": [["x.com", 99, 0, None]]}}}
    out = df.build(raw, {"10.0.2.5": "客廳電視"}.get, {"1.1.1.1": "US", "2.2.2.2": "DE", "3.3.3.3": "JP"}.get)
    tv, phone = out["devices"]
    assert phone["n_companies"] == 1 and phone["companies"] == [["LINE", 5]]      # 查不到位址的怪網域不算公司
    assert out["ready"] and tv["name"] == "客廳電視" and phone["name"] == "10.0.2.9" and phone["grade"] == "?"
    assert tv["per_day"] == 100 and tv["n_countries"] == 2 and tv["countries"][0] == ["美國", 300] and tv["n_trackers"] == 1 and tv["trackers"] == [["ads.example", 300]]
    assert tv["n_companies"] == 3 and tv["grade"] == "C" and "43%" in tv["tip"]
    links = {(x["d"], x["c"], x["w"]): x["n"] for x in out["links"]}
    assert links[("客廳電視", "串流影音", "美國")] == 300 and links[("客廳電視", df.BLOCKED, "沒有連出去")] == 304
    assert links[("客廳電視", "其他", "德國")] == 90 and links[("客廳電視", "其他", df.HOME)] == 10 and links[("客廳電視", "其他", df.UNKNOWN)] == 6
    sites = {(x["d"], x["c"], x["w"]): x["sites"] for x in out["links"]}
    assert sites[("客廳電視", "串流影音", "美國")] == [["netflix.com", 300]] and sites[("客廳電視", df.BLOCKED, "沒有連出去")] == [["ads.example", 300]]
    assert sum(n for (d, _, _), n in links.items() if d == "客廳電視") == 710      # 每一次查詢都算到（前 80 名以外的在「其他」）
    assert df.build({}, str, str) == {"ready": False, "error": None, "devices": [], "links": []}


def test_host_tool_reads_querylog(tmp_path):
    """hoststatus.py：主網域、DNS 回應裡的位址、只算最近 7 天、被擋的不拿位址。"""
    import importlib.util
    from pathlib import Path

    spec = importlib.util.spec_from_file_location("hoststatus", Path(__file__).parent.parent / "hosttools" / "hoststatus.py")
    hs = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(hs)
    assert hs.site("a.b.example.com") == "example.com" and hs.site("x.example.com.tw") == "example.com.tw" and hs.site("line.me") == "line.me"
    # 一個最小的 DNS 回應：1 個問題（a.example.com A）、1 個回答 93.184.216.34
    q = b"\x01a\x07example\x03com\x00\x00\x01\x00\x01"
    msg = b"\x00\x01\x81\x80\x00\x01\x00\x01\x00\x00\x00\x00" + q + b"\xc0\x0c\x00\x01\x00\x01\x00\x00\x00\x3c\x00\x04" + bytes([93, 184, 216, 34])
    ans = base64.b64encode(msg).decode()
    assert hs.answer_ip(ans) == "93.184.216.34" and hs.answer_ip("!!!") is None and hs.answer_ip("") is None
    log = tmp_path / "q.json"
    rows = [{"T": "2026-12-09T10:00:00+08:00", "QH": "a.example.com", "QT": "A", "IP": "10.0.2.5", "Answer": ans, "Result": {}},
            {"T": "2026-12-09T10:00:01+08:00", "QH": "b.example.com", "QT": "A", "IP": "10.0.2.5", "Answer": ans, "Result": {}},
            {"T": "2026-12-09T10:00:02+08:00", "QH": "ads.bad.net", "QT": "A", "IP": "10.0.2.5", "Answer": ans, "Result": {"IsFiltered": True}},
            {"T": "2026-12-01T10:00:00+08:00", "QH": "old.example.com", "QT": "A", "IP": "10.0.2.5", "Answer": ans, "Result": {}},
            {"T": "2026-12-09T10:00:03+08:00", "QH": "p.example.com", "QT": "PTR", "IP": "10.0.2.5", "Answer": "", "Result": {}}]
    log.write_text("\n".join(json.dumps(r) for r in rows) + "\nnot json\n")
    d = hs.flows(log, datetime(2026, 12, 9, 12))
    dev = d["devices"]["10.0.2.5"]
    assert d["since"] == "2026-12-03" and dev["n"] == 3 and dev["blocked"] == 1 and dev["sites"] == 2
    assert dev["top"] == [["example.com", 2, 0, "93.184.216.34"], ["bad.net", 1, 1, None]]
    # AdGuard 換檔後：舊檔 q.json.1 也要讀到
    (tmp_path / "q.json.1").write_text(json.dumps({"T": "2026-12-05T09:00:00+08:00", "QH": "c.example.com", "QT": "A", "IP": "10.0.2.5", "Answer": ans, "Result": {}}) + "\n")
    dev = hs.flows(log, datetime(2026, 12, 9, 12))["devices"]["10.0.2.5"]
    assert dev["n"] == 4 and dev["top"][0][:3] == ["example.com", 3, 0]
    assert "error" in hs.flows(tmp_path / "none.json", datetime(2026, 12, 9, 12))


def test_merge_same_device():
    from plughub import dnsflow
    raw = {"days": 7, "devices": {
        "10.0.2.145": {"n": 10, "blocked": 2, "sites": 2, "top": [["a.com", 8, 0, "1.1.1.1"], ["ads.net", 2, 2, None]], "rest": [0, 0]},
        "10.0.2.138": {"n": 5, "blocked": 0, "sites": 1, "top": [["a.com", 5, 0, "1.1.1.1"]], "rest": [1, 0]},
        "10.0.2.9": {"n": 3, "blocked": 0, "sites": 1, "top": [["b.com", 3, 0, None]], "rest": [0, 0]}}}
    same = {"10.0.2.145": "AA", "10.0.2.138": "AA", "10.0.2.9": "BB"}
    m = dnsflow.merge(raw, same.get)["devices"]
    assert set(m) == {"10.0.2.145、10.0.2.138", "10.0.2.9"}
    d = m["10.0.2.145、10.0.2.138"]
    assert d["n"] == 15 and d["blocked"] == 2 and d["top"][0] == ["a.com", 13, 0, "1.1.1.1"] and d["rest"] == [1, 0] and d["sites"] == 2
    assert dnsflow.merge(raw, lambda ip: None) is raw  # 沒有同一台的：原樣
