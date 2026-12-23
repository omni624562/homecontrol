"""家庭中控這邊的「資安中心」連線（sechub/）：只走樹莓派本機，要帶金鑰。

- 金鑰、第一次搬家的資料放在 /bridge（docker-compose 的 ./secbridge，只有這兩個容器看得到）
- 資安中心停了：家庭中控的守衛、陷阱照樣跑，只有「攻擊情報」「自動防禦」看不到
"""
from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import secrets
import shutil
import sqlite3
import threading
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

_LOGGER = logging.getLogger(__name__)
HEADER = "X-Bridge-Key"
UID = 1000  # 資安中心容器用的帳號


class SecDown(RuntimeError):
    """資安中心連不上。"""


def _own(p: Path, mode: int) -> None:
    os.chmod(p, mode)
    if hasattr(os, "geteuid") and os.geteuid() == 0:
        os.chown(p, UID, UID)


class SecLink:
    def __init__(self, folder: Path, base: str) -> None:
        self.dir = folder
        self.base = base.rstrip("/")
        self._key = ""

    @property
    def key(self) -> str:
        """金鑰：沒有就做一把。"""
        if not self._key:
            p = self.dir / "key"
            try:
                self._key = p.read_text("utf-8").strip()
            except OSError:
                pass
            if len(self._key) < 32:
                self.dir.mkdir(parents=True, exist_ok=True)
                self._key = secrets.token_hex(32)
                p.write_text(self._key, "utf-8")
                _own(p, 0o600)
        return self._key

    def ok(self, given: str | None) -> bool:
        return secrets.compare_digest((given or "").encode(), self.key.encode())

    def call(self, method: str, path: str, body: bytes | None = None, timeout: float = 30) -> tuple[int, bytes]:
        """叫資安中心：回 (狀態碼, 內容)。連不上丟 SecDown。"""
        req = urllib.request.Request(self.base + path, method=method, data=body, headers={HEADER: self.key, "Content-Type": "application/json"})
        try:
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.status, r.read()
        except urllib.error.HTTPError as err:
            return err.code, err.read()
        except OSError as err:
            raise SecDown(f"資安中心沒有回應：{err}") from err

    def json(self, method: str, path: str, body: Any = None, timeout: float = 30) -> Any:
        code, raw = self.call(method, path, json.dumps(body).encode() if body is not None else None, timeout)
        if code >= 400:
            raise SecDown(f"資安中心回 {code}")
        return json.loads(raw)

    def export(self, data_dir: Path) -> bool:
        """第一次：把攻擊情報、封鎖清單放到 /bridge/import 給資安中心接手（原本的檔案留著不動）。做過就不再做。"""
        out = self.dir / "import"
        if (out / "done").exists():
            return False
        self.key  # noqa: B018  先確定金鑰做好了
        out.mkdir(parents=True, exist_ok=True)
        _own(out, 0o700)
        if (data_dir / "intel.db").exists():
            a, b = sqlite3.connect(data_dir / "intel.db"), sqlite3.connect(out / "intel.db")
            try:
                a.backup(b)
            finally:
                a.close()
                b.close()
        for name in ("intel.json", "routerfw.json", "router_known_hosts"):
            if (data_dir / name).exists():
                shutil.copyfile(data_dir / name, out / name)
        try:
            key = json.loads((data_dir / "secrets.json").read_text("utf-8")).get("abuseipdb_key")
        except (OSError, ValueError):
            key = None
        if key:  # 只給 AbuseIPDB 的，Claude 的金鑰留在家庭中控
            (out / "secrets.json").write_text(json.dumps({"abuseipdb_key": key}), "utf-8")
        for p in out.iterdir():
            _own(p, 0o600)
        (out / "done").write_text("ok", "utf-8")
        _own(out / "done", 0o600)
        _LOGGER.info("攻擊情報和封鎖清單交給資安中心了")
        return True


# ---------- 證據寫到 NAS ----------

_NAME = re.compile(r"\d{4}-\d{2}/evidence-\d{4}-\d{2}-\d{2}(-r\d{1,3})?\.jsonl")
_nas_lock = threading.Lock()


def nas_vault(body: dict[str, Any]) -> dict[str, Any]:
    """只會往後加、只會讀：沒有改和刪。放在備份資料夾旁邊的 homecontrol-evidence。"""
    from . import backup  # noqa: PLC0415

    base = backup.target_dir()
    name = str(body.get("name") or "")
    if not _NAME.fullmatch(name):
        raise ValueError("檔名不對")
    if base is None or not base.is_dir():
        raise RuntimeError("沒有掛上，或現在連不到")
    if not _nas_lock.acquire(timeout=5):  # NAS 沒回應時檔案操作會一直卡著：不要一直排隊進去
        raise RuntimeError("上一次還沒寫完，NAS 可能沒有回應")
    try:
        p = base.parent / "homecontrol-evidence" / name
        size = p.stat().st_size if p.exists() else None
        if body.get("do") == "hash":
            if size is None:
                return {"size": None, "sha": None}
            h = hashlib.sha256()
            with open(p, "rb") as f:
                while b := f.read(1 << 20):
                    h.update(b)
            return {"size": size, "sha": h.hexdigest()}
        if body.get("do") != "append":
            raise ValueError("不知道要做什麼")
        at, data = int(body.get("at") or 0), str(body.get("data") or "").encode()
        if size and size > at:  # 上次寫到一半斷掉（或寫完了但資安中心沒收到回覆）：後面那段一樣就接著寫
            with open(p, "rb") as f:
                f.seek(at)
                tail = f.read(len(data) + 1)
            if not data.startswith(tail):
                return {"ok": False, "size": size}
            data = data[len(tail):]
        elif (size or 0) != at:
            return {"ok": False, "size": size}
        p.parent.mkdir(parents=True, exist_ok=True)
        with open(p, "ab") as f:
            f.write(data)
            f.flush()
            os.fsync(f.fileno())
        return {"ok": True, "size": p.stat().st_size}
    finally:
        _nas_lock.release()
