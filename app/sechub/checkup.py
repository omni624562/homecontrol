"""健檢：電腦一加入就看，本來就開著的危險東西也要講（machines.py 只看「多出來的」）。

- 埠是從樹莓派真的連連看，別台連得到才算；電腦自己開著但防火牆擋住的不提
- 看的是現在的樣子：弄好就自己消失。家人說「我要用」的收起來
- 指令是寫死的，不放電腦送來的文字：被控制的電腦也不能讓人貼上奇怪的指令
"""
from __future__ import annotations

import re
import socket
from concurrent.futures import ThreadPoolExecutor
from typing import Any

# Windows 本來就會開、關不掉也不用關的；445、139 另外講
NORMAL = {"windows": {135, 139, 445, 2179, 5040, 5357, 7680, 47001}, "linux": {22}}
ALIVE = (135, 445, 22)  # 一定會回的：分得出「關掉了」和「電腦睡著了」
REMOTE = re.compile(r"(TeamViewer|AnyDesk|RustDesk|ScreenConnect|UltraViewer|Splashtop|LogMeIn|ToDesk|Sunlogin|SunloginClient|Chrome Remote Desktop|chromoting)", re.I)
DB = {1433: "SQL Server", 3306: "MySQL", 5432: "PostgreSQL", 6379: "Redis", 9200: "Elasticsearch", 27017: "MongoDB"}
VNC = set(range(5900, 5910))


def ports(facts: dict[str, Any]) -> set[int]:
    out = set()
    for p in facts.get("ports") or []:
        m = re.fullmatch(r"tcp (\d{1,5})", p) if isinstance(p, str) else None
        if m and 0 < int(m.group(1)) < 65536:
            out.add(int(m.group(1)))
    return out


def probe(ip: str, want: set[int], timeout: float = 1.5) -> dict[int, bool] | None:
    """從樹莓派連連看 → {埠: 連得到嗎}。整台都沒回應就 None（可能睡著了，不能當成關掉了）。"""
    def one(p: int) -> tuple[int, bool | None]:
        try:
            with socket.create_connection((ip, p), timeout=timeout):
                return p, True
        except ConnectionRefusedError:
            return p, False
        except OSError:
            return p, None
    todo = sorted(want)[:40] + [p for p in ALIVE if p not in want]
    with ThreadPoolExecutor(10) as ex:
        got = dict(ex.map(one, todo))
    if all(v is None for v in got.values()):
        return None
    return {p: bool(got[p]) for p in got if p in want}


def _item(i: str, level: str, title: str, why: str, how: str, cmd: str | None = None) -> dict[str, Any]:
    return {"id": i, "level": level, "title": title, "why": why, "how": how, "cmd": cmd}


def look(os: str, f: dict[str, Any], reach: dict[int, bool] | None) -> list[dict[str, Any]]:
    """現在有哪些可以改的。reach：從樹莓派連的結果；還沒連過就照電腦自己說的。"""
    win = os == "windows"
    up = {p for p in ports(f) if reach is None or reach.get(p)}
    out = []
    if win and up & {5985, 5986}:
        out.append(_item("winrm", "mid", "遠端管理（WinRM）開著", "知道密碼的人，可以從家裡別台裝置對這台下指令。一般人用不到，有些公司軟體或開發工具會打開它。",
                         "用系統管理員打開 PowerShell，貼上這行：", "Stop-Service WinRM; Set-Service WinRM -StartupType Disabled"))
    if win and f.get("rdp") is True and (reach is None or reach.get(3389) or 3389 not in ports(f)):
        out.append(_item("rdp", "mid", "遠端桌面開著", "知道密碼的人，可以從別台看到並操作這台的畫面。勒索軟體很常從這裡進來。", "設定 → 系統 → 遠端桌面 → 關掉。"))
    if up & VNC:
        out.append(_item("vnc", "mid", "遠端畫面（VNC）開著，家裡誰都連得到", "VNC 的密碼最多只看 8 個字，而且很多沒有加密。",
                         "沒在用就關掉。要用的話，把它改成只給自己連（TigerVNC 加上 -localhost yes），再從你的電腦用 SSH 接過去：", None if win else "ssh -L 5901:localhost:5901 帳號@這台的IP"))
    if 23 in up:
        out.append(_item("telnet", "mid", "Telnet 開著", "帳號密碼是明文傳的，同一個網路上的人看得到。", "關掉它，改用 SSH。"))
    if 21 in up:
        out.append(_item("ftp", "mid", "FTP 開著", "帳號密碼是明文傳的，同一個網路上的人看得到。", "關掉它，改用 SFTP 或網路芳鄰。"))
    if 2375 in up:
        out.append(_item("docker", "high", "Docker 的遠端控制開著，不用密碼", "連得到的人等於有這台的最高權限。", "關掉 Docker 的 tcp://…:2375 設定（Docker Desktop：Settings → General）。"))
    db = sorted(up & DB.keys())
    if db:
        out.append(_item("db", "mid", f"資料庫開給全家（{'、'.join(DB[p] for p in db)}）", "資料庫通常只有這台自己的程式要用，不需要讓別台連。", "把它的設定改成只聽 127.0.0.1。"))
    auto = [x for x in f.get("auto") or [] if isinstance(x, str)]
    tools = list(dict.fromkeys(m.group(1) for m in map(REMOTE.search, auto) if m))
    if tools:
        out.append(_item("remote", "mid", f"遠端控制軟體會自己啟動（{'、'.join(tools[:3])}）", "帳號被偷的話，外面的人可以直接操作這台，路由器也擋不到。詐騙也常叫人裝這種軟體。",
                         "沒在用就移除：設定 → 應用程式 → 已安裝的應用程式。偶爾才用的話，關掉「開機時啟動」，並打開兩步驟驗證。" if win else "沒在用就移除。偶爾才用的話，關掉自動啟動，並打開兩步驟驗證。"))
    users = {x for x in f.get("users") or [] if isinstance(x, str)}
    if win:
        boss = [n for n in (x.rsplit("\\", 1)[-1] for x in f.get("admins") or [] if isinstance(x, str)) if n in users]
        if len(boss) > 1:
            out.append(_item("admins", "low", f"有 {len(boss)} 個管理員帳號（{'、'.join(boss[:4])}）", "管理員點到壞東西，整台都會中；一般帳號的影響小很多。",
                             "不用裝程式的人改成一般帳號：設定 → 帳戶 → 其他使用者 → 變更帳戶類型。至少留一個管理員。"))
        if up & {139, 445}:
            out.append(_item("smb", "low", "檔案分享（網路芳鄰）開著", "家裡有一台中毒，常會從這裡傳過來。有在分享資料夾或印表機就留著。",
                             "沒在用的話：設定 → 網路和網際網路 → 進階網路設定 → 進階共用設定 → 關掉「檔案及印表機共用」。"))
    else:
        people = sorted(users - {"root"})
        if len(people) > 1:
            out.append(_item("users", "low", f"有 {len(people)} 個帳號可以登入（{'、'.join(people[:4])}）", "不用的帳號就是多一扇門。", "已經沒在用的，不要刪，先鎖起來（把「帳號」換成那個名字）：", "sudo usermod -L -s /usr/sbin/nologin 帳號"))
        only = sorted({x.split("（")[0] for x in f.get("admins") or [] if isinstance(x, str) and "（docker）" in x} - {x.split("（")[0] for x in f.get("admins") or [] if isinstance(x, str) and "（sudo）" in x})
        if only:
            out.append(_item("dockergrp", "low", f"{'、'.join(only[:4])} 可以用 Docker", "能用 Docker 就等於有最高權限，不用輸入密碼。", "不需要的話拿掉（把「帳號」換成那個名字）：", "sudo gpasswd -d 帳號 docker"))
    known = NORMAL.get(os, set()) | VNC | DB.keys() | {21, 23, 2375, 3389, 5985, 5986}
    rest = sorted(up - known)
    if rest:
        out.append(_item("other", "low", f"還有 {len(rest)} 個服務家裡誰都連得到（{'、'.join(map(str, rest[:8]))}{'…' if len(rest) > 8 else ''}）", "可能是你自己架的，也可能是忘了關的。沒有密碼的服務，家裡任何一台中毒的裝置都能用它。",
                         "知道是什麼、還在用，就按「我要用」。不知道的話，查一下是哪個程式開的：",
                         "Get-NetTCPConnection -State Listen | Select-Object LocalPort, @{n='程式';e={(Get-Process -Id $_.OwningProcess).Name}} | Sort-Object LocalPort" if win else "sudo ss -ltnp"))
    order = {"high": 0, "mid": 1, "low": 2}
    return sorted(out, key=lambda x: order[x["level"]])
