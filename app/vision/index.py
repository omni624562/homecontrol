"""半夜重看前一天的錄影：每台攝影機的人、狗、包包…框出來記住，算成「長什麼樣子」的數字，給摘要和打字找錄影用。

- 錄影是錄影機（app/recorder）存的 1 分鐘一段 MP4；這裡只解關鍵影格（Jetson 硬體解碼，一分鐘的影片 0.6 秒），每 2 張取 1 張
- 每張：YOLOX 找東西 → 會動的東西（人、狗、貓、包包、行李箱、腳踏車…）裁下來，SigLIP 2（Apache 2.0，多語言）算特徵
  同一個地方一直放著的東西（同類、框幾乎一樣）2 分鐘內只算一次
- 存在 /index/<攝影機>/<YYYYMMDD>.npz（時間、類別、分數、框、特徵 FP16），保留 KEEP_DAYS 天；旁邊的 .npy 是沒壓縮的特徵、
  .q8.npy 是縮成一格一個位元組的（先用它快速挑，再用 .npy 算準），找錄影用
- 摘要：有人出現的時段（中間斷不到 VISIT_GAP 秒算同一次）、每類東西出現幾次
- 找：關鍵字先對到類別（人、狗…，很準），其餘的描述用 SigLIP 排名（顏色、穿著；從上往下拍的小人比較不準）
影像不存檔；特徵是數字，看不出原本的畫面。
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable

import cv2
import numpy as np

import ghost

LOG = logging.getLogger("vision.index")
REC = Path("/rec")
OUT = Path("/index")
SIGLIP = Path("/models/siglip2")
KEEP_DAYS = 31  # 天：分析結果留多久（錄影的「有事的片段」留 30 天，找錄影也能找那麼久）
RUN_AT = 2  # 半夜 2 點開始
EVERY_KEY = 2  # 每幾張關鍵影格看一張（約 2.4 秒一張）
MIN_SCORE = 0.45
PERSON_MIN = 0.55  # 人：跟即時判斷「有人」同一個門檻（床上的被子 0.49 不算）
VISIT_GAP = 20  # 秒：人不見這麼久才算這次結束
VISIT_MIN = 2  # 至少幾張看到人才算一次「有人來」
STATIC_S = 600  # 秒：同一個地方一直放著的東西（同類、框幾乎一樣），多久才再算一次特徵
PER_DAY = 12  # 找錄影：一台一天最多拿幾個最像的（最後只留 12 個）
WORDS_KEEP = 200  # 找過的字留幾個（只存雜湊和特徵，不存打了什麼）
TEXT_IDLE = 600  # 秒：文字模型多久沒用就放掉（1 GB 多）
DYNAMIC = {"person", "dog", "cat", "bird", "backpack", "handbag", "suitcase", "umbrella", "bicycle", "motorcycle", "car", "truck",
           "sports_ball", "skateboard"}  # 會移動、會被帶進帶出的東西（椅子、瓶子、書這些家裡本來就有的不記）
# 中文關鍵字 → 物件類別（找的時候先篩這個）
WORDS = {"人": "person", "男": "person", "女": "person", "小孩": "person", "外送": "person", "快遞": "person", "郵差": "person",
         "狗": "dog", "貓": "cat", "鳥": "bird", "背包": "backpack", "包包": "handbag", "手提包": "handbag", "提袋": "handbag",
         "行李箱": "suitcase", "雨傘": "umbrella", "傘": "umbrella", "腳踏車": "bicycle", "單車": "bicycle", "機車": "motorcycle",
         "摩托車": "motorcycle", "汽車": "car", "車子": "car", "卡車": "truck", "球": "sports_ball", "滑板": "skateboard",
         }
# 「東西多了」時，多的是什麼（英文描述 SigLIP 比較準；名稱給人看）
ITEMS = {"包裹": ["a cardboard box", "a delivery package", "a parcel on the floor"], "袋子": ["a plastic bag", "a shopping bag", "a paper bag"],
         "垃圾袋": ["a garbage bag"], "外送餐點": ["a food delivery bag"], "鞋子": ["a pair of shoes", "shoes on the floor"],
         "雨傘": ["an umbrella"], "推車": ["a baby stroller", "a shopping cart", "a hand truck"], "腳踏車": ["a bicycle"],
         "空的": ["an empty floor", "a tiled floor", "an empty corridor", "a wall"]}
ITEM_MARGIN = 0.01  # 要比「空的」明顯像才說是什麼（實測：電風扇被看成包裹只差 0.007，紙盒差 0.026）
NAMES = {"person": "人", "dog": "狗", "cat": "貓", "bird": "鳥", "backpack": "背包", "handbag": "包包", "suitcase": "行李箱", "umbrella": "雨傘",
         "bicycle": "腳踏車", "motorcycle": "機車", "car": "汽車", "truck": "卡車"}


def _iou(a, b) -> float:
    iw = max(0.0, min(a[0] + a[2], b[0] + b[2]) - max(a[0], b[0]))
    ih = max(0.0, min(a[1] + a[3], b[1] + b[3]) - max(a[1], b[1]))
    inter = iw * ih
    return inter / (a[2] * a[3] + b[2] * b[3] - inter + 1e-9)


def seg_start(p: Path) -> float | None:
    try:
        return datetime.strptime(p.stem, "%Y%m%d-%H%M%S").timestamp()
    except ValueError:
        return None


def visits(times: np.ndarray, cls: np.ndarray) -> list[dict[str, Any]]:
    """有人的時間點 → 一次一次的「有人來」（中間斷不到 VISIT_GAP 秒算同一次）。"""
    ts = np.sort(times[cls == "person"])
    out: list[dict[str, Any]] = []
    for t in ts:
        if out and t - out[-1]["end"] <= VISIT_GAP:
            out[-1]["end"] = float(t)
            out[-1]["n"] += 1
        else:
            out.append({"start": float(t), "end": float(t), "n": 1})
    return out


def _shrink(emb: np.ndarray) -> np.ndarray:
    """特徵縮成 int8（每一欄各自的比例放在最前面 4 列）：FP16 轉換很慢，int8 快三倍以上。"""
    f = emb.astype(np.float32)
    s = (np.maximum(np.abs(f).max(0), 1e-6) / 127 if len(f) else np.ones(emb.shape[1])).astype(np.float32)
    return np.concatenate([np.frombuffer(s.tobytes(), np.int8).reshape(4, -1), np.round(f / s).astype(np.int8)])


def _rough(q8: np.ndarray, idx: np.ndarray, te: np.ndarray) -> tuple[np.ndarray, float]:
    """用 int8 算大概的分數，和誤差最多多少。"""
    qs = te * np.frombuffer(np.ascontiguousarray(q8[:4]).tobytes(), np.float32)
    body = q8[4:]
    full = len(idx) == len(body)
    sc = np.empty(len(idx), np.float32)
    for i in range(0, len(idx), 2048):
        sc[i:i + 2048] = (body[i:i + 2048] if full else body[idx[i:i + 2048]]).astype(np.float32) @ qs
    return sc, 6 * float(np.sqrt((qs ** 2).sum() / 12)) + 1e-5


def _spread(sc: np.ndarray, t: np.ndarray, n: int) -> list[int]:
    """照分數從高到低，30 秒內的算同一筆，拿到 n 個就停。"""
    out: list[int] = []
    left = sc.copy()
    while len(out) < n and len(left):
        j = int(left.argmax())
        if left[j] == -np.inf:
            break
        out.append(j)
        left[np.abs(t - t[j]) < 30] = -np.inf
    return out


def _read_words() -> dict[str, list[float]]:
    try:
        d = json.loads((OUT / ".words.json").read_text())
        return {k: v for k, v in d.items() if len(v) == 768}
    except (OSError, ValueError, AttributeError, TypeError):
        return {}


class Index:
    def __init__(self, detect: Callable[[np.ndarray], list[dict[str, Any]]], gpu: list[str]) -> None:
        import onnxruntime as ort

        self.detect = detect
        self.gpu = gpu
        self.vision = ort.InferenceSession(str(SIGLIP / "vision_model_fp16.onnx"), providers=gpu)
        self.text = None
        self.text_used = 0.0
        self._labels: dict[str, np.ndarray] | None = None
        self.lock = threading.Lock()
        self._small: dict[str, tuple[int, dict[str, np.ndarray]]] = {}  # 找錄影：時間、類別、框（小，留在記憶體）
        self._words = _read_words()
        self.status: dict[str, Any] = {"running": False, "last": None, "error": None}
        from tokenizers import Tokenizer

        self.tok = Tokenizer.from_file(str(SIGLIP / "tokenizer.json"))
        threading.Thread(target=self._loop, daemon=True).start()

    # ---- 特徵 ----
    def _img_emb(self, crops: list[np.ndarray]) -> np.ndarray:
        x = np.stack([((cv2.resize(cv2.cvtColor(c, cv2.COLOR_BGR2RGB), (224, 224)).astype(np.float32) / 255.0 - 0.5) / 0.5).transpose(2, 0, 1) for c in crops])
        e = self.vision.run(["pooler_output"], {"pixel_values": x})[0].astype(np.float32)
        return (e / np.linalg.norm(e, axis=1, keepdims=True)).astype(np.float16)

    def warm(self) -> None:
        """有人點了「找錄影」的輸入框：先把文字模型載入，打完字就能找。"""
        if self.text is None:
            threading.Thread(target=self._txt_emb, args=("人",), daemon=True).start()

    def _query(self, q: str) -> np.ndarray:
        """找過的字留著算好的特徵：再找一次不用載入模型。"""
        k = hashlib.sha256(q.lower().encode()).hexdigest()[:24]
        if k not in self._words:
            e = self._txt_emb(q)
            with self.lock:
                self._words[k] = [round(float(v), 5) for v in e]
                for old in list(self._words)[:-WORDS_KEEP]:
                    del self._words[old]
                tmp = OUT / ".words.tmp"
                tmp.write_text(json.dumps(self._words))
                tmp.replace(OUT / ".words.json")
        return np.array(self._words[k], np.float32)

    def _txt_emb(self, q: str) -> np.ndarray:
        import onnxruntime as ort

        with self.lock:
            if self.text is None:
                self.text = ort.InferenceSession(str(SIGLIP / "text_model_fp16.onnx"), providers=["CPUExecutionProvider"])  # GPU 記憶體留給別的
            self.text_used = time.time()
            ids = self.tok.encode(q.lower()).ids[:64]
            e = self.text.run(["pooler_output"], {"input_ids": np.array([ids + [0] * (64 - len(ids))], np.int64)})[0][0].astype(np.float32)
        return e / np.linalg.norm(e)

    # ---- 多了什麼東西（「東西多了」的區域）----
    def classify(self, img: np.ndarray, box: list[float]) -> dict[str, Any]:
        """區域裡多的是什麼：跟每種東西的描述比，最像的比「空地板」還像才算（不然就是看不出來）。"""
        h, w = img.shape[:2]
        x, y, bw, bh = box
        x0, y0, x1, y1 = int(max(0, x) * w), int(max(0, y) * h), int(min(1, x + bw) * w), int(min(1, y + bh) * h)
        if x1 - x0 < 8 or y1 - y0 < 8:
            return {"label": None}
        e = self._img_emb([img[y0:y1, x0:x1]])[0].astype(np.float32)
        if self._labels is None:
            self._labels = {name: np.stack([self._txt_emb(t) for t in texts]) for name, texts in ITEMS.items()}
        sc = {name: float((te @ e).max()) for name, te in self._labels.items()}
        best = max((k for k in sc if k != "空的"), key=lambda k: sc[k])
        label = best if sc[best] > sc["空的"] + ITEM_MARGIN else None
        return {"label": label, "scores": {k: round(v, 3) for k, v in sorted(sc.items(), key=lambda kv: -kv[1])}}

    # ---- 分析一天 ----
    def run_day(self, day: date, cams: list[str] | None = None) -> dict[str, Any]:
        done = {}
        for d in sorted(REC.iterdir()) if REC.is_dir() else []:
            if not d.is_dir() or (cams and d.name not in cams):
                continue
            segs = sorted(p for p in d.glob(f"{day:%Y%m%d}-*.mp4"))
            if segs:
                done[d.name] = self._index_cam(d.name, day, segs)
        return done

    def _index_cam(self, cam: str, day: date, segs: list[Path]) -> int:
        t0 = time.time()
        rows_t, rows_c, rows_s, rows_b, embs = [], [], [], [], []
        recent: list[tuple[float, str, list[float]]] = []  # 最近算過特徵的（時間、類別、框）：一直放著的東西不重複算
        for p in segs:
            start = seg_start(p)
            if start is None:
                continue
            cap = cv2.VideoCapture(f"filesrc location={p} ! qtdemux ! h264parse ! nvv4l2decoder skip-frames=2 ! nvvidconv ! "
                                   "video/x-raw,format=BGRx ! videoconvert ! video/x-raw,format=BGR ! appsink sync=false", cv2.CAP_GSTREAMER)
            k = 0
            while True:
                ok, img = cap.read()
                if not ok:
                    break
                k += 1
                if k % EVERY_KEY:
                    continue
                t = start + cap.get(cv2.CAP_PROP_POS_MSEC) / 1000 if cap.get(cv2.CAP_PROP_POS_MSEC) > 0 else start + k * 1.2
                h, w = img.shape[:2]
                crops, meta = [], []
                for o in self.detect(img):
                    if o["name"] not in DYNAMIC or o["score"] < (PERSON_MIN if o["name"] == "person" else MIN_SCORE):
                        continue
                    b = o["box"]
                    if o["name"] != "person" and any(c == o["name"] and t - rt < STATIC_S and _iou(rb, b) > 0.85 for rt, c, rb in recent):
                        continue
                    x0, y0, x1, y1 = int(b[0] * w), int(b[1] * h), int((b[0] + b[2]) * w), int((b[1] + b[3]) * h)
                    if x1 - x0 < 8 or y1 - y0 < 8:
                        continue
                    crops.append(img[max(0, y0):y1, max(0, x0):x1])
                    meta.append((t, o["name"], o["score"], b))
                    recent.append((t, o["name"], b))
                if crops:
                    embs.append(self._img_emb(crops))
                    for t_, c_, s_, b_ in meta:
                        rows_t.append(t_), rows_c.append(c_), rows_s.append(s_), rows_b.append(b_)
                recent = [r for r in recent if t - r[0] < STATIC_S]
            cap.release()
        out = OUT / cam
        out.mkdir(parents=True, exist_ok=True)
        tmp = out / f".{day:%Y%m%d}.npz.tmp"  # 寫好才換上去：這時候有人在找，不會讀到寫一半的
        with tmp.open("wb") as f:
            np.savez_compressed(f, t=np.array(rows_t, np.float64), cls=np.array(rows_c, dtype="U16"),
                                score=np.array(rows_s, np.float32), box=np.array(rows_b, np.float32).reshape(-1, 4),
                                emb=np.concatenate(embs) if embs else np.zeros((0, 768), np.float16))
        tmp.replace(out / f"{day:%Y%m%d}.npz")
        LOG.info("%s %s：%d 段、%d 個東西、%.0f 秒", cam, day, len(segs), len(rows_t), time.time() - t0)
        return len(rows_t)

    @staticmethod
    def _complete(cam: str, day: date, end: float) -> bool:
        """那天分析過、而且是那天結束之後才分析的（當天先分析的只有前半天，要重做）。"""
        p = OUT / cam / f"{day:%Y%m%d}.npz"
        return p.exists() and p.stat().st_mtime >= end

    # ---- 讀 ----
    def _load(self, cam: str, day: date) -> dict[str, np.ndarray] | None:
        p = OUT / cam / f"{day:%Y%m%d}.npz"
        if not p.exists():
            return None
        with np.load(p) as z:
            return {k: z[k] for k in z.files}

    def _day(self, cam: str, day: date) -> tuple[dict[str, np.ndarray], Path] | None:
        """找錄影用的一天：小的欄位留在記憶體；特徵另外放一份沒壓縮的（解壓縮要 0.1 秒以上，30 天就是好幾秒）。"""
        p = OUT / cam / f"{day:%Y%m%d}.npz"
        try:
            at = p.stat().st_mtime_ns
        except OSError:
            return None
        side = p.with_suffix(".npy")
        got = self._small.get(str(p))
        if got is None or got[0] != at:
            with np.load(p) as z:
                got = (at, {"t": z["t"], "cls": z["cls"], "box": z["box"]})
            self._small[str(p)] = got
        # 旁邊那份的時間跟 .npz 一模一樣才算同一份（那天重新分析過就重做）
        q8 = p.with_suffix(".q8.npy")
        if any(not x.exists() or x.stat().st_mtime_ns != at for x in (side, q8)):
            with np.load(p) as z:
                emb = z["emb"]
            for x, make in ((side, lambda: emb), (q8, lambda: _shrink(emb))):
                tmp = p.with_name(f".{p.stem}-{threading.get_ident()}.tmp")
                with tmp.open("wb") as f:
                    np.save(f, make())
                os.utime(tmp, ns=(at, at))
                tmp.replace(x)
        return got[1], side

    @staticmethod
    def _best(cam: str, z: dict[str, np.ndarray], side: Path, want: list[str], te: np.ndarray) -> list[tuple[float, str, float, str, list[float]]]:
        """一天裡最像的幾個（太多同一段的會在外面合併，所以多拿一點）。"""
        idx = np.nonzero(np.isin(z["cls"], want))[0] if want else np.arange(len(z["t"]))
        emb = np.load(side, mmap_mode="r")
        if not len(idx) or len(emb) != len(z["t"]):
            return []
        pick: list[int] | None = None
        sc = np.empty(0, np.float32)
        if len(idx) > 1000:
            q8 = np.load(side.with_suffix(".q8.npy"), mmap_mode="r")
            if len(q8) != len(emb) + 4:
                return []
            near, eps = _rough(q8, idx, te)
            got = _spread(near, z["t"][idx], PER_DAY)
            cut = float(near[got[-1]]) - 3 * eps
            few = idx[near >= cut]
            sc = emb[few].astype(np.float32) @ te
            got = _spread(sc, z["t"][few], PER_DAY)
            # 沒挑進來的，真的分數最多是 cut + eps：選到的都比它高，就跟整份算的一模一樣
            if len(got) == PER_DAY and sc[got[-1]] > cut + eps:
                idx, pick = few, got
        if pick is None:
            sc = (emb if len(idx) == len(emb) else emb[idx]).astype(np.float32) @ te
            pick = _spread(sc, z["t"][idx], PER_DAY)
        return [(float(sc[j]), cam, float(z["t"][idx[j]]), str(z["cls"][idx[j]]), z["box"][idx[j]].tolist()) for j in pick]

    def summary(self, day: date, ghosts: set[str] | None = None) -> dict[str, Any]:
        """ghosts：門口的攝影機，一直不動、分數不高的「人」（鞋子、雨傘）不算有人來。"""
        cams = {}
        for d in sorted(OUT.iterdir()) if OUT.is_dir() else []:
            z = self._load(d.name, day)
            if z is None:
                continue
            if d.name in (ghosts or ()) and len(z["t"]):
                keep = ~np.array(ghost.mask(z["t"], z["cls"], z["score"], z["box"]), bool)
                z = {k: (v[keep] if len(v) == len(keep) else v) for k, v in z.items()}
            v = [x for x in visits(z["t"], z["cls"]) if x["n"] >= VISIT_MIN]  # 只有一張看到人的不算（扶手上掛的東西常被認成人）
            counts = {}
            for c in set(z["cls"].tolist()) - {"person"}:
                if c in NAMES:
                    counts[c] = len(visits(z["t"][z["cls"] == c], np.array(["person"] * int((z["cls"] == c).sum()))))
            cams[d.name] = {"visits": v, "counts": counts}
        return {"day": f"{day:%Y-%m-%d}", "cams": cams, "indexed": bool(cams)}

    def search(self, q: str, days: int = 7, cam: str | None = None, limit: int = 12) -> dict[str, Any]:
        q = (q or "").strip()[:80]
        if not q:
            return {"hits": []}
        want = sorted({c for w, c in WORDS.items() if w in q})
        te = self._query(q)
        jobs = []
        today = date.today()
        for d in sorted(OUT.iterdir()) if OUT.is_dir() else []:
            if cam and d.name != cam:
                continue
            for i in range(days + 1):
                try:
                    got = self._day(d.name, today - timedelta(days=i))
                except Exception as err:  # noqa: BLE001  一天壞掉不能讓整個找不到
                    LOG.warning("%s 前 %d 天讀不出來：%s", d.name, i, err)
                    continue
                if got is not None and len(got[0]["t"]):
                    jobs.append((d.name, *got, want, te))
        with ThreadPoolExecutor(4) as pool:
            hits = [h for one in pool.map(lambda a: self._best(*a), jobs) for h in one]
        hits.sort(key=lambda h: -h[0])
        out: list[dict[str, Any]] = []
        for s, c, t, cl, b in hits:  # 同一台、30 秒內的算同一筆
            if any(h["cam"] == c and abs(h["t"] - t) < 30 for h in out):
                continue
            out.append({"cam": c, "t": round(t, 1), "cls": cl, "box": [round(v, 4) for v in b], "score": round(s, 3)})
            if len(out) >= limit:
                break
        return {"hits": out, "classes": want}

    # ---- 排程 ----
    def _loop(self) -> None:
        while True:
            try:
                self._catch_up()
                with self.lock:
                    if self.text is not None and time.time() - self.text_used > TEXT_IDLE:
                        self.text = None
            except Exception as err:  # noqa: BLE001
                self.status["error"] = str(err)[:200]
                LOG.exception("分析錄影失敗")
            time.sleep(300)

    def _catch_up(self) -> None:
        """半夜 2 點後：前幾天還沒分析的（錄影還在的）補做；太舊的刪掉。"""
        now = datetime.now()
        for d in OUT.iterdir() if OUT.is_dir() else []:
            for f in d.glob("*.npz"):
                try:
                    if (now - datetime.strptime(f.stem, "%Y%m%d")).days > KEEP_DAYS:
                        f.unlink()
                        f.with_suffix(".npy").unlink(missing_ok=True)
                        f.with_suffix(".q8.npy").unlink(missing_ok=True)
                        self._small.pop(str(f), None)
                    else:
                        self._day(d.name, datetime.strptime(f.stem, "%Y%m%d").date())  # 先準備好，找的時候才快
                except ValueError:
                    pass
                except Exception as err:  # noqa: BLE001  一個檔案壞掉不能讓整晚的分析停下來
                    LOG.warning("%s 讀不出來：%s", f, err)
        if now.hour < RUN_AT:
            return
        for i in range(KEEP_DAYS, 0, -1):
            day = (now - timedelta(days=i)).date()
            end = datetime.combine(day + timedelta(days=1), datetime.min.time()).timestamp() + 120
            todo = [d.name for d in REC.iterdir() if d.is_dir() and any(d.glob(f"{day:%Y%m%d}-*.mp4")) and not self._complete(d.name, day, end)] if REC.is_dir() else []
            if todo:
                self.status.update(running=True, day=f"{day}")
                self.run_day(day, todo)
                self.status.update(running=False, last=f"{day}", error=None)
