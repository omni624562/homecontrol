"""日照紀錄：白天每幾分鐘看一次室內攝影機，記下畫面各區塊有多亮（不存照片）。

用途：算日照要知道對面大樓擋到天空的哪裡，但樓層數不知道。陽光照進客廳的那段時間，
太陽的方位和高度是算得出來的；累積幾個晴天，就能反推「太陽在哪些位置照得進來」。

記的是 32×18 格的亮度和每格的明暗差（每格 0～255，一筆各 576 個位元組），看不出人和東西，只看得出哪一塊地板被太陽照到。
"""

from __future__ import annotations

import base64
import json
import time
from datetime import datetime
from pathlib import Path
from typing import Any

GRID = (32, 18)
EVERY = 300  # 每 5 分鐘一筆
KEEP_DAYS = 30
MIN_ELEV = 2.0  # 太陽高度低於這個（度）不記：天還沒亮、或已經下山
LIT = 0.02  # 畫面有 2% 以上被直射，才算「有照到太陽」（少於這個多半是反光、雜訊）
TEX = 80  # 格子裡最亮和最暗差多少以上才算直射：陽光穿過窗框會有清楚的明暗條紋，被照亮的白牆、燈光是平滑的
CELL = 20  # 算明暗差時每格縮成 20×20 像素


def grids(jpeg: bytes) -> tuple[bytes, bytes] | None:
    """畫面縮成 32×18 格：每格的平均亮度，和每格裡面的明暗差（第 95 和第 5 百分位相減）。"""
    try:
        import cv2
        import numpy as np

        img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_GRAYSCALE)
        if img is None:
            return None
        g = cv2.resize(img, GRID, interpolation=cv2.INTER_AREA).tobytes()
        w, h = GRID
        big = cv2.resize(img, (w * CELL, h * CELL), interpolation=cv2.INTER_AREA)
        cells = big.reshape(h, CELL, w, CELL).transpose(0, 2, 1, 3).reshape(h, w, CELL * CELL)
        tex = np.percentile(cells, 95, axis=2) - np.percentile(cells, 5, axis=2)
        return g, np.clip(tex, 0, 255).astype(np.uint8).tobytes()
    except Exception:  # noqa: BLE001
        return None


def grid(jpeg: bytes) -> bytes | None:
    r = grids(jpeg)
    return r[0] if r else None


def sunlit(g: bytes, tex: bytes | None = None) -> float:
    """畫面有多少比例被太陽直射（0～1）：比整個畫面的中間值亮 25% 以上、而且夠亮（170 以上）的格子。
    白牆在陰天也很亮，所以不能只看絕對亮度；攝影機會自動調曝光，地上的陽光多半只到 180～220，
    不能要求接近全白（以前用 235，幾乎都漏掉）。
    有明暗差（tex）的話，還要格子裡有窗框影子那種明暗條紋：中午整面白牆被照亮、開著的立燈，
    亮度夠但很平滑，不是直射（2026-12-05 中午照片：沒有 tex 算成 23%，實際只有窗邊 2～3%）。"""
    if not g:
        return 0.0
    med = sorted(g)[len(g) // 2]
    return sum(1 for i, v in enumerate(g) if v >= 170 and v >= med * 1.25 and (tex is None or tex[i] >= TEX)) / len(g)


def _lit(r: dict[str, Any]) -> float:
    return sunlit(base64.b64decode(r["g"]), base64.b64decode(r["x"]) if r.get("x") else None)


class SunLog:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "sunlog.json"
        self.rows: list[dict[str, Any]] = []  # {"t", "cam", "az", "el", "lit", "g"（base64）}
        # 判斷「天色暗了」的其他訊號，先記一陣子看哪個準（還不拿來開燈）：
        self.ir: list[dict[str, Any]] = []  # 攝影機夜視燈開關的時間：{"t", "cam", "on"}，只記有變的那一刻
        self.ir_now: dict[str, dict[str, Any]] = {}  # 每台最後一次看到的：{"t", "on"}
        self.out: list[dict[str, Any]] = []  # 氣象署日照站每 10 分鐘：{"t", "station", "hours"（今天累積日照時數）, "uv", "text"}
        self._last: dict[str, float] = {}
        self._dirty = False
        try:
            saved = json.loads(self.path.read_text("utf-8"))
        except Exception:  # noqa: BLE001
            saved = {}
        self.rows = saved.get("rows") or []
        self.ir = saved.get("ir") or []
        self.ir_now = saved.get("ir_now") or {}
        self.out = saved.get("out") or []
        # 判斷方式改過的話，用存下來的亮度格子重算（格子本身沒變）
        for r in self.rows:
            try:
                lit = round(_lit(r), 3)
            except Exception:  # noqa: BLE001
                continue
            if r.get("lit") != lit:
                r["lit"] = lit
                self._dirty = True

    def due(self, cam_id: str, now: float) -> bool:
        return now - self._last.get(cam_id, 0) >= EVERY

    def skip(self, cam_id: str, now: float) -> None:
        self._last[cam_id] = now

    def add(self, cam_id: str, now: float, az: float, el: float, jpeg: bytes) -> dict[str, Any] | None:
        self._last[cam_id] = now
        r = grids(jpeg)
        if r is None:
            return None
        g, tex = r
        row = {"t": round(now), "cam": cam_id, "az": round(az, 1), "el": round(el, 1), "lit": round(sunlit(g, tex), 3),
               "g": base64.b64encode(g).decode(), "x": base64.b64encode(tex).decode()}
        self.rows.append(row)
        cut = now - KEEP_DAYS * 86400
        if self.rows and self.rows[0]["t"] < cut:
            self.rows = [r for r in self.rows if r["t"] >= cut]
        self._dirty = True
        return row

    def add_ir(self, cam_id: str, now: float, on: bool) -> None:
        """攝影機夜視燈現在開著沒；跟上次不一樣才記一筆。"""
        last = self.ir_now.get(cam_id)
        if last is None or last["on"] != on:
            self.ir.append({"t": round(now), "cam": cam_id, "on": on})
        self.ir_now[cam_id] = {"t": round(now), "on": on}
        self._trim(now)
        self._dirty = True

    def add_out(self, obs: dict[str, Any]) -> bool:
        """氣象署日照站的一筆觀測（同一個觀測時間只記一次）。"""
        try:
            t = round(datetime.fromisoformat(obs["at"]).timestamp())
        except Exception:  # noqa: BLE001
            return False
        if self.out and self.out[-1]["t"] >= t:
            return False
        self.out.append({"t": t, "station": obs.get("station"), "hours": obs.get("hours"), "uv": obs.get("uv"), "text": obs.get("text")})
        self._trim(t)
        self._dirty = True
        return True

    def _trim(self, now: float) -> None:
        cut = now - KEEP_DAYS * 86400
        if self.ir and self.ir[0]["t"] < cut:
            self.ir = [x for x in self.ir if x["t"] >= cut]
        if self.out and self.out[0]["t"] < cut:
            self.out = [x for x in self.out if x["t"] >= cut]

    def save(self) -> None:
        if not self._dirty:
            return
        self._dirty = False
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"rows": self.rows, "ir": self.ir, "ir_now": self.ir_now, "out": self.out}), "utf-8")
        tmp.replace(self.path)

    def day(self, start: float, end: float) -> dict[str, Any]:
        """某一天每台攝影機的日照：每 5 分鐘一筆照到幾成、幾點開始照到、照了多久、最多照到幾成（生活頁的日照卡片用）。"""
        cams: dict[str, list[dict[str, Any]]] = {}
        for r in self.rows:
            if start <= r["t"] < end:
                cams.setdefault(r["cam"], []).append({"t": r["t"], "lit": r["lit"]})
        out = []
        for cam, pts in cams.items():
            on = [p for p in pts if p["lit"] >= LIT]
            peak = max(pts, key=lambda p: p["lit"])
            out.append({
                "cam": cam, "points": pts,
                "first": on[0]["t"] if on else None, "last": on[-1]["t"] if on else None,
                "minutes": len(on) * EVERY // 60,
                "peak": peak["lit"], "peak_t": peak["t"],
                "now": pts[-1],
            })
        # 外面：日照時數比上一筆多，就是這 10 分鐘有出太陽（每天半夜歸零，所以只跟同一天的比）
        pts = [x for x in self.out if start <= x["t"] < end]
        outside = []
        for i, x in enumerate(pts):
            prev = pts[i - 1]["hours"] if i else None
            sunny = None if prev is None or x["hours"] is None else x["hours"] > prev + 1e-6
            outside.append({"t": x["t"], "sunny": sunny, "uv": x["uv"], "text": x["text"]})
        ir = {}
        for cam, v in self.ir_now.items():
            before = [x["on"] for x in self.ir if x["cam"] == cam and x["t"] < start]
            ir[cam] = {"on": v["on"], "t": v["t"],
                       "before": before[-1] if before else None,  # 今天 0 點時開著沒（None＝那時候還沒開始記）
                       "changes": [{"t": x["t"], "on": x["on"]} for x in self.ir if x["cam"] == cam and start <= x["t"] < end]}
        return {"cams": out, "lit": LIT, "every": EVERY, "outside": {"station": pts[-1]["station"] if pts else None, "points": outside}, "ir": ir}

    def summary(self) -> dict[str, Any]:
        """給畫面和檢查用：記了幾筆、幾天、最近一筆。"""
        days = {time.strftime("%Y-%m-%d", time.localtime(r["t"])) for r in self.rows}
        last = self.rows[-1] if self.rows else None
        return {"rows": len(self.rows), "days": len(days), "last": {k: last[k] for k in ("t", "cam", "az", "el", "lit")} if last else None}
