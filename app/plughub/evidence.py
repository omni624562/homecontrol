"""證據：外面來的每一筆連線都永久存進 SQLite（data/evidence.db），可以依 IP 和日期查、匯出 CSV（例如要報案時）。

- 守門的每一筆紀錄（擋下、封鎖、家人按指紋登入、陷阱來訪）
- 陷阱裡的細節：方法、網址、工具（User-Agent）、試的帳號密碼、要我們下載的位址、被拿回來用的假密碼
家裡和 VPN 的連線不記（本來就不經過守門）。一天幾十筆，存十年也只有幾十 MB。
"""

from __future__ import annotations

import csv
import io
import json
import logging
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any, Callable

_LOGGER = logging.getLogger(__name__)

SCHEMA = """
CREATE TABLE IF NOT EXISTS visits (
  id INTEGER PRIMARY KEY,
  t INTEGER NOT NULL,          -- 時間（Unix 秒）
  ip TEXT NOT NULL,
  kind TEXT NOT NULL,          -- 守門的種類（unknown、probe、bait、ban、login、trap、cred、canary…）
  path TEXT,
  device TEXT,                 -- 家人的裝置名稱（登入時）
  method TEXT,
  ua TEXT,
  fp TEXT,                     -- 工具指紋
  host TEXT,                   -- 對方敲的是哪個位址（陷阱：家裡 IP）
  extra TEXT                   -- JSON：帳密、下載位址、假密碼
);
CREATE INDEX IF NOT EXISTS visits_t ON visits(t);
CREATE INDEX IF NOT EXISTS visits_ip ON visits(ip, t);
"""
COLS = ("t", "ip", "kind", "path", "device", "method", "ua", "fp", "host", "extra")
LIMIT = 500


def _s(v: Any, n: int) -> str | None:
    """外面的人送來的字：只留看得懂的、截短。"""
    if v is None or v == "":
        return None
    return "".join(ch if ch.isprintable() else "?" for ch in str(v))[:n]


class Evidence:
    def __init__(self, data_dir: Path, clock: Callable[[], float] = time.time) -> None:
        self.path = Path(data_dir) / "evidence.db"
        self.clock = clock
        self._lock = threading.Lock()
        self.db = sqlite3.connect(self.path, check_same_thread=False, isolation_level=None)
        self.db.execute("PRAGMA journal_mode=WAL")
        self.db.executescript(SCHEMA)
        try:
            self.path.chmod(0o600)
        except OSError:
            pass

    def add(self, ip: str, kind: str, path: str | None = None, device: str | None = None, *, method: str | None = None, ua: str | None = None,
            fp: str | None = None, host: str | None = None, extra: dict[str, Any] | None = None, t: float | None = None) -> None:
        row = (round(t if t is not None else self.clock()), _s(ip, 64) or "?", _s(kind, 16) or "?", _s(path, 300), _s(device, 80), _s(method, 10), _s(ua, 300),
               _s(fp, 16), _s(host, 80), json.dumps(extra, ensure_ascii=False)[:4000] if extra else None)
        try:
            with self._lock:
                self.db.execute(f"INSERT INTO visits ({','.join(COLS)}) VALUES ({','.join('?' * len(COLS))})", row)
        except sqlite3.Error as err:
            _LOGGER.warning("證據存不了：%s", err)

    def trap(self, e: dict[str, Any], ua: str | None) -> None:
        """陷阱的一筆（honeypot.Trap.record 的結果）：細節全部留下。"""
        extra = {k: e[k] for k in ("cred", "urls", "canary", "page") if e.get(k)}
        kind = "canary" if e.get("canary") else "cred" if e.get("cred") else "trap"
        self.add(e["ip"], kind, e.get("path"), method=e.get("m"), ua=ua, fp=e.get("fp"), host=e.get("to"), extra=extra or None, t=e.get("t"))

    def query(self, ip: str | None = None, since: float | None = None, until: float | None = None, limit: int = LIMIT) -> list[dict[str, Any]]:
        where, args = [], []
        if ip:
            if ip.endswith("*"):  # 例如 183.204.62.*
                where.append("ip LIKE ?")
                args.append(ip[:-1].replace("%", "").replace("_", "") + "%")
            else:
                where.append("ip = ?")
                args.append(ip)
        if since:
            where.append("t >= ?")
            args.append(int(since))
        if until:
            where.append("t < ?")
            args.append(int(until))
        sql = f"SELECT {','.join(COLS)} FROM visits {'WHERE ' + ' AND '.join(where) if where else ''} ORDER BY t DESC, id DESC"
        if limit:
            sql += f" LIMIT {int(limit)}"
        with self._lock:
            rows = self.db.execute(sql, args).fetchall()
        out = []
        for r in rows:
            d = dict(zip(COLS, r))
            d["extra"] = json.loads(d["extra"]) if d["extra"] else None
            out.append({k: v for k, v in d.items() if v is not None})
        return out

    def csv(self, ip: str | None = None, since: float | None = None, until: float | None = None) -> str:
        def cell(v: Any) -> Any:
            # 對方可以在網址、瀏覽器名稱裡塞 =、+、-、@ 開頭的字：用試算表打開會被當成公式，前面加一個 ' 就只是文字
            return "'" + v if isinstance(v, str) and v[:1] in ("=", "+", "-", "@", "\t", "\r") else v

        buf = io.StringIO()
        w = csv.writer(buf)
        w.writerow(["time_utc", *COLS[1:]])
        for d in reversed(self.query(ip, since, until, limit=0)):
            w.writerow([time.strftime("%Y-%m-%d %H:%M:%S", time.gmtime(d["t"])), *[json.dumps(d[k], ensure_ascii=False) if k == "extra" and k in d else cell(d.get(k, ""))
                                                                                    for k in COLS[1:]]])
        return buf.getvalue()

    def daily(self, since: float) -> dict[str, dict[str, Any]]:
        """每個 IP 每天（台灣時間）幾筆、最後一筆的時間：{ip: {"days": {"2026-12-08": 3}, "last": t}}。地圖的時間回放用。"""
        with self._lock:
            rows = self.db.execute("SELECT ip, date(t + 28800, 'unixepoch'), COUNT(*), MAX(t) FROM visits WHERE t >= ? AND kind != 'login' GROUP BY 1, 2", (since,)).fetchall()
        out: dict[str, dict[str, Any]] = {}
        for ip, day, n, last in rows:
            d = out.setdefault(ip, {"days": {}, "last": 0})
            d["days"][day] = n
            d["last"] = max(d["last"], last)
        return out

    def status(self) -> dict[str, Any]:
        with self._lock:
            n, first, ips = self.db.execute("SELECT COUNT(*), MIN(t), COUNT(DISTINCT ip) FROM visits").fetchone()
        size = 0
        for f in (self.path, self.path.with_name(self.path.name + "-wal")):  # 新寫的先在 -wal 檔裡
            try:
                size += f.stat().st_size
            except OSError:
                pass
        return {"n": n, "first": first, "ips": ips, "size": size}
