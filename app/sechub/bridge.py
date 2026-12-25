"""跟家庭中控講話（http://127.0.0.1:8100/api/bridge/…，帶金鑰）。問到的資料存一份，家庭中控停了就用上次的。"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

_LOGGER = logging.getLogger(__name__)
HEADER = "X-Bridge-Key"
CTX_EVERY = 300
PENDING_MAX = 50
PENDING_KEEP = 86400


def read_key(path: Path) -> str:
    try:
        return path.read_text("utf-8").strip()
    except OSError:
        return ""


class BridgeError(RuntimeError):
    def __init__(self, msg: str, status: int = 0) -> None:
        super().__init__(msg)
        self.status = status  # 0＝連不上家庭中控


class Bridge:
    def __init__(self, base: str, key_file: Path, data_dir: Path) -> None:
        self.base = base.rstrip("/")
        self._lock = threading.RLock()  # 通知會從好幾條線同時進來
        self.key_file = key_file
        self.path = data_dir / "bridge.json"
        self.ctx: dict[str, Any] = {}
        self.ctx_at = 0.0
        self.fresh = False  # 這次啟動後問到過了嗎：存著的那份可能是更新前的格式
        self.pending: list[dict[str, Any]] = []  # 還沒送出去的通知
        try:
            d = json.loads(self.path.read_text("utf-8"))
            self.ctx, self.ctx_at, self.pending = d.get("ctx") or {}, d.get("at") or 0.0, d.get("pending") or []
        except (OSError, ValueError):
            pass

    @property
    def key(self) -> str:
        return read_key(self.key_file)

    def save(self) -> None:
        with self._lock:
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps({"ctx": self.ctx, "at": self.ctx_at, "pending": self.pending}, ensure_ascii=False), "utf-8")
            os.chmod(tmp, 0o600)
            tmp.replace(self.path)

    def call(self, method: str, path: str, body: Any = None, timeout: float = 15) -> Any:
        req = urllib.request.Request(f"{self.base}/api/bridge/{path}", method=method, data=json.dumps(body).encode() if body is not None else None,
                                     headers={HEADER: self.key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return json.loads(r.read())
        except urllib.error.HTTPError as err:
            try:
                msg = json.loads(err.read()).get("detail") or str(err)
            except ValueError:
                msg = str(err)
            raise BridgeError(str(msg), err.code) from err
        except (OSError, ValueError) as err:
            raise BridgeError(f"連不上家庭中控：{err}") from err

    def raw(self, method: str, path: str, body: bytes | None = None, timeout: float = 60) -> tuple[int, bytes]:
        """家庭中控原本的 API（給 server.py 的「監測」用；能轉哪幾個由那邊決定）。"""
        req = urllib.request.Request(self.base + path, method=method, data=body, headers={"Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as err:
            return err.code, err.read()
        except OSError as err:
            raise BridgeError(f"連不上家庭中控：{err}") from err

    def refresh(self, now: float | None = None, force: bool = False) -> dict[str, Any]:
        """家裡的狀況：家人用過的 IP、掉進陷阱的攻擊者、裝置名稱、路由器怎麼連。問不到就用上次的。"""
        now = now or time.time()
        if force or not self.fresh or now - self.ctx_at >= CTX_EVERY:
            try:
                self.ctx, self.ctx_at, self.fresh = self.call("GET", "context"), now, True
                self.save()
            except BridgeError as err:
                _LOGGER.info("%s", err)
        return self.ctx

    def notify(self, title: str, text: str, level: str = "default", tab: str = "story") -> None:
        """請家庭中控推播；送不出去就先記著（flush 會再試），不會因為家庭中控在重開就漏掉。"""
        with self._lock:  # 好幾條線會同時來：不鎖的話一則會送兩次、另一則不見
            self.pending = [*self.pending, {"title": title, "text": text, "level": level, "tab": tab, "t": round(time.time())}][-PENDING_MAX:]
            self.save()
        self.flush()

    def flush(self) -> int:
        with self._lock:
            return self._flush()

    def _flush(self) -> int:
        sent = 0
        while self.pending:
            n = self.pending[0]
            late = time.time() - n["t"]
            if late <= PENDING_KEEP:
                try:
                    self.call("POST", "notify", {**n, "text": n["text"] + (f"（{time.strftime('%m/%d %H:%M', time.localtime(n['t']))} 發生的，剛剛才送得出去）" if late > 600 else "")})
                except BridgeError as err:
                    if err.status in (0, 401, 403, 503):
                        break  # 晚一點再試
                    _LOGGER.warning("通知送不出去，丟掉：%s", err)
                else:
                    sent += 1
            self.pending.pop(0)
        self.save()
        return sent
