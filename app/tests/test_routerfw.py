"""路由器主動防禦清單：台灣清單、封鎖清單、陷阱攻擊者、計數。"""

import time

import pytest

from plughub import routerfw as fw

APNIC = """2|apnic|20261213|x
apnic|TW|ipv4|61.216.0.0|65536|19990101|allocated
apnic|TW|ipv4|122.116.0.0|131072|20040101|allocated
apnic|JP|ipv4|1.0.16.0|4096|20110412|allocated
apnic|TW|ipv6|2001:b000::|32|20000101|allocated
apnic|TW|ipv4|1.34.0.0|65536|20100101|assigned
apnic|TW|ipv4|1.35.0.0|65536|20100101|assigned"""


def test_tw_nets():
    assert fw.tw_nets(APNIC) == ["1.34.0.0/15", "61.216.0.0/16", "122.116.0.0/15"]


def test_family_always_in():
    nets = fw.with_family(["61.216.0.0/16"], ["61.216.89.235", "203.0.113.9", "10.0.2.5", "2001:db8::1", "bad"])
    assert "61.216.0.0/16" in nets and len(nets) == 1  # 203.0.113.9 不是公開位址、10.x 是家裡的
    nets = fw.with_family(["61.216.0.0/16"], ["8.8.4.4"])
    assert "8.8.4.0/24" in nets


def test_spamhaus():
    text = '{"cidr":"1.10.16.0/20","sblid":"SBL1"}\n{"type":"metadata","records":2}\nnot json\n{"cidr":"1.19.0.0/16"}'
    assert fw.spamhaus_nets(text) == ["1.10.16.0/20", "1.19.0.0/16"]


def test_attackers():
    rows = [("45.61.187.99", "trap", "/../../etc/passwd"), ("1.1.1.1", "trap", "/"), ("2.2.2.2", "cred", "/login"),
            ("3.3.3.3", "trap", "/cgi-bin/luci/;stok=/locale"), ("4.4.4.4", "trap", "/..%2f..%2fWindows%5Cwin.ini"), ("10.0.2.9", "trap", "/../x")]
    assert fw.attackers(rows, lambda ip: not ip.startswith("10.")) == ["2.2.2.2", "3.3.3.3", "4.4.4.4", "45.61.187.99"]


def test_lists_never_block_family(tmp_path):
    f = fw.RouterFw(tmp_path)
    f.s["tw"] = [f"61.{i // 256}.{i % 256}.0/24" for i in range(0, 600, 2)]
    f.s["spam"] = ["61.216.0.0/16", "5.5.5.0/24"]
    tw, block = f.lists(["61.216.89.235"], ["61.216.89.235", "45.61.187.99"])
    assert len(tw) >= 1 and sorted(block) == ["45.61.187.99", "5.5.5.0/24"]
    f.s["tw"] = ["61.216.0.0/16"]  # 清單太短（抓壞了）：台灣限制不開
    assert f.lists([], [])[0] == []


def test_push_cmd_and_counts():
    data = fw.RouterFw.push_input(["61.216.0.0/16"], ["5.5.5.0/24"])
    assert data == b"61.216.0.0/16\n--\n5.5.5.0/24\n"
    assert "mv /jffs/homefw/tw.txt.tmp /jffs/homefw/tw.txt" in fw.PUSH_CMD and "HC_FWD" in fw.COUNT_CMD
    out = """HC_FWD|12|      12      624 DROP       all  --  ppp0   *       0.0.0.0/0            0.0.0.0/0            match-set hc_block src
HC_FWD|3|       3      180 DROP       all  --  *      ppp0    0.0.0.0/0            0.0.0.0/0            match-set hc_block dst
HC_FWD|40|      40     2400 DROP       tcp  --  ppp0   *       0.0.0.0/0            10.0.2.77            tcp dpt:8443 ! match-set hc_tw src
HC_IN|5|        5      300 DROP       all  --  ppp0   *       0.0.0.0/0            0.0.0.0/0            match-set hc_block src
HC_JET|2|       2      120 DROP       all  --  *      *       0.0.0.0/0            0.0.0.0/0"""
    assert fw.parse_counts(out) == {"block_in": 17, "block_out": 3, "geo": 40, "jetson": 2}


OK = "".join(f"{c}|ok|\n" for c in fw.COUNT_CHAINS)  # 四條鏈都讀到了


def test_counts_add_up_between_rule_rebuilds():
    """推清單會重建規則、累計數歸零：只在推完那一刻讀的話永遠是 0。要把每次讀到的增加量記下來。"""
    s: dict = {}
    t0 = time.mktime((2026, 12, 24, 10, 5, 0, 0, 0, -1))
    assert fw.count_sum(s, t0) is None  # 還沒開始記：不是「擋下 0 次」
    fw.count_add(s, {"block_in": 500, "geo": 7}, t0)  # 第一次：只記起點
    assert fw.count_sum(s, t0) == {"block_in": 0, "block_out": 0, "geo": 0, "jetson": 0} and s["count_since"] == round(t0)
    fw.count_add(s, {"block_in": 560, "geo": 9, "block_out": 1}, t0 + 600)
    assert fw.count_sum(s, t0 + 600) == {"block_in": 60, "block_out": 1, "geo": 2, "jetson": 0}
    fw.count_add(s, {"block_in": 12}, t0 + 1200)  # 規則重建過：從 0 數起
    assert fw.count_sum(s, t0 + 1200)["block_in"] == 72
    assert not fw.count_read(s, "", t0 + 1800) and s["count_last"]["block_in"] == 12  # 沒讀到東西：不動，不能當成 0
    line = "HC_IN|40|      40     2400 DROP       all  --  ppp0   *       0.0.0.0/0            0.0.0.0/0            match-set hc_block src\n"
    assert fw.count_read(s, line + OK, t0 + 2400)
    assert fw.count_sum(s, t0 + 2400)["block_in"] == 100 and fw.count_hours(s, t0 + 2400) == 0.7
    for h in range(1, fw.COUNT_KEEP + 5):
        fw.count_add(s, {"block_in": 40 + h}, t0 + 2400 + h * 3600)
    end = t0 + 2400 + (fw.COUNT_KEEP + 4) * 3600
    assert len(s["count_hours"]) == fw.COUNT_KEEP and fw.count_sum(s, end)["block_in"] == 24 and fw.count_hours(s, end) == 24


def test_counts_burst_right_after_rebuild_is_not_undercounted():
    """規則重建後馬上暴增、衝過舊的累計數：只看「自己有沒有變小」會以為沒重建、只記差額。四個是一起重建的，有一個變小就全部從 0 算。"""
    s: dict = {}
    t0 = time.mktime((2026, 12, 24, 10, 5, 0, 0, 0, -1))
    fw.count_add(s, {"block_in": 5000, "geo": 300, "block_out": 2}, t0)
    fw.count_add(s, {"block_in": 5200, "geo": 4, "block_out": 0}, t0 + 600)  # geo、block_out 變小＝重建過；block_in 重建後衝到 5200
    assert fw.count_sum(s, t0 + 600) == {"block_in": 5200, "block_out": 0, "geo": 4, "jetson": 0}


def test_counts_partial_read_is_ignored():
    """只讀到一部分（一條鏈被鎖住、正在重建）：數字會變小，看起來像歸零，接著整段被重複算。少一條就整次不算。"""
    s: dict = {}
    t0 = time.mktime((2026, 12, 24, 10, 5, 0, 0, 0, -1))
    row = lambda c, n: f"{c}|{n}|  {n}  99 DROP  all  --  ppp0  *  0.0.0.0/0  0.0.0.0/0  match-set hc_block src\n"  # noqa: E731
    assert fw.count_read(s, row("HC_FWD", 15) + row("HC_IN", 5000) + OK, t0)
    part = row("HC_FWD", 20) + "HC_FWD|ok|\nHC_JET|ok|\nHC_OUT|ok|\n"  # HC_IN 沒讀到
    assert not fw.count_read(s, part, t0 + 600) and s["count_last"]["block_in"] == 5015
    assert fw.count_read(s, row("HC_FWD", 20) + row("HC_IN", 5035) + OK, t0 + 1200)
    assert fw.count_sum(s, t0 + 1200) == {"block_in": 40, "block_out": 0, "geo": 0, "jetson": 0}
    assert "iptables -w" in fw.COUNT_CMD and "|ok|" in fw.COUNT_CMD


def test_counts_gap_and_stale():
    """讀不到路由器的時候：過期的數字不能當成「最近 24 小時擋下 0 次」；恢復以後，空檔那幾天多出來的不能全算在最後一小時。"""
    s: dict = {}
    t0 = time.mktime((2026, 12, 20, 10, 5, 0, 0, 0, -1))
    fw.count_add(s, {"block_in": 100}, t0)
    fw.count_add(s, {"block_in": 160}, t0 + 600)
    assert fw.count_sum(s, t0 + 600)["block_in"] == 60
    assert fw.count_sum(s, t0 + 3 * 3600) is None and fw.count_sum(s, t0 + 30 * 3600) is None  # 2 小時沒讀到新的：不知道，不是 0
    fw.count_add(s, {"block_in": 15160}, t0 + 600 + 72 * 3600)  # 停了 3 天才又讀到：這 3 天一共多 15000
    day = fw.count_sum(s, t0 + 600 + 72 * 3600)["block_in"]
    assert 4900 <= day <= 5300  # 大約三分之一，不是 15000
    assert sum(h.get("block_in", 0) for h in s["count_hours"].values()) == 15060  # 分攤以後總數不變
    fw.count_start(s, "", t0 + 80 * 3600)  # 推完清單但沒讀完整：規則確定重建過，從 0 起算
    assert s["count_last"] == dict.fromkeys(fw.COUNT_KINDS, 0)


def test_can_block_guards():
    fam = ["61.10.20.30"]
    assert fw.can_block("45.61.187.99", fam)
    assert not fw.can_block("61.10.20.99", fam)  # 家人用過的 /24
    assert not fw.can_block("8.8.8.8", fam) and not fw.can_block("1.1.1.1", fam)  # 公共 DNS
    assert not fw.can_block("10.0.2.5", fam) and not fw.can_block("127.0.0.1", fam)
    assert not fw.can_block("2001:db8::1", fam) and not fw.can_block("x; reboot", fam)
    assert not fw.can_block("45.61.187.99", fam, {"45.61.187.99"})  # 家裡自己的對外 IP、標過是家人的


def test_ai_block_list_and_unblock(tmp_path):
    r = fw.RouterFw(tmp_path)
    r.s["spam"] = ["192.0.2.0/24"]
    now = time.time()
    assert r.ai_add("45.61.187.99", "路由器擋下外面對樹莓派的攻擊", now)
    r.ai_add("61.10.20.99", "家人那一段", now)  # 就算記進來，出清單時也會被擋掉
    r.ai_add("203.0.113.7", "過期的", now - 31 * 86400)
    _tw, block = r.lists(["61.10.20.30"], ["198.51.100.4"])
    assert "45.61.187.99" in block and "198.51.100.4" in block
    assert "61.10.20.99" not in block and "203.0.113.7" not in block
    r.ai_del("45.61.187.99", now)
    r.ai_del("198.51.100.4", now)  # 家人說是誤報：規則抓到的也不再封
    _tw, block = r.lists(["61.10.20.30"], ["198.51.100.4"])
    assert "45.61.187.99" not in block and "198.51.100.4" not in block
    assert not r.ai_add("45.61.187.99", "又來", now)
    assert fw.RouterFw(tmp_path).s["ai_allow"].keys() >= {"45.61.187.99"}


def test_quick_cmd_only_takes_an_ip():
    assert "ipset -! add hc_block 45.61.187.99" in fw.quick_cmd("45.61.187.99", True)
    assert "ipset -! del hc_block 45.61.187.99" in fw.quick_cmd("45.61.187.99", False)
    with pytest.raises(ValueError):
        fw.quick_cmd("1.2.3.4; reboot", True)


def test_check_net_rules():
    assert fw.check_net("43.224.224.214/22", []) == "43.224.224.0/22"
    assert fw.check_net("43.224.224.214", []) == "43.224.224.214"
    for bad in ("10.0.0.0/24", "43.0.0.0/8", "1.1.1.0/25", "abc"):
        try:
            fw.check_net(bad, [])
            raise AssertionError(bad)
        except ValueError:
            pass
    try:
        fw.check_net("43.224.224.0/22", ["43.224.225.9"])
        raise AssertionError
    except ValueError as err:
        assert "家人" in str(err)


def test_manual_in_lists_and_status(tmp_path):
    r = fw.RouterFw(tmp_path)
    r.s["spam"] = ["5.5.5.0/24"]
    r.manual_add("43.224.224.0/22", "攻擊台灣網站", 1797000000)
    _tw, block = r.lists([], [])
    assert "43.224.224.0/22" in block
    assert r.status()["manual"][0]["net"] == "43.224.224.0/22"
    _tw, block = r.lists(["43.224.225.9"], [])  # 之後家人真的在這段：不封
    assert "43.224.224.0/22" not in block
    assert r.manual_del("43.224.224.0/22") and not r.manual_del("43.224.224.0/22")
    assert fw.RouterFw(tmp_path).s["manual"] == {}


def test_quick_net_cmd():
    assert "ipset -! add hc_block 43.224.224.0/22" in fw.quick_net_cmd("43.224.224.0/22", True)
    assert "grep -vxF 43.224.224.0/22" in fw.quick_net_cmd("43.224.224.0/22", False)


def test_feed_ips_and_nets24():
    assert fw.feed_ips("# c\n1.2.3.4\n10.0.0.1\n5.6.7.8\t3\nbad\n") == ["1.2.3.4", "5.6.7.8"]
    ips = ["9.9.1.1", "9.9.1.2", "9.9.1.3", "9.9.2.1", "8.8.8.1", "8.8.8.2", "8.8.8.3", "7.7.7.1", "7.7.7.2", "7.7.7.3"]
    assert fw.nets24(ips, {"7.7.7"}) == ["9.9.1.0/24"]  # 8.8.8 是公共 DNS、7.7.7 是家人用過的


def test_lists_order_dedupe_and_family(tmp_path, monkeypatch):
    r = fw.RouterFw(tmp_path)
    r.s["spam"] = ["5.5.5.0/24"]
    r.s["feeds"] = {"ipsum": {"ips": ["6.6.6.6", "4.4.4.4"], "at": 1}, "blde": {"ips": ["6.6.6.6", "3.3.3.3", "1.1.1.1"], "at": 1}}
    r.s["ai_allow"] = {"4.4.4.4": 1}
    _tw, block = r.lists(["3.3.3.200"], ["2.2.2.1", "2.2.2.2", "2.2.2.3"])
    assert block[:4] == ["2.2.2.1", "2.2.2.2", "2.2.2.3", "2.2.2.0/24"]
    assert "6.6.6.6" in block and block.count("6.6.6.6") == 1
    assert "4.4.4.4" not in block  # 按過不要封
    assert "3.3.3.3" not in block  # 家人用過同一個 /24
    assert "1.1.1.1" not in block  # 公共 DNS
    assert r.which("6.6.6.6").startswith("IPsum")
    assert "整段" in r.which("2.2.2.9")
    monkeypatch.setattr(fw, "BLOCK_MAX", 3)
    assert len(r.lists([], [])[1]) <= 3


def test_parse_hits_and_notify_once(tmp_path):
    now = time.mktime((2026, 12, 21, 12, 0, 0, 0, 0, -1))
    log = ("Dec 21 11:59:01 kernel: HC_OUT IN=br0 OUT=ppp0 MAC=60:cf:84:41:27:d0:b0:4f:13:d5:04:97:08:00 SRC=10.0.2.50 DST=6.6.6.6 "
           "LEN=60 TOS=0x00 PROTO=TCP SPT=5555 DPT=443 WINDOW=1\n"
           "Dec 21 11:59:30 kernel: HC_JET IN=br0 OUT=ppp0 MAC=60:cf:84:41:27:d0:3c:6d:66:1e:b0:55:08:00 SRC=10.0.2.60 DST=9.9.9.1 LEN=76 PROTO=UDP SPT=1 DPT=3333 LEN=56\n"
           "Dec 21 11:59:40 kernel: something else\n")
    hits = fw.parse_hits(log, now)
    assert hits[0] == {"t": int(now) - 59, "what": "out", "mac": "B0:4F:13:D5:04:97", "src": "10.0.2.50", "dst": "6.6.6.6", "port": 443, "proto": "TCP"}
    assert hits[1]["what"] == "jet" and hits[1]["port"] == 3333 and hits[1]["proto"] == "UDP"
    r = fw.RouterFw(tmp_path)
    g = r.add_hits(hits, now)
    assert len(g) == 2 and g[0]["n"] == 1
    assert r.add_hits(hits, now) == []  # 同樣的紀錄不再算
    later = [{**hits[0], "t": hits[0]["t"] + 100}]
    assert r.add_hits(later, now + 100) == []  # 6 小時內同一台不再通知
    assert r.add_hits([{**hits[0], "t": hits[0]["t"] + 8 * 3600}], now + 8 * 3600)


def test_counts_out_chain():
    txt = "HC_OUT|7|    7   420 DROP       all  --  *      *       0.0.0.0/0            0.0.0.0/0\nHC_FWD|2|    2 100 DROP all -- ppp0 * 0/0 0/0 match-set hc_block src\n"
    c = fw.parse_counts(txt)
    assert c["block_out"] == 7 and c["block_in"] == 2


def test_decoy_hangup_is_not_a_hit():
    """誘餌掛斷攻擊者（RST）不算樹莓派想連壞位址；真的往外開連線（SYN）就算用同一個埠也要記。"""
    now = time.mktime((2026, 12, 22, 21, 10, 0, 0, 0, -1))
    ln = ("Dec 22 21:07:03 kernel: HC_OUT IN=br0 OUT=ppp0 MAC=60:cf:84:41:27:d0:2c:cf:67:26:f7:22:08:00 SRC=10.0.2.77 DST=103.214.74.136 "
          "LEN=40 TOS=0x00 PREC=0x00 TTL=62 ID=0 DF PROTO=TCP SPT={} DPT=58716 WINDOW=0 RES=0x00 {} URGP=0 ")
    assert fw.parse_hits(ln.format(12222, "RST"), now) == []
    assert fw.parse_hits(ln.format(12323, "ACK FIN"), now) == []
    assert fw.parse_hits(ln.format(12222, "ACK SYN"), now) == []  # 回應別人連進來
    assert len(fw.parse_hits(ln.format(12222, "SYN"), now)) == 1
    h = fw.parse_hits(ln.format(33378, "SYN"), now)
    assert h[0]["port"] == 58716
    assert len(fw.parse_hits(ln.format(33378, "RST"), now)) == 1  # 別的埠照舊
