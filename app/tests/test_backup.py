import sqlite3
import tarfile
import threading
import time
from datetime import date, datetime

from plughub import backup


def _seed(data_dir):
    (data_dir / "store.json").write_text('{"rooms": []}', "utf-8")
    (data_dir / "weather_cache.json").write_text("{}", "utf-8")  # 快取：不備份
    (data_dir / "matterbridge" / "storage").mkdir(parents=True)
    (data_dir / "matterbridge" / "storage" / "fabric.json").write_text("x", "utf-8")
    db = sqlite3.connect(data_dir / "energy.db")
    db.execute("CREATE TABLE t (v INTEGER)")
    db.execute("INSERT INTO t VALUES (42)")
    db.commit()
    return db  # 備份時資料庫還開著


def test_backup_contents(data_dir, tmp_path):
    db = _seed(data_dir)
    dest = tmp_path / "nas"
    out = backup.make_backup(data_dir, dest, date(2026, 11, 20))
    db.close()
    assert out.name == "plughub-2026-11-20.tar.gz"
    with tarfile.open(out) as tar:
        names = set(tar.getnames())
        assert {"store.json", "energy.db", "matterbridge/storage/fabric.json"} <= names
        assert "weather_cache.json" not in names
        tar.extract("energy.db", tmp_path / "restore")
    got = sqlite3.connect(tmp_path / "restore" / "energy.db").execute("SELECT v FROM t").fetchone()
    assert got == (42,)
    assert not list(dest.glob(".*.part"))


def test_prune_keeps_latest(data_dir, tmp_path):
    _seed(data_dir).close()
    dest = tmp_path / "nas"
    for d in range(1, 8):
        backup.make_backup(data_dir, dest, date(2026, 11, d), keep=3)
    # 最近 3 份＋每週最早的（11/1 那週、11/2 那週）＋每月最早的（11/1）
    assert sorted(p.name for p in dest.glob("*.tar.gz")) == [
        "plughub-2026-11-01.tar.gz", "plughub-2026-11-02.tar.gz", "plughub-2026-11-05.tar.gz", "plughub-2026-11-06.tar.gz", "plughub-2026-11-07.tar.gz"]


def test_prune_three_tiers(tmp_path):
    from datetime import timedelta

    dest = tmp_path / "nas"
    dest.mkdir()
    start = date(2025, 1, 1)
    for i in range(800):  # 兩年多，每天一份
        (dest / f"plughub-{(start + timedelta(days=i)).isoformat()}.tar.gz").write_bytes(b"x")
    (dest / "plughub-notes.tar.gz").write_bytes(b"x")  # 不是日期的不動
    backup.prune(dest)
    left = sorted(backup._date_of(p) for p in dest.glob("*.tar.gz") if backup._date_of(p))
    newest = start + timedelta(days=799)
    assert sum(1 for d in left if (newest - d).days < 30) == 30
    months = {(d.year, d.month) for d in left}
    assert len(months) == 27 and date(2025, 1, 1) in left  # 每個月都還在，最早那份永久
    old_weeks = [d for d in left if 30 <= (newest - d).days < 52 * 7]
    assert 45 <= len({d.isocalendar()[:2] for d in old_weeks}) <= 50
    assert (dest / "plughub-notes.tar.gz").exists()
    assert len(left) < 120


def test_skips_geo_db(data_dir, tmp_path):
    import tarfile

    _seed(data_dir).close()
    (data_dir / "geo").mkdir()
    (data_dir / "geo" / "dbip-city-lite.mmdb").write_bytes(b"x" * 100)
    (data_dir / "tor-exits.txt").write_text("1.2.3.4")
    out = backup.make_backup(data_dir, tmp_path / "nas", date(2026, 11, 1))
    names = tarfile.open(out).getnames()
    assert not any(n.startswith("geo") for n in names) and "tor-exits.txt" not in names


def test_daily_schedule_and_failure_notice(data_dir, tmp_path, monkeypatch):
    _seed(data_dir).close()
    monkeypatch.setenv("PLUGHUB_BACKUP_ROOT", str(tmp_path / "nas"))
    (tmp_path / "nas").mkdir()
    notes = []
    b = backup.Backup(data_dir, lambda t, m: notes.append(t))
    assert not b.due(datetime(2026, 11, 20, 3, 29))
    assert b.due(datetime(2026, 11, 20, 3, 30))
    assert b.run(datetime(2026, 11, 20, 3, 30))["ok"]
    assert not b.due(datetime(2026, 11, 20, 23, 0))  # 一天一次
    assert b.due(datetime(2026, 11, 21, 3, 30))
    # 重新啟動：今天已經備份過就不再備
    assert not backup.Backup(data_dir, print).due(datetime(2026, 11, 20, 12, 0))
    assert b.report()["count"] == 1

    # NAS 不見了：通知
    monkeypatch.setenv("PLUGHUB_BACKUP_SUBDIR", "x")
    (tmp_path / "nas" / "x").write_text("不是資料夾")
    assert not b.run(datetime(2026, 11, 21, 3, 30))["ok"]
    assert notes == ["備份失敗"]


def test_hung_nas_does_not_stop_the_app(data_dir, monkeypatch):
    """NAS 沒回應時讀資料夾會一直卡著：畫面和排程不能跟著等（2026-12-30 紅隊）。"""
    gate = threading.Event()
    monkeypatch.setattr(backup, "target_dir", lambda: gate.wait(20) and None)
    b = backup.Backup(data_dir, print)
    t = time.time()
    assert not b.ready() and b.report()["loading"] and time.time() - t < 0.5
    told = []
    b.notify, b._scan_at = (lambda *a: told.append(a[0])), t - backup.SCAN_STUCK - 1
    b.ready(), b.ready()
    assert told == ["備份沒有辦法做"]  # 卡半小時：講一次就好
    gate.set()


def test_not_configured(data_dir, tmp_path, monkeypatch):
    monkeypatch.setenv("PLUGHUB_BACKUP_ROOT", str(tmp_path / "missing"))
    b = backup.Backup(data_dir, print)
    assert b.report()["loading"] and not b._listing or b.report()["configured"] is False  # 還沒看過 NAS：不等，先說在讀
    for _ in range(100):
        if b.ready():
            break
        time.sleep(0.02)
    assert b.report()["configured"] is False
    assert b.run()["ok"] is False


def test_verify_ok_and_broken(data_dir, tmp_path):
    import pytest

    db = _seed(data_dir)
    out = backup.make_backup(data_dir, tmp_path / "nas", date(2026, 11, 20))
    db.close()
    backup.verify(out)  # 還原得回來
    bad = tmp_path / "bad.tar.gz"
    with tarfile.open(bad, "w:gz") as tar:
        (tmp_path / "store.json").write_text("{not json", "utf-8")
        tar.add(tmp_path / "store.json", "store.json")
    with pytest.raises(ValueError):
        backup.verify(bad)
    empty = tmp_path / "empty.tar.gz"
    with tarfile.open(empty, "w:gz"):
        pass
    with pytest.raises(RuntimeError):
        backup.verify(empty)
