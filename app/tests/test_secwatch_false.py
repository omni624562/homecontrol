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
