"""停水停電：公告的範圍有沒有包含家裡的地址。"""

from plughub.localinfo import addr_hit


def test_road_only_notice_matches_full_address():
    assert addr_hit("中山路二段120號", "板橋區：中山路二段、民生路")
    assert addr_hit("中山路二段", "板橋區：中山路二段、民生路")
    assert not addr_hit("中山路二段120號", "板橋區：民生路、文化路")
    assert not addr_hit("中山路二段120號", "板橋區：中山路一段")


def test_lane_notice_only_matches_that_lane():
    assert not addr_hit("中山路120號", "中山路15巷、民生路")
    assert addr_hit("中山路15巷8號", "中山路15巷、民生路")
    assert not addr_hit("中山路22巷8號", "中山路15巷、民生路")
    assert addr_hit("中山路120號", "中山路15巷、中山路")  # 另一筆寫了整條路
    assert addr_hit("中山路", "中山路15巷")  # 只填路名：寧可多報


def test_number_range_and_parity():
    assert addr_hit("中山路49號", "中山路1號至100號")
    assert not addr_hit("中山路149號", "中山路1號至100號")
    assert addr_hit("中山路49號", "中山路1~99號單號")
    assert not addr_hit("中山路48號", "中山路1~99號單號")
    assert addr_hit("台北路5號", "臺北路")


def test_report_only_lists_relevant(app_module):
    local = app_module.hub.local
    app_module.hub.store.data["settings"].setdefault("local", {})["roads"] = ["中山路49號"]
    base = {"kind": "power", "src": "台電", "start": "2026-01-01T09:00", "end": "2099-01-01T10:00", "reason": ""}
    local.outages = [{**base, "id": "a", "area": "某區：中山路", "hit": local._hit("某區：中山路")},
                     {**base, "id": "b", "area": "某區：民生路", "hit": local._hit("某區：民生路")}]
    r = local.report()
    assert [x["id"] for x in r["outages"]] == ["a"] and r["outages_other"] == 1
