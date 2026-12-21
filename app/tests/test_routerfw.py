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
    assert len(tw) >= 1 and block == ["5.5.5.0/24", "45.61.187.99"]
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
