"""IP 大概在哪裡（國家、城市、經緯度）：用 DB-IP 的免費離線資料庫，放在樹莓派上查，不會把 IP 送出去。

每月初 DB-IP 出新版，下載一次（約 60 MB 壓縮檔，解開約 130 MB）。授權 CC BY 4.0，畫面上要寫「IP Geolocation by DB-IP」。
雲端主機的位置是機房所在地，不是人在哪裡；城市級只是大概。
"""

from __future__ import annotations

import asyncio
import gzip
import logging
import shutil
import time
import urllib.request
from datetime import date
from functools import lru_cache
from pathlib import Path
from typing import Any

_LOGGER = logging.getLogger(__name__)

URL = "https://download.db-ip.com/free/dbip-city-lite-{}.mmdb.gz"
ASN_URL = "https://download.db-ip.com/free/dbip-asn-lite-{}.mmdb.gz"
REFRESH_S = 32 * 86400


def months_back(today: date, n: int = 2) -> list[str]:
    out, y, m = [], today.year, today.month
    for _ in range(n):
        out.append(f"{y:04d}-{m:02d}")
        y, m = (y, m - 1) if m > 1 else (y - 1, 12)
    return out


class Geo:
    def __init__(self, data_dir: Path) -> None:
        self.dir = data_dir / "geo"
        self.path = self.dir / "dbip-city-lite.mmdb"
        self.url = URL
        self._reader: Any = None
        self.error: str | None = None
        self.busy = False
        self._tried = 0.0

    def _open(self) -> Any:
        if self._reader is None and self.path.exists():
            import maxminddb

            self._reader = maxminddb.open_database(str(self.path))
            self._lookup.cache_clear()
        return self._reader

    @property
    def ready(self) -> bool:
        try:
            return self._open() is not None
        except Exception:  # noqa: BLE001
            return False

    def lookup(self, ip: str) -> dict[str, Any] | None:
        """{lat, lon, city, country}；查不到（家裡的 IP、資料庫還沒下載）就 None。"""
        try:
            return self._lookup(ip) if self._open() is not None else None
        except Exception:  # noqa: BLE001
            return None

    @lru_cache(maxsize=4096)
    def _lookup(self, ip: str) -> dict[str, Any] | None:
        d = self._reader.get(ip)
        loc = (d or {}).get("location") or {}
        if loc.get("latitude") is None:
            return None
        name = lambda x: ((x or {}).get("names") or {}).get("en")  # noqa: E731
        return {"lat": round(float(loc["latitude"]), 2), "lon": round(float(loc["longitude"]), 2),
                "city": name(d.get("city")), "country": (d.get("country") or {}).get("iso_code")}

    async def refresh(self) -> None:
        """資料庫沒有、或超過一個月：下載新版（失敗就留著舊的，下次再試）。"""
        if self.busy or time.time() - self._tried < 1800 or (self.path.exists() and time.time() - self.path.stat().st_mtime < REFRESH_S):
            return
        self._tried = time.time()
        self.busy = True
        try:
            await asyncio.to_thread(self._download)
            self.error = None
        except Exception as err:  # noqa: BLE001
            self.error = str(err)[:200]
            _LOGGER.info("下載 IP 位置資料庫失敗：%s", err)
        finally:
            self.busy = False

    def _download(self) -> None:
        import maxminddb

        self.dir.mkdir(parents=True, exist_ok=True)
        gz, tmp = self.dir / f"dl-{self.path.stem}.mmdb.gz", self.dir / f"dl-{self.path.stem}.mmdb"
        last: Exception | None = None
        for month in months_back(date.today()):  # 月初新版可能還沒出：退回上個月
            try:
                req = urllib.request.Request(self.url.format(month), headers={"User-Agent": "home-hub"})
                with urllib.request.urlopen(req, timeout=120) as r, open(gz, "wb") as f:
                    shutil.copyfileobj(r, f)
                break
            except Exception as err:  # noqa: BLE001
                last = err
        else:
            raise RuntimeError(f"下載失敗：{last}")
        with gzip.open(gz, "rb") as src, open(tmp, "wb") as dst:
            shutil.copyfileobj(src, dst)
        gz.unlink(missing_ok=True)
        maxminddb.open_database(str(tmp)).close()  # 檢查檔案是好的
        old, self._reader = self._reader, None
        if old is not None:
            old.close()
        tmp.replace(self.path)
        _LOGGER.info("IP 資料庫更新好了：%s", self.path.name)


class Asn(Geo):
    """IP 是哪個網路業者（ASN，離線資料庫，每月更新）：{asn, org}。"""

    def __init__(self, data_dir: Path) -> None:
        super().__init__(data_dir)
        self.path = self.dir / "dbip-asn-lite.mmdb"
        self.url = ASN_URL

    @lru_cache(maxsize=4096)
    def _lookup(self, ip: str) -> dict[str, Any] | None:
        d = self._reader.get(ip) or {}
        if not d.get("autonomous_system_number"):
            return None
        return {"asn": d["autonomous_system_number"], "org": d.get("autonomous_system_organization")}


def points(sources: list[dict[str, Any]], geo: Geo, daily: dict[str, dict[str, Any]] | None = None) -> list[dict[str, Any]]:
    """門口紀錄的來源（同一單位一群）→ 地圖上的點：同一個城市的合在一起，次數照 IP 平分。
    每個點帶：代表 IP、試過的網址、他們做的事、所屬單位被封鎖幾次；daily（證據資料庫，ip → {"days": {日期: 次數}, "last"}）有給就加每天幾次和最後一次的時間。"""
    pts: dict[tuple[float, float], dict[str, Any]] = {}
    for g in sources:
        ips = g.get("ips") or []
        if not ips or g.get("tag") == "mine":
            continue
        share = (g.get("n") or 0) / len(ips)
        seen: set[tuple[float, float]] = set()
        for ip in ips:
            loc = geo.lookup(ip)
            if not loc:
                continue
            k = (round(loc["lat"], 1), round(loc["lon"], 1))
            p = pts.setdefault(k, {"lat": loc["lat"], "lon": loc["lon"], "city": loc["city"], "country": loc["country"],
                                   "n": 0.0, "ips": 0, "orgs": [], "tags": [], "ip_list": [], "paths": [], "cats": [], "banned": 0, "days": {}, "last": None})
            p["n"] += share
            p["ips"] += 1
            org = g.get("org") or ip
            if org not in p["orgs"] and len(p["orgs"]) < 4:
                p["orgs"].append(org)
            if g.get("tag") not in p["tags"]:
                p["tags"].append(g.get("tag"))
            if len(p["ip_list"]) < 5:
                p["ip_list"].append(ip)
            if k not in seen:  # 單位的資料一個點只算一次
                seen.add(k)
                p["banned"] += g.get("banned") or 0
                p["paths"] += [x for x in g.get("paths") or [] if x not in p["paths"]][: max(0, 4 - len(p["paths"]))]
                p["cats"] += [c for c in (g.get("c") or {}) if c not in p["cats"]]
            d = (daily or {}).get(ip)
            if d:
                for day, n in d["days"].items():
                    p["days"][day] = p["days"].get(day, 0) + n
                p["last"] = max(p["last"] or 0, d["last"])
    out = [{**p, "n": round(p["n"])} for p in pts.values()]
    return sorted(out, key=lambda p: -p["n"])
