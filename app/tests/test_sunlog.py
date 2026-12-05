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
    row = log.add("c", 1000, 140.4, 32.1, _jpeg(patch))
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
