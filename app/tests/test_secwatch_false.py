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


def test_expected_host_changes():
    """預告：只有本機的埠和檢查程式更新算；多開的埠有一個沒預告（或是對外的）就整筆照常記；過期太久不算；其他種類一律不算。"""
    ex = [{"what": "port", "value": "4173", "why": "預覽", "at": 1000, "until": 1900},
          {"what": "self", "value": "", "why": "更新檢查程式", "at": 1000, "until": 1900}]
    assert sw.expected(ex, "樹莓派多開了埠", ["tcp 4173 本機"], 1200) == "預覽"
    assert sw.expected(ex, "樹莓派多開了埠", ["tcp 4173 本機"], 1900 + 599) == "預覽"      # 過期後 10 分鐘內看到的還算
    assert sw.expected(ex, "樹莓派多開了埠", ["tcp 4173 本機"], 1900 + 601) is None
    assert sw.expected(ex, "樹莓派多開了埠", ["tcp 4173 本機"], 900) is None              # 預告之前就開的
    assert sw.expected(ex, "樹莓派多開了埠", ["tcp 4173"], 1200) is None                  # 對外的埠
    assert sw.expected(ex, "樹莓派多開了埠", ["tcp 4173 本機", "tcp 6444 本機"], 1200) is None
    assert sw.expected(ex, "檢查樹莓派的那支程式被改了", [], 1200) == "更新檢查程式"
    for t in ("樹莓派多了一把 SSH 金鑰", "樹莓派多了能登入的帳號", "樹莓派多了排程", "App 的容器裡有檔案被改了"):
        assert sw.expected(ex, t, [], 1200) is None
