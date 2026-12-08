#!/usr/bin/env python3
"""主機健康狀態：每 5 分鐘把樹莓派和 Jetson 的狀況寫成一個 JSON 檔，給家控中心的「網路監測」看。

只讀不改。要用 root 跑（讀 sshd 的實際設定、防火牆規則、AdGuard 的查詢紀錄），由 hoststatus.timer 觸發。
Jetson 用 nan 的金鑰登入（~/.ssh/config 的 Host jetson），不用 sudo，看得到的才回報。

寫到 /home/nan/homecontrol/app/data/hoststatus.json（容器裡是 /data/hoststatus.json）。
AdGuard 的每台裝置統計比較花時間，一小時才算一次，其他時候沿用上次的。
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime
from pathlib import Path

OUT = Path(os.environ.get("HOSTSTATUS_OUT", "/home/nan/homecontrol/app/data/hoststatus.json"))
QUERYLOG = Path("/opt/AdGuardHome/data/querylog.json")
ADGUARD_EVERY = 3600
JETSON_USER = "nan"

# 在 Jetson 上跑（一般使用者就讀得到的東西）
JETSON_SCRIPT = r"""
echo "failed=$(systemctl --failed --plain --no-legend 2>/dev/null | awk '{print $1}' | tr '\n' ' ')"
echo "disk=$(df -P / | awk 'NR==2{print $5}' | tr -d %)"
t=0; for z in /sys/class/thermal/thermal_zone*/temp; do v=$(cat $z 2>/dev/null || echo 0); [ "$v" -gt "$t" ] && t=$v; done; echo "temp=$t"
echo "reboot=$([ -e /var/run/reboot-required ] && echo 1 || echo 0)"
echo "uptime=$(cut -d' ' -f1 /proc/uptime)"
echo "pass=$(cat /etc/ssh/sshd_config /etc/ssh/sshd_config.d/*.conf 2>/dev/null | grep -iE '^\s*PasswordAuthentication' | head -1 | awk '{print tolower($2)}')"
echo "l4t=$(dpkg-query -W -f='${Version}' nvidia-l4t-core 2>/dev/null)"
echo "root=$(cat /etc/ssh/sshd_config /etc/ssh/sshd_config.d/*.conf 2>/dev/null | grep -iE '^\s*PermitRootLogin' | head -1 | awk '{print tolower($2)}')"
"""


def sh(cmd: list[str], timeout: float = 20) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return p.returncode, p.stdout
    except Exception as err:  # noqa: BLE001
        return 1, str(err)


def active(unit: str) -> str:
    return sh(["systemctl", "is-active", unit])[1].strip() or "unknown"


def enabled(unit: str) -> str:
    return sh(["systemctl", "is-enabled", unit])[1].strip() or "unknown"


def pi() -> dict:
    out: dict = {}
    rc, txt = sh(["sshd", "-T"])
    conf = dict(line.split(" ", 1) for line in txt.splitlines() if " " in line) if rc == 0 else {}
    out["ssh_password"] = conf.get("passwordauthentication")
    out["ssh_root"] = conf.get("permitrootlogin")
    out["homefw"] = active("homefw.service")
    rc, rules = sh(["nft", "list", "table", "inet", "homefw"])
    out["homefw_hash"] = hashlib.sha256(rules.encode()).hexdigest()[:16] if rc == 0 else None
    out["homefw_drop"] = rc == 0 and "policy drop" in rules
    out["adguard"] = active("AdGuardHome.service")
    out["wireguard"] = enabled("wg-quick@wg0.service")
    failed_txt = sh(["systemctl", "--failed", "--plain", "--no-legend"])[1]
    out["failed"] = [ln.split()[0] for ln in failed_txt.splitlines() if ln.strip()]
    u = shutil.disk_usage("/")
    out["disk"] = round(u.used / u.total * 100)
    try:
        out["temp"] = round(int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000, 1)
    except Exception:  # noqa: BLE001
        out["temp"] = None
    out["reboot"] = Path("/var/run/reboot-required").exists()
    out["uptime"] = float(Path("/proc/uptime").read_text().split()[0])
    return out


def jetson() -> dict:
    rc, txt = sh(["runuser", "-u", JETSON_USER, "--", "ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "jetson", JETSON_SCRIPT], timeout=30)
    if rc != 0:
        return {"ok": False, "error": (txt.strip().splitlines() or ["連不上"])[-1][:200]}
    kv = dict(line.split("=", 1) for line in txt.splitlines() if "=" in line)
    num = lambda k: float(kv[k]) if kv.get(k, "").replace(".", "", 1).isdigit() else None  # noqa: E731
    temp = num("temp")
    return {
        "ok": True,
        "failed": kv.get("failed", "").split(),
        "disk": num("disk"),
        "temp": round(temp / 1000, 1) if temp else None,
        "reboot": kv.get("reboot") == "1",
        "uptime": num("uptime"),
        "ssh_password": kv.get("pass") or None,
        "ssh_root": kv.get("root") or None,
        "l4t": kv.get("l4t") or None,
    }


def adguard() -> dict:
    """AdGuard 查詢紀錄（目前這個檔，從上次換檔開始）：每天、每台裝置（IP）查了幾次、擋了幾次。"""
    days: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    blocked_names: dict[str, int] = defaultdict(int)
    first = None
    try:
        with QUERYLOG.open(encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    q = json.loads(line)
                except ValueError:
                    continue
                t = q.get("T", "")[:10]
                if not t:
                    continue
                first = first or q.get("T")
                c = days[t][q.get("IP") or "?"]
                c[0] += 1
                if (q.get("Result") or {}).get("IsFiltered"):
                    c[1] += 1
                    if t == datetime.now().strftime("%Y-%m-%d"):
                        blocked_names[q.get("QH") or "?"] += 1
    except OSError as err:
        return {"at": time.time(), "error": str(err)[:200]}
    top = sorted(blocked_names.items(), key=lambda x: -x[1])[:10]
    return {"at": time.time(), "since": first, "days": {d: dict(v) for d, v in sorted(days.items())[-14:]}, "top_blocked_today": top}


def _sha(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return None


def tripwire() -> dict:
    """被闖進來時會留下的痕跡（安全巡查比對前後兩次，有變就記一筆）：
    SSH 金鑰、能登入的帳號、sudo 設定、開著的埠、排程、自己裝的系統服務、App 容器裡被改的檔案。"""
    out: dict = {}
    keys: dict = {}
    homes = [Path("/root")] + sorted(p for p in Path("/home").glob("*") if p.is_dir())
    for h in homes:
        f = h / ".ssh" / "authorized_keys"
        try:
            lines = [ln.split() for ln in f.read_text().splitlines() if ln.strip() and not ln.startswith("#")]
        except OSError:
            continue
        keys[str(f)] = sorted(f"{(ln[-1] if len(ln) > 2 else '?')[:40]} {hashlib.sha256(' '.join(ln[:2]).encode()).hexdigest()[:10]}" for ln in lines if len(ln) >= 2)
    out["keys"] = keys
    users = []
    for ln in Path("/etc/passwd").read_text().splitlines():
        f = ln.split(":")
        if len(f) >= 7 and not f[6].endswith(("nologin", "false", "sync")):
            users.append(f[0])
    out["users"] = sorted(users)
    sudo = [Path("/etc/sudoers")] + sorted(Path("/etc/sudoers.d").glob("*"))
    out["sudo"] = {str(p): _sha(p) for p in sudo if p.is_file()}
    ports = set()
    for ln in sh(["ss", "-Hlntu"])[1].splitlines():
        f = ln.split()
        if len(f) < 5:
            continue
        addr, _, port = f[4].rpartition(":")
        if not port.isdigit() or int(port) >= 32768:
            continue
        local = addr in ("127.0.0.1", "[::1]") or addr.startswith("127.")
        ports.add(f"{f[0]} {port}{' 本機' if local else ''}")
    out["ports"] = sorted(ports)
    cron = [Path("/etc/crontab")] + sorted(Path("/etc/cron.d").glob("*")) + sorted(Path("/var/spool/cron/crontabs").glob("*"))
    out["cron"] = {str(p): _sha(p) for p in cron if p.is_file()}
    units = sorted(p for p in Path("/etc/systemd/system").glob("*") if p.suffix in (".service", ".timer", ".path", ".socket") and p.is_file() and not p.is_symlink())
    units += sorted(p for h in homes for p in (h / ".config/systemd/user").glob("*") if p.suffix in (".service", ".timer") and p.is_file())
    out["units"] = {(p.name if p.parent == Path("/etc/systemd/system") else str(p)): _sha(p) for p in units}
    out["self"] = _sha(Path(__file__))  # 這支用 root 跑：被改就等於有人拿到 root
    rc, diff = sh(["docker", "diff", "plughub"])
    if rc == 0:
        base = {"/backup", "/keys", "/keys/router", "/data"}
        out["container"] = sorted(ln[:120] for ln in diff.splitlines() if ln[2:] not in base and "__pycache__" not in ln and not ln[2:].startswith("/tmp"))[:50]
    return out


def main() -> int:
    prev = {}
    try:
        prev = json.loads(OUT.read_text())
    except Exception:  # noqa: BLE001
        pass
    data = {"at": time.time(), "pi": pi(), "jetson": jetson()}
    try:
        data["tripwire"] = tripwire()
    except Exception as err:  # noqa: BLE001
        data["tripwire"] = {"error": str(err)[:200]}
    ag = prev.get("adguard") or {}
    data["adguard"] = adguard() if time.time() - (ag.get("at") or 0) >= ADGUARD_EVERY - 60 or "--adguard" in sys.argv else ag
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    os.chmod(tmp, 0o644)
    tmp.replace(OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
