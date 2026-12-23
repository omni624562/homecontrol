"""常來的人：門口沒認出是誰的「有人來」，記下外觀特徵（Jetson SigLIP 2）和一張全身小圖，7 天內同一個人來 3 次以上就自動成一群，
讓家人取名字（清潔阿姨、送貨的…）。

外觀只當「可能是誰」的建議，家人按了才算（2026-12-23：以前自動寫名字，用一群人的平均特徵比，結果門口 25 次不同的人都寫成同一個人）。
建議用家人選過的那幾次一張一張比（picks，7 天後刪，因為衣服會換），不用平均。

存在 data/visitors.json（特徵是數字，看不出原本的樣子）和 data/faces_thumbs/visitor_*.jpg（全身小圖），都 7 天後刪。
"""
from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

from .reid import SAME, _unit

KEEP_S = 7 * 86400
GROUP_MIN = 3


class Visitors:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "visitors.json"
        self.thumbs = data_dir / "faces_thumbs"
        try:
            d = json.loads(self.path.read_text("utf-8"))
        except (FileNotFoundError, ValueError):
            d = {}
        self.visits: list[dict[str, Any]] = d.get("visits") or []  # {"id", "t", "cam", "emb", "thumb"}
        self.named: list[dict[str, Any]] = d.get("named") or []  # {"id", "name", "emb", "n"}（以前取的名字；平均特徵不再拿來認人）
        self.picks: list[dict[str, Any]] = d.get("picks") or []  # 家人選過「這是誰」的：{"item", "pid", "emb", "t"}

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"visits": self.visits, "named": self.named, "picks": self.picks}), "utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    def prune(self, now: float | None = None) -> None:
        now = now or time.time()
        for v in [v for v in self.visits if now - v["t"] > KEEP_S]:
            if v.get("thumb"):
                (self.thumbs / v["thumb"]).unlink(missing_ok=True)
        self.visits = [v for v in self.visits if now - v["t"] <= KEEP_S]
        self.picks = [p for p in self.picks if now - p["t"] <= KEEP_S]

    def pick(self, item: str, pid: str | None, emb: Any, t: float) -> None:
        """家人選了這一筆是誰（pid 空的＝改回不認得）：記下這次的外觀，之後穿得像的給建議。"""
        self.picks = [p for p in self.picks if p["item"] != item]
        if pid:
            self.picks.append({"item": item, "pid": pid, "emb": [round(float(x), 4) for x in _unit(emb)], "t": round(t)})
        self.save()

    def guess(self, emb: Any) -> str | None:
        """外觀最像哪個人（只是建議）：要夠像，而且比第二個人明顯像。"""
        e = _unit(emb)
        best: dict[str, float] = {}
        for p in self.picks:
            best[p["pid"]] = max(best.get(p["pid"], 0.0), float(e @ _unit(p["emb"])))
        top = sorted(best.items(), key=lambda kv: -kv[1])
        if not top or top[0][1] < SAME or (len(top) > 1 and top[0][1] - top[1][1] < 0.02):
            return None
        return top[0][0]

    def add(self, cam: str, t: float, emb: Any, thumb: bytes | None) -> None:
        vid = uuid.uuid4().hex[:10]
        name = None
        if thumb:
            self.thumbs.mkdir(exist_ok=True)
            name = f"visitor_{vid}.jpg"
            (self.thumbs / name).write_bytes(thumb)
            os.chmod(self.thumbs / name, 0o600)
        self.visits.append({"id": vid, "t": round(t), "cam": cam, "emb": [round(float(x), 4) for x in _unit(emb)], "thumb": name})
        self.prune(t)
        self.save()

    def groups(self) -> list[dict[str, Any]]:
        """7 天內來過的不認得的人，外觀像的分成一群（貪婪法）；來 GROUP_MIN 次以上的才列出來。"""
        import numpy as np

        groups: list[dict[str, Any]] = []
        for v in sorted(self.visits, key=lambda x: x["t"]):
            e = _unit(v["emb"])
            best = max(groups, key=lambda g: float(e @ g["emb"]), default=None)
            if best is not None and float(e @ best["emb"]) >= SAME:
                best["visits"].append(v)
                best["emb"] = _unit(np.mean([_unit(x["emb"]) for x in best["visits"]], axis=0))
            else:
                groups.append({"emb": e, "visits": [v]})
        out = []
        for g in groups:
            vs = g["visits"]
            if len(vs) < GROUP_MIN:
                continue
            days = sorted({datetime.fromtimestamp(v["t"]).strftime("%a") for v in vs})
            hours = sorted(datetime.fromtimestamp(v["t"]).hour for v in vs)
            out.append({"id": vs[0]["id"], "count": len(vs), "visit_ids": [v["id"] for v in vs], "first": vs[0]["t"], "last": vs[-1]["t"],
                        "weekdays": [datetime.fromtimestamp(v["t"]).weekday() for v in vs], "hours": [hours[0], hours[-1]],
                        "thumbs": [v["thumb"] for v in vs if v.get("thumb")][-3:], "_days": days})
        return sorted(out, key=lambda g: -g["count"])

    def name_group(self, gid: str, pid: str) -> int:
        """家人說這一群是誰：那幾次的外觀都記成他（之後給建議用），從群裡拿掉（小圖也刪）。回傳幾次，找不到是 0。"""
        g = next((g for g in self.groups() if g["id"] == gid), None)
        if g is None:
            return 0
        ids = set(g["visit_ids"])
        for v in [v for v in self.visits if v["id"] in ids]:
            self.picks.append({"item": v["id"], "pid": pid, "emb": v["emb"], "t": v["t"]})
            if v.get("thumb"):
                (self.thumbs / v["thumb"]).unlink(missing_ok=True)
        self.visits = [v for v in self.visits if v["id"] not in ids]
        self.save()
        return len(ids)

    def forget(self, nid: str) -> bool:
        before = len(self.named)
        self.named = [n for n in self.named if n["id"] != nid]
        self.save()
        return len(self.named) != before
