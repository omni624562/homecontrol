"""一次性的數字驗證碼：配對碼、看攝影機的開通碼、推播驗證碼都用這一套。

以前這三種各寫各的，規則也不一樣。現在同一個規則：
- 只存雜湊，有效期內用一次就失效
- 輸錯 max_fails 次：這組碼作廢；有設 lock_s 的話再鎖一段時間（鎖住時對的也不收）
- 可以分對象（key）：例如推播驗證碼是每台裝置各一組，互不影響

誰可以要、多久能要一次、怎麼送（LINE、推播、畫面上顯示），由用的地方決定。
"""

from __future__ import annotations

import hashlib
import hmac
import secrets
import time
from typing import Callable


def _hash(code: str) -> str:
    return hashlib.sha256(code.encode()).hexdigest()


def digits_of(code: object) -> str:
    return "".join(ch for ch in str(code or "") if ch.isdigit())


class OneTimeCodes:
    def __init__(self, digits: int = 6, ttl: float = 600, max_fails: int = 5, lock_s: float = 300, clock=time.time) -> None:
        self.digits, self.ttl, self.max_fails, self.lock_s, self.clock = digits, ttl, max_fails, lock_s, clock
        self._codes: dict[str, tuple[str, float]] = {}  # 對象 → (雜湊, 到幾點)
        self._fails: dict[str, int] = {}
        self._fail_at: dict[str, float] = {}  # 上次輸錯是什麼時候（隔超過 ttl 就重新算）
        self._locked: dict[str, float] = {}

    def new(self, key: str = "") -> str:
        code = f"{secrets.randbelow(10 ** self.digits):0{self.digits}d}"
        self._codes[key] = (_hash(code), self.clock() + self.ttl)
        # 輸錯的次數不歸零（隔超過 ttl 才重算）：不然一直要新的碼就可以一直猜，永遠不會被鎖
        return code

    def left(self, key: str = "") -> int:
        """這組碼還剩幾秒（沒有或過期回 0）。"""
        c = self._codes.get(key)
        return max(0, round(c[1] - self.clock())) if c else 0

    def locked_for(self, key: str = "") -> int:
        return max(0, round(self._locked.get(key, 0) - self.clock()))

    def try_(self, code: object, key: str = "", also: Callable[[str], bool] | None = None) -> str:
        """回傳 "ok"、"locked"（鎖住中）、"expired"（沒有碼或過期）、"wrong"（不對）、"void"（錯太多次，作廢了）。
        also：另一個也算數的來源（例如樹莓派指令列產生、存在檔案裡的配對碼），這裡沒對上才問它。"""
        if self.locked_for(key):
            return "locked"
        code = digits_of(code)
        c = self._codes.get(key)
        if c and c[1] > self.clock() and hmac.compare_digest(_hash(code), c[0]):
            del self._codes[key]
            self._fails.pop(key, None)
            return "ok"
        if also is not None and also(code):
            self._fails.pop(key, None)
            return "ok"
        if (not c or c[1] <= self.clock()) and also is None:
            self._codes.pop(key, None)
            return "expired"
        now = self.clock()
        if now - self._fail_at.get(key, now) > self.ttl:
            self._fails.pop(key, None)
        self._fail_at[key] = now
        self._fails[key] = self._fails.get(key, 0) + 1
        if self._fails[key] >= self.max_fails:
            self._fails.pop(key, None)
            self._codes.pop(key, None)  # 這組碼作廢
            if self.lock_s:
                self._locked[key] = self.clock() + self.lock_s
            return "void"
        return "wrong"

    def check(self, code: object, key: str = "", also: Callable[[str], bool] | None = None) -> bool:
        return self.try_(code, key, also) == "ok"
