from plughub import secwatch as sw


def test_mark_false_rewords(tmp_path):
    """誤報：標題加「誤報：」，內容改寫成實際發生的事；已經標過、還是舊說法的也改寫，改過的不再動。"""
    w = sw.SecWatch.__new__(sw.SecWatch)
    w.s = {"findings": [
        {"kind": "trap", "title": "抓到", "detail": "1.1.1.1 叫我們去下載 https://a.example/（沒有去連）"},
        {"kind": "trap", "title": "誤報：抓到", "detail": "2.2.2.2 叫我們去下載 https://b.example/（沒有去連）（舊說明）"},
        {"kind": "trap", "title": "抓到", "detail": "3.3.3.3 叫我們去下載 http://evil/x.sh（沒有去連）"},
    ]}
    w.save = lambda: None
    fix = lambda d: ("改寫：" + d.split(" ")[0]) if "叫我們去下載" in d else None
    assert w.mark_false("trap", ["https://a.example/"], fix) == 2
    f = w.s["findings"]
    assert (f[0]["title"], f[0]["detail"]) == ("誤報：抓到", "改寫：1.1.1.1")
    assert (f[1]["title"], f[1]["detail"]) == ("誤報：抓到", "改寫：2.2.2.2")
    assert f[2]["title"] == "抓到" and "evil" in f[2]["detail"]  # 真的病毒位址不動
    assert w.mark_false("trap", [], fix) == 0


def test_tidy_groups_cves_and_folds_background():
    """一個漏洞一筆 → 一個產品一筆；第一次就開著的埠、誤報收到「原本就這樣」；真的事件不動；再跑一次不變。"""
    f = [
        {"t": 1, "kind": "ports", "title": "NAS 開著要注意的埠", "detail": "x"},
        {"t": 2, "kind": "cve", "title": "DSM 有新公布的漏洞（9.8 分）", "detail": "CVE-1：a"},
        {"t": 2, "kind": "cve", "title": "DSM 有新公布的漏洞（7.5 分）", "detail": "CVE-2：b"},
        {"t": 2, "kind": "cve", "title": "GS1200 有新公布的漏洞（8.8 分）", "detail": "CVE-3：c"},
        {"t": 3, "kind": "trap", "title": "誤報：抓到", "detail": "y"},
        {"t": 4, "kind": "recon", "title": "有人在慢慢偵察：跳板輪換", "detail": "z"},
        {"t": 5, "kind": "ports", "title": "NAS 多開了埠", "detail": "w"},
    ]
    assert sw.tidy(f)
    assert [x["title"] for x in f if x["kind"] == "cve"] == ["DSM：近 4 個月公布 2 個漏洞（最高 9.8 分）", "GS1200：近 4 個月公布 1 個漏洞（最高 8.8 分）"]
    assert "CVE-1、CVE-2" in f[1]["detail"]
    assert [x["t"] for x in f if not x.get("bg")] == [4, 5]
    assert not sw.tidy(f)
