"""攝影機「一直沒動的人」：框幾乎一模一樣、持續 30 分鐘以上，多半是東西被認成人（娃娃、掛著的衣服）。

真的人坐著也會動（換姿勢、轉頭），框的邊會差好幾 %；東西的框每張只差零點幾 %。
找到了就放進首頁鈴鐺問要不要「不要看這裡」；不自動忽略（真的有人一直坐那裡也說不定）。
"""
from __future__ import annotations

from typing import Any

STILL_S = 30 * 60  # 這麼久都沒動才算
GONE_S = 120  # 這麼久沒再看到這個框：當它不見了
JITTER = 0.012  # 框的四個邊跟第一次看到時都差不到這麼多（佔畫面的比例），才算「沒動」
MAX_CANDS = 8

Box = list[float]  # 0～1 的 x, y, w, h


def _edges(b: Box) -> tuple[float, float, float, float]:
    return b[0], b[1], b[0] + b[2], b[1] + b[3]


def _same(a: Box, b: Box) -> bool:
    return all(abs(p - q) < JITTER for p, q in zip(_edges(a), _edges(b)))


def feed(cands: list[dict[str, Any]], boxes: list[Box], now: float) -> list[dict[str, Any]]:
    """這一張看到的人框 → 更新候選名單：{"box", "since"（開始沒動）, "last"（最後看到）}。"""
    out = [c for c in cands if now - c["last"] < GONE_S]
    for b in boxes:
        hit = next((c for c in out if _same(c["box"], b)), None)
        if hit:
            hit["last"] = now
        elif len(out) < MAX_CANDS:
            out.append({"box": [round(float(v), 4) for v in b], "since": now, "last": now})
    return out


def stuck(cands: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
    """現在還在、而且已經 STILL_S 都沒動的。"""
    return [c for c in cands if c["last"] - c["since"] >= STILL_S and now - c["last"] < GONE_S]


def ignore_poly(b: Box) -> list[list[float]]:
    """要加進「不要看的地方」的方框：四周多留 15%（最少 2% 畫面），不超出畫面。"""
    x0, y0, x1, y1 = _edges(b)
    px, py = max(0.02, b[2] * 0.15), max(0.02, b[3] * 0.15)
    x0, y0, x1, y1 = max(0.0, x0 - px), max(0.0, y0 - py), min(1.0, x1 + px), min(1.0, y1 + py)
    r = lambda v: round(v, 4)  # noqa: E731
    return [[r(x0), r(y0)], [r(x1), r(y0)], [r(x1), r(y1)], [r(x0), r(y1)]]
