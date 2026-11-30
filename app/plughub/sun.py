"""日出、日落時間（不用上網）。

演算法：美國海軍天文台 Almanac for Computers（NOAA 常用的簡化版），誤差約 1～2 分鐘，
和 TP-Link 插座自己算的結果一致。位置用插座裡存的經緯度（Kasa App 設定時寫進去的）。
"""

from __future__ import annotations

import math
from datetime import date, datetime, timedelta, timezone

ZENITH = 90.833  # 太陽上緣碰到地平線（含大氣折射）


def _event(day: date, lat: float, lon: float, rising: bool, tz_hours: float) -> float | None:
    """回傳當地時間（小時，0～24）；極區沒有日出日落時回傳 None。"""
    rad, deg = math.radians, math.degrees
    n = day.timetuple().tm_yday
    lng_hour = lon / 15
    t = n + ((6 if rising else 18) - lng_hour) / 24
    m = 0.9856 * t - 3.289
    l = (m + 1.916 * math.sin(rad(m)) + 0.020 * math.sin(rad(2 * m)) + 282.634) % 360
    ra = deg(math.atan(0.91764 * math.tan(rad(l)))) % 360
    ra = (ra + (math.floor(l / 90) * 90 - math.floor(ra / 90) * 90)) / 15
    sin_dec = 0.39782 * math.sin(rad(l))
    cos_dec = math.cos(math.asin(sin_dec))
    cos_h = (math.cos(rad(ZENITH)) - sin_dec * math.sin(rad(lat))) / (cos_dec * math.cos(rad(lat)))
    if not -1 <= cos_h <= 1:
        return None
    h = (360 - deg(math.acos(cos_h)) if rising else deg(math.acos(cos_h))) / 15
    local_t = h + ra - 0.06571 * t - 6.622
    return (local_t - lng_hour + tz_hours) % 24


def minutes(day: date, lat: float, lon: float, kind: str) -> int | None:
    """當天日出（kind="sunrise"）或日落（"sunset"）是幾點幾分（從午夜算的分鐘數）。"""
    noon = datetime.combine(day, datetime.min.time()) + timedelta(hours=12)
    tz = noon.astimezone().utcoffset().total_seconds() / 3600
    hours = _event(day, lat, lon, kind == "sunrise", tz)
    return None if hours is None else int(round(hours * 60)) % 1440


def position(when: datetime, lat: float, lon: float) -> tuple[float, float]:
    """太陽現在在哪：（方位角，高度角），單位是度。方位角從正北順時針算（東 90、南 180、西 270）。

    NOAA 的簡化公式，誤差約 0.2 度以內；when 沒有時區就當成這台機器的當地時間。
    """
    rad, deg = math.radians, math.degrees
    utc = when.astimezone(timezone.utc)
    n = utc.timetuple().tm_yday
    hours = utc.hour + utc.minute / 60 + utc.second / 3600
    g = 2 * math.pi / 365 * (n - 1 + (hours - 12) / 24)
    eqtime = 229.18 * (0.000075 + 0.001868 * math.cos(g) - 0.032077 * math.sin(g) - 0.014615 * math.cos(2 * g) - 0.040849 * math.sin(2 * g))
    dec = (0.006918 - 0.399912 * math.cos(g) + 0.070257 * math.sin(g) - 0.006758 * math.cos(2 * g) + 0.000907 * math.sin(2 * g)
           - 0.002697 * math.cos(3 * g) + 0.00148 * math.sin(3 * g))
    ha = rad((hours * 60 + eqtime + 4 * lon) / 4 - 180)  # 時角
    la = rad(lat)
    cos_zen = max(-1.0, min(1.0, math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(ha)))
    el = 90 - deg(math.acos(cos_zen))
    az = (deg(math.atan2(math.sin(ha), math.cos(ha) * math.sin(la) - math.tan(dec) * math.cos(la))) + 180) % 360
    return az, el
