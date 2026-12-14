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
import base64
import ipaddress
import os
import shutil
import subprocess
import sys
import time
from collections import defaultdict
from datetime import datetime, timedelta
from pathlib import Path

OUT = Path(os.environ.get("HOSTSTATUS_OUT", "/home/nan/homecontrol/app/data/hoststatus.json"))
QUERYLOG = Path("/opt/AdGuardHome/data/querylog.json")
ADGUARD_EVERY = 3600
FLOWS_OUT = OUT.with_name("dnsflows.json")  # 每台裝置最近 7 天查了哪些網站（App 的隱私標籤、連線關係圖用）；只留在樹莓派，不進備份
FLOW_DAYS, FLOW_TOP = 7, 80
SLD2 = {"co", "com", "net", "org", "gov", "edu", "ac", "ne", "or", "idv", "go", "mil"}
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


def querylog(path: Path = QUERYLOG):
    """AdGuard 查詢紀錄一行一行讀出來：先讀換檔留下的舊檔（querylog.json.1），再讀目前這個檔。
    AdGuard 依「保留幾天」換檔，剛換完目前的檔只有幾個小時；兩個都讀才看得到最近 7 天。兩個都沒有就丟 OSError。"""
    files = [f for f in (path.with_name(path.name + ".1"), path) if f.exists()]
    if not files:
        raise OSError(f"找不到 {path}")
    for f in files:
        with f.open(encoding="utf-8", errors="replace") as fh:
            for line in fh:
                try:
                    q = json.loads(line)
                except ValueError:
                    continue
                if isinstance(q, dict):
                    yield q


def adguard() -> dict:
    """AdGuard 查詢紀錄（舊檔＋目前的檔）：每天、每台裝置（IP）查了幾次、擋了幾次。"""
    days: dict[str, dict[str, list[int]]] = defaultdict(lambda: defaultdict(lambda: [0, 0]))
    blocked_names: dict[str, int] = defaultdict(int)
    first = None
    try:
        for q in querylog():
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


def site(host: str) -> str:
    """主網域：a.b.example.com → example.com；a.example.com.tw → example.com.tw。"""
    p = host.lower().rstrip(".").split(".")
    if len(p) <= 2:
        return ".".join(p)
    return ".".join(p[-(3 if len(p[-1]) == 2 and p[-2] in SLD2 else 2):])


def answer_ip(b64: str) -> str | None:
    """DNS 回應（base64）裡第一個 A／AAAA 位址；看不懂就 None。"""
    try:
        m = base64.b64decode(b64)
        qd, an = int.from_bytes(m[4:6], "big"), int.from_bytes(m[6:8], "big")

        def skip(i: int) -> int:
            while True:
                n = m[i]
                if n == 0:
                    return i + 1
                if n & 0xC0:
                    return i + 2
                i += n + 1
        i = 12
        for _ in range(qd):
            i = skip(i) + 4
        for _ in range(an):
            i = skip(i)
            typ, ln = int.from_bytes(m[i:i + 2], "big"), int.from_bytes(m[i + 8:i + 10], "big")
            data = m[i + 10:i + 10 + ln]
            i += 10 + ln
            if (typ == 1 and ln == 4) or (typ == 28 and ln == 16):
                return str(ipaddress.ip_address(data))
    except Exception:  # noqa: BLE001
        pass
    return None


def flows(path: Path = QUERYLOG, today: datetime | None = None) -> dict:
    """AdGuard 查詢紀錄 → 每台裝置（IP）最近 7 天查了哪些網站（合到主網域）：[網站, 幾次, 擋了幾次, 解析到的一個 IP]，最多 80 個。"""
    since = ((today or datetime.now()) - timedelta(days=FLOW_DAYS - 1)).strftime("%Y-%m-%d")
    dev: dict[str, dict[str, list]] = defaultdict(lambda: defaultdict(lambda: [0, 0, None]))
    try:
        for q in querylog(path):
            if q.get("T", "")[:10] < since or q.get("QT") not in ("A", "AAAA", "HTTPS"):
                continue
            c = dev[q.get("IP") or "?"][site(q.get("QH") or "?")]
            c[0] += 1
            if (q.get("Result") or {}).get("IsFiltered"):
                c[1] += 1
            elif c[2] is None and q.get("Answer"):
                c[2] = answer_ip(q["Answer"])
    except OSError as err:
        return {"at": time.time(), "error": str(err)[:200]}
    out = {}
    for ip, sites in dev.items():
        top = sorted(sites.items(), key=lambda kv: -kv[1][0])
        rest = top[FLOW_TOP:]
        out[ip] = {"n": sum(v[0] for v in sites.values()), "blocked": sum(v[1] for v in sites.values()), "sites": len(sites),
                   "top": [[k, *v] for k, v in top[:FLOW_TOP]], "rest": [sum(v[0] for _, v in rest), sum(v[1] for _, v in rest)]}
    return {"at": time.time(), "since": since, "days": FLOW_DAYS, "devices": out}


def _sha(path: Path) -> str | None:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()[:16]
    except OSError:
        return None


DPKG_LOG = Path("/var/log/dpkg.log")
_DPKG_ACTS = {"install": 3, "upgrade": 3, "configure": 3, "remove": 3, "purge": 3, "status": 4}  # 套件名稱在第幾欄


def dpkg_recent(since: float, path: Path = DPKG_LOG) -> set[str]:
    """since 之後裝過、升級過、移除過的套件（dpkg.log）。系統自動更新改到的檔案靠這個認出來。"""
    out: set[str] = set()
    try:
        lines = path.read_text(errors="replace").splitlines()[-5000:]
    except OSError:
        return out
    for ln in lines:
        f = ln.split()
        col = _DPKG_ACTS.get(f[2]) if len(f) >= 4 else None
        if col is None or len(f) <= col:
            continue
        try:
            t = datetime.strptime(f"{f[0]} {f[1]}", "%Y-%m-%d %H:%M:%S").timestamp()
        except ValueError:
            continue
        if t >= since:
            out.add(f[col].split(":")[0])
    return out


def dpkg_owner(path: str) -> set[str]:
    """這個檔案是哪些套件裝的（dpkg -S）；不是套件的檔案就空的。"""
    rc, out = sh(["dpkg", "-S", path], timeout=10)
    if rc != 0:
        return set()
    pkgs = out.splitlines()[0].rsplit(": ", 1)[0] if out else ""
    return {x.strip().split(":")[0] for x in pkgs.split(",") if x.strip()}


def from_claude(pid: int, depth: int = 30) -> bool:
    """這個程式是不是 Claude 的工作階段開的（往上找父程式，有 claude 就算）。"""
    for _ in range(depth):
        if pid <= 1:
            return False
        try:
            if "claude" in Path(f"/proc/{pid}/cmdline").read_bytes().replace(b"\0", b" ").decode(errors="replace").lower():
                return True
            pid = int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])
        except (OSError, ValueError, IndexError):
            return False
    return False


def _parent(pid: int) -> int:
    return int(Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[1])


def ide_port(port: str, pid: int, homes: list[Path], parent=_parent, depth: int = 30) -> bool:
    """這個埠是不是 VS Code 裡的 Claude Code 擴充功能開的（給編輯器和 Claude 互通用，只開在本機）。
    Claude Code 會在使用者的 ~/.claude/ide/<埠號>.lock 記下是哪個程式開的：檔案要是真的檔案（不是連結）、
    擁有者是那個家目錄的人，而且裡面寫的程式就是在聽這個埠的程式或它的上層。對外的埠不會問到這裡。"""
    for h in homes:
        lock = h / ".claude" / "ide" / f"{port}.lock"
        try:
            if lock.is_symlink() or not lock.is_file() or lock.stat().st_uid != h.stat().st_uid:
                continue
            want = int(json.loads(lock.read_text("utf-8")).get("pid") or 0)
        except (OSError, ValueError, TypeError, AttributeError):
            continue
        cur = pid
        for _ in range(depth):
            if cur <= 1 or want <= 1:
                break
            if cur == want:
                return True
            try:
                cur = parent(cur)
            except (OSError, ValueError, IndexError):
                break
    return False


def same_as_git(path: Path) -> str | None:
    """這個檔案跟 git 最新版本一模一樣 → 版本號（表示是跟著 App 更新的）；不一樣就 None。
    git 用 nan 的身分跑、關掉 hooks 和 fsmonitor：不讓 repo 裡的設定拿到 root。"""
    git = ["runuser", "-u", "nan", "--", "git", "-c", "core.hooksPath=/dev/null", "-c", "core.fsmonitor=false", "-C", str(path.parent)]
    rc, _ = sh(git + ["diff", "--quiet", "HEAD", "--", path.name], timeout=15)
    if rc != 0:
        return None
    rc, out = sh(git + ["rev-parse", "--short", "HEAD"], timeout=15)
    return out.strip() or "?" if rc == 0 else None


def tripwire(since: float | None = None) -> dict:
    """被闖進來時會留下的痕跡（安全巡查比對前後兩次，有變就記一筆）：
    SSH 金鑰、能登入的帳號、sudo 設定、開著的埠、排程、自己裝的系統服務、App 容器裡被改的檔案。
    why：看得出是誰改的那幾項 → 原因（系統自動更新、跟著 App 更新、Claude 開的埠）。金鑰、帳號、容器不給原因，一律要人看。"""
    why: dict = {}
    since = since or time.time() - 600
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
    for ln in sh(["ss", "-Hlntup"])[1].splitlines():
        f = ln.split()
        if len(f) < 5:
            continue
        addr, _, port = f[4].rpartition(":")
        if not port.isdigit() or int(port) >= 32768:
            continue
        local = addr in ("127.0.0.1", "[::1]") or addr.startswith("127.")
        name = f"{f[0]} {port}{' 本機' if local else ''}"
        ports.add(name)
        pid = ln.split("pid=", 1)[1].split(",", 1)[0] if "pid=" in ln else ""
        if local and pid.isdigit() and from_claude(int(pid)):  # 只認只開在本機的；對外的埠一律要人看
            why[name] = "Claude 的工作階段開的"
        elif local and pid.isdigit() and ide_port(port, int(pid), homes):
            why[name] = "VS Code 裡的 Claude Code 開的（編輯器和 Claude 互通用）"
    out["ports"] = sorted(ports)
    cron = [Path("/etc/crontab")] + sorted(Path("/etc/cron.d").glob("*")) + sorted(Path("/var/spool/cron/crontabs").glob("*"))
    out["cron"] = {str(p): _sha(p) for p in cron if p.is_file()}
    units = sorted(p for p in Path("/etc/systemd/system").glob("*") if p.suffix in (".service", ".timer", ".path", ".socket") and p.is_file() and not p.is_symlink())
    units += sorted(p for h in homes for p in (h / ".config/systemd/user").glob("*") if p.suffix in (".service", ".timer") and p.is_file())
    out["units"] = {(p.name if p.parent == Path("/etc/systemd/system") else str(p)): _sha(p) for p in units}
    out["self"] = _sha(Path(__file__))  # 這支用 root 跑：被改就等於有人拿到 root
    ver = same_as_git(Path(__file__))
    if ver:
        why["self"] = f"跟著 App 更新（版本 {ver}）"
    recent = dpkg_recent(since - 120)
    if recent:  # 只在這 5 分鐘有裝更新時才查是哪個套件的檔案
        for what in ("sudo", "cron", "units"):
            for key in out[what]:
                path = key if key.startswith("/") else f"/etc/systemd/system/{key}"
                pkgs = dpkg_owner(path) & recent
                if pkgs:
                    why[key] = f"系統自動更新（{'、'.join(sorted(pkgs))}）"
    out["why"] = why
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
        data["tripwire"] = tripwire(prev.get("at"))
    except Exception as err:  # noqa: BLE001
        data["tripwire"] = {"error": str(err)[:200]}
    ag = prev.get("adguard") or {}
    fresh = time.time() - (ag.get("at") or 0) >= ADGUARD_EVERY - 60 or "--adguard" in sys.argv
    data["adguard"] = adguard() if fresh else ag
    if fresh or not FLOWS_OUT.exists():  # 跟 AdGuard 統計一起，每小時一次
        try:
            ftmp = FLOWS_OUT.with_suffix(".tmp")
            ftmp.write_text(json.dumps(flows(), ensure_ascii=False))
            os.chmod(ftmp, 0o644)
            ftmp.replace(FLOWS_OUT)
        except Exception:  # noqa: BLE001
            pass
    tmp = OUT.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False))
    os.chmod(tmp, 0o644)
    tmp.replace(OUT)
    return 0


if __name__ == "__main__":
    sys.exit(main())
