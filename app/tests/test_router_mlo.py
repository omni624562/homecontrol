import asyncio
import json
import time

import pytest

from plughub import router as router_mod
from plughub.router import SCRIPT, Router, mlo_links

MAIN, LINK = "EA:1C:F4:0C:26:B4", "EA:1C:F4:0C:26:B5"
NAMES = {MAIN: {"name": "Pixel-11-Pro", "mlo_2G_mac": LINK, "mlo_5G_mac": LINK, "mlo_5G1_mac": "",
                "mlo_all_mac": f"<{MAIN}<{LINK}"},
         "AA:BB:CC:DD:EE:FF": {"name": "TV"}}


def make():
    return Router(lambda: {}, "/dev/null", lambda _: None)


def test_mlo_links():
    assert mlo_links(MAIN, NAMES[MAIN]) == {LINK}
    assert mlo_links("AA:BB:CC:DD:EE:FF", NAMES["AA:BB:CC:DD:EE:FF"]) == set()


def test_link_mac_counts_as_main():
    r = make()
    r._read_names(NAMES)
    r._apply_live({r.canon(LINK.lower()): ("wl1", -45)})
    assert r.online(MAIN)
    assert LINK not in r.clients


def test_old_link_entry_merged():
    r = make()
    r.clients = {LINK: {"mac": LINK, "seen": time.time(), "band": "5G"},
                 MAIN: {"mac": MAIN, "seen": time.time() - 9000, "ip": "10.0.2.111"}}
    r._read_names(NAMES)
    assert LINK not in r.clients
    assert r.online(MAIN) and r.clients[MAIN]["ip"] == "10.0.2.111"


def test_clientlist_link_mac():
    r = make()
    r._read_names(NAMES)
    r._read_list({"60:CF:84:41:27:D0": {"5G": {LINK: {"ip": "", "rssi": "-45"}}}})
    assert r.online(MAIN) and LINK not in r.clients


def test_live_before_names():
    r = make()
    live = {r.canon(LINK): ("wl1", -45)}  # 對照表還沒到
    r._read_names(NAMES)
    r._apply_live(live)
    assert LINK not in r.clients and r.online(MAIN)


def test_mlo_all_and_conflicts_ignored():
    r = make()
    r._read_names({
        # 虛擬機那筆的 mlo_all_mac 列著筆電的 MAC：不用 mlo_all_mac
        "00:15:5D:02:F0:02": {"name": "HyperV", "mlo_all_mac": "<1A:C1:D4:BF:1E:38<1A:C1:D4:BF:1E:39"},
        # 兩台都說 …:39 是它的：不合併
        "B0:3C:DC:D9:C2:4A": {"name": "LAPTOP", "mlo_5G_mac": "1A:C1:D4:BF:1E:39"},
        "1A:C1:D4:BF:1E:38": {"name": "android", "mlo_5G_mac": "1A:C1:D4:BF:1E:39"},
        # link MAC 自己也是一台裝置：不合併
        "AA:00:00:00:00:01": {"name": "x", "mlo_5G_mac": "AA:00:00:00:00:02"},
        "AA:00:00:00:00:02": {"name": "y"},
        **NAMES,
    })
    assert r.alias == {LINK: MAIN}


PHONE, PLINK = "1A:C1:D4:BF:1E:38", "1A:C1:D4:BF:1E:39"
STALE = {"B0:3C:DC:D9:C2:4A": {"name": "LAPTOP", "mlo_5G_mac": PLINK}, PHONE: {"name": "Pixel-9", "mlo_5G_mac": PLINK}}
LIST = {"60:CF:84:41:27:D0": {"6G_1": {PLINK: {"ifname": "wl2.1", "mld_mac": PHONE, "mlo_active": 0}}}}


def test_live_mld_beats_stale_claim():
    """2027-01-01：筆電的舊紀錄也說 …:39 是它的，Pixel-9 顯示離線、另外多一台沒名字的。即時清單說了算。"""
    for order in ("names first", "list first"):
        r = make()
        r.clients = {PHONE: {"mac": PHONE, "seen": time.time() - 9000, "ip": "10.0.2.140"}}
        r._apply_live({PLINK: ("wl2.1", -56)})
        if order == "names first":
            r._read_names(STALE)
            assert PLINK in r.clients
            r._read_mld(LIST)
        else:
            r._read_mld(LIST)
            r._read_names(STALE)
        assert r.alias == {PLINK: PHONE}
        assert PLINK not in r.clients and r.online(PHONE) and r.clients[PHONE]["ip"] == "10.0.2.140"
        r._read_mld({"60:CF:84:41:27:D0": {}})  # 手機走了也還記得
        assert r.canon(PLINK) == PHONE


def test_mld_ignores_bad_values():
    r = make()
    r._read_mld({"N": {"6G": {PLINK: {"mld_mac": ""}, PHONE: {"mld_mac": PHONE}, MAIN: {"mld_mac": "00:00:00:00:00:00"}}}})
    assert r.mld == {} and r.alias == {}


def test_session_reads_mld_from_router_output(monkeypatch):
    """整條線走一遍：clientlist.json 沒有 mld_mac，要從 allwclientlist.json（@M）讀。"""
    assert "@M $(tr -d '\\n' < /tmp/allwclientlist.json" in SCRIPT
    lines = ["I wl2.1 4 castle", "@T 1", f"R wl2.1 {PLINK} -50", "@M " + json.dumps(LIST),
             "@L " + json.dumps({"60:CF:84:41:27:D0": {"6G_1": {PLINK: {"ip": "", "rssi": "-50"}}}}),
             "@N " + json.dumps(STALE), "@D <RT-BE92U>10.0.2.1>60:CF:84:41:27:D0>1", "@E"]

    class Proc:
        returncode = 0

    async def go():
        out, err = asyncio.StreamReader(), asyncio.StreamReader()
        out.feed_data("".join(x + "\n" for x in lines).encode())
        out.feed_eof()
        err.feed_eof()
        Proc.stdout, Proc.stderr = out, err

        async def spawn(*a, **k):
            return Proc

        monkeypatch.setattr(router_mod.asyncio, "create_subprocess_exec", spawn)
        r = Router(lambda: {"host": "10.0.2.1", "user": "x"}, "/dev/null", lambda _: None)
        with pytest.raises(RuntimeError, match="連線結束"):
            await r._session()
        return r

    r = asyncio.run(go())
    assert list(r.clients) == [PHONE] and r.online(PHONE) and r.clients[PHONE]["rssi"] == -50
    assert r.clients[PHONE]["band"] == "6G" and r.clients[PHONE]["ssid"] == "castle"  # wl2 是 6 GHz，以前寫成 5G
