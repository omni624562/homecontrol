#!/usr/bin/env python3
"""把這台電腦的安全狀況送到家裡的資安中心。每 10 分鐘一次，用一般帳號跑，不需要 sudo，也不接受任何指令。

  python3 homesec.py show     只看會送什麼，不送
  python3 homesec.py install  裝起來（~/.homesec 和一行 crontab）
  python3 homesec.py remove   拿掉

會送：開了哪些埠、誰從哪裡 SSH 登入、可以登入的帳號、SSH 金鑰的指紋、會自己啟動的服務、容器名稱、很忙的程式名稱、有沒有更新。
不會送：檔案內容、檔名、打過的指令、密碼。
"""
import glob
import hashlib
import hmac
import json
import os
import re
import secrets
import ssl
import subprocess
import sys
import urllib.request

ID, SECRET, URLS = "@ID@", "@SECRET@", "@URL@".split()
HOME = os.path.expanduser("~/.homesec")
MARK = "# homesec"
MINER = re.compile(r"^(xmrig|xmr-stak|minerd|cpuminer|ccminer|t-rex|lolminer|nbminer|ethminer|phoenixminer|nanominer|teamredminer|srbminer|kdevtmpfsi|kinsing)", re.I)


def run(*cmd):
    try:
        r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=60, env={"XDG_RUNTIME_DIR": "/run/user/%d" % os.getuid(), **os.environ, "LC_ALL": "C", "PATH": "/usr/sbin:/usr/bin:/sbin:/bin"})
        return r.stdout.decode("utf-8", "replace") if r.returncode == 0 else None
    except Exception:
        return None


def read(path, tail=None):
    try:
        with open(path, "rb") as f:
            if tail:
                f.seek(max(0, os.path.getsize(path) - tail))
            return f.read().decode("utf-8", "replace")
    except OSError:
        return None


def ports():
    out = run("ss", "-Hltn")
    if out is None:
        return None
    got = set()
    for ln in out.splitlines():
        f = ln.split()
        addr, _, port = f[3].rpartition(":") if len(f) > 3 else ("", "", "")
        if port.isdigit() and not re.match(r"127\.|\[::1\]|\[::ffff:127\.", addr):
            got.add(int(port))
    return ["tcp %d" % p for p in sorted(got)]


def logins():
    text = read("/var/log/auth.log", 4000000)
    return None if text is None else sorted({"%s %s" % (u, ip) for u, ip in re.findall(r"sshd\[\d+\]: Accepted \S+ for (\S+) from (\S+) port", text)})


def users():
    text = read("/etc/passwd")
    return None if text is None else [f[0] for f in (ln.split(":") for ln in text.splitlines()) if len(f) > 6 and not re.search(r"(nologin|false|sync)$", f[6])]


def admins():
    text = read("/etc/group")
    if text is None:
        return None
    return sorted({"%s（%s）" % (u, f[0]) for f in (ln.split(":") for ln in text.splitlines()) if len(f) > 3 and f[0] in ("sudo", "docker", "wheel") for u in f[3].split(",") if u})


def keys():
    out = []
    for path in ("authorized_keys", "authorized_keys2"):
        path = os.path.expanduser("~/.ssh/" + path)
        if os.path.exists(path):
            got = run("ssh-keygen", "-lf", path)
            if got is None and (read(path) or "").strip():
                return None
            out += [" ".join(ln.split()[1:]) for ln in (got or "").splitlines()]
    return out


def auto():
    units = run("systemctl", "list-unit-files", "--state=enabled", "--no-legend", "--no-pager")
    if units is None:
        return None
    out = [ln.split()[0] for ln in units.splitlines() if ln.split() and not ln.split()[0].startswith("snap-")]
    out += ["cron:" + os.path.basename(p) for d in ("cron.d", "cron.hourly", "cron.daily", "cron.weekly") for p in glob.glob("/etc/%s/*" % d)]
    # 排程裡沒有 XDG_RUNTIME_DIR，run() 會補上：不然看不到自己帳號底下的服務
    mine = run("systemctl", "--user", "list-unit-files", "--state=enabled", "--no-legend", "--no-pager")
    out += ["user:" + ln.split()[0] for ln in (mine or "").splitlines() if ln.split()]
    for ln in (run("crontab", "-l") or "").splitlines():
        if ln.strip() and not ln.startswith("#") and MARK not in ln:
            out.append("crontab:" + hashlib.sha256(ln.encode()).hexdigest()[:12])  # 內容不送，只送指紋：有沒有多就夠了
    return sorted(set(out))


def procs():
    out = run("ps", "-eo", "user:20,pcpu,comm")
    if out is None:
        return None, None
    # ps 的 CPU 是「從啟動到現在的平均」：剛開始跑的也看得出來，一直很忙的不會漏
    rows = [ln.split(None, 2) for ln in out.splitlines()[1:]]
    rows = [r for r in rows if len(r) == 3]
    miners = {r[2] for r in rows if MINER.match(r[2])}
    for p in glob.glob("/proc/[0-9]*/cmdline"):
        if re.search(r"stratum\+(tcp|ssl)://", read(p) or ""):
            miners.add((read(os.path.dirname(p) + "/comm") or "?").strip())
    return sorted(miners), [[r[0], r[2], float(r[1])] for r in rows if float(r[1]) >= 50][:20]


def updates():
    out = run("apt", "list", "--upgradable")
    if out is None:
        return {}
    rows = [ln for ln in out.splitlines() if "/" in ln]
    return {"pending": len(rows), "security": sum("-security" in ln.split()[0] for ln in rows), "reboot": os.path.exists("/var/run/reboot-required")}


def collect():
    miners, busy = procs()
    dk = run("docker", "ps", "--format", "{{.Names}}")
    ver = re.search(r'PRETTY_NAME="?([^"\n]+)', read("/etc/os-release") or "")
    return {"ver": ver.group(1) if ver else "Linux", "kernel": os.uname().release, "ports": ports(), "logins": logins(), "users": users(), "admins": admins(), "keys": keys(), "auto": auto(),
            "containers": None if dk is None else dk.split(), "miners": miners, "busy": busy, "updates": updates()}


def sign(*parts):
    return hmac.new(SECRET.encode(), "|".join(parts).encode(), hashlib.sha256).hexdigest()


def post(url, data):
    # 家裡的憑證是自己做的，這裡不驗憑證：改用下面的 hello 確認對方知道密碼，密碼本身不會送出去
    ctx = ssl.create_default_context()
    ctx.check_hostname, ctx.verify_mode = False, ssl.CERT_NONE
    req = urllib.request.Request(url, data=json.dumps(data).encode(), headers={"Content-Type": "application/json"})
    with urllib.request.build_opener(urllib.request.ProxyHandler({}), urllib.request.HTTPSHandler(context=ctx)).open(req, timeout=20) as r:
        return json.loads(r.read())


def send():
    err = None
    for url in URLS:
        try:
            nonce = secrets.token_hex(16)
            h = post(url + "/api/agent/hello", {"id": ID, "nonce": nonce})
            if not hmac.compare_digest(str(h.get("proof")), sign("hello", nonce)):
                raise RuntimeError("對方不是家裡的資安中心，沒有送")
            body = json.dumps(collect(), ensure_ascii=False)
            post(url + "/api/agent/report", {"id": ID, "once": h["once"], "sig": sign("report", h["once"], body), "body": body})
            return
        except Exception as e:
            err = e
    raise SystemExit("沒送成：%s" % err)


def cron(add):
    old = subprocess.run(["crontab", "-l"], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL).stdout.decode()
    lines = [ln for ln in old.splitlines() if MARK not in ln]
    if add:
        lines.append("*/10 * * * * /usr/bin/python3 %s/agent.py send >/dev/null 2>&1 %s" % (HOME, MARK))
    if lines:
        subprocess.run(["crontab", "-"], input=("\n".join(lines) + "\n").encode(), check=True)
    elif old:
        subprocess.run(["crontab", "-r"], check=True)


def main(what):
    if what == "show":
        print(json.dumps(collect(), ensure_ascii=False, indent=1))
    elif what == "send":
        send()
    elif what == "install":
        os.makedirs(HOME, mode=0o700, exist_ok=True)
        text = read(os.path.abspath(__file__))
        fd = os.open(HOME + "/agent.py", os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as f:
            f.write(text)
        cron(True)
        send()
        print("裝好了，第一份已經送到資安中心。之後每 10 分鐘一次。")
    elif what == "remove":
        cron(False)
        if os.path.exists(HOME + "/agent.py"):
            os.remove(HOME + "/agent.py")
        print("拿掉了。")
    else:
        print(__doc__)


if __name__ == "__main__":
    main(sys.argv[1] if len(sys.argv) > 1 else "")
