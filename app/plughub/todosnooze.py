"""首頁鈴鐺「先不用提醒」：記住哪一項被按過、當時多嚴重、當時的數字。

前端判斷要不要再出現：過期（預設 30 天）、變更嚴重（info→warn→bad）、或數字變大（例如斷線次數）就再提醒。
存在 data/todo_snooze.json（先寫暫存檔再換掉）。
"""

from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any

TONES = ("info", "warn", "bad")


class TodoSnooze:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "todo_snooze.json"
        self.items: dict[str, dict[str, Any]] = {}
        try:
            raw = json.loads(self.path.read_text("utf-8"))
            if isinstance(raw, dict):
                self.items = {str(k): v for k, v in raw.items() if isinstance(v, dict)}
        except (OSError, ValueError):
            pass
        self._prune()

    def _prune(self) -> None:
        now = time.time()
        self.items = {k: v for k, v in self.items.items() if float(v.get("until") or 0) > now}

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.items, ensure_ascii=False), "utf-8")
        os.replace(tmp, self.path)

    def list(self) -> dict[str, dict[str, Any]]:
        self._prune()
        return dict(self.items)

    def snooze(self, key: str, tone: str, n: float = 0, days: float = 30) -> dict[str, dict[str, Any]]:
        key = key.strip()[:120]
        if not key:
            raise ValueError("缺少項目")
        if tone not in TONES:
            raise ValueError("嚴重程度不對")
        days = min(max(float(days), 0.04), 90)
        self.items[key] = {"tone": tone, "n": float(n or 0), "until": time.time() + days * 86400, "at": time.time()}
        self._prune()
        self._save()
        return self.list()

    def clear(self, key: str) -> dict[str, dict[str, Any]]:
        if self.items.pop(key, None) is not None:
            self._save()
        return self.list()
