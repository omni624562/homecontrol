from datetime import datetime, timedelta, timezone

import cv2
import numpy as np

from plughub import sun, sunlog

TZ = timezone(timedelta(hours=8))


def test_sun_position_taipei():
    # 台北附近：11 月底早上太陽在東南、不高；夏至中午幾乎在頭頂；冬至中午在正南 41 度左右
    az, el = sun.position(datetime(2026, 11, 30, 9, 21, tzinfo=TZ), 25.09, 121.48)
    assert 135 < az < 146 and 30 < el < 34
    az, el = sun.position(datetime(2026, 6, 21, 12, 0, tzinfo=TZ), 25.09, 121.48)
    assert el > 87
    az, el = sun.position(datetime(2026, 12, 21, 11, 55, tzinfo=TZ), 25.09, 121.48)
    assert 176 < az < 186 and 40.5 < el < 42.5
    assert sun.position(datetime(2026, 11, 30, 2, 0, tzinfo=TZ), 25.09, 121.48)[1] < 0  # 半夜在地平線下


def _jpeg(img):
    return cv2.imencode(".jpg", img)[1].tobytes()


def test_sunlit_patch_vs_bright_wall(tmp_path):
    room = np.full((180, 320), 120, np.uint8)
    patch = room.copy()
    patch[110:170, 120:220] = 255  # 地板上一塊太陽
    wall = np.full((180, 320), 225, np.uint8)  # 陰天的白牆：整片都亮，不是直射
    assert sunlog.sunlit(sunlog.grid(_jpeg(patch))) > 0.05
    assert sunlog.sunlit(sunlog.grid(_jpeg(room))) == 0
    assert sunlog.sunlit(sunlog.grid(_jpeg(wall))) == 0
    # 攝影機自動曝光：地上的陽光只到 200 左右，不是全白，也要算
    soft = room.copy()
    soft[110:170, 120:220] = 200
    assert sunlog.sunlit(sunlog.grid(_jpeg(soft))) > 0.05

    log = sunlog.SunLog(tmp_path)
    assert log.due("c", 1000)
    sun = room.copy()  # 真的陽光穿過窗框：亮暗條紋（存了明暗差之後，平滑的亮塊不算直射）
    for x in range(120, 220, 8):
        sun[110:170, x:x + 5] = 255
    row = log.add("c", 1000, 140.4, 32.1, _jpeg(sun))
    assert row["lit"] > 0.05 and len(row["g"]) == 768 and not log.due("c", 1100) and log.due("c", 1300)
    log.add("c", 1000 + 31 * 86400, 140, 32, _jpeg(room))  # 超過 30 天的丟掉
    log.save()
    again = sunlog.SunLog(tmp_path)
    assert len(again.rows) == 1 and again.summary()["rows"] == 1
    # 舊的判斷記下的 lit 會在載入時重算
    again.rows[0]["lit"] = 0.5  # 留下來的是沒有陽光的那筆，重算後應該是 0
    again._dirty = True
    again.save()
    assert sunlog.SunLog(tmp_path).rows[0]["lit"] == 0


def test_day_summary(tmp_path):
    log = sunlog.SunLog(tmp_path)
    base = 100000
    for i, lit in enumerate([0.0, 0.01, 0.05, 0.12, 0.08, 0.0]):
        log.rows.append({"t": base + i * 300, "cam": "c", "az": 120, "el": 20, "lit": lit, "g": ""})
    log.rows.append({"t": base - 90000, "cam": "c", "az": 120, "el": 20, "lit": 0.5, "g": ""})  # 前一天的不算
    d = log.day(base, base + 86400)
    c = d["cams"][0]
    assert c["first"] == base + 600 and c["last"] == base + 1200 and c["minutes"] == 15
    assert c["peak"] == 0.12 and c["peak_t"] == base + 900 and c["now"]["lit"] == 0.0 and len(c["points"]) == 6
    assert log.day(0, 10)["cams"] == []


def test_outside_and_ir(tmp_path):
    log = sunlog.SunLog(tmp_path)
    day0 = datetime(2026, 12, 5, tzinfo=TZ).timestamp()
    for hhmm, hours in (("09:00", 2.0), ("09:10", 2.1), ("09:20", 2.1), ("09:20", 2.1), ("09:30", 2.25)):
        log.add_out({"at": f"2026-12-05T{hhmm}:00+08:00", "station": "臺北", "hours": hours, "uv": 3, "text": "晴"})
    assert len(log.out) == 4  # 同一個觀測時間只記一次
    for i, on in enumerate([False, False, True, True, False]):
        log.add_ir("c", day0 + 60000 + i * 300, on)
    assert [x["on"] for x in log.ir] == [False, True, False]  # 只記有變的那一刻
    log.save()
    d = sunlog.SunLog(tmp_path).day(day0, day0 + 86400)
    assert [p["sunny"] for p in d["outside"]["points"]] == [None, True, False, True] and d["outside"]["station"] == "臺北"
    assert d["ir"]["c"]["on"] is False and len(d["ir"]["c"]["changes"]) == 3
    assert d["ir"]["c"]["before"] is None  # 0 點之前還沒開始記
    log2 = sunlog.SunLog(tmp_path)
    log2.add_ir("c", day0 + 86400 + 100, False)
    assert log2.day(day0 + 86400, day0 + 2 * 86400)["ir"]["c"]["before"] is False


def test_texture_rules_out_smooth_bright_wall():
    import cv2
    import numpy as np

    from plughub import sunlog

    img = np.full((360, 640), 90, np.uint8)
    img[0:180, 320:640] = 210  # 右上：整片平滑的亮牆（被照亮，不是直射）
    for x in range(0, 320, 16):  # 左下：陽光穿過窗框，亮暗條紋
        img[200:360, x:x + 10] = 230
    ok, jpg = cv2.imencode(".jpg", img)
    g, tex = sunlog.grids(jpg.tobytes())
    smooth_only = sunlog.sunlit(g)  # 沒看明暗差：亮牆也算進去
    with_tex = sunlog.sunlit(g, tex)
    assert smooth_only > 0.2
    assert 0.0 < with_tex < 0.2  # 亮牆排除，條紋留下


def test_add_stores_texture_and_reload_uses_it(tmp_path):
    import cv2
    import numpy as np

    from plughub import sunlog

    img = np.full((360, 640), 90, np.uint8)
    img[0:180, 320:640] = 210
    ok, jpg = cv2.imencode(".jpg", img)
    log = sunlog.SunLog(tmp_path)
    row = log.add("c", 1000.0, 180, 40, jpg.tobytes())
    assert row["x"] and row["lit"] == 0.0
    log.save()
    again = sunlog.SunLog(tmp_path)
    assert again.rows[0]["lit"] == 0.0
