"""人臉：找臉（YuNet，MIT）、認人（SFace，Apache 2.0），都在樹莓派上跑。

- 只在攝影機看到人的時候才找臉（省 CPU）。
- 家人和訪客的臉只存「數字特徵」（每張 128 個數字），不存照片：data/faces.json（600 權限）。
- 陌生人的小圖、區域／線偵測到時的畫面（連拍幾張）存在 data/faces_thumbs/，7 天後自動刪掉；只有「可以看攝影機」的裝置拿得到。
- 判斷結果三種：known（認得：家人或訪客）、stranger（看清楚了、但誰都不像）、unclear（臉太小、太暗、側臉）。
"""
from __future__ import annotations

import json
import logging
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any

from .camera import MODEL

_LOGGER = logging.getLogger(__name__)

MODELS = MODEL.parent
DET_MODEL = MODELS / "face_detection_yunet_2023mar.onnx"
REC_MODEL = MODELS / "face_recognition_sface_2021dec.onnx"
DET_SCALE = 0.5  # 找臉時先把畫面縮成一半（1080p 整張要 0.3 秒，一半約 0.08 秒）
MATCH = 0.363  # SFace 建議的門檻：餘弦相似度到這裡算同一個人
STRONG = 0.5  # 這麼像就直接相信，不用等手機連上 Wi-Fi
CLEAR_W = 48  # 原圖上臉寬至少這麼多像素、偵測分數夠高，才算「看清楚」（才可能判成陌生人）
CLEAR_SCORE = 0.9
SAMPLES = 10  # 登記時每個人存幾個特徵
ENROLL_S = 40  # 登記最多拍幾秒
MIN_SAMPLES = 3
LOG_KEEP_S = 7 * 86400
LOG_MAX = 500


def _norm(v: Any) -> Any:
    import numpy as np

    v = np.asarray(v, dtype=np.float32).flatten()
    n = float(np.linalg.norm(v))
    return v / n if n else v


class Engine:
    """找臉＋認人。第一次用到才載入模型。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._det = None
        self._rec = None

    def _load(self) -> None:
        if self._det is None:
            import cv2

            self._det = cv2.FaceDetectorYN.create(str(DET_MODEL), "", (320, 320), 0.7, 0.3, 50)
            self._rec = cv2.FaceRecognizerSF.create(str(REC_MODEL), "")

    def analyze(self, jpeg: bytes) -> list[dict[str, Any]]:
        """一張 JPEG → 每張臉：{"w": 原圖臉寬, "score": 偵測分數, "clear": 看清楚了嗎, "feat": 特徵, "box": (x, y, w, h)}"""
        import cv2
        import numpy as np

        with self._lock:
            self._load()
            img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                return []
            small = cv2.resize(img, None, fx=DET_SCALE, fy=DET_SCALE, interpolation=cv2.INTER_AREA)
            self._det.setInputSize((small.shape[1], small.shape[0]))
            _, found = self._det.detect(small)
            out = []
            for f in found if found is not None else []:
                full = f.copy()
                full[:14] = f[:14] / DET_SCALE  # 框和 5 個特徵點換回原圖座標
                w, score = float(full[2]), float(full[14])
                feat = _norm(self._rec.feature(self._rec.alignCrop(img, full)))
                out.append({"w": w, "score": score, "clear": w >= CLEAR_W and score >= CLEAR_SCORE, "feat": feat,
                            "box": tuple(int(x) for x in full[:4])})
            return out

    def from_thumb(self, thumb: bytes) -> list[float]:
        """紀錄裡存的臉部小圖（160 像素）→ 特徵：太小找不到臉，先放大 4 倍。找不到就空的。"""
        import cv2
        import numpy as np

        img = cv2.imdecode(np.frombuffer(thumb, np.uint8), cv2.IMREAD_COLOR)
        if img is None or max(img.shape[:2]) > 200:  # 不是臉的小圖（整個畫面）
            return []
        ok, buf = cv2.imencode(".jpg", cv2.resize(img, None, fx=4, fy=4, interpolation=cv2.INTER_CUBIC))
        found = self.analyze(buf.tobytes()) if ok else []
        return [round(float(x), 5) for x in max(found, key=lambda f: f["w"])["feat"]] if found else []

    @staticmethod
    def thumb(jpeg: bytes, box: tuple[int, int, int, int], size: int = 160) -> bytes:
        """把臉（多留一點邊）裁成小圖。"""
        import cv2
        import numpy as np

        img = cv2.imdecode(np.frombuffer(jpeg, np.uint8), cv2.IMREAD_COLOR)
        x, y, w, h = box
        m = int(max(w, h) * 0.4)
        x0, y0 = max(0, x - m), max(0, y - m)
        crop = img[y0:min(img.shape[0], y + h + m), x0:min(img.shape[1], x + w + m)]
        if crop.size == 0:
            return b""
        scale = size / max(crop.shape[:2])
        crop = cv2.resize(crop, None, fx=scale, fy=scale, interpolation=cv2.INTER_AREA)
        ok, buf = cv2.imencode(".jpg", crop, [cv2.IMWRITE_JPEG_QUALITY, 80])
        return buf.tobytes() if ok else b""


def classify(face: dict[str, Any], match: tuple[str | None, float]) -> tuple[str, str | None, float]:
    """一張臉 → ("known", 誰, 相似度) / ("stranger", None, 相似度) / ("unclear", None, 相似度)。"""
    pid, sim = match
    if pid and sim >= MATCH:
        return "known", pid, sim
    return ("stranger" if face.get("clear") else "unclear"), None, sim


class Gallery:
    """認得的人：家人（id = 「誰在家」的人）和訪客（id = g-…），每人幾個特徵。"""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "faces.json"
        self.people: dict[str, dict[str, Any]] = {}
        self._arr: dict[str, Any] = {}
        try:
            self.people = json.loads(self.path.read_text("utf-8")).get("people") or {}
        except FileNotFoundError:
            pass
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("讀不到人臉資料：%s", err)

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"people": self.people}, ensure_ascii=False), "utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)
        self._arr = {}

    def set(self, pid: str, name: str, kind: str, feats: list[Any], **extra: Any) -> None:
        self.people[pid] = {**(self.people.get(pid) or {}), "name": name, "kind": kind,
                            "feats": [[round(float(x), 5) for x in f] for f in feats], "at": round(time.time()), **extra}
        self.save()

    def remove(self, pid: str) -> bool:
        if self.people.pop(pid, None) is None:
            return False
        self.save()
        return True

    def learn(self, pid: str, name: str, kind: str, feat: list[float], **extra: Any) -> bool:
        """家人在紀錄上選了「這是誰」：把那張臉加進他的特徵。太像已經有的、已經夠多的就不加。"""
        import numpy as np

        old = (self.people.get(pid) or {}).get("feats") or []
        f = np.asarray(feat, dtype=np.float32)
        if len(old) >= SAMPLES * 2 or any(float(np.asarray(o, dtype=np.float32) @ f) >= 0.97 for o in old):
            return False
        self.set(pid, name, kind, [*old, feat], **extra)
        return True

    def unlearn(self, pid: str, feat: list[float]) -> None:
        """選錯了改掉：從那個人的特徵拿掉這張臉。"""
        import numpy as np

        p = self.people.get(pid)
        if not p:
            return
        f = np.asarray(feat, dtype=np.float32)
        left = [o for o in p.get("feats") or [] if float(np.asarray(o, dtype=np.float32) @ f) < 0.9999]
        if not left and p.get("kind") != "guest":
            self.remove(pid)
        elif len(left) < len(p.get("feats") or []):
            p["feats"] = left
            self.save()

    def guess(self, feat: list[float]) -> tuple[str, float] | None:
        """紀錄上的建議「可能是誰」：夠像、而且比第二像的人明顯像。只是建議，家人按了才算。"""
        import numpy as np

        f = np.asarray(feat, dtype=np.float32)
        sims = sorted(((float((np.asarray(p["feats"], dtype=np.float32) @ f).max()), pid) for pid, p in self.people.items() if p.get("feats")), reverse=True)
        if not sims or sims[0][0] < MATCH or (len(sims) > 1 and sims[0][0] - sims[1][0] < 0.05):
            return None
        return sims[0][1], round(sims[0][0], 2)

    def match(self, feat: Any) -> tuple[str | None, float]:
        """最像誰、多像（餘弦相似度）。"""
        import numpy as np

        best: tuple[str | None, float] = (None, 0.0)
        for pid, p in self.people.items():
            if not p.get("feats"):
                continue
            if pid not in self._arr:
                self._arr[pid] = np.asarray(p["feats"], dtype=np.float32)
            sim = float((self._arr[pid] @ feat).max())
            if sim > best[1]:
                best = (pid, sim)
        return best

    def public(self) -> list[dict[str, Any]]:
        return [{"id": pid, "name": p.get("name"), "kind": p.get("kind"), "samples": len(p.get("feats") or []), "at": p.get("at"),
                 "notify": p.get("notify", True)} for pid, p in self.people.items()]


def jpeg_size(jpeg: bytes) -> tuple[int, int] | None:
    """JPEG 的寬、高（只讀檔頭，不解碼）；看不懂就 None。"""
    i = 2
    n = len(jpeg)
    if jpeg[:2] != b"\xff\xd8":
        return None
    while i + 9 < n:
        if jpeg[i] != 0xFF:
            i += 1
            continue
        m = jpeg[i + 1]
        if m in (0xD8, 0x01) or 0xD0 <= m <= 0xD7:
            i += 2
            continue
        ln = int.from_bytes(jpeg[i + 2:i + 4], "big")
        if m in (0xC0, 0xC1, 0xC2, 0xC3, 0xC5, 0xC6, 0xC7, 0xC9, 0xCA, 0xCB, 0xCD, 0xCE, 0xCF):
            return int.from_bytes(jpeg[i + 7:i + 9], "big"), int.from_bytes(jpeg[i + 5:i + 7], "big")
        i += 2 + ln
    return None


TV_KEEP_S = 86400  # 電視看過一次，記著它的位置一天（電視不會動；偵測偶爾漏掉也照樣擋）


def _inside(px: float, py: float, b: list[float], pad: float = 0.05) -> bool:
    x, y, w, h = b
    return x - pad * w <= px <= x + (1 + pad) * w and y - pad * h <= py <= y + (1 + pad) * h


def on_screen(box: tuple[int, ...], size: tuple[int, int], screens: list[list[float]], people: list[list[float]] | None = None) -> bool:
    """臉（原圖像素 x, y, w, h）是不是電視裡的人：臉的中心在電視框裡（框是 0～1 的 x, y, w, h，往外放寬 5%），
    而且沒有哪個「人」的框包著這張臉、又伸到電視下面（真的人站在電視前面，身體會到地上；電視裡的人整個在電視裡）。"""
    cx, cy = (box[0] + box[2] / 2) / size[0], (box[1] + box[3] / 2) / size[1]
    for s in screens:
        if not _inside(cx, cy, s):
            continue
        real = any(_inside(cx, cy, p, 0) and p[1] + p[3] > s[1] + s[3] * 1.1 for p in people or [])
        if not real:
            return True
    return False


def pick_samples(cands: list[tuple[float, Any]], n: int = SAMPLES) -> list[Any]:
    """登記：從拍到的臉裡挑品質最好、又彼此不要太像的 n 個（不同角度比較認得準）。"""
    import numpy as np

    out: list[Any] = []
    for _, f in sorted(cands, key=lambda x: -x[0]):
        if all(float(np.dot(f, g)) < 0.97 for g in out):
            out.append(f)
        if len(out) >= n:
            break
    return out


class FaceLog:
    """認臉紀錄（最近 7 天）：家人、訪客只記名字；陌生人多存一張小圖。"""

    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "faces_log.json"
        self.dir = data_dir / "faces_thumbs"
        self.items: list[dict[str, Any]] = []
        try:
            self.items = json.loads(self.path.read_text("utf-8")).get("items") or []
        except FileNotFoundError:
            pass
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("讀不到認臉紀錄：%s", err)

    def add(self, item: dict[str, Any], thumb: bytes | None = None) -> dict[str, Any]:
        item = {"id": uuid.uuid4().hex[:10], "t": round(time.time()), **item, "thumb": bool(thumb)}
        if thumb:
            self._write(f"{item['id']}.jpg", thumb)
        i = len(self.items)
        while i and self.items[i - 1]["t"] > item["t"]:  # 晚一點才記的（例如人走了才判斷）：照發生的時間插進去
            i -= 1
        self.items.insert(i, item)
        self.prune()
        return item

    def get(self, item_id: str) -> dict[str, Any] | None:
        return next((x for x in self.items if x["id"] == item_id), None)

    def public(self, limit: int = 300) -> list[dict[str, Any]]:
        """給畫面的（新的在前）：底線開頭的是內部用的（臉的特徵），不送出去。"""
        return [{k: v for k, v in x.items() if not k.startswith("_")} for x in reversed(self.items[-limit:])]

    def set_thumb(self, item: dict[str, Any], jpeg: bytes) -> None:
        if item in self.items and jpeg:
            self._write(f"{item['id']}.jpg", jpeg)
            item["thumb"] = True

    def _write(self, name: str, data: bytes) -> None:
        self.dir.mkdir(exist_ok=True)
        p = self.dir / name
        p.write_bytes(data)
        os.chmod(p, 0o600)

    def add_frame(self, item: dict[str, Any], jpeg: bytes) -> None:
        """偵測到之後接著拍的畫面（{id}_1.jpg、{id}_2.jpg…）。紀錄已經刪掉就不存。"""
        if item not in self.items or not jpeg:
            return
        n = int(item.get("frames") or 0) + 1
        self._write(f"{item['id']}_{n}.jpg", jpeg)
        item["frames"] = n
        self.prune()

    def prune(self, now: float | None = None) -> None:
        now = now or time.time()
        keep = [x for x in self.items if now - x["t"] < LOG_KEEP_S][-LOG_MAX:]
        for x in self.items:
            if x not in keep:
                if x.get("thumb"):
                    (self.dir / f"{x['id']}.jpg").unlink(missing_ok=True)
                for n in range(1, int(x.get("frames") or 0) + 1):
                    (self.dir / f"{x['id']}_{n}.jpg").unlink(missing_ok=True)
        self.items = keep
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"items": self.items}, ensure_ascii=False), "utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    def thumb_path(self, item_id: str) -> Path | None:
        if not re.fullmatch(r"[0-9a-f]{1,32}(_\d{1,2})?", item_id):
            return None
        p = self.dir / f"{item_id}.jpg"
        return p if p.exists() else None
