"""證據保險箱：重要的紀錄一筆接一筆加上封條（HMAC 鏈），每 10 分鐘複製到 NAS。

- 每一筆的封條 = HMAC(金鑰, 上一筆的封條＋這一筆)：改了、刪了、插了任何一筆，後面全部對不起來。金鑰只在資安中心
- NAS 上一天一個檔案（YYYY-MM/evidence-YYYY-MM-DD.jsonl），只往後加。寫的人是家庭中控（它本來就連著 NAS）；它沒有金鑰，改了會被發現
- NAS 上的檔案變短、不見、內容不對：馬上通知，並另外寫一份完整的（-r2、-r3…），舊的留著當證據
- 樹莓派整個被拿走時，NAS 上的還在；要連 NAS 都擋得住，要在 NAS 開「快照」
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

KEEP_DAYS = 90  # 樹莓派上留多久（NAS 上的不刪）
CHUNK = 400_000
ZERO = "0" * 32


def canon(row: dict[str, Any]) -> str:
    return json.dumps(row, ensure_ascii=False, sort_keys=True, separators=(",", ":"))


class Vault:
    def __init__(self, data_dir: Path, key_dir: Path | None = None) -> None:
        self.dir = data_dir
        self.lock = threading.Lock()
        self.db = sqlite3.connect(str(data_dir / "vault.db"), check_same_thread=False)
        self.db.executescript("""
            CREATE TABLE IF NOT EXISTS rec (id INTEGER PRIMARY KEY, day TEXT NOT NULL, row TEXT NOT NULL, seal TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS rec_day ON rec (day, id);
            CREATE TABLE IF NOT EXISTS file (day TEXT PRIMARY KEY, ver INTEGER NOT NULL, size INTEGER NOT NULL, last INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS kv (k TEXT PRIMARY KEY, v TEXT);
        """)
        self.key = self._load_key(data_dir, key_dir)

    @staticmethod
    def _load_key(data_dir: Path, key_dir: Path | None) -> bytes:
        """金鑰放在只有資安中心掛得到的資料夾（SEC_KEY_DIR）；家庭中控讀得到 data_dir，所以不能放那裡。
        以前放在 data_dir 的：搬過去，確認內容一樣才把舊的刪掉。"""
        env = os.environ.get("SEC_KEY_DIR")
        if key_dir is None and env and Path(env).is_dir() and os.access(env, os.W_OK):
            key_dir = Path(env)
        old = data_dir / "vault.key"
        p = (key_dir or data_dir) / "vault.key"
        if p != old and old.exists():
            if not p.exists():
                p.write_text(old.read_text("utf-8"), "utf-8")
                os.chmod(p, 0o600)
            if p.read_text("utf-8").strip() == old.read_text("utf-8").strip():
                old.unlink()
            else:  # 兩把不一樣：舊的那把才對得上以前的封條，不要動它
                p = old
        if not p.exists():
            p.write_text(secrets.token_hex(32), "utf-8")
            os.chmod(p, 0o600)
        return p.read_text("utf-8").strip().encode()

    def get(self, k: str, d: Any = None) -> Any:
        r = self.db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else d

    def put(self, k: str, v: Any) -> None:
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (k, json.dumps(v)))
            self.db.commit()

    def _seal(self, prev: str, n: int, row: str) -> str:
        return hmac.new(self.key, f"{prev}|{n}|{row}".encode(), hashlib.sha256).hexdigest()[:32]

    def add(self, rows: list[dict[str, Any]], mark: dict[str, Any] | None = None) -> int:
        """收進去（t, src, …）。mark：同一次寫入順便記住讀到哪裡，當機也不會漏、不會重複。"""
        with self.lock:
            last = self.db.execute("SELECT id, seal FROM rec ORDER BY id DESC LIMIT 1").fetchone() or (self._kv("base_id", 0), self._kv("base", ZERO))
            n, seal = last
            today = time.strftime("%Y-%m-%d")
            for r in rows:
                n += 1
                text = canon(r)
                seal = self._seal(seal, n, text)
                self.db.execute("INSERT INTO rec VALUES (?,?,?,?)", (n, today, text, seal))
            for k, v in (mark or {}).items():
                self.db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (k, json.dumps(v)))
            self.db.commit()
        return len(rows)

    def _kv(self, k: str, d: Any) -> Any:
        r = self.db.execute("SELECT v FROM kv WHERE k=?", (k,)).fetchone()
        return json.loads(r[0]) if r else d

    def verify(self) -> dict[str, Any]:
        """從頭算一次封條，看樹莓派上的紀錄有沒有被改過。"""
        prev, n, bad, more = ZERO, -1, None, True
        while more and bad is None:  # 一次 2000 筆：全部一口氣算的話，這幾秒誰要寫紀錄（按封鎖）都得等
            with self.lock:
                base = self._kv("base_id", 0)
                if base > n:  # 剛開始，或算到一半舊的被清掉了
                    prev, n = self._kv("base", ZERO), base
                rows = self.db.execute("SELECT id, row, seal FROM rec WHERE id > ? ORDER BY id LIMIT 2000", (n,)).fetchall()
            more = bool(rows)
            for i, row, seal in rows:
                if i != n + 1 or not hmac.compare_digest(self._seal(prev, i, row), seal):
                    bad = i
                    break
                prev, n = seal, i
        return {"ok": bad is None, "n": n, "bad": bad}

    def rows(self, srcs: tuple[str, ...], since: float) -> list[dict[str, Any]]:
        """拿回這幾種來源、這個時間之後的紀錄（串事件用）。"""
        day = time.strftime("%Y-%m-%d", time.localtime(since))
        with self.lock:
            got = [r for (r,) in self.db.execute(f"SELECT row FROM rec WHERE day >= ? AND ({' OR '.join('instr(row, ?)' for _ in srcs)})", (day, *(f'"src":"{s}"' for s in srcs)))]
        out = [json.loads(r) for r in got]
        return [r for r in out if r["src"] in srcs and r["t"] >= since]

    # ---- 複製到 NAS ----
    @staticmethod
    def name(day: str, ver: int) -> str:
        return f"{day[:7]}/evidence-{day}{f'-r{ver}' if ver > 1 else ''}.jsonl"

    def _lines(self, day: str, after: int, limit: int | None = None) -> tuple[bytes, int]:
        out, size, last = [], 0, after
        for i, row, seal in self.db.execute("SELECT id, row, seal FROM rec WHERE day=? AND id>? ORDER BY id", (day, after)):
            b = f'{{"n":{i},"seal":"{seal}","rec":{row}}}\n'.encode()
            if limit and size + len(b) > limit and out:
                break
            out.append(b)
            size += len(b)
            last = i
        return b"".join(out), last

    def file(self, day: str) -> tuple[int, int, int]:
        return self.db.execute("SELECT ver, size, last FROM file WHERE day=?", (day,)).fetchone() or (1, 0, 0)

    def pending_days(self) -> list[str]:
        return [d for d, m in self.db.execute("SELECT day, MAX(id) FROM rec GROUP BY day ORDER BY day").fetchall() if m > self.file(d)[2]]

    def next_part(self, day: str) -> dict[str, Any] | None:
        ver, size, last = self.file(day)
        with self.lock:
            data, end = self._lines(day, last, CHUNK)
        return {"name": self.name(day, ver), "at": size, "data": data.decode(), "last": end} if data else None

    def written(self, day: str, part: dict[str, Any]) -> None:
        ver = self.file(day)[0]
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO file VALUES (?,?,?,?)", (day, ver, part["at"] + len(part["data"].encode()), part["last"]))
            self.db.commit()

    def restart(self, day: str) -> int:
        """NAS 上那一天的檔案被動過：換一個檔名從頭寫。"""
        ver = self.file(day)[0] + 1
        with self.lock:
            self.db.execute("INSERT OR REPLACE INTO file VALUES (?,?,0,0)", (day, ver))
            self.db.commit()
        return ver

    def expect(self, day: str) -> dict[str, Any] | None:
        """NAS 上那一天的檔案應該長怎樣（大小、SHA-256）。"""
        ver, size, last = self.file(day)
        if not size:
            return None
        h = hashlib.sha256()
        with self.lock:
            for i, row, seal in self.db.execute("SELECT id, row, seal FROM rec WHERE day=? AND id<=? ORDER BY id", (day, last)):
                h.update(f'{{"n":{i},"seal":"{seal}","rec":{row}}}\n'.encode())
        return {"name": self.name(day, ver), "size": size, "sha": h.hexdigest()}

    def days(self, n: int) -> list[str]:
        return [d for (d,) in self.db.execute("SELECT day FROM file WHERE size>0 ORDER BY day DESC LIMIT ?", (n,))]

    def prune(self, now: float) -> int:
        """樹莓派上只留 90 天，而且要已經在 NAS 上才刪。封條的起點往後移，剩下的照樣驗得過。"""
        cut = time.strftime("%Y-%m-%d", time.localtime(now - KEEP_DAYS * 86400))
        with self.lock:
            hold = [d for d, m in self.db.execute("SELECT day, MAX(id) FROM rec GROUP BY day") if m > self.file(d)[2]]
            cut = min([cut, *hold])
            r = self.db.execute("SELECT id, seal FROM rec WHERE day<? ORDER BY id DESC LIMIT 1", (cut,)).fetchone()
            if not r:
                return 0
            n = self.db.execute("DELETE FROM rec WHERE id<=?", (r[0],)).rowcount
            for k, v in (("base_id", r[0]), ("base", r[1])):
                self.db.execute("INSERT OR REPLACE INTO kv VALUES (?,?)", (k, json.dumps(v)))
            self.db.commit()
        return n

    def status(self) -> dict[str, Any]:
        with self.lock:
            n = self.db.execute("SELECT COUNT(*) FROM rec").fetchone()[0]
            head = self.db.execute("SELECT id, seal FROM rec ORDER BY id DESC LIMIT 1").fetchone() or (self._kv("base_id", 0), self._kv("base", ZERO))
            files = [{"day": d, "name": self.name(d, v), "size": s} for d, v, s in self.db.execute("SELECT day, ver, size FROM file ORDER BY day DESC LIMIT 14")]
            wait = self.db.execute("SELECT COUNT(*) FROM rec WHERE id > (SELECT COALESCE(MAX(last),0) FROM file)").fetchone()[0]
        return {"n": n, "total": head[0], "seal": head[1][:8], "files": files, "wait": wait, "nas_at": self.get("nas_at"), "nas_error": self.get("nas_error"),
                "checked": self.get("checked"), "alarm": self.get("alarm")}
