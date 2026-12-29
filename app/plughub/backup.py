"""每天自動備份 data/ 到 NAS（或任何掛進容器 /backup 的資料夾）。

- 每天 03:30 打包成 plughub-YYYY-MM-DD.tar.gz
- 分三層留：每天一份留最近 KEEP 份；每週一份（那週最早的）留 WEEKS 週；每月一份（那個月最早的）永久保留
- energy.db 用 SQLite 的線上備份（不會備到寫一半的資料庫）
- 下載來的快取（天氣、路線、垃圾車…）不備份，重新啟動會再抓
- 每份備份做完都試著還原一次（解開、檢查資料庫完整），確定救得回來
- 失敗會通知（LINE），設定頁顯示上次備份的時間

還原：停掉容器，把備份檔解開到 app/data/，再啟動。資安中心的在 secdata/，要放回 app/secdata/（擁有者 1000）。
"""

from __future__ import annotations

import io
import logging
import os
import sqlite3
import tarfile
import tempfile
import threading
import time
from datetime import date, datetime
from pathlib import Path
from typing import Any

_LOGGER = logging.getLogger(__name__)

KEEP = 30
WEEKS = 52
PREFIX = "plughub-"
# 可以重新下載的快取，不用備份
SKIP = {
    "alerts_cache.json", "bus_routes.json", "garbage_arrivals.json", "garbage_lines.json",
    "roads.json", "usage_cache.json", "weather_cache.json", "pair_code.json",
    "secret.key",  # 帳密的金鑰不放進備份：備份被拿走也解不開攝影機帳密（還原後要重新輸入）
    # 明文的金鑰也不放（2026-12-25 紅隊審查）：NAS 上的備份被拿走，不能連 API 金鑰、LINE 權杖、NAS 密碼、推播簽名金鑰一起送出去。
    # 還原後要到設定重新貼上；手機的推播要重新打開一次
    "secrets.json", "push.json",
    "tor-exits.txt",  # Tor 出口清單：每天重新下載
    "dnsflows.json",  # 每台裝置查了哪些網站：每小時從 AdGuard 重算，瀏覽去向不放進備份
}
SKIP_DIRS = {"geo"}  # 地圖用的 IP 位置資料庫（120 MB）：重新啟動會再下載
# 憑證的私鑰：家用根憑證的私鑰可以簽出任何網站的憑證，手機都信任它，絕對不能跟著備份出去。
# 還原後會自己重新簽一張；手機要重新安裝根憑證
SKIP_KEYS_IN = "tls"


def target_dir() -> Path | None:
    """備份放哪裡：/backup（docker-compose 掛進來的）底下的 PLUGHUB_BACKUP_SUBDIR；沒有掛就不備份。"""
    root = Path(os.environ.get("PLUGHUB_BACKUP_ROOT", "/backup"))
    if not root.is_dir():
        return None
    sub = os.environ.get("PLUGHUB_BACKUP_SUBDIR", "").strip("/")
    return root / sub if sub else root


def _sqlite_copy(src: Path) -> bytes:
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / src.name
        a, b = sqlite3.connect(src), sqlite3.connect(out)
        try:
            a.backup(b)
        finally:
            a.close()
            b.close()
        return out.read_bytes()


def make_backup(data_dir: Path, dest: Path, today: date | None = None, keep: int = KEEP) -> Path:
    """打包 data_dir 到 dest；回傳備份檔路徑。失敗丟出例外。"""
    today = today or date.today()
    dest.mkdir(parents=True, exist_ok=True)
    final = dest / f"{PREFIX}{today.isoformat()}.tar.gz"
    tmp = dest / f".{final.name}.part"
    with tarfile.open(tmp, "w:gz") as tar:
        for path in sorted(data_dir.rglob("*")):
            rel = path.relative_to(data_dir)
            if not path.is_file() or rel.name in SKIP or rel.parts[0] in SKIP_DIRS or (rel.parts[0] == SKIP_KEYS_IN and rel.suffix == ".key") or rel.suffix in (".tmp", ".part") or rel.name.endswith(("-wal", "-shm", "-journal")):
                continue
            if rel.suffix == ".db":
                blob = _sqlite_copy(path)
                info = tarfile.TarInfo(str(rel))
                info.size = len(blob)
                info.mtime = int(path.stat().st_mtime)
                info.mode = 0o644
                tar.addfile(info, io.BytesIO(blob))
            else:
                try:
                    tar.add(path, arcname=str(rel), recursive=False)
                except FileNotFoundError:  # 打包時剛好被換掉
                    continue
        extra = Path(os.environ.get("PLUGHUB_SECDATA") or "/nonexistent")  # 資安中心的資料（只讀掛進來）：放在備份的 secdata/ 底下
        for path in sorted(extra.glob("*")) if extra.is_dir() else []:
            if path.suffix == ".db":
                blob = _sqlite_copy(path)
                info = tarfile.TarInfo(f"secdata/{path.name}")
                info.size, info.mtime = len(blob), int(path.stat().st_mtime)
                tar.addfile(info, io.BytesIO(blob))
            elif path.suffix == ".json":
                tar.add(path, arcname=f"secdata/{path.name}", recursive=False)
    # 確認打包得出來的檔案讀得回來
    with tarfile.open(tmp, "r:gz") as tar:
        names = tar.getnames()
    if "store.json" not in names and (data_dir / "store.json").exists():
        tmp.unlink(missing_ok=True)
        raise RuntimeError("備份裡沒有 store.json")
    tmp.replace(final)
    prune(dest, keep)
    return final


def verify(path: Path) -> None:
    """確認備份還原得回來：解得開、資料庫完整、store.json 讀得懂。有問題就丟出例外。"""
    import json

    with tempfile.TemporaryDirectory() as tmp, tarfile.open(path, "r:gz") as tar:
        names = tar.getnames()
        if "store.json" not in names:
            raise RuntimeError("備份裡沒有 store.json")
        for m in tar.getmembers():
            if m.name == "store.json" or m.name.endswith(".db"):
                if not m.isfile() or ".." in Path(m.name).parts or m.name.startswith("/"):
                    raise RuntimeError(f"備份裡的 {m.name} 不對")
                tar.extract(m, tmp, filter="data")
        json.loads((Path(tmp) / "store.json").read_text("utf-8"))
        for db in Path(tmp).rglob("*.db"):
            con = sqlite3.connect(db)
            try:
                ok = con.execute("PRAGMA integrity_check").fetchone()[0]
            finally:
                con.close()
            if ok != "ok":
                raise RuntimeError(f"{db.name} 不完整：{ok}")


def _date_of(p: Path) -> date | None:
    try:
        return date.fromisoformat(p.name[len(PREFIX) : -len(".tar.gz")])
    except ValueError:
        return None


def prune(dest: Path, keep: int = KEEP, weeks: int = WEEKS) -> list[Path]:
    """分三層留：最近 keep 份；最近 weeks 週每週最早的一份；每個月最早的一份（永久）。其他的刪掉。"""
    files = sorted((d, p) for p in dest.glob(f"{PREFIX}*.tar.gz") if (d := _date_of(p)))
    if keep <= 0 or not files:
        return []
    stay = {p for _, p in files[-keep:]}
    newest = files[-1][0]
    week_first: dict[tuple[int, int], Path] = {}
    month_first: dict[tuple[int, int], Path] = {}
    for d, p in files:  # 由舊到新：第一個看到的就是那週／那月最早的
        if (newest - d).days < weeks * 7:
            week_first.setdefault(tuple(d.isocalendar())[:2], p)
        month_first.setdefault((d.year, d.month), p)
    stay |= set(week_first.values()) | set(month_first.values())
    old = [p for _, p in files if p not in stay]
    for p in old:
        p.unlink(missing_ok=True)
    return old


SCAN_STUCK = 1800  # 讀 NAS 的資料夾半小時還沒回來：當成 NAS 沒回應


class Backup:
    """每天固定時間備份一次；狀態給設定頁看。"""

    HOUR, MINUTE = 3, 30

    def __init__(self, data_dir: Path, notify) -> None:
        self.data_dir = data_dir
        self.notify = notify  # (title, message) -> None
        self.last: dict[str, Any] = {}
        self._done_day: str | None = None
        self.busy = False
        self._listing: dict[str, Any] | None = None
        self._scanning, self._scan_at, self._told = False, 0.0, False

    def _scan(self) -> dict[str, Any]:
        """看備份資料夾裡有幾份（NAS 上，不要每次畫面更新都去讀）。"""
        dest = target_dir()
        try:
            files = sorted(dest.glob(f"{PREFIX}*.tar.gz")) if dest and dest.is_dir() else []
        except OSError:
            files = []
        self._listing = {
            "configured": dest is not None,
            "dir": os.environ.get("PLUGHUB_BACKUP_LABEL") or (str(dest) if dest else None),
            "count": len(files),
            "latest": files[-1].name if files else None,
        }
        return self._listing

    def ready(self) -> bool:
        """看過 NAS 了沒；還沒就在背景看。NAS 沒回應時，讀資料夾會一直卡著，不能在主程式裡等（整個 App 會跟著停）。"""
        if self._listing is None and self._scanning and not self._told and time.time() - self._scan_at > SCAN_STUCK:
            self._told = True  # 一直沒回應：備份不會做，要讓人知道
            self.notify("備份沒有辦法做", "放備份的 NAS 一直沒有回應，今天的設定備份可能不會做。請看一下 NAS 有沒有開、網路線有沒有插好；它回來以後會自己恢復。")
        if self._listing is None and not self._scanning:
            self._scanning = True
            self._scan_at = time.time()

            def run() -> None:
                try:
                    self._scan()
                finally:
                    self._scanning = False
            threading.Thread(target=run, daemon=True, name="backup-scan").start()
        return self._listing is not None

    def report(self) -> dict[str, Any]:
        seen = self._listing if self.ready() else {"configured": True, "dir": None, "count": 0, "latest": None, "loading": True}
        return {**(seen or {}), **self.last, "busy": self.busy}

    def due(self, now: datetime) -> bool:
        day = now.date().isoformat()
        if self._done_day is None:  # 剛啟動：今天已經備份過就不再備
            latest = (self._listing or self._scan())["latest"]
            self._done_day = latest[len(PREFIX):len(PREFIX) + 10] if latest else ""
        return self._done_day != day and (now.hour, now.minute) >= (self.HOUR, self.MINUTE)

    def run(self, now: datetime | None = None) -> dict[str, Any]:
        """同步執行（放到 thread 裡跑）。"""
        now = now or datetime.now()
        self._done_day = now.date().isoformat()
        dest = target_dir()
        if dest is None:
            self.last = {"ok": False, "at": time.time(), "error": "沒有設定備份資料夾"}
            return self.last
        self.busy = True
        try:
            path = make_backup(self.data_dir, dest, now.date())
            verify(path)  # 每次都試著還原一次（很小，幾秒內）
            self.last = {"ok": True, "at": time.time(), "file": path.name, "size": path.stat().st_size, "error": None,
                         "verified": True}
            _LOGGER.info("備份完成：%s（%d KB）", path, path.stat().st_size // 1024)
        except Exception as err:  # noqa: BLE001
            self.last = {"ok": False, "at": time.time(), "error": str(err)[:200]}
            _LOGGER.exception("備份失敗")
            self.notify("備份失敗", f"家庭中控今天沒有備份成功：{str(err)[:120]}")
        finally:
            self.busy = False
            self._scan()
        return self.last
