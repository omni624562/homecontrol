"""Chromecast（含內建 Chromecast 的電視、Nest Hub）：只讀狀態，不送任何控制指令。

怎麼找：家裡每個連線中的裝置，問一下 8008 埠的 /setup/eureka_info（Cast 裝置都會回），
回了就是 Cast 裝置。找到的位址記在 data/cast.json，重開後直接連。
不靠 mDNS：有些電視（例如 Sony）用 mDNS 找不到。
連上後 pychromecast 會自己保持連線、斷了自己重連；這裡只定時讀它最新的狀態。
"""
from __future__ import annotations

import json
import logging
import re
import threading
import time
import urllib.request
import uuid as uuidlib
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

_LOGGER = logging.getLogger(__name__)

SCAN_EVERY = 600  # 多久重新找一次 Cast 裝置（秒）
PROBE_TIMEOUT = 1.5
STATES = {"PLAYING", "PAUSED", "BUFFERING", "IDLE"}


def probe(ip: str) -> dict[str, Any] | None:
    """問這個位址是不是 Cast 裝置；是的話回 {id, ip, name, model}。"""
    try:
        with urllib.request.urlopen(f"http://{ip}:8008/setup/eureka_info?params=name,device_info", timeout=PROBE_TIMEOUT) as r:
            info = json.loads(r.read(65536))
    except Exception:  # noqa: BLE001  不是 Cast 裝置、沒開、逾時都一樣
        return None
    uid = info.get("ssdp_udn") or (info.get("device_info") or {}).get("ssdp_udn")
    if not uid:
        return None
    try:
        uid = str(uuidlib.UUID(str(uid)))
    except ValueError:
        return None
    model = (info.get("device_info") or {}).get("model_name")
    if not model:  # 新的韌體 eureka_info 不給型號，改看 UPnP 的裝置描述
        try:
            with urllib.request.urlopen(f"http://{ip}:8008/ssdp/device-desc.xml", timeout=PROBE_TIMEOUT) as r:
                m = re.search(r"<modelName>([^<]{1,60})</modelName>", r.read(65536).decode("utf-8", "replace"))
                model = m.group(1).strip() if m else None
        except Exception:  # noqa: BLE001
            model = None
    if model == "Eureka Dongle":  # 插在電視上的 Chromecast 回報的是內部代號
        model = "Chromecast"
    return {"id": uid, "ip": ip, "name": str(info.get("name") or "")[:60], "model": str(model)[:60] if model else None}


class Casts:
    def __init__(self, data_dir: str | Path) -> None:
        self.path = Path(data_dir) / "cast.json"
        self.hosts: dict[str, dict[str, Any]] = {}  # uuid → {id, ip, name, model}
        self.conn: dict[str, Any] = {}  # uuid → pychromecast.Chromecast
        self.last_scan = 0.0
        self._lock = threading.Lock()
        try:
            self.hosts = {h["id"]: h for h in json.loads(self.path.read_text("utf-8")).get("hosts", []) if h.get("id") and h.get("ip")}
        except (OSError, ValueError, TypeError, KeyError):
            self.hosts = {}
        try:
            import pychromecast  # noqa: F401
            self.ok = True
        except ImportError:  # 測試環境沒裝
            self.ok = False

    def _save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps({"hosts": list(self.hosts.values())}, ensure_ascii=False), "utf-8")
        tmp.replace(self.path)

    def scan(self, ips: set[str]) -> None:
        """在這些位址裡找 Cast 裝置（會花幾秒，要在背景執行緒跑）。"""
        self.last_scan = time.time()
        ips = {ip for ip in ips if ip} | {h["ip"] for h in self.hosts.values()}
        with ThreadPoolExecutor(16) as ex:
            found = [x for x in ex.map(probe, sorted(ips)) if x]
        changed = False
        with self._lock:
            for f in found:
                old = self.hosts.get(f["id"])
                if old != f:
                    if old and old["ip"] != f["ip"]:
                        self._drop(f["id"])  # 換了位址：舊的連線丟掉重連
                    self.hosts[f["id"]] = f
                    changed = True
        if changed:
            self._save()

    def _drop(self, uid: str) -> None:
        cc = self.conn.pop(uid, None)
        if cc is not None:
            try:
                cc.disconnect(timeout=2)
            except Exception:  # noqa: BLE001
                pass

    def connect(self) -> None:
        """還沒連的就連上（背景執行緒）。"""
        if not self.ok:
            return
        import pychromecast
        for uid, h in list(self.hosts.items()):
            if uid in self.conn:
                continue
            try:
                cc = pychromecast.get_chromecast_from_host((h["ip"], 8009, uuidlib.UUID(uid), h.get("model"), h.get("name")), tries=1, timeout=5)
                cc.wait(timeout=8)
            except Exception as err:  # noqa: BLE001  電視拔電、不在家都可能，下一輪再試
                _LOGGER.debug("Chromecast %s 連不上：%s", h.get("name"), err)
                continue
            with self._lock:
                self.conn[uid] = cc

    def snapshot(self) -> list[dict[str, Any]]:
        out = []
        with self._lock:
            items = [(h, self.conn.get(uid)) for uid, h in self.hosts.items()]
        for h, cc in items:
            d: dict[str, Any] = {"id": h["id"], "name": h.get("name") or "Chromecast", "model": h.get("model"), "online": False,
                                 "standby": None, "app": None, "state": None, "title": None, "sub": None, "volume": None, "muted": None}
            if cc is not None:
                try:
                    d["online"] = bool(cc.socket_client.is_connected)
                    d["model"] = d["model"] or getattr(cc.cast_info, "model_name", None)
                    s = cc.status
                    if d["online"] and s is not None:
                        d.update(standby=s.is_stand_by, app=s.display_name or None,
                                 volume=round((s.volume_level or 0) * 100), muted=bool(s.volume_muted))
                        m = cc.media_controller.status
                        if d["app"] and m is not None and m.player_state in STATES:
                            d.update(state=m.player_state, title=(m.title or None),
                                     sub=(m.artist or m.series_title or m.album_name or None))
                except Exception:  # noqa: BLE001
                    d["online"] = False
            for k in ("title", "sub", "app"):
                if isinstance(d[k], str):
                    d[k] = d[k][:120]
            out.append(d)
        return sorted(out, key=lambda x: x["name"])

    def close(self) -> None:
        with self._lock:
            for uid in list(self.conn):
                self._drop(uid)
