"""網頁伺服器：手機上的網頁 App 和它用的 API。

GET  /api/state             目前全部的狀態
GET  /api/events            狀態一有變動就推送（Server-Sent Events）
POST /api/plugs/{id}/power  {"on": true/false}
PATCH /api/plugs/{id}       {"name", "room", "keep_on", "night", "max_on_s"}
POST /api/off               {"room", "standby_only"} 關閉並記住，可以 /api/restore 復原
POST /api/on                {"room"} 打開整個房間，可以 /api/restore 復原
POST /api/restore
POST /api/rooms             {"name"}；PATCH/DELETE /api/rooms/{id}
POST /api/order             {"plugs": [...], "rooms": [...], "scenes": [...]}
POST /api/plugs/{id}/timer  {"seconds": 90}（或 {"minutes": 10}）打開、多久後自動關閉；DELETE 取消
POST /api/scenes            {"name", "icon", "actions", "others"}；PUT/DELETE /api/scenes/{id}
POST /api/scenes/{id}/run   執行情境（可以 /api/restore 復原）
POST /api/schedules         新增排程；PUT/DELETE /api/schedules/{id}
PUT  /api/settings
PUT  /api/away              離家模式 {"enabled", "start", "end", "plugs", "auto_on", "auto_h", "auto_off"}
GET/PUT /api/floorplan      訊號地圖（房間、裝置位置、Wi-Fi 基地台）；POST/GET/DELETE /api/floorplan/image 底圖
GET/PUT /api/sensing        Wi-Fi 感測（實驗）：訊號擾動、各房間動靜；{"enabled": false} 停止記錄
GET /api/sensing/replay     動靜回放：最近 24 小時每 5 分鐘一格
GET /api/sensing/week       一週動靜：每間房「星期幾 × 幾點」有動靜的比例
GET /api/net/events         斷線紀錄：外網、基地台卡住、Wi-Fi、插座、停電恢復
GET /api/net/plug-health    插座連線健檢：斷幾次、訊號、建議
GET/POST /api/cameras       網路攝影機（認人）；PUT/DELETE /api/cameras/{id}（room、enabled、alert、帳密）；GET …/{id}/snapshot.jpg 現在的畫面；POST …/{id}/segment 點一下就框；GET …/{id}/clip.mp4?t= 錄影片段；GET/PUT /api/recorder 錄影機；GET/PUT /api/vision GPU 辨識
GET /api/faces              認臉：認得的人、動作、登記（POST/DELETE /api/faces/enroll；用相片 POST /api/faces/photos）、紀錄；PUT /api/faces/actions、PUT/DELETE /api/faces/{id}
PUT /api/cameras/access     誰可以看攝影機；POST …/access/send-code 驗證碼送到手機、POST …/access/claim 開通這台
GET /api/report/monthly     每月報告預覽（上個月）
GET/PUT /api/motion-rules   動靜自動化：{"rules": [{"room","plug","start","end","off_min","need_home","enabled"}]}
GET /api/locate/{id}         人在哪個房間（實驗）：每個房間教了幾筆、現在的判斷；POST …/train {"room", "seconds"?} 教幾分鐘（預設 5）、DELETE …/train 停止、DELETE /api/locate/{id}?room= 清掉
GET  /api/energy             用電（插座自己記錄的開機時間 × 瓦數）
GET  /api/plugs/{id}/usage  插座自己記錄的使用時間；POST /api/plugs/{id}/reboot 重新啟動
PUT/DELETE /api/kasa-rules  直接修改／刪除插座裡 Kasa App 設的排程
POST /api/kasa-rules/adopt  Kasa App 設的排程改由家庭中控管理
PUT/DELETE /api/kasa-away   Kasa App 設的離家模式：啟用／停用、刪除
POST /api/cloud/unbind      斷開所有插座的 TP-Link 雲端（要帶 {"confirm": "斷開"}）
POST /api/discover          立刻重新找插座
PUT  /api/matter            Google Home 串接外掛回報配對狀態（只接受樹莓派本機）
GET  /api/matter/qr.svg     配對用的 QR code
GET  /api/auth              這台裝置配對了沒；POST /api/auth/pair {"code","name"} 配對（拿到 cookie）
POST /api/auth/key {"pub"} 在家登記裝置金鑰；POST /api/auth/proof/challenge、/api/auth/proof {"sig"} 用它換短期通行證（外面來的連線要有）
POST /api/guard/lookup/{ip} 查來源的公開登記資料（RDAP：國家、單位、檢舉信箱）
GET  /api/guard             外面的連線紀錄、封鎖中的來源；DELETE /api/guard/bans/{ip} 解除封鎖
POST /api/auth/logout       登出這台（下次從外面連要重按指紋；配對留著）
POST /api/auth/send-code    配對碼送到手機通知；POST /api/auth/code 已配對的裝置產生配對碼
GET/PATCH/DELETE /api/auth/devices[/{id}]  已配對的裝置（PATCH {"name"} 改名、{"remote"} 在外面也能用、{"from"} 跟家裡 IP 那一筆合成同一台）
GET /api/devices           裝置（同一台的各種身分合成一列）；PATCH /api/devices/{id} {"name","remote","view","auto","merge","split"}；
                           DELETE /api/devices/{id} 移除；POST …/{id}/allow 讓它在外面新增通行金鑰；DELETE …/{id}/key 移除它的通行金鑰
POST /api/auth/invite {"base","name","remote","view"} 加一台裝置的 QR code
GET/PUT /api/remote        在外面用：網址、轉送、總開關 {"on"}
GET/PUT /api/passkeys      通行金鑰（從外面連一律要按指紋）：{"minutes"}；POST …/register/options、…/register {"credential","name"} 登記；
                           DELETE /api/passkeys/{id} 移除；POST …/reverify 全部重驗；POST …/allow/{裝置} 讓那台 10 分鐘內從外面新增；
                           POST …/push-code 把驗證碼推播回這台、…/push-code/verify {"code"} 對了就能新增
GET/POST/DELETE /api/push  這台裝置的網頁推播訂閱（POST {"subscription"}）；PUT {"cats"} 要收哪幾類通知；POST /api/push/test；GET /api/push/devices；GET /sw.js 推播用的 service worker
POST …/auth/options、…/auth {"credential"} 驗證
GET  /api/tls               HTTPS 狀態；GET /api/tls/ca.crt 下載根憑證（不用配對）
GET  /api/health            健康檢查（不用配對）：{"ok", "version"}；主程式卡住回 503
GET  /api/netwatch          網路監測（健康、設定被改、外網品質、AdGuard）；POST /api/netwatch/check 重新檢查、
                            POST /api/netwatch/accept {"id"} 這是我改的、POST /api/netwatch/reboot {"who": "jetson"} 重新開機、GET/POST /api/todo/snooze 首頁鈴鐺先不用提醒、POST /api/netwatch/speedtest 現在測速
GET  /api/trap              陷阱（外面直接敲 IP 的進假網站）：同一夥、試的帳密、病毒位址、假密碼被用；GET /api/trap/report/{ip} 檢舉信草稿
GET  /api/recon             慢慢偵察：外面來源一年的精簡紀錄裡看得到的樣子
GET  /api/evidence?ip=&from=&to=  證據：外面每一筆連線（永久存在 evidence.db）；ip 可用 1.2.3.*，日期 YYYY-MM-DD（台灣時間）；/api/evidence.csv 下載
GET  /api/dnsflow           裝置足跡：每台裝置往外連到哪裡（AdGuard 查詢紀錄；隱私標籤、連線關係圖）
GET  /api/guard/map?days=   敲門的來源在世界地圖上的位置（離線 IP 位置資料庫）
GET  /api/secwatch          安全巡查（試用中）；POST /api/secwatch/notify {"kind","on"} 某一項發不發通知、POST /api/secwatch/expect {"what":"port"/"self","value","why","minutes"} 預告樹莓派上等一下的變動（只收本機；只能是本機的埠或檢查程式更新）、POST /api/secwatch/nas {"url","user","password"} 加一台 NAS 讀 DSM 版本（{"url","remove":true} 拿掉）、POST /api/secwatch/mark {"t","title","v"} 標一筆是真的（real）還是誤報（false）、null 取消；POST /api/secwatch/ai {"on"} 每筆新紀錄請 Claude 看（只給意見）、POST /api/secwatch/run {"what": scan/cve} 現在掃；GET /api/secwatch/notes 攻擊者筆記、POST /api/secwatch/notes/run 現在更新、POST /api/secwatch/notes/state {"id","state":on/off} 開關建議的規則和假頁面
POST /api/backup            立刻備份 data/

除了 /api/auth*、/api/health、/api/tls/ca.crt，所有 /api/ 都要先配對（樹莓派本機除外）。
GET  /matterbridge          拿通行證，轉到 Matterbridge 管理頁（:8283）
"""

from __future__ import annotations

import asyncio
import contextlib
import io
import json
import logging
import math
import os
import re
import secrets
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import asynccontextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import segno
import uvicorn
from fastapi import Body, FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.middleware.gzip import GZipMiddleware

from . import sun as sunpos
from . import guard as guardmod
from . import honeypot as honeypotmod
from . import recon as reconmod
from . import evidence as evidencemod
from . import attacknotes as notesmod
from . import stuck as stuck_mod
from . import auth as authmod
from . import devices as devmod
from .codes import OneTimeCodes
from . import devkey as devkeymod
from . import passkey as passkeymod
from . import push as pushmod
from .todosnooze import TodoSnooze
from . import camera as camera_mod
from . import vision as vision_mod
from . import segment as segment_mod
from . import tls as tlsmod
from . import remote as remotemod
from . import routerfw as routerfwmod
from . import secbridge as secbridgemod
from .locate import MIN_SAMPLES as LOCATE_MIN, TRAIN_CHOICES as LOCATE_CHOICES, TRAIN_S as LOCATE_TRAIN_S
from .assistant import MODELS as ASSISTANT_MODELS, Assistant
from .claude_vision import FEATURES as CV_FEATURES, ClaudeVision
from .ideas import Ideas
from .patrol import Patrol
from .hub import APP_VERSION, SOURCE, Hub, Locked, arrive_rule
from .summary import build_summary
from .notify import LineError, Notifier
from .store import ICONS, Store, _hms

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")

DATA_DIR = Path(os.environ.get("PLUGHUB_DATA", "/data"))
STATIC = Path(__file__).parent / "static"

store = Store(DATA_DIR)
hub = Hub(store, Notifier(store.dir / "secrets.json"))
assistant = Assistant(hub)
hub.assistant = assistant
hub.claude = ClaudeVision(hub)  # Claude 看影像（預設關）
hub.patrol = Patrol(hub)  # Claude 巡家（預設關）
hub.ideas = Ideas(hub)  # Claude 從習慣建議自動化（有金鑰才做）
hub.assistant = assistant
auth = authmod.Auth(DATA_DIR)
passkeys = passkeymod.Passkeys(DATA_DIR)  # 從外面連一律要按指紋
proofs = devkeymod.Proofs()  # 裝置金鑰：外面來的連線要有用它簽出來的短期通行證
todo_snooze = TodoSnooze(DATA_DIR)  # 首頁鈴鐺「先不用提醒」
push = pushmod.Push(DATA_DIR)  # 網頁推播：把驗證碼送回同一台裝置
_LOGGER = logging.getLogger(__name__)


HTTPS_PORT = int(os.environ.get("PLUGHUB_HTTPS_PORT", "8443"))  # 0 = 不開 HTTPS
_LOOP: asyncio.AbstractEventLoop | None = None  # 主迴圈（有些端點在別的執行緒跑，要排工作回來用）
_guard_tasks: set[Any] = set()


async def _guard_judge(title: str, text: str) -> None:
    """先請 Claude 看一下紀錄，把它的判斷接在通知後面；問不到就照原樣送（通知不能因為它而不見）。"""
    note = ""
    try:
        await asyncio.sleep(3)  # 等一下「查來源」的結果，一起給它看
        note, _usd = await asyncio.wait_for(guardmod.judge(hub.assistant, guard.log, guard.info), 35)
        guard.ai_last = {"t": round(time.time()), "text": note}
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("Claude 判讀連線紀錄失敗：%s", err)
        guard.ai_last = {"t": round(time.time()), "error": str(err)[:200] or type(err).__name__}
    guard.save(force=True)
    hub.notifier.sec(title, text + (f"\nClaude 判讀：{note}" if note else ""))


def _guard_notify(title: str, text: str) -> None:
    if guard.ai and hub.assistant.configured and _LOOP and not _LOOP.is_closed():
        fut = asyncio.run_coroutine_threadsafe(_guard_judge(title, text), _LOOP)
        _guard_tasks.add(fut)
        fut.add_done_callback(_guard_tasks.discard)
        return
    hub.notifier.sec(title, text)


async def _guard_lookup(ip: str) -> dict[str, Any]:
    info = await asyncio.to_thread(guardmod.lookup, ip)
    guard.set_info(ip, info)
    return info


def _guard_want(ip: str) -> None:
    """有來源被封：在背景查它是哪裡來的（查不到就算了）。"""
    if _LOOP and not _LOOP.is_closed():
        fut = asyncio.run_coroutine_threadsafe(_guard_lookup(ip), _LOOP)
        _guard_tasks.add(fut)
        fut.add_done_callback(lambda f: (_guard_tasks.discard(f), f.exception()))


_slow = 0  # 正在被拖慢的回應有幾個（有上限：不能讓拖慢這件事反過來拖垮自己）
SLOW_MAX = 40


async def _guard_slow(ip: str) -> None:
    global _slow  # noqa: PLW0603
    secs = guard.delay(ip)
    if secs and _slow < SLOW_MAX:
        _slow += 1
        try:
            await asyncio.sleep(secs)
        finally:
            _slow -= 1


guard = guardmod.Guard(DATA_DIR, _guard_notify)  # 外面來的：紀錄、試太多次就暫時封鎖
guard.want = _guard_want
remote = remotemod.Remote(hub, auth, HTTPS_PORT, tlsmod.local_ips)  # 在外面用（不用 VPN）
_sni = tlsmod.SniSwitch()
trap = honeypotmod.Trap(DATA_DIR)  # 外面直接敲 IP 的：送進假網站、記下他們做什麼
trap.on_visit = guard.note
recon = reconmod.Recon(DATA_DIR)  # 每個外面來源留一年的精簡紀錄：看有沒有人慢慢偵察
evidence = evidencemod.Evidence(DATA_DIR)  # 外面每一筆連線永久存成證據（可以依 IP、日期查，匯出 CSV）
# 攻擊情報、路由器的封鎖清單在「資安中心」（另一個容器，sechub/）；這裡只代轉給舊的安全頁
sec = secbridgemod.SecLink(Path(os.environ.get("PLUGHUB_BRIDGE") or DATA_DIR / "bridge"), os.environ.get("PLUGHUB_SEC", "http://127.0.0.1:8101"))
notes = notesmod.AttackNotes(DATA_DIR, hub.assistant)  # 攻擊者筆記：每週請 Claude 把外面來的分成攻擊行動、接著上週的更新
if not evidence.status()["n"]:  # 第一次：手上已經有的紀錄先放進去
    for _e in guard.log:
        if _e["kind"] not in reconmod.TRAP_KINDS:
            evidence.add(_e["ip"], _e["kind"], _e.get("path"), _e.get("device"), t=_e["t"], extra={"n": _e["n"]} if _e.get("n", 1) > 1 else None)
    for _e in trap.events:
        evidence.trap(_e, (trap.groups.get(_e.get("fp") or "") or {}).get("ua"))


def _on_guard_event(ip: str, kind: str, path: str | None, device: str | None) -> None:
    recon.see(ip, kind, path, device)
    if kind not in reconmod.TRAP_KINDS:  # 陷阱的那幾種由 trap.on_record 存（細節比較多）
        evidence.add(ip, kind, path, device)
        if kind != "login":
            _learned(ip, None, path, f" {guardmod.KIND_TEXT.get(kind, kind)}")


def _learned(ip: str, fp: str | None, path: str | None, what: str) -> None:
    """外面來的一筆有沒有符合攻擊者筆記裡家人開過的規則 → 安全巡查記一筆（同一條規則、同一個 IP 一天一筆）。"""
    if not remotemod.is_outside(ip) or ip in guard.mine:
        return
    org = (guard.info.get(ip) or {}).get("org")
    for r in notes.check(ip, fp, path, org):
        hub.secwatch.add("rule", f"rule-{r['id']}-{ip}-{time.strftime('%Y%m%d')}", f"符合學到的規則：{notesmod.RULE_TYPES[r['type']]} {r['value'][:40]}",
                         f"{ip}{f'（{org}）' if org else ''}{what}{f' {path[:80]}' if path else ''}。為什麼盯它：{r['why']}", src=ip)


def _trap_record(e: dict[str, Any], ua: str | None) -> None:
    evidence.trap(e, ua)
    _learned(e["ip"], e.get("fp"), e.get("path"), " 在 App 的誘餌裡叫了")


guard.on_event = _on_guard_event
trap.on_record = _trap_record
trap.extra_page = notes.bait
if not recon.hits:  # 第一次：陷阱裡已經有的紀錄也拿來找跳板輪換
    recon.hits = [[e["t"], e["ip"], e["fp"]] for e in trap.events if e.get("fp")][-reconmod.HITS_MAX :]
hub.secwatch.ai_home = lambda: _public_names() | {e.get("to") or "" for e in trap.events}  # 送給 Claude 前遮掉家裡的對外 IP、網址
hub.secwatch.tor_fn = recon  # 每天更新一次 Tor 出口清單
hub.secwatch.recon_fn = lambda: _recon_signals()  # 每小時看一次，有樣子就記到安全巡查

def _ai_context(ips: list[str]) -> list[dict[str, Any]]:
    """安全巡查請 Claude 看紀錄時的前後文：這幾個外面的 IP 以前在這裡做過什麼（只給整理過的數字和網址，送出前 secwatch 還會遮家裡的東西）。"""
    from collections import Counter  # noqa: PLC0415

    groups = _recon_signals()
    out = []
    for ip in ips:
        rows = evidence.query(ip=ip, limit=2000)
        info = guard.info.get(ip) or {}
        d: dict[str, Any] = {"ip": ip, "network": info.get("org") or info.get("name"), "country": info.get("country"), "type": guardmod.source_tag(info) if info else None}
        if rows:
            days = {time.strftime("%m/%d", time.localtime(r["t"])) for r in rows}
            d.update(first=time.strftime("%Y/%m/%d", time.localtime(rows[-1]["t"])), last=time.strftime("%Y/%m/%d", time.localtime(rows[0]["t"])),
                     visits=len(rows), days=len(days), what=dict(Counter(guardmod.KIND_TEXT.get(r["kind"], r["kind"]) for r in rows).most_common(5)),
                     paths=[p for p, _ in Counter((r.get("path") or "")[:60] for r in rows if r.get("path")).most_common(6)],
                     tool=next((r["ua"][:80] for r in rows if r.get("ua")), None))
        if guard.blocked(ip):
            d["blocked_now"] = True
        camps = notes.match({r["fp"] for r in rows if r.get("fp")}, {info["org"]} if info.get("org") else set(), {r["path"] for r in rows if r.get("path")})
        if camps:
            d["known_campaigns"] = [{k: c.get(k) for k in ("name", "what", "targets", "affects_home", "status")} for c in camps]
        g = next((g for g in groups if ip in g["ips"] or (info.get("org") and g["org"] == info.get("org"))), None)
        if g:
            d["slow_scouting_group"] = {"signals": [reconmod.SIGNAL_TEXT.get(x, x) for x in g["signals"]], "ips": g["nips"], "days": g["days"], "weeks": g["weeks"]}
        out.append({k: v for k, v in d.items() if v not in (None, [], {})})
    return out


hub.secwatch.ai_context = _ai_context


def _home_models() -> list[str]:
    """家裡有的裝置型號和版本（給攻擊者筆記判斷會不會中；不送 IP、名稱）。"""
    sw = hub.secwatch.s
    out = [f"{x['what']} {x.get('ver') or ''}".strip() for x in (sw.get("versions") or {}).get("items") or [] if x.get("what")]
    out += [f"Synology {n.get('model') or 'NAS'} DSM {n['version']}" for n in sw.get("nas") or [] if n.get("version")]
    out += sorted({c["model"] for c in (sw.get("cve") or {}).get("items") or [] if c.get("model")})
    return out + ["Raspberry Pi 5（Debian 12）上的家庭中控 App（自己寫的 FastAPI）", "攝影機（只在家裡網路、被擋上網）"]


async def _notes_run() -> None:
    """更新攻擊者筆記；新出現、對準家裡的行動記到安全巡查。"""
    rows = [r for r in evidence.query(since=time.time() - notesmod.EVERY, limit=5000)
            if r["kind"] != "login" and remotemod.is_outside(r["ip"]) and r["ip"] not in guard.mine]
    groups = notesmod.summarize(rows, guard.info.get, guardmod.source_tag)
    from . import secai  # noqa: PLC0415

    home, names = set(hub.secwatch.ai_home() if hub.secwatch.ai_home else _public_names()), hub.secwatch._ai_names()  # 家裡的網址和對外 IP（陷阱記到的 to）
    home |= {r["host"] for r in rows if r.get("host")}  # 對方敲的位址＝家裡的對外 IP 或網址
    try:
        alerts = await notes.run(groups, _home_models(), lambda t: secai.redact(t, home, names))
    except Exception as err:  # noqa: BLE001
        _LOGGER.info("更新攻擊者筆記失敗：%s", err)
        return
    for c in alerts:
        hub.secwatch.add("campaign", f"camp-{c['id']}-{time.strftime('%Y%m%d')}", f"攻擊行動對準家裡：{c['name']}",
                         "。".join(x for x in (c["what"], c["affects_why"], c["advice"]) if x))


hub.secwatch.notes = notes
notes.taken = lambda p: honeypotmod.page_for("GET", p) != "slow" or p in reconmod.TRIP_PATHS or p.startswith(("/api/", "/assets/")) or _real_api(p)
hub.secwatch.notes_fn = _notes_run
trap.on_find = lambda kind, key, title, text, ip=None: hub.secwatch.add("trap", f"{kind}:{key}", title, text, src=ip if ip and remotemod.is_outside(ip) else None)
_FALSE_URL = re.compile(r"^(\S+) 叫我們去下載 (\S+?)（沒有去連")


def _false_url_text(detail: str) -> str | None:
    """誤記成病毒位址的那幾筆：把「叫我們去下載」改寫成實際發生的事。"""
    m = _FALSE_URL.match(detail)
    if not m:
        return None
    ip, u = m.groups()
    if honeypotmod._url_host(u) in {(e.get("to") or "").lower() for e in trap.events}:  # 對方連的就是這個位址 = 家裡自己的
        return f"{ip} 連進來時帶著家裡自己的位址 {u}（瀏覽器說「我從這一頁來」），當時誤記成病毒位址。沒有人叫我們下載東西。"
    return f"{ip} 是掃描程式，它在自我介紹裡附了自己的說明網頁 {u}，當時誤記成病毒位址。沒有人叫我們下載東西。"


# 以前誤記的病毒位址：安全巡查那幾筆標成誤報、內容改寫（每次啟動都看一次，舊說法的也改）
hub.secwatch.mark_false("trap", trap.false_urls, _false_url_text)


_public_assets_cache: dict[str, set[str] | None] = {}


def _public_assets() -> set[str] | None:
    """登入前就要的畫面檔（登入頁那一份和它直接用到的）：從 Vite 的 manifest 算。其他頁面的程式要登入後才給。
    沒有 manifest（沒經過 Docker 編譯）就回 None，不擋。"""
    if "v" in _public_assets_cache:
        return _public_assets_cache["v"]
    out: set[str] | None = None
    try:
        man = json.loads((WEB / ".vite" / "manifest.json").read_text("utf-8"))
        out = set()
        todo = [k for k, v in man.items() if v.get("isEntry")]
        seen: set[str] = set()
        while todo:
            k = todo.pop()
            if k in seen or k not in man:
                continue
            seen.add(k)
            c = man[k]
            for f in [c.get("file")] + (c.get("css") or []) + (c.get("assets") or []):
                if f:
                    out.add("/" + f)
            todo += c.get("imports") or []
    except (OSError, ValueError, AttributeError) as err:
        _LOGGER.info("沒有畫面的 manifest，外面還沒登入也給全部畫面檔：%s", err)
        out = None
    _public_assets_cache["v"] = out
    return out


def _outside_in(request: Request) -> bool:
    """外面來的這個瀏覽器已經完整過關（通行證、在外面能用、裝置金鑰、最近按過指紋）。"""
    device = auth.check(_token(request))
    if not device or not remote.cfg["on"] or not device.get("remote"):
        return False
    if device.get("dk") and not proofs.ok(request.cookies.get(devkeymod.COOKIE), device):
        return False
    return passkeys.fresh(device)


_api_res: list[Any] = []


def _real_api(path: str) -> bool:
    """這個網址是不是 App 真的有的 API（不公開的那些）。"""
    if not _api_res:
        _api_res.extend(r.path_regex for r in app.routes if getattr(r, "path", "").startswith("/api/") and getattr(r, "path_regex", None) and r.path not in OPEN_PATHS)
    return any(rx.match(path) for rx in _api_res)


def _tripped(request: Request) -> Response:
    """碰了絆線（只寫在登入頁程式碼裡、從來沒人用的假位址）：一定是在研究這個網站的人。回得像真的一樣（要登入），讓他繼續試。"""
    ip = request.client.host if request.client else "?"
    path = request.url.path
    out = remotemod.is_outside(ip)
    device = auth.check(_token(request))
    where = None
    if out:
        guard.fail(ip, "trip", device["name"] if device else None, path)
        recon.flag(ip, "trip")
        who = f"外面的 {ip}" + (f"（拿著「{device['name']}」的通行證）" if device else "")
    else:
        who = f"家裡的 {hub.secwatch._dev_name(ip)}（{ip}）"
        where = hub.secwatch.where(ip)
    hub.secwatch.add("tripwire", f"trip-{ip}-{time.strftime('%Y%m%d')}", "有人碰了絆線",
                     f"{who} 叫了 {path}。這個位址只寫在登入頁的程式碼裡、從來沒有東西在用；會來叫的是在研究這個網站的人"
                     + ("" if out else "。是家裡的裝置：它可能被入侵了，或有人在家裡的網路上"), where=where, src=ip if out else None)
    return JSONResponse({"detail": "Unauthorized"}, status_code=401)


def _public_names() -> set[str]:
    """家裡網址（外面的家人用這個連）；不知道就是空的，那就不設陷阱。"""
    host = remote.sync_host()
    return ({host.lower()} if host else set()) | set(_sni.names)


def _tls_names() -> list[str]:
    """憑證除了家裡的 IP 和名稱，也包含從外面連的網址（路由器的 DDNS 名稱）。"""
    host = remote.sync_host()
    return [host] if host else []


class _QuietServer(uvicorn.Server):
    """同一個程式裡多開一個 HTTPS 埠：訊號（Ctrl+C、Docker 停止）交給主要的那個處理。"""

    def capture_signals(self):  # type: ignore[override]
        return contextlib.nullcontext()


async def _https(app_: FastAPI) -> tuple[uvicorn.Server, asyncio.Task] | None:
    """開 HTTPS（8443）：憑證不在、快到期、IP 變了就先重簽。失敗只記一行，不影響原本的 HTTP。"""
    try:
        p = await asyncio.to_thread(tlsmod.ensure, DATA_DIR, names=_tls_names())
        cfg = uvicorn.Config(app_, host="0.0.0.0", port=HTTPS_PORT, ssl_keyfile=str(p["key"]), ssl_certfile=str(p["crt"]),
                             lifespan="off", proxy_headers=False, server_header=False, log_level="warning", timeout_graceful_shutdown=3)
        cfg.load()
        _sni.attach(cfg.ssl)  # 用外面網址連時換成路由器的 Let's Encrypt 憑證
        _sni.load(DATA_DIR, remote.sync_host())
        srv = _QuietServer(cfg)
        task = asyncio.create_task(srv.serve())
        _LOGGER.info("HTTPS 開在 %s 埠", HTTPS_PORT)
        return srv, task
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("HTTPS 沒有開成：%s", err)
        # http 8100 只開給樹莓派自己，HTTPS 沒開成手機就連不上了，要讓人知道
        hub.notifier.send("家庭中控連不上", f"HTTPS 沒有開成，手機暫時連不上：{err}")
        return None


HOME_GEAR = ("ASUS 路由器（RT-BE92U，AiMesh）、TP-Link Kasa 智慧插座、Foscam 網路攝影機、Raspberry Pi（Debian、Docker、AdGuard Home、"
             "Home Assistant、Jellyfin、PostgreSQL、Portainer、go2rtc、Matterbridge）、NVIDIA Jetson Orin Nano、Google Home／Matter、Windows 筆電、Android 手機")


def _fw_family(now: float) -> list[str]:
    """家人的裝置最近 90 天從外面連過的 IP（在執行緒裡跑）。"""
    with evidence._lock:
        fam = [r[0] for r in evidence.db.execute("SELECT DISTINCT ip FROM visits WHERE device IS NOT NULL AND device != '' AND t >= ?", (now - routerfwmod.FAMILY_DAYS * 86400,))]
    return [ip for ip in fam if remotemod.is_outside(ip)]


def _home_ips() -> set[str]:
    return set(hub.secwatch.ai_home() if hub.secwatch.ai_home else ())


async def _ai_real(f: dict[str, Any]) -> dict[str, Any] | None:
    """Claude 判定某一筆是真的攻擊 → 請資安中心把來源加進路由器的封鎖清單（30 天）。
    來源是 App 記的 f["src"]，不是 Claude 講的；家人用過的、標過是家人的、家裡自己的對外 IP、公共 DNS 不封（資安中心會檢查）。"""
    ip = f.get("src")
    if f["kind"] not in routerfwmod.AI_KINDS or not ip or not remotemod.is_outside(ip):
        return None
    try:
        return (await asyncio.to_thread(sec.json, "POST", "/api/bridge/ai-block", {"ip": ip, "why": f["title"]}, 60))["block"]
    except secbridgemod.SecDown as err:
        _LOGGER.warning("沒有封鎖 %s：%s", ip, err)
        return None


def _ai_unblock(ip: str) -> None:
    """家人把那一筆標成誤報：解除封鎖，之後也不再自動封這個 IP。"""
    async def go() -> None:
        try:
            await asyncio.to_thread(sec.json, "POST", "/api/bridge/ai-unblock", {"ip": ip}, 60)
        except secbridgemod.SecDown as err:
            _LOGGER.warning("沒有解除 %s：%s", ip, err)
            hub.notifier.sec("沒有解除封鎖", f"資安中心現在連不上，{ip} 還封著。等它恢復後，到資安中心「自動防禦」按「解除」。", tab="fw")
    hub._spawn(go())


async def _daily_run() -> dict[str, Any]:
    """每天一次：過去 24 小時外面連進來的狀況整理成數字，請 Claude 合起來看（只回「有沒有不尋常」和一小段話）。"""
    from collections import Counter  # noqa: PLC0415

    from . import secai  # noqa: PLC0415

    now = time.time()
    try:
        blocked = await asyncio.to_thread(sec.json, "GET", "/api/bridge/fw")
    except secbridgemod.SecDown:
        blocked = {"counts": None, "counts_hours": None, "ai_block": {}}
    week = [r for r in evidence.query(since=now - 7 * 86400, limit=20000) if r["kind"] != "login" and remotemod.is_outside(r["ip"]) and r["ip"] not in guard.mine and not r.get("device")]
    rows = [r for r in week if r["t"] >= now - 86400]
    per_day = Counter(time.strftime("%m/%d", time.localtime(r["t"])) for r in week)
    sw = hub.secwatch
    day = {
        "strangers": {"visits": len(rows), "ips": len({r["ip"] for r in rows}), "countries": dict(Counter((guard.info.get(r["ip"]) or {}).get("country") or "?" for r in rows).most_common(6))},
        "per_day": dict(sorted(per_day.items())),
        "groups": notesmod.summarize(rows, guard.info.get, guardmod.source_tag)[:15],
        "records": sw.daily_records(now),
        "router": {"blocked_packets_last_24h": blocked["counts"], "hours_counted": blocked.get("counts_hours") if blocked["counts"] is not None else None,
                   "ips_30_days": sw._aip_stats().get("total")},
        "auto_blocked": [ip for ip, v in blocked["ai_block"].items() if v["t"] >= now - 86400],
        "yesterday": (sw.s.get("daily") or {}).get("text"),
    }
    home, names = set(sw.ai_home() if sw.ai_home else _public_names()), sw._ai_names()
    home |= {r["host"] for r in rows if r.get("host")}
    got, _usd = await secai.daily(assistant, secai.redact(json.dumps(day, ensure_ascii=False), home, names))
    return got


hub.secwatch.on_real = _ai_real
hub.secwatch.on_unblock = _ai_unblock
hub.secwatch.daily_fn = _daily_run


async def _tls_renew(srv: uvicorn.Server) -> None:
    """每 10 分鐘檢查一次：IP、外面的網址變了、快到期就重簽，直接換上（新的連線就用新的憑證，不用重開）。
    每 6 小時（開機後 1 分鐘先一次）從路由器讀 Let's Encrypt 憑證，有換新就換上。"""
    last_pull = 0.0
    await asyncio.sleep(60)
    while True:
        try:
            p = await asyncio.to_thread(tlsmod.ensure, DATA_DIR, names=_tls_names())
            if srv.config.ssl is not None:
                srv.config.ssl.load_cert_chain(str(p["crt"]), str(p["key"]))
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("檢查 HTTPS 憑證失敗：%s", err)
        if time.time() - last_pull > remotemod.PULL_EVERY:
            last_pull = time.time()
            try:
                if await remote.pull_public(DATA_DIR):
                    _LOGGER.info("換上路由器的 Let's Encrypt 憑證")
            except Exception as err:  # noqa: BLE001
                _LOGGER.info("沒有用路由器的憑證：%s", err)
            try:
                await asyncio.to_thread(_sni.load, DATA_DIR, remote.sync_host())
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("載入公開憑證失敗：%s", err)
        await asyncio.sleep(600)


def _warm() -> None:
    """第一次打開要問外面的，先問好放著。"""
    with contextlib.suppress(Exception):
        hub.notifier.usage()


@asynccontextmanager
async def lifespan(app_: FastAPI):
    global _LOOP  # noqa: PLW0603
    _LOOP = asyncio.get_running_loop()
    # 預設只有 8 個執行緒：幾台攝影機同時沒回應就會全部卡住，別的功能要排隊
    _LOOP.set_default_executor(ThreadPoolExecutor(32, thread_name_prefix="work"))
    threading.Thread(target=_warm, daemon=True).start()
    try:
        await asyncio.to_thread(sec.export, DATA_DIR)
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("交給資安中心的資料沒有放好：%s", err)
    await hub.start()
    _drop_router_macs()
    https = await _https(app_) if HTTPS_PORT else None
    renew = asyncio.create_task(_tls_renew(https[0])) if https else None
    migrate = asyncio.create_task(asyncio.to_thread(_visits_migrate))  # 留著參照，不然可能被收掉
    yield
    migrate.cancel()
    if renew:
        renew.cancel()
    if https:
        https[0].should_exit = True
        try:
            await asyncio.wait_for(https[1], 5)
        except Exception:  # noqa: BLE001
            pass
    await hub.stop()
    hub.usage.save()
    hub.activity.maybe_save(force=True)


app = FastAPI(title="插座", lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)  # API 清單不公開（不在 /api/ 底下，會漏在驗證之外）


class _Gzip:
    """壓縮網頁和 API 回應（手機在 Wi-Fi 邊緣、用 4G 時快很多）。

    即時推送（/api/events）不能壓：壓縮會把小訊息卡在緩衝區裡送不出去；圖片本來就壓過了也不壓。
    """
    SKIP = ("/api/events", "/api/floorplan/image", "/api/assistant/chat")

    def __init__(self, app: Any) -> None:
        self.app = app
        self.gz = GZipMiddleware(app, minimum_size=1000, compresslevel=6)

    async def __call__(self, scope: Any, receive: Any, send: Any) -> None:
        path = scope.get("path", "") if scope["type"] == "http" else ""
        if path and not path.startswith(self.SKIP) and not path.endswith((".png", ".jpg", ".webp", ".ico")):
            await self.gz(scope, receive, send)
        else:
            await self.app(scope, receive, send)


app.add_middleware(_Gzip)

LOCAL = {"127.0.0.1", "::1", "localhost"}
# 不用配對就能用的：配對本身、健康檢查
OPEN_PATHS = {"/api/auth", "/api/auth/pair", "/api/auth/send-code", "/api/auth/handoff/claim", "/api/health", "/api/tls/ca.crt"}  # 根憑證是公開的，還沒配對的裝置也要能先裝
PASSKEY_OPEN = {"/api/passkeys/auth/options", "/api/passkeys/auth", "/api/passkeys/push-code", "/api/passkeys/push-code/verify"}  # 外面還沒按指紋的裝置只能做這兩件事
PROOF_PATHS = {"/api/auth/proof/challenge", "/api/auth/proof"}  # 用裝置金鑰換短期通行證
# 剛用通行碼換到網址的裝置：10 分鐘內可以從外面登記第一把通行金鑰（其他什麼都還不能做）
PASSKEY_BOOT = {"/api/passkeys", "/api/passkeys/register/options", "/api/passkeys/register"}
BROWSER_ASKS = {"/favicon.ico", "/robots.txt", "/apple-touch-icon.png", "/apple-touch-icon-precomposed.png"}  # 瀏覽器自己會來要的，沒有也不算猜網址
HOME_ONLY = {"/api/auth/pair", "/api/auth/send-code", "/api/auth/handoff", "/matterbridge"}  # 從外面不能配對、不能要配對碼、不能開 Matterbridge 管理頁
# 管理用的（安全、網路、裝置權限、系統、Claude 設定）：只能在家裡 Wi-Fi 或 VPN 用；外面就算過關了也不給
ADMIN_PREFIXES = ("/api/secwatch", "/api/evidence", "/api/guard", "/api/trap", "/api/recon", "/api/dnsflow", "/api/netwatch",
                  "/api/net", "/api/backup", "/api/devices", "/api/remote", "/api/setup", "/api/discover", "/api/matter",
                  "/api/kasa/auth", "/api/tls", "/api/routerfw", "/api/intel", "/api/bridge")
ADMIN_EXACT = {"/api/assistant", "/api/evidence.csv"}
ADMIN_OPEN = {"/api/tls/ca.crt", "/api/net/plug-health"}  # 根憑證公開；插座連線狀況是日常的


def admin_write(method: str, path: str) -> bool:
    """日常也會讀、但「改」算管理的：家人名單（決定哪些手機在家不用配對）、LINE 通知設定。「其實在家／已經出門」是日常的，不算。"""
    if method in ("GET", "HEAD", "OPTIONS"):
        return False
    if path.startswith("/api/auth/devices/") or path == "/api/notify":
        return True
    return path == "/api/people" or (path.startswith("/api/people/") and not path.endswith("/presence"))


def admin_only(path: str) -> bool:
    """這個位址是不是管理用的（外面不能用，要在家裡或連 VPN）。"""
    if path in ADMIN_OPEN:
        return False
    return path in ADMIN_EXACT or any(path == p or path.startswith(p + "/") for p in ADMIN_PREFIXES)


def _is_local(request: Request) -> bool:
    return bool(request.client and request.client.host in LOCAL)


def _arp_mac(ip: str) -> str | None:
    """樹莓派的 ARP 表（容器用主機網路，看得到）：IP → MAC。"""
    try:
        with open("/proc/net/arp", encoding="ascii") as f:
            next(f, None)
            for line in f:
                cols = line.split()
                if len(cols) >= 4 and cols[0] == ip and cols[2] != "0x0":
                    return cols[3].upper()
    except OSError:
        pass
    return None


def _router_ip() -> str | None:
    return (store.data["settings"].get("router") or {}).get("host")


def _router_macs() -> set[str]:
    """路由器自己的 MAC（主機和各節點）：經過路由器轉進來的連線在 ARP 表上會是這些，不能當成裝置的 MAC。"""
    mine = {n["mac"].upper() for n in hub.router.nodes if n.get("mac")}
    ip = _router_ip()
    own = _arp_mac(ip) if ip else None
    if own:
        mine.add(own)
    return mine


def _drop_router_macs() -> None:
    """以前把路由器的 MAC 誤記成裝置的 MAC（經過路由器轉進來的連線），好幾台被當成同一台：清掉。"""
    mine = _router_macs()
    bad = [d for d in auth.devices if (d.get("mac") or "").upper() in mine]
    for d in bad:
        d.pop("mac")
    if bad:
        auth.save()


def _mac_of(ip: str) -> str | None:
    """這個 IP 現在是哪台裝置：先看樹莓派的 ARP 表（最直接），再問路由器的連線清單。"""
    if ip == _router_ip():
        return None  # 經過路由器轉進來的（VPN、外面連回家的網址）：來源是路由器，不是那台裝置
    mine = _router_macs()
    mac = _arp_mac(ip)
    if mac:
        return None if mac in mine else mac
    for mac, c in hub.router.clients.items():
        if c.get("ip") == ip and hub.router.online(mac) and mac.upper() not in mine:
            return mac
    return None


def trusted_devices() -> dict[str, str]:
    """不用配對的裝置：「誰在家」登記的家人手機、網路裝置裡勾了「信任」的。MAC → 名稱。"""
    out: dict[str, str] = {}
    for mac, d in store.data["net_devices"].items():
        if d.get("trusted"):
            out[mac] = d.get("label") or hub.router.name_of(mac)
    for person in store.data["people"]:
        for mac in person["macs"]:
            out[mac] = f"{person['name']}的手機"
    return out


def _trusted(request: Request) -> dict[str, Any] | None:
    return _trusted_ip(request.client.host) if request.client else None


def _trusted_ip(ip: str) -> dict[str, Any] | None:
    mac = _mac_of(ip)
    name = trusted_devices().get(mac or "")
    return {"id": f"mac:{mac}", "name": name, "trusted": True} if name else None


def _token(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip()
    return request.cookies.get(authmod.COOKIE)


def _tool_fp(request: Request) -> str:
    """工具指紋（和陷阱用的一樣：User-Agent + 標頭名稱和順序）。"""
    return honeypotmod.fingerprint([(k.decode("latin-1"), v.decode("latin-1")) for k, v in request.scope.get("headers", [])])[0]


@app.middleware("http")
async def require_pairing(request: Request, call_next):
    path = request.url.path
    if request.client and remotemod.is_outside(request.client.host) and honeypotmod.wants(request.headers.get("host"), _public_names()):
        # 從外面直接敲 IP（不是用家裡網址）：一定不是家人，送進陷阱，真的 App 完全不給看
        recon.hit(request.client.host, _tool_fp(request))
        trap.home_names = tuple(_public_names())
        return await trap.respond(request)
    if path in reconmod.TRIP_PATHS:
        return _tripped(request)
    if request.client and path.startswith("/assets/") and remotemod.is_outside(request.client.host):
        pub = _public_assets()
        if pub is not None and path not in pub and not _outside_in(request):
            # 外面還沒過關就想拿 App 內部的程式（登入頁的程式裡看得到檔名）：不給，記下來
            guard.fail(request.client.host, "peek", path=path)
            recon.flag(request.client.host, "app")
            await _guard_slow(request.client.host)
            return Response(status_code=404)
    guarded = path.startswith("/api/") or path == "/matterbridge"
    if guarded and request.method not in ("GET", "HEAD", "OPTIONS"):
        # 別的網站不能借瀏覽器的通行證來按開關
        origin = request.headers.get("origin")
        if origin:  # "null"（沙盒裡的框、被轉址過的表單）也算別的網站
            from urllib.parse import urlsplit

            if urlsplit(origin).netloc != request.headers.get("host", ""):
                return JSONResponse({"detail": "不接受其他網站的請求"}, status_code=403)
    outside = bool(request.client) and remotemod.is_outside(request.client.host)
    if outside:
        left = guard.blocked(request.client.host)
        if left:  # 試太多次的來源：一段時間內什麼都不給（連登入畫面也不給），而且慢慢回
            await _guard_slow(request.client.host)
            return JSONResponse({"detail": "試太多次了，晚一點再來", "blocked": True}, status_code=429, headers={"Retry-After": str(left)})
    if outside and path in HOME_ONLY:
        return JSONResponse({"detail": "配對只能在家裡做：連上家裡的 Wi-Fi 再配對", "outside": True}, status_code=403)
    token = _token(request)
    if outside and guarded and path not in OPEN_PATHS:
        # 外面來的：只認通行證，而且那台要打開「在外面也能用」；Wi-Fi 自動認得的不算
        device = auth.check(token)
        if not remote.allow(device, request.client.host):
            guard.fail(request.client.host, "denied" if device else "unknown", device["name"] if device else None, path)
            if not device and not token and not request.headers.get("x-hub-app") and _real_api(path):
                recon.flag(request.client.host, "app")  # 沒有任何通行證、不是畫面送的，卻知道 App 真的有的位址
            await _guard_slow(request.client.host)
            return JSONResponse({"detail": "這台裝置不能在外面用", "unpaired": True, "outside": True}, status_code=401)
        # 還沒過關的裝置只能做「過關」要用的那幾件事：按指紋、要驗證碼、（被允許時）新增通行金鑰、用裝置金鑰簽名
        # 剛被邀請、還沒有通行金鑰的裝置只能「登記」，不能改通行金鑰的設定
        boot = path in PASSKEY_BOOT and (path != "/api/passkeys" or request.method == "GET") and auth.booting(device)
        opening = path in PASSKEY_OPEN or path in PROOF_PATHS or boot
        if not opening and device.get("dk") and not proofs.ok(request.cookies.get(devkeymod.COOKIE), device):
            # 通行證對，但這個瀏覽器沒有用裝置金鑰簽出來的短期通行證（被複製到別台的通行證會卡在這裡）
            return JSONResponse({"detail": "要先確認是原本那個瀏覽器", "unpaired": True, "outside": True, "proof": True}, status_code=401)
        if not opening and not passkeys.fresh(device):
            return JSONResponse({"detail": "在外面要先用通行金鑰確認是你", "unpaired": True, "outside": True, "passkey": True}, status_code=401)
        # 有人在操作（按了東西，或畫面回報有在用）才往後延；畫面自己在背景更新的不算，放著不動就會到期
        if not opening and (request.method != "GET" or path == "/api/auth/active") and path != "/api/auth/logout" and passkeys.touch(device):
            auth.save()
        request.state.device = device
        # 舊的裝置位址（改名、開外面權限、刪掉）跟 /api/devices 一樣：在外面只能看
        if admin_only(path) or admin_write(request.method, path):
            return JSONResponse({"detail": "這是管理用的，只能在家裡或連 VPN 用", "outside": True, "admin": True}, status_code=403)
    elif guarded and path not in OPEN_PATHS and not _is_local(request):
        device = auth.check(token)
        if device and request.client:
            mac = _mac_of(request.client.host)
            mac = hub.router.canon(mac) if mac else None
            if mac and device.get("mac") != mac:
                device["mac"] = mac
                auth.save()
            elif not mac and device.get("mac") and device["mac"].upper() in _router_macs():
                device.pop("mac")  # 以前誤記成路由器的 MAC（好幾台會被當成同一台）
                auth.save()
        device = device or _trusted(request)
        if not device:
            return JSONResponse({"detail": "這台裝置還沒配對", "unpaired": True}, status_code=401)
        request.state.device = device
    response = await call_next(request)
    if outside and not getattr(request.state, "device", None) and path not in BROWSER_ASKS:
        recon.hit(request.client.host, _tool_fp(request))  # 找跳板輪換用（同一支工具幾分鐘內換好幾個網路）
    if outside and response.status_code == 404 and not getattr(request.state, "device", None) and path not in BROWSER_ASKS:
        # 沒登入的人在猜網址（掃描機器人）；試到誘餌網址的第一次就封
        guard.fail(request.client.host, "bait" if guardmod.is_bait(path) else "probe", path=path)
        await _guard_slow(request.client.host)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")  # 別的網站不能把這個畫面包進去騙人點
    response.headers.setdefault("Referrer-Policy", "no-referrer")
    # 通行證用滿 30 天就換一張新的（只換 cookie 裡的；換了舊的還認 1 天）
    device = getattr(request.state, "device", None)
    cookie = request.cookies.get(authmod.COOKIE)
    if device and not device.get("trusted") and cookie and token == cookie and auth.rotate_due(device, cookie):
        _set_token(response, request, auth.rotate(device))
    # 使用統計：會改東西的操作，用處理它的函式名稱記一次（不記內容、不記是誰）
    if guarded and request.method in ("POST", "PUT", "PATCH", "DELETE") and response.status_code < 400:
        endpoint = request.scope.get("endpoint")
        name = getattr(endpoint, "__name__", "")
        if name and name not in USAGE_SKIP:
            hub.usage.hit(f"api:{name}")
    return response


def _plug(plug_id: str):
    if plug_id not in hub.plugs:
        raise HTTPException(404, "找不到這個插座")
    return hub.plugs[plug_id]


async def _done() -> dict[str, Any]:
    await hub.changed()
    return {"ok": True}


# ---- 配對 ----

_last_sent: float | None = None  # 上次送配對碼（monotonic；開機不到 1 分鐘時 0 會被誤判成剛送過）


@app.get("/api/auth")
async def auth_status(request: Request) -> dict[str, Any]:
    if request.client and remotemod.is_outside(request.client.host):
        device = auth.check(_token(request))
        ok = remote.allow(device, request.client.host)
        unproved = ok and bool(device.get("dk")) and not proofs.ok(request.cookies.get(devkeymod.COOKIE), device)  # 要先用裝置金鑰簽名
        need = ok and (unproved or not passkeys.fresh(device))  # 通行證對了，但還要過關
        ok = ok and not need
        return {"paired": ok, "outside": True, "device": {"id": device["id"], "name": device["name"]} if ok and device else None,
                "can_send": False, "locked_for": 0, **({"dk": bool(device.get("dk")), "idle_s": passkeys.minutes * 60} if ok and device else {}),
                **({"passkey": True, "enroll": auth.booting(device), "push": bool(device and device.get("push")), "idle_s": passkeys.minutes * 60, **({"proof": True} if unproved else {})} if need else {})}
    device = auth.check(_token(request)) or _trusted(request)
    return {
        **({"dk": bool(device.get("dk"))} if device and "hash" in device else {}),
        "paired": bool(device) or _is_local(request),
        "device": {"id": device["id"], "name": device["name"]} if device else None,
        "can_send": bool(hub.notifier.status().get("line")),
        "locked_for": auth.locked_for(),
    }


@app.post("/api/auth/pair")
async def auth_pair(request: Request, body: dict = Body(...)) -> Response:
    if auth.locked_for():
        raise HTTPException(429, f"輸錯太多次，請 {max(1, round(auth.locked_for() / 60))} 分鐘後再試")
    got = auth.pair(str(body.get("code") or ""), str(body.get("name") or ""), request.headers.get("user-agent", ""))
    if not got:
        raise HTTPException(403, "配對碼不對或已經過期")
    token, device = got
    _LOGGER.info("新裝置配對：%s", device["name"])
    hub.notifier.send("有新裝置配對", f"「{device['name']}」可以控制家庭中控了；不是你的話到設定 → 裝置與權限移除")
    response = JSONResponse({"ok": True, "device": {"id": device["id"], "name": device["name"]}})
    _set_token(response, request, token)
    return response


def _set_token(response: Response, request: Request, token: str) -> None:
    # Secure：只走 HTTPS，不會在明文連線上被看到（http 8100 只剩樹莓派自己用）
    response.set_cookie(authmod.COOKIE, token, max_age=authmod.COOKIE_MAX_AGE, httponly=True, samesite="strict", path="/",
                        secure=request.url.scheme == "https")


@app.post("/api/auth/handoff")
async def auth_handoff(request: Request) -> dict[str, Any]:
    """已經能用的裝置（在家、VPN）要換到另一個網址開：給一張一次性的通行碼（2 分鐘有效）。"""
    device = getattr(request.state, "device", None)
    return {"token": auth.handoff_new(device if device and "hash" in device else None), "expires_in": authmod.HANDOFF_TTL}


@app.post("/api/auth/invite")
async def auth_invite(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """加一台裝置：已經信任的裝置（在家、VPN，或在外面過了所有關卡）產生一次性的連結和 QR code，新裝置打開就配對好。
    5 分鐘有效、只能用一次。新裝置在外面的話，接著要自己新增通行金鑰才進得來。"""
    if body.get("view") and not _can_view(request):
        raise HTTPException(403, "這台自己不能看攝影機，不能把這個權限給新裝置")
    base = str(body.get("base") or "").rstrip("/")
    host = remote.sync_host()
    from urllib.parse import urlsplit

    u = urlsplit(base)
    if not host or u.scheme != "https" or (u.hostname or "").lower() != host.lower():
        raise HTTPException(400, "要用家庭中控的網址（路由器的 DDNS）才能邀請")
    by = getattr(request.state, "device", None)
    if not _is_local(request) and not (by and "hash" in by):
        # 只靠「這支手機的 MAC 在家人名單裡」認得的裝置可以日常使用，但不能幫別的裝置開門（MAC 可以冒用）
        raise HTTPException(403, "這台裝置要先配對過，才能邀請新裝置")
    token = auth.invite_new(str(body.get("name") or ""), remote=bool(body.get("remote", True)), view=bool(body.get("view")))
    url = f"{base}/?handoff={token}#settings/s-devices"
    out = io.BytesIO()
    segno.make(url, error="m").save(out, kind="svg", scale=5, border=2, dark="#000", light="#fff")
    _LOGGER.info("邀請新裝置：由 %s", (by or {}).get("name") or "樹莓派本機")
    return {"url": url, "qr": out.getvalue().decode("utf-8"), "expires_in": authmod.INVITE_TTL}


@app.post("/api/auth/handoff/claim")
async def auth_handoff_claim(request: Request, body: dict = Body(...)) -> Response:
    got = auth.handoff_claim(str(body.get("token") or ""), request.headers.get("user-agent", ""))
    if not got:
        _guard_fail(request, "link")
        raise HTTPException(403, "這個連結過期或用過了，回原本那一頁再按一次")
    token, device = got
    if device.get("from"):
        # 同一台裝置、同一個瀏覽器自己帶過來的：原本能看攝影機的話，網址這邊也能看（用 QR code 邀請的新裝置不會有）
        if device["from"] in hub.cameras.viewers and device["id"] not in hub.cameras.viewers:
            hub.cameras.viewers.append(device["id"])
            hub.cameras.save()
        _LOGGER.info("裝置換到網址：%s", device["name"])
        hub.notifier.send("有裝置改用網址開", f"「{device['name']}」用通行碼配對了網址這一邊；不是你的話到設定 → 裝置與權限移除")
    else:
        if auth.invited_view and device["id"] not in hub.cameras.viewers:  # 邀請時說好的權限
            hub.cameras.viewers.append(device["id"])
            hub.cameras.save()
        _LOGGER.info("新裝置用邀請連結配對：%s", device["name"])
        hub.notifier.send("有新裝置配對", f"「{device['name']}」用邀請的 QR code 配對了；不是你的話到設定 → 裝置與權限 移除它")
    response = JSONResponse({"ok": True, "device": {"id": device["id"], "name": device["name"]}})
    _set_token(response, request, token)
    return response


# ---- 裝置金鑰：通行證綁在那一個瀏覽器上 ----


def _set_proof(response: Response, request: Request, device: dict[str, Any]) -> None:
    response.set_cookie(devkeymod.COOKIE, proofs.issue(device["id"]), max_age=devkeymod.PROOF_TTL, httponly=True, samesite="strict", path="/",
                        secure=request.url.scheme == "https")


def _bind_key(device: dict[str, Any], pub: Any) -> bool:
    """把這個瀏覽器的公鑰記在這台裝置名下（換了一把的話，之前的短期通行證作廢）。"""
    pub = devkeymod.clean_pub(pub)
    if not pub:
        return False
    if device.get("dk") != pub:
        device["dk"] = pub
        proofs.drop(device["id"])
        auth.save()
    return True


@app.post("/api/auth/key")
async def auth_key(request: Request, body: dict = Body(...)) -> Response:
    """在家（區網、VPN）登記或換掉這個瀏覽器的裝置金鑰。從外面只能在按通行金鑰的同時換（見 /api/passkeys/auth）。"""
    if request.client and remotemod.is_outside(request.client.host):
        raise HTTPException(403, "裝置金鑰只能在家裡換；在外面請用通行金鑰確認")
    device = getattr(request.state, "device", None)
    if not device or "hash" not in device:
        raise HTTPException(409, "這台沒有自己的通行證，不用裝置金鑰")
    if not _bind_key(device, body.get("pub")):
        raise HTTPException(400, "公鑰的格式不對")
    response = JSONResponse({"ok": True})
    _set_proof(response, request, device)
    return response


@app.post("/api/auth/proof/challenge")
async def auth_proof_challenge(request: Request) -> dict[str, Any]:
    device = getattr(request.state, "device", None)
    if not device or not device.get("dk"):
        raise HTTPException(409, "這台沒有裝置金鑰")
    return {"nonce": proofs.challenge(device["id"])}


@app.post("/api/auth/proof")
async def auth_proof(request: Request, body: dict = Body(...)) -> Response:
    device = getattr(request.state, "device", None)
    token = proofs.prove(device, body.get("sig")) if device else None
    if not token:
        _guard_fail(request, "proof")
        raise HTTPException(403, "簽名不對：這個瀏覽器不是當初那一個")
    response = JSONResponse({"ok": True, "seconds": devkeymod.PROOF_TTL})
    response.set_cookie(devkeymod.COOKIE, token, max_age=devkeymod.PROOF_TTL, httponly=True, samesite="strict", path="/",
                        secure=request.url.scheme == "https")
    return response


@app.post("/api/auth/send-code")
async def auth_send_code() -> dict[str, Any]:
    """配對畫面：把配對碼送到手機通知（LINE），也印在伺服器紀錄裡。"""
    global _last_sent
    if _last_sent is not None and time.monotonic() - _last_sent < 60:
        raise HTTPException(429, "剛剛送過了，1 分鐘後再試")
    _last_sent = time.monotonic()
    code = auth.new_code()
    _LOGGER.warning("配對碼：%s（10 分鐘內有效）", code)
    hub.notifier.send("配對碼", f"{code}\n10 分鐘內有效。不是你要求的話，可以不用理它")
    return {"ok": True}


@app.post("/api/auth/code")
async def auth_new_code() -> dict[str, Any]:
    """已經配對的裝置幫新裝置產生配對碼。"""
    return {"code": auth.new_code(), "expires_in": authmod.CODE_TTL}


@app.get("/api/auth/devices")
async def auth_devices(request: Request) -> dict[str, Any]:
    device = getattr(request.state, "device", None)
    online = {m for m in hub.router.clients if hub.router.online(m)}
    left = {d["id"]: passkeys.left(d) for d in auth.devices}
    return {
        "devices": [{**d, "pk_left": left.get(d["id"], 0), "key": bool(passkeys.of(d["id"]))} for d in auth.public(device["id"] if device else None)],
        "passkey": passkeys.required(),
        # 自動認得的（不用配對）
        "trusted": [{"mac": m, "name": n, "online": m in online, "current": bool(device and device["id"] == f"mac:{m}")}
                    for m, n in trusted_devices().items()],
    }


@app.patch("/api/auth/devices/{device_id}")
async def auth_rename(device_id: str, request: Request, body: dict = Body(...)) -> dict[str, Any]:
    if "remote" in body:
        if not auth.set_remote(device_id, bool(body["remote"])):
            raise HTTPException(404, "找不到這台裝置")
    if "name" in body and not auth.rename(device_id, str(body.get("name") or "")):
        raise HTTPException(404, "找不到這台裝置")
    if "from" in body:
        if body["from"] and not _can_view(request) and bool(_same(device_id) & set(hub.cameras.viewers)) != bool(_same(str(body["from"])) & set(hub.cameras.viewers)):
            raise HTTPException(403, "其中一台可以看攝影機：要由可以看攝影機的裝置來合併")
        if not auth.link(device_id, str(body["from"]) if body["from"] else None):
            raise HTTPException(400, "這兩筆不能合在一起")
    return {"ok": True}


# ---- 裝置：一台一列，權限（在家不用配對、在外面用、看攝影機）都在這裡改 ----


def _owners() -> dict[str, str]:
    return {m: p["name"] for p in store.data["people"] for m in p["macs"]}


def _devices(request: Request | None = None) -> list[dict[str, Any]]:
    return devmod.build(auth.devices, trusted_devices(), _owners(), set(hub.cameras.viewers),
                        has_key=lambda i: bool(passkeys.of(i)), pk_left=passkeys.left, booting=auth.booting,
                        me=_me(request) if request else None)


def _device(dev_id: str) -> dict[str, Any]:
    d = next((x for x in _devices() if dev_id in x["ids"]), None)
    if d is None:
        raise HTTPException(404, "找不到這台裝置")
    return d


def _records(d: dict[str, Any]) -> list[dict[str, Any]]:
    return [x for x in auth.devices if x["id"] in d["ids"]]


@app.get("/api/devices")
def devices_get(request: Request) -> dict[str, Any]:
    return {"devices": _devices(request), "can_view": _can_view(request), "viewers": len(hub.cameras.viewers)}


@app.patch("/api/devices/{dev_id}")
async def devices_patch(dev_id: str, request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """{"name"} 改名、{"remote"} 在外面用、{"view"} 看攝影機、{"auto"} 在家不用配對、{"merge": 另一台} 其實是同一台、{"split": true} 拆開"""
    d = _device(dev_id)
    recs = _records(d)
    macs = [i[4:] for i in d["ids"] if i.startswith("mac:")]
    if "name" in body:
        name = str(body["name"] or "").strip()[:34]
        if not name:
            raise HTTPException(400, "名字不能空白")
        if recs:
            for r in recs:
                auth.rename(r["id"], name)
        elif d["auto_fixed"]:
            raise HTTPException(409, "家人的手機名字在「網路裝置 → 誰在家」改")
        else:
            for m in macs:
                store.data["net_devices"].setdefault(m, {"first": time.time()})["label"] = name
            store.save()
    if "remote" in body:
        if not recs:
            raise HTTPException(409, "這台只有 Wi-Fi 自動認得，在外面不算數：先用「加一台裝置」的 QR code 配對一次")
        for r in recs:
            auth.set_remote(r["id"], bool(body["remote"]))
    if "view" in body:
        if not _can_view(request):
            raise HTTPException(403, "要由已經可以看攝影機的裝置來開關這個權限")
        keep = [v for v in hub.cameras.viewers if v not in d["ids"]]
        hub.cameras.viewers = keep + (d["ids"] if body["view"] else [])
        hub.cameras.save()
    if "push" in body:
        subs = [r for r in recs if r.get("push")]
        if not subs:
            raise HTTPException(409, "這台還沒打開推播：要在那台裝置上打開家庭中控的「設定 → 通知」，按一次「打開推播」（瀏覽器要那台自己同意）")
        for r in subs:
            if body["push"]:
                r.pop("push_off", None)
                if not r.get("push_cats"):  # 從沒選過要收哪幾類：家裡的全部都收（門口和攝影機要能看攝影機）；資安中心的要自己開，最緊急的還是會收到
                    r["push_cats"] = [c for c in PUSH_CATS if c != "sec" and (c not in PUSH_NEED_VIEW or set(d["ids"]) & set(hub.cameras.viewers))]
                    r["push_split"] = True
            else:
                r["push_off"] = True
        auth.save()
    if "auto" in body:
        if not macs:
            raise HTTPException(409, "還不知道這台的網路卡位址：讓它在家連一次 Wi-Fi 打開家庭中控，就能設成不用配對")
        if not body["auto"] and d["auto_fixed"]:
            raise HTTPException(409, "這是家人的手機（在「誰在家」登記的），一定會自動認得；要取消請到「網路裝置 → 誰在家」")
        for m in macs:
            if m not in _owners():
                store.data["net_devices"].setdefault(m, {"first": time.time()})["trusted"] = bool(body["auto"])
        store.save()
    if body.get("merge"):
        o = _device(str(body["merge"]))
        if o["id"] == d["id"]:
            raise HTTPException(400, "要選另一台裝置")
        if d["view"] != o["view"] and not _can_view(request):
            raise HTTPException(403, "其中一台可以看攝影機：要由可以看攝影機的裝置來合併")
        orecs = _records(o)
        if recs and orecs:
            root = next((r for r in recs if not r.get("from")), None) or next((r for r in orecs if not r.get("from")), None)
            other = orecs[0] if root in recs else recs[0]
            if root is None or not auth.link(root["id"], other["id"]):
                raise HTTPException(400, "這兩台合不起來")
        elif recs or orecs:  # 一邊只有 MAC（Wi-Fi 自動認得的）：把那個 MAC 記到配對記錄上
            rec, mac = (recs or orecs)[0], next(i[4:] for i in (o if recs else d)["ids"] if i.startswith("mac:"))
            rec["mac"] = mac
            auth.save()
        else:
            raise HTTPException(400, "兩台都只是 Wi-Fi 自動認得的：到「網路裝置」把它們設成同一台")
        if d["remote"] or o["remote"]:  # 合起來之後權限要一致
            for r in recs + orecs:
                auth.set_remote(r["id"], True)
        if d["view"] or o["view"]:
            hub.cameras.viewers = list(dict.fromkeys([*hub.cameras.viewers, *d["ids"], *o["ids"]]))
            hub.cameras.save()
        name = d["name"] if d["remote"] or not o["remote"] else o["name"]
        for r in recs + orecs:
            auth.rename(r["id"], name)
    if body.get("split"):
        for r in recs:
            if r.get("from"):
                auth.link(r["id"], None)
    return devices_get(request)


@app.delete("/api/devices/{dev_id}")
async def devices_delete(dev_id: str, request: Request) -> dict[str, Any]:
    """移除這台裝置：配對、通行金鑰、看攝影機的權限都拿掉（家人手機、不用配對的還是會在家自動認得）。"""
    d = _device(dev_id)
    recs = _records(d)
    if not recs:
        raise HTTPException(409, "這台沒有配對過，只是 Wi-Fi 自動認得：要取消請關掉「在家不用配對」")
    for r in recs:
        for k in passkeys.of(r["id"]):
            passkeys.remove(k["id"])
        proofs.drop(r["id"])
        auth.remove(r["id"])
    gone = {r["id"] for r in recs}
    if gone & set(hub.cameras.viewers):
        hub.cameras.viewers = [v for v in hub.cameras.viewers if v not in gone]
        hub.cameras.save()
    _pk_prune()
    return devices_get(request)


@app.post("/api/devices/{dev_id}/allow")
def devices_allow(dev_id: str, request: Request) -> dict[str, Any]:
    d = _device(dev_id)
    if not d["outside"]:
        raise HTTPException(409, "這台沒有配對過")
    passkeys_allow(d["outside"], request)
    return devices_get(request)


@app.delete("/api/devices/{dev_id}/key")
def devices_key_delete(dev_id: str, request: Request) -> dict[str, Any]:
    d = _device(dev_id)
    done = False
    for r in _records(d):
        for k in passkeys.of(r["id"]):
            passkeys.remove(k["id"])
            done = True
    if not done:
        raise HTTPException(404, "這台沒有通行金鑰")
    _pk_prune()
    return devices_get(request)


# ---- 通行金鑰：從外面連要按指紋 ----


def _pk_prune() -> None:
    """裝置的「驗過了」要對得上一把還在的通行金鑰：那把被移除了（或不知道是哪一把驗的），就要重驗。"""
    alive = {k["id"] for k in passkeys.keys}
    dirty = False
    for d in auth.devices:
        if d.get("pk_at") and d.get("pk_key") not in alive:
            d.pop("pk_at", None)
            d.pop("pk_key", None)
            dirty = True
    if dirty:
        auth.save()


_pk_prune()  # 啟動時也對一次（以前驗過但沒記是哪一把的，一律重驗）
# 以前登記的通行金鑰沒記是哪台裝置的：從「這台是用哪一把驗的」對回去
for _k in passkeys.keys:
    if "device" not in _k:
        _d = next((d for d in auth.devices if d.get("pk_key") == _k["id"]), None) or next((d for d in auth.devices if d.get("name") == _k.get("name")), None)
        if _d:
            _k["device"] = _d["id"]
            passkeys.save()


def _pk_who(request: Request) -> str:
    device = getattr(request.state, "device", None)
    return device["id"] if device else "local"


def _pk_rp(request: Request) -> tuple[str, str]:
    """通行金鑰綁的網址（路由器的 DDNS 名稱）和這個頁面的來源；不是用那個網址開的就不能用。"""
    if not passkeys.ok:
        raise HTTPException(503, "這個版本沒有裝通行金鑰要用的套件")
    host = remote.sync_host()
    if not host:
        raise HTTPException(409, "路由器沒有開 DDNS：沒有網址就不能用通行金鑰")
    if request.url.scheme != "https" or (request.url.hostname or "").lower() != host.lower():
        raise HTTPException(409, f"通行金鑰綁在網址上：請改用 https://{host} 開這個頁面再試")
    return host, f"https://{request.headers.get('host', host)}"


@app.get("/api/passkeys")
def passkeys_get(request: Request) -> dict[str, Any]:
    host = remote.sync_host()
    here = bool(host) and request.url.scheme == "https" and (request.url.hostname or "").lower() == host.lower()
    return {**passkeys.public(), "host": host, "here": here}


@app.put("/api/passkeys")
def passkeys_set(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    try:
        passkeys.set(int(body["minutes"]))
    except (passkeymod.PasskeyError, KeyError, TypeError, ValueError) as err:
        raise HTTPException(400, str(err) if isinstance(err, passkeymod.PasskeyError) else "設定的值不對") from err
    return passkeys_get(request)


@app.post("/api/passkeys/register/options")
def passkeys_register_options(request: Request) -> dict[str, Any]:
    host, _origin = _pk_rp(request)
    try:
        return passkeys.register_options(_pk_who(request), host)
    except passkeymod.PasskeyError as err:
        raise HTTPException(400, str(err)) from err


@app.post("/api/passkeys/register")
def passkeys_register(request: Request, body: dict = Body(...)) -> Response:
    host, origin = _pk_rp(request)
    device = getattr(request.state, "device", None)
    try:
        key = passkeys.register(_pk_who(request), host, origin, body.get("credential") or {},
                                str(body.get("name") or "") or (device or {}).get("name") or "")
    except passkeymod.PasskeyError as err:
        raise HTTPException(400, str(err)) from err
    bound = False
    if device and "hash" in device:  # 登記時已經按過指紋，等於驗過了
        device["pk_at"] = round(time.time())
        device["pk_key"] = key["id"]
        device.pop("boot_until", None)
        auth.save()
        bound = _bind_key(device, body.get("pub"))  # 剛按過指紋：順便綁（或換）這個瀏覽器的裝置金鑰
    hub.notifier.send("登記了新的通行金鑰", f"「{key['name']}」可以用來在外面確認身分了；不是你的話到設定 → 裝置與權限 移除")
    response = JSONResponse(passkeys_get(request))
    if bound:
        _set_proof(response, request, device)
    return response


@app.delete("/api/passkeys/{key_id}")
def passkeys_remove(key_id: str, request: Request) -> dict[str, Any]:
    if not passkeys.remove(key_id):
        raise HTTPException(404, "找不到這把通行金鑰")
    _pk_prune()  # 用這把驗過的裝置馬上失效，下次在外面要重驗
    return passkeys_get(request)


@app.delete("/api/passkeys/device/{device_id}")
def passkeys_remove_of(device_id: str) -> dict[str, Any]:
    """移除某台裝置登記的通行金鑰（那台馬上要重新設定才能在外面用）。"""
    mine = passkeys.of(device_id)
    if not mine:
        raise HTTPException(404, "這台沒有通行金鑰")
    for k in mine:
        passkeys.remove(k["id"])
    _pk_prune()
    return {"ok": True}


@app.post("/api/passkeys/allow/{device_id}")
def passkeys_allow(device_id: str, request: Request) -> dict[str, Any]:
    """讓某台裝置在 10 分鐘內從外面新增它自己的通行金鑰。只有已經信任的裝置（在家、VPN，或在外面按過指紋）叫得到這裡。"""
    target = auth.allow_boot(device_id)
    if target is None:
        raise HTTPException(404, "找不到這台裝置")
    by = getattr(request.state, "device", None)
    hub.notifier.send("允許新增通行金鑰", f"「{(by or {}).get('name') or '樹莓派本機'}」讓「{target['name']}」在 10 分鐘內新增通行金鑰。不是你的話到設定 → 裝置與權限移除它")
    return {"ok": True, "seconds": authmod.BOOT_S}


# ---- 網頁推播：綁在這台裝置的這個瀏覽器上 ----


def _push_device(request: Request) -> dict[str, Any]:
    device = getattr(request.state, "device", None)
    if not device or "hash" not in device:
        raise HTTPException(409, "這台是 Wi-Fi 自動認得的（或樹莓派本機），沒有自己的通行證：先用配對碼配對一次，才能綁推播")
    return device


def _push_send(device: dict[str, Any], payload: dict[str, Any]) -> None:
    try:
        push.send(device["push"], payload)
        _LOGGER.info("推播送出：%s（%s）", device["name"], payload.get("tag") or payload.get("title"))
    except pushmod.Gone as err:
        device.pop("push", None)
        auth.save()
        raise HTTPException(410, str(err)) from err
    except pushmod.PushError as err:
        raise HTTPException(502, str(err)) from err


# 推播通知的分類：每台裝置自己選要收哪幾類（LINE 照常發全部，不受影響）
PUSH_CATS: dict[str, tuple[str, str]] = {
    "urgent": ("緊急", "跌倒、警報聲、沒人在家卻有人進門、高風險電器關不掉"),
    "door": ("門口和攝影機", "有人來、陌生人、訪客、偵測到的事"),
    "family": ("家人動態", "家人回家、要出門了"),
    "other": ("其他通知", "垃圾車、天氣、插座提醒、每週摘要：原本只有 LINE 收的"),
    "sec": ("資安中心", "攻擊、可疑的裝置、網路監測：盾牌圖示，標題有「資安中心」。最緊急的，開著「緊急」也會收到"),
}
SEC_TABS = {"home", "story", "inside", "intel", "fw", "net", "vault", "drill"}
PUSH_KEEP, PUSH_KEEP_LOW = 86400, 7200  # 手機在休眠、沒訊號時留多久：緊急和資安中心一天，其他（垃圾車、回家…）2 小時，太晚就沒意義。驗證碼照 push.TTL
PUSH_NEED_VIEW = {"door"}  # 這幾類跟攝影機畫面有關：只有可以看攝影機的裝置才收


def push_cat(title: str, priority: str, cat: str | None) -> str | None:
    """這則通知算哪一類。重要程度是 urgent、或標題有警示符號的，一律算緊急。"""
    if cat == "sec":
        return "sec"  # 資安中心的自己一類，不混進家裡的緊急通知
    if priority == "urgent" or title.lstrip().startswith(("⚠️", "🔥")):
        return "urgent"
    return cat if cat in PUSH_CATS else "other"  # 沒分類的（原本只送 LINE 的）都算「其他通知」


def _push_one(device: dict[str, Any], payload: dict[str, Any], ttl: int) -> None:
    try:
        push.send(device["push"], payload, ttl)
    except pushmod.Gone:
        device.pop("push", None)  # 訂閱失效（清了瀏覽器資料、移除 App）：清掉，畫面上會顯示沒開
        auth.save()
    except Exception as err:  # noqa: BLE001
        _LOGGER.warning("推播沒送到「%s」：%s", device.get("name"), err)


def _push_fanout(title: str, message: str, priority: str, cat: str | None, link: str | None) -> None:
    """每則通知都會經過這裡：推給選了這一類的裝置。內容只有文字（不放畫面），點了再開 App 看。"""
    cat = push_cat(title, priority, cat)
    if cat is None:
        return
    viewers = set(hub.cameras.viewers)
    payload = {"title": title, "body": message[:300], "url": link or "/", "tag": f"{cat}:{title[:40]}",
               "actions": [{"action": "open", "title": "看錄影" if link and "/clip/" in link else "打開"}]}
    payload["t"] = round(time.time() * 1000)  # 晚一點才到的，也看得出是什麼時候的事
    ttl = PUSH_KEEP if cat in ("urgent", "sec") else PUSH_KEEP_LOW
    want = {cat}
    if cat == "sec":  # 點了開資安中心的那一頁；在外面打不開，就開家庭中控的說明頁
        payload.update(url="/#security", sec=f"#{link if link in SEC_TABS else 'story'}", actions=[{"action": "open", "title": "打開資安中心"}])
        want |= {"urgent"} if priority == "urgent" else set()
    for d in list(auth.devices):
        if not d.get("push") or d.get("push_off") or not want & set(d.get("push_cats") or []):
            continue
        if cat in PUSH_NEED_VIEW and not (_same(d["id"]) & viewers):
            continue
        threading.Thread(target=_push_one, args=(d, payload, ttl), daemon=True).start()


def _split_sec() -> None:
    """2026-12-23 以前資安的通知算在「其他通知」裡：收「其他」的裝置，資安中心這一類也先開著（只做一次，之後家人自己關）。"""
    todo = [d for d in auth.devices if d.get("push_cats") and not d.get("push_split")]
    for d in todo:
        d["push_split"] = True
        if "other" in d["push_cats"] and "sec" not in d["push_cats"]:
            d["push_cats"] = [*d["push_cats"], "sec"]
    if todo:
        auth.save()


_split_sec()
hub.notifier.listeners.append(_push_fanout)
hub.notifier.covered = lambda: any(d.get("push") and not d.get("push_off") and "other" in (d.get("push_cats") or []) for d in auth.devices)
hub.notifier.line_on = lambda: (store.data["settings"].get("notify") or {}).get("line", True) is not False


def _is_mobile(ua: str) -> bool:
    """手機、平板的瀏覽器（推播以行動裝置為主：電腦要瀏覽器開著才收得到）。"""
    return any(k in (ua or "") for k in ("Android", "iPhone", "iPad", "iPod", "Mobile"))


def _note_mobile(device: dict[str, Any], request: Request, body: dict | None = None) -> None:
    """記下這台是不是行動裝置：瀏覽器自己說的優先（iPad 會假裝成電腦），沒說就看 User-Agent。"""
    mobile = bool(body["mobile"]) if body and "mobile" in body else device.get("mobile")
    if mobile is None:
        mobile = _is_mobile(request.headers.get("user-agent", ""))
    if device.get("mobile") != mobile:
        device["mobile"] = mobile
        auth.save()


def _push_info(request: Request) -> dict[str, Any]:
    device = getattr(request.state, "device", None)
    real = bool(device and "hash" in device)
    can_view = _can_view(request)
    if real:
        _note_mobile(device, request)
    return {"key": push.public_key(), "can": real, "on": bool(real and device.get("push") and not device.get("push_off")), "mobile": device.get("mobile") if real else None,
            "cats": [c for c in (device.get("push_cats") or []) if c in PUSH_CATS] if real else [],
            "all": [{"id": k, "name": n, "hint": h, "locked": k in PUSH_NEED_VIEW and not can_view} for k, (n, h) in PUSH_CATS.items()]}


@app.get("/api/push")
def push_get(request: Request) -> dict[str, Any]:
    return _push_info(request)


@app.put("/api/push")
def push_put(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """這台裝置要收哪幾類通知：{"cats": ["urgent", "door"]}。要先打開推播（POST /api/push）。"""
    device = _push_device(request)
    if not device.get("push"):
        raise HTTPException(409, "這台還沒打開推播")
    cats = [c for c in PUSH_CATS if c in (body.get("cats") or [])]
    if any(c in PUSH_NEED_VIEW for c in cats) and not _can_view(request):
        raise HTTPException(403, "這一類跟攝影機有關，只有可以看攝影機的裝置才能收")
    device["push_cats"] = cats
    device["push_split"] = True
    auth.save()
    _note_mobile(device, request, body)
    return _push_info(request)


@app.post("/api/push/test")
def push_test(request: Request) -> dict[str, Any]:
    device = _push_device(request)
    if not device.get("push"):
        raise HTTPException(409, "這台還沒打開推播")
    _push_send(device, {"title": "測試通知", "body": f"「{device['name']}」收得到推播", "url": "/#settings/s-notify", "tag": "push-test",
                        "actions": [{"action": "open", "title": "打開"}]})
    return {"ok": True}


@app.get("/api/push/devices")
def push_devices(request: Request) -> dict[str, Any]:
    """哪些裝置開了推播、各收哪幾類（同一台的幾筆記錄合成一列）。"""
    out = []
    for d in _devices(request):
        recs = _records(d)
        subs = [r for r in recs if r.get("push")]
        cats = [c for c in PUSH_CATS if any(c in (r.get("push_cats") or []) for r in subs)]
        if d["paired"]:
            kinds = [r["mobile"] for r in recs if r.get("push") and r.get("mobile") is not None] or [r["mobile"] for r in recs if r.get("mobile") is not None]
            out.append({"id": d["id"], "name": d["name"], "owner": d["owner"], "current": d["current"],
                        "sub": bool(subs),  # 這台的瀏覽器訂閱過推播（只能在那台自己打開）
                        "on": any(not r.get("push_off") for r in subs),  # 會收到推播（設定頁可以勾掉）
                        "mobile": (any(kinds) if kinds else None),  # True 手機／平板、False 電腦、None 還不知道
                        "cats": [PUSH_CATS[c][0] for c in cats]})
    out.sort(key=lambda x: (not x["on"], not x["sub"], x["mobile"] is not True))  # 收得到的、訂閱過的、行動裝置排前面
    return {"devices": out}


@app.post("/api/push")
def push_subscribe(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """這台裝置的瀏覽器訂閱推播（只有信任的環境叫得到：在家、VPN，或在外面按過指紋）。會先送一則試試看。"""
    device = _push_device(request)
    try:
        sub = pushmod.clean(body.get("subscription"))
    except pushmod.PushError as err:
        raise HTTPException(400, str(err)) from err
    device["push"] = sub
    device.pop("push_off", None)  # 這台自己按了「打開推播」：設定頁關掉的那個也一起打開
    auth.save()
    _note_mobile(device, request, body)
    _push_send(device, {"title": "推播設定好了", "body": f"「{device['name']}」收得到推播了", "url": "/#settings/s-notify", "tag": "push-on"})
    return _push_info(request)


@app.delete("/api/push")
def push_unsubscribe(request: Request) -> dict[str, Any]:
    device = _push_device(request)
    device.pop("push", None)
    auth.save()
    return push_get(request)


# 推播驗證碼：手機在外面、沒有能用的通行金鑰時，把驗證碼推播回同一台（當初在信任環境訂閱的那個瀏覽器）
PUSH_CODE_TTL = 10 * 60
PUSH_CODE_TRIES = 5
PUSH_CODE_PER_HOUR = 5
_push_codes = OneTimeCodes(digits=8, ttl=PUSH_CODE_TTL, max_fails=PUSH_CODE_TRIES, lock_s=0)  # 每台裝置各一組
_push_asked: dict[str, list[float]] = {}  # 裝置 → 最近一小時要過幾次


@app.post("/api/passkeys/push-code")
def passkeys_push_code(request: Request) -> dict[str, Any]:
    device = _push_device(request)
    if not device.get("push"):
        raise HTTPException(409, "這台沒有打開推播")
    now = time.time()
    asked = _push_asked[device["id"]] = [t for t in _push_asked.get(device["id"], []) if now - t < 3600]
    if asked and now - asked[-1] < 60:
        raise HTTPException(429, "剛剛送過了，1 分鐘後再試")
    if len(asked) >= PUSH_CODE_PER_HOUR:
        raise HTTPException(429, "要太多次了，1 小時後再試")
    asked.append(now)
    code = _push_codes.new(device["id"])
    _push_send(device, {"title": "家庭中控驗證碼", "body": f"{code[:4]} {code[4:]}（10 分鐘內有效）點這則通知就會自動填入。不是你要的話不用理它",
                        "url": f"/?pkcode={code}", "tag": "pk-code"})
    return {"ok": True, "expires_in": PUSH_CODE_TTL}


@app.post("/api/passkeys/push-code/verify")
def passkeys_push_code_verify(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """驗證碼對了：這台 10 分鐘內可以新增它的通行金鑰（跟別台幫它按「讓它新增」一樣）。"""
    device = _push_device(request)
    got = _push_codes.try_(body.get("code"), device["id"])
    if got != "ok":
        _guard_fail(request, "code")
        raise HTTPException(403, {"expired": "驗證碼過期了，再送一次", "void": "輸錯太多次，這組驗證碼作廢了，再送一次"}.get(got, "驗證碼不對"))
    auth.allow_boot(device["id"])
    hub.notifier.send("允許新增通行金鑰", f"「{device['name']}」用推播驗證碼確認是同一台裝置，10 分鐘內可以新增通行金鑰。不是你的話到設定 → 裝置與權限移除它")
    return {"ok": True, "seconds": authmod.BOOT_S}


@app.post("/api/passkeys/reverify")
def passkeys_reverify() -> dict[str, Any]:
    """讓所有裝置在外面都要重按一次指紋（覺得手機被借走、通行證外洩時用）。"""
    for d in auth.devices:
        d.pop("pk_at", None)
        d.pop("pk_key", None)
    auth.save()
    return {"ok": True}


def _guard_fail(request: Request, kind: str) -> None:
    """外面來的驗證失敗：記一筆、算分數（家裡的不算）。"""
    if request.client and remotemod.is_outside(request.client.host):
        device = getattr(request.state, "device", None)
        guard.fail(request.client.host, kind, device["name"] if device else None)


@app.get("/api/guard")
def guard_status() -> dict[str, Any]:
    """外面的連線紀錄：誰進來過、誰被擋、現在封鎖了哪些來源。"""
    return {**guard.public(), "ai_ready": hub.assistant.configured}


@app.get("/api/guard/stats")
def guard_stats(days: int = 1) -> dict[str, Any]:
    """外面的連線分析：今天（days=1）或最近 7、30 天，誰來敲門（依單位分組）、在找什麼、家人登入、一句話結論、要不要進首頁鈴鐺。
    還沒查過來源的被擋 IP 順便在背景查（每次最多 5 個，只送對方的 IP）。"""
    for ip in guard.unlooked(days):
        _guard_want(ip)
    return guard.stats(days)


@app.get("/api/guard/map")
def guard_map(days: int = 7) -> dict[str, Any]:
    """敲門的來源大概在哪裡（安全頁的世界地圖）：用樹莓派上的 DB-IP 離線資料庫查，不送 IP 出去。"""
    from . import geoip

    st = guard.stats(days)
    return {"ready": hub.geo.ready, "busy": hub.geo.busy, "error": hub.geo.error,
            "points": geoip.points(st.get("sources") or [], hub.geo, evidence.daily(time.time() - days * 86400)) if hub.geo.ready else []}


@app.get("/api/dnsflow")
def dnsflow_get() -> dict[str, Any]:
    """裝置足跡：每台裝置往外連到哪裡（隱私標籤、連線關係圖）。資料是 AdGuard 的查詢紀錄，全部在樹莓派上算。"""
    from . import dnsflow  # noqa: PLC0415

    names = hub.netwatch.ip_names(history=True)  # 7 天內換過 IP 的裝置，舊 IP 也對得到名字
    macs = hub.netwatch.ip_macs(history=True)
    geo = hub.geo if hub.geo.ready else None

    def name_of(ip: str) -> str | None:
        first = ip.split("、")[0]  # 同一台的好幾個 IP 合在一起時，用第一個查名字
        if first.startswith("10.16."):
            return "VPN：從外面連進來的裝置"  # 路由器的 OpenVPN 伺服器發的位址
        if first not in names:
            return None
        cur = hub.secwatch._dev_name(first)
        return names[first] if cur == first else cur  # 現在沒人用這個 IP：用以前那台的名字
    return dnsflow.build(dnsflow.merge(dnsflow.load(DATA_DIR), macs.get), name_of,
                         lambda addr: ((geo.lookup(addr) or {}).get("country") if geo else None))


@app.get("/api/trap")
def trap_status() -> dict[str, Any]:
    """陷阱：最近一週掉進來的、換了 IP 的同一夥、他們試的帳號密碼、病毒位址、假密碼被用。"""
    return trap.status(lambda ip: guard.info.get(ip), guardmod.source_tag)


def _tw_day(s: str | None, end: bool = False) -> float | None:
    """YYYY-MM-DD（台灣時間）→ 那天開始的時間；end=True 給隔天開始。"""
    if not s:
        return None
    try:
        import calendar  # noqa: PLC0415

        t = calendar.timegm(time.strptime(s[:10], "%Y-%m-%d")) - 8 * 3600
    except ValueError as err:
        raise HTTPException(400, "日期要寫成 2026-12-08") from err
    return t + 86400 if end else t


# ---- 資安中心（sechub/）：舊的安全頁還在用的兩塊，原樣轉過去 ----

@app.api_route("/api/routerfw", methods=["GET"])
@app.api_route("/api/routerfw/{rest:path}", methods=["POST"])
@app.api_route("/api/intel", methods=["GET"])
@app.api_route("/api/intel/{rest:path}", methods=["GET", "POST", "PUT"])
async def sec_proxy(request: Request, rest: str = "") -> Response:
    """路由器的封鎖清單（/api/routerfw…）、攻擊情報（/api/intel…）：由資安中心回答。"""
    path = request.url.path + (f"?{request.url.query}" if request.url.query else "")
    try:
        code, raw = await asyncio.to_thread(sec.call, request.method, path, (await request.body()) or None, 180)
    except secbridgemod.SecDown as err:
        raise HTTPException(503, "資安中心現在沒有在跑，等一下再試") from err
    return Response(raw, status_code=code, media_type="application/json")


def _bridge_only(request: Request) -> None:
    """只給樹莓派上的資安中心：本機來的、而且金鑰對。"""
    if not _is_local(request) or not sec.ok(request.headers.get(secbridgemod.HEADER)):
        raise HTTPException(403, "只給資安中心用")


def _bridge_context() -> dict[str, Any]:
    now = time.time()
    with evidence._lock:
        rows = evidence.db.execute("SELECT ip, kind, path FROM visits WHERE kind IN ('trap','cred','canary') AND t >= ?", (now - routerfwmod.TRAP_DAYS * 86400,)).fetchall()
    labels = store.data.get("net_devices") or {}
    guess = store.data.get("net_probe") or {}
    plug_names = {k: "、".join(hub.name(hub.plugs[p]) for p in e.plugs if p in hub.plugs) for k, e in list(hub.devices.items())}
    macs = {m.upper(): (labels.get(m) or {}).get("label") or plug_names.get(m) or (guess.get(m) or {}).get("guess") or hub.router.name_of(m) for m in {*labels, *hub.router.clients}}
    macs |= {link.upper(): macs[m.upper()] for link, m in hub.router.alias.items() if macs.get(m.upper())}
    cfg = store.data["settings"].get("router") or {}
    personal = {m.upper() for p in store.data["people"] for m in p["macs"]} | {str(d["mac"]).upper() for d in auth.devices if d.get("mac")}
    probes = store.data.get("net_probe") or {}
    now_ip = hub.netwatch.ip_macs()
    ips = {m: ip for ip, m in now_ip.items()}
    devs = [{"mac": m, "name": macs.get(m) or m, "ip": ips.get(m), "vendor": (hub.router.names.get(m) or {}).get("vendor"), "kind": (probes.get(m) or {}).get("kind"), "plug": m in hub.devices,
             "personal": m in personal or bool((labels.get(m) or {}).get("trusted")) or bool(int(m[:2], 16) & 2)}  # 隨機 MAC 的是手機、平板
            for m in sorted({*labels, *hub.router.clients}) if re.fullmatch(r"(?:[0-9A-F]{2}:){5}[0-9A-F]{2}", m)]
    vers = [str(i.get("what") or "") for i in (hub.secwatch.s.get("versions") or {}).get("items") or []]
    models = sorted({*(w.split()[-1] for w in vers if w), *((hub.secwatch.s.get("cve") or {}).get("models") or [])})
    return {
        "devs": devs, "models": [m for m in models if re.search(r"\d", m)],
        "family": _fw_family(now), "attack": routerfwmod.attackers(rows, lambda ip: remotemod.is_outside(ip) and ip not in guard.mine),
        "mine": sorted(guard.mine), "home": sorted(_home_ips()), "wan_ip": (hub.netwatch.router_raw or {}).get("wan_ip"),
        "macs": {k: v for k, v in macs.items() if v}, "ips": hub.netwatch.ip_names(), "names": sorted(_public_names()),
        "router": {k: cfg.get(k) for k in ("host", "user", "port")}, "ai": bool(assistant.configured),
    }


@app.get("/api/bridge/context")
async def bridge_context(request: Request) -> dict[str, Any]:
    """資安中心要知道的：家人用過的 IP（不能封）、陷阱裡的攻擊者、裝置名稱、路由器怎麼連（沒有密碼，用金鑰檔）。"""
    _bridge_only(request)
    return await asyncio.to_thread(_bridge_context)


@app.get("/api/bridge/flows")
async def bridge_flows(request: Request) -> dict[str, Any]:
    """每台裝置最近 7 天查了哪些網址（AdGuard，每小時整理）。只給機器的；個人的手機、電腦不給。"""
    from . import dnsflow  # noqa: PLC0415

    _bridge_only(request)
    macs = hub.netwatch.ip_macs()
    ok = {d["mac"] for d in (await asyncio.to_thread(_bridge_context))["devs"] if not d["personal"]}
    raw = await asyncio.to_thread(dnsflow.load, DATA_DIR)
    return {"at": raw.get("at") or 0, "devices": {ip: v for ip, v in (raw.get("devices") or {}).items() if macs.get(ip) in ok}, "macs": {ip: m for ip, m in macs.items() if m in ok}}


@app.post("/api/bridge/check")
async def bridge_check(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """這個來源（IP＋通行證）是不是認得的裝置；規則跟家庭中控在家裡用時一樣。"""
    _bridge_only(request)
    ip = str(body.get("ip") or "")
    if not ip or remotemod.is_outside(ip):
        return {"ok": False}
    device = auth.check(str(body.get("token") or "") or None) or _trusted_ip(ip)
    return {"ok": True, "id": device["id"], "name": device["name"]} if device else {"ok": False}


@app.post("/api/bridge/notify")
async def bridge_notify(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    _bridge_only(request)
    level = body.get("level") if body.get("level") in ("default", "high", "urgent") else "default"
    tab = body.get("tab") if body.get("tab") in SEC_TABS else "story"
    hub.notifier.sec(str(body.get("title") or "")[:120], str(body.get("text") or "")[:1000], level, tab)
    return {"ok": True}


@app.post("/api/bridge/claude")
async def bridge_claude(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """資安中心請 Claude 看（週報、即時分析）：金鑰、每月上限、遮掉家裡位址都在這邊。"""
    from . import secai  # noqa: PLC0415

    _bridge_only(request)
    if not assistant.configured:
        raise HTTPException(409, "還沒設定 Claude 的金鑰")
    data = secai.redact(str(body.get("data") or ""), _home_ips() or _public_names(), hub.secwatch._ai_names())
    try:
        if body.get("what") == "weekly":
            return (await secai.weekly(assistant, data))[0]
        if body.get("what") == "analyze":
            return (await secai.analyze(assistant, data, HOME_GEAR))[0]
    except Exception as err:  # noqa: BLE001
        raise HTTPException(409, str(err)[:200]) from err
    raise HTTPException(400, "不知道要看什麼")


@app.post("/api/bridge/explained")
async def bridge_explained(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """資安中心確認過這一筆不用家人判斷（例如打的是誘餌）：{"t", "title", "text"}。家人標過的不動。"""
    _bridge_only(request)
    f = next((f for f in hub.secwatch.s["findings"] if f["t"] == body.get("t") and f["title"] == body.get("title")), None)
    if not f or f.get("mark") or f["kind"] != "router":
        return {"ok": False}
    if not f.get("bg"):
        f["bg"] = True
        f["detail"] = f"{f['detail']}。{str(body.get('text') or '')[:200]}"
        hub.secwatch.save()
    return {"ok": True}


@app.post("/api/bridge/nas")
async def bridge_nas(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """資安中心知道的 NAS 版本：安全分數、DSM 漏洞用它比對。"""
    _bridge_only(request)
    hub.secwatch.nas_known([r for r in body.get("nas") or [] if isinstance(r, dict)])
    return {"ok": True}


@app.post("/api/bridge/unblocked")
async def bridge_unblocked(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """在資安中心解除了 Claude 自動封鎖的來源：安全巡查那幾筆標「已解除」。"""
    _bridge_only(request)
    for f in hub.secwatch.s["findings"]:
        if (f.get("block") or {}).get("ip") == body.get("ip") and not f["block"].get("off"):
            f["block"]["off"] = round(time.time())
    hub.secwatch.save()
    return {"ok": True}


@app.post("/api/bridge/evidence")
async def bridge_evidence(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """資安中心收證據：入口的每一筆（visit 之後的，一次最多 2000）和安全巡查的紀錄（finding 之後的）。"""
    _bridge_only(request)
    after, since = int(body.get("visit") or 0), float(body.get("finding") or 0)

    def read() -> dict[str, Any]:
        with evidence._lock:
            rows = evidence.db.execute(f"SELECT id, {', '.join(evidencemod.COLS)} FROM visits WHERE id > ? ORDER BY id LIMIT 2000", (after,)).fetchall()
        found = [f for f in hub.secwatch.s["findings"] if f["t"] > since]
        return {"visits": [{k: v for k, v in zip(evidencemod.COLS, r[1:]) if v is not None} for r in rows], "visit": rows[-1][0] if rows else after,
                "findings": [{k: f.get(k) for k in ("t", "kind", "title", "detail", "src", "where") if f.get(k)} for f in found], "finding": max([since, *(f["t"] for f in found)])}
    return await asyncio.to_thread(read)


@app.post("/api/bridge/vault")
async def bridge_vault(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """資安中心的證據寫到 NAS：{"do": "append", "name", "at", "data"}（檔案剛好是 at 這麼長才往後加）、{"do": "hash", "name"}。不能改、不能刪。"""
    _bridge_only(request)
    try:
        return await asyncio.to_thread(secbridgemod.nas_vault, body)
    except (OSError, ValueError, RuntimeError) as err:
        raise HTTPException(503, f"NAS：{err}") from err


@app.get("/api/bridge/cert")
async def bridge_cert(request: Request) -> dict[str, str]:
    """資安中心用同一張憑證（只走本機；根憑證的私鑰不給）。"""
    _bridge_only(request)
    d = DATA_DIR / "tls"

    def read(name: str) -> str:
        try:
            return (d / name).read_text("utf-8")
        except OSError:
            return ""
    out = {n: await asyncio.to_thread(read, n) for n in ("server.crt", "server.key", "public.crt", "public.key")}
    if not out["server.crt"] or not out["server.key"]:
        raise HTTPException(503, "憑證還沒好")
    return {**out, "host": remote.sync_host() or ""}


@app.get("/api/evidence")
def evidence_query(ip: str | None = None, frm: str | None = Query(None, alias="from"), to: str | None = None) -> dict[str, Any]:
    """證據：外面每一筆連線。最多回 500 筆（最新的在前）；全部要用 CSV 下載。"""
    rows = evidence.query(ip.strip() if ip else None, _tw_day(frm), _tw_day(to, end=True))
    return {**evidence.status(), "rows": rows, "limit": evidencemod.LIMIT}


@app.get("/api/evidence.csv")
def evidence_csv(ip: str | None = None, frm: str | None = Query(None, alias="from"), to: str | None = None) -> Response:
    text = evidence.csv(ip.strip() if ip else None, _tw_day(frm), _tw_day(to, end=True))
    return Response("\ufeff" + text, media_type="text/csv; charset=utf-8", headers={"Content-Disposition": 'attachment; filename="evidence.csv"'})


@app.get("/api/recon")
def recon_status() -> dict[str, Any]:
    """慢慢偵察：一年的精簡紀錄裡，現在看得到的樣子（碰絆線、猜到 App 名稱、知道網址的陌生人、好幾週回來、網址越試越多）。"""
    return recon.status(_recon_signals(), recon.mix(_guard_info, _research))


def _guard_info(ip: str) -> dict[str, Any] | None:
    return guard.info.get(ip)


def _research(ip: str) -> bool:
    return ip in guard.info and guardmod.source_tag(guard.info[ip]) == "research"


def _recon_signals() -> list[dict[str, Any]]:
    return recon.analyze(_guard_info, _research, set(guard.mine), lambda fp: (trap.groups.get(fp) or {}).get("ua"))


@app.get("/api/trap/report/{ip}")
async def trap_report(ip: str) -> dict[str, Any]:
    """給這個來源網路業者的英文檢舉信（收件人是登記的檢舉信箱）。只準備，不會寄；屋主自己寄。"""
    if not guard.known(ip):
        try:
            await asyncio.wait_for(_guard_lookup(ip), 12)
        except Exception:  # noqa: BLE001
            pass
    try:
        return trap.report(ip, guard.info.get(ip))
    except KeyError:
        raise HTTPException(404, "App 的誘餌裡沒有這個來源") from None


@app.post("/api/guard/mine")
def guard_mine(body: dict = Body(...)) -> dict[str, Any]:
    """{"ip", "on"}：這個來源是家人（分析裡不算成攻擊；不會因此免封鎖）。"""
    ip = str(body.get("ip") or "")
    if not any(e["ip"] == ip for e in guard.log) and not any(ip in (d.get("blocked") or {}) for d in guard.daily.values()):
        raise HTTPException(404, "紀錄裡沒有這個來源")
    guard.set_mine(ip, body.get("on") is not False)
    return guard.stats(int(body.get("days") or 1))


@app.post("/api/guard/lookup/{ip}")
async def guard_lookup(ip: str) -> dict[str, Any]:
    """查這個來源的公開登記資料（國家、單位、檢舉信箱）。會連到外面的 IP 登記機構，只送這個 IP。"""
    if not any(e["ip"] == ip for e in guard.log) and ip not in guard.bans and not any(ip in (d.get("blocked") or {}) for d in guard.daily.values()):
        raise HTTPException(404, "紀錄裡沒有這個來源")
    try:
        await asyncio.wait_for(_guard_lookup(ip), 12)
    except Exception as err:  # noqa: BLE001
        raise HTTPException(502, "查不到這個來源的登記資料") from err
    return guard_status()


@app.put("/api/guard")
def guard_set(body: dict = Body(...)) -> dict[str, Any]:
    """{"ai": bool}：封鎖、通行證可能外流時，要不要請 Claude 判讀（會把紀錄送到 Anthropic）。"""
    if not isinstance(body.get("ai"), bool):
        raise HTTPException(400, "設定的值不對")
    if body["ai"] and not hub.assistant.configured:
        raise HTTPException(400, "還沒設定 Claude 金鑰：到設定 → 外部服務與隱私")
    guard.set_ai(body["ai"])
    return guard_status()


@app.delete("/api/guard/bans/{ip}")
def guard_unban(ip: str) -> dict[str, Any]:
    if not guard.unban(ip):
        raise HTTPException(404, "這個來源沒有被封鎖")
    return guard_status()


@app.get("/api/auth/active")
def auth_active() -> dict[str, Any]:
    """畫面回報「有人在用」（滑、點、打字）：外面的閒置時間從這裡重新算（在驗證那一層記的，這裡不用做事）。"""
    return {"ok": True}


@app.post("/api/auth/logout")
def auth_logout(request: Request) -> dict[str, Any]:
    """登出這台：忘掉它按過指紋，下次從外面連要重按。配對、通行金鑰都留著（整台拿掉是 DELETE /api/auth/devices/{id}）。"""
    device = getattr(request.state, "device", None)
    paired = bool(device) and "hash" in device
    if paired:
        device.pop("pk_at", None)
        device.pop("pk_key", None)
        device.pop("boot_until", None)
        auth.save()
    return {"ok": True, "paired": paired, "outside": bool(request.client) and remotemod.is_outside(request.client.host)}


@app.post("/api/passkeys/auth/options")
def passkeys_auth_options(request: Request) -> dict[str, Any]:
    host, _origin = _pk_rp(request)
    try:
        return passkeys.auth_options(_pk_who(request), host)
    except passkeymod.PasskeyError as err:
        raise HTTPException(400, str(err)) from err


@app.post("/api/passkeys/auth")
def passkeys_auth(request: Request, body: dict = Body(...)) -> Response:
    """按了指紋：簽名對了，這台裝置在一段時間內從外面連都不用再按；通行證順便換新（舊的馬上失效）。"""
    host, origin = _pk_rp(request)
    try:
        key = passkeys.verify(_pk_who(request), host, origin, body.get("credential") or {})
    except passkeymod.PasskeyError as err:
        _guard_fail(request, "passkey")
        raise HTTPException(403, str(err)) from err
    device = getattr(request.state, "device", None)
    response = JSONResponse({"ok": True, "key": key["name"], "left": passkeys.minutes * 60})
    if device and "hash" in device:  # 配對過的裝置（Wi-Fi 自動認得的、樹莓派本機只是試按，不用記）
        first_out = not device.get("pk_out_at")
        new_key = device.get("pk_key") not in (None, key["id"])
        device["pk_at"] = round(time.time())
        device["pk_key"] = key["id"]
        outside = bool(request.client and remotemod.is_outside(request.client.host))
        if outside:
            device["pk_out_at"] = device["pk_at"]
        if _bind_key(device, body.get("pub")):  # 剛按過指紋：順便綁（或換）這個瀏覽器的裝置金鑰
            _set_proof(response, request, device)
        cookie = request.cookies.get(authmod.COOKIE)
        if cookie and auth.is_current(device, cookie):
            _set_token(response, request, auth.rotate(device, grace=0))
        else:
            auth.save()
        if outside:
            guard.event(request.client.host, "login", device["name"])  # 每一次都記在家裡狀況 → 安全
        # 自己天天在外面按指紋不用每次通知：只有這台第一次從外面登入、或改用另一把通行金鑰時才通知
        if outside and (first_out or new_key):
            hub.notifier.send("在外面用通行金鑰登入", f"「{device['name']}」在外面用「{key['name']}」確認了身分。不是你的話到設定 → 裝置與權限 按「讓所有裝置重新驗證」")
    return response


@app.get("/api/remote")
def remote_status() -> dict[str, Any]:
    """在外面用：網址、路由器有沒有轉送、憑證有沒有包含網址。"""
    try:
        cert = tlsmod.info(DATA_DIR) if HTTPS_PORT else {}
    except Exception:  # noqa: BLE001
        cert = {}
    try:
        public = tlsmod.public_info(DATA_DIR, remote.sync_host()) if HTTPS_PORT else None
    except Exception:  # noqa: BLE001
        public = None
    return remote.status(cert, public)


@app.put("/api/remote")
def remote_set(body: dict = Body(...)) -> dict[str, Any]:
    remote.set(body)
    return remote_status()


@app.delete("/api/auth/devices/{device_id}")
async def auth_remove(device_id: str) -> dict[str, Any]:
    if not auth.remove(device_id):
        raise HTTPException(404, "找不到這台裝置")
    return {"ok": True}


# ---- 健康檢查、版本、備份 ----


@app.get("/api/health")
async def health(request: Request) -> Response:
    ok = hub.watchdog.healthy()
    if request.client and remotemod.is_outside(request.client.host):  # 外面不用驗證就問得到：只說活著沒，不說版本
        return JSONResponse({"ok": ok}, status_code=200 if ok else 503)
    return JSONResponse(
        {"ok": ok, "version": APP_VERSION, "stalled_s": round(hub.watchdog.stalled_for(), 1)},
        status_code=200 if ok else 503,
    )


@app.post("/api/backup")
async def backup_now() -> dict[str, Any]:
    if hub.backup.busy:
        raise HTTPException(409, "正在備份")
    hub.backup.busy = True
    result = await asyncio.to_thread(hub.backup.run)
    await hub.changed()
    if not result.get("ok"):
        raise HTTPException(500, result.get("error") or "備份失敗")
    return result


# ---- 狀態 ----


@app.get("/api/state")
async def state() -> dict[str, Any]:
    return hub.snapshot()


@app.get("/api/events")
async def events(request: Request) -> StreamingResponse:
    async def stream():
        version = -1
        while not await request.is_disconnected():
            new = await hub.wait_change(version, timeout=15)
            if new != version:
                version = new
                yield f"data: {json.dumps(hub.snapshot(), ensure_ascii=False)}\n\n"
            else:
                yield ": ping\n\n"  # 讓手機和中間的網路設備知道連線還在

    return StreamingResponse(
        stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# ---- 插座 ----


@app.post("/api/plugs/{plug_id}/power")
async def set_power(plug_id: str, body: dict = Body(...)) -> dict[str, Any]:
    _plug(plug_id)
    SOURCE.set("matter" if body.get("source") == "matter" else "app")
    try:
        await hub.set_power(plug_id, bool(body.get("on")), force=bool(body.get("force")))
    except Locked as err:
        raise HTTPException(423, f"「{err}」已鎖定，要先在裝置詳細解鎖") from err
    except Exception as err:  # noqa: BLE001
        raise HTTPException(502, f"插座沒有回應：{err}") from err
    return {"ok": True}


@app.post("/api/plugs/{plug_id}/timer")
async def set_timer(plug_id: str, body: dict = Body(...)) -> dict[str, Any]:
    _plug(plug_id)
    try:
        seconds = float(body["seconds"]) if "seconds" in body else float(body.get("minutes")) * 60
    except (TypeError, ValueError, KeyError):
        raise HTTPException(400, "請輸入時間") from None
    if not 1 <= seconds <= 24 * 3600:
        raise HTTPException(400, "定時要在 1 秒到 24 小時之間")
    try:
        await hub.set_timer(plug_id, seconds)
    except Locked as err:
        raise HTTPException(423, f"{err}，要先解鎖才能定時") from err
    except Exception as err:  # noqa: BLE001
        raise HTTPException(502, f"插座沒有回應：{err}") from err
    return {"ok": True}


@app.delete("/api/plugs/{plug_id}/timer")
async def cancel_timer(plug_id: str) -> dict[str, Any]:
    _plug(plug_id)
    await hub.cancel_timer(plug_id)
    return {"ok": True}


@app.patch("/api/plugs/{plug_id}")
async def update_plug(plug_id: str, body: dict = Body(...)) -> dict[str, Any]:
    _plug(plug_id)
    meta = store.meta(plug_id)
    if "name" in body:
        name = (body["name"] or "").strip()
        meta.name = name or None
    if "short" in body:
        meta.short = (body["short"] or "").strip()[:8] or None
    if "icon" in body:
        icon = body["icon"] or None
        if icon is not None and icon not in ICONS:
            raise HTTPException(400, "沒有這個圖示")
        meta.icon = icon
    if "room" in body:
        room = body["room"]
        if room is not None and not store.room(room):
            raise HTTPException(400, "沒有這個區域")
        meta.room = room
    for key in ("keep_on", "night", "matter", "risky"):
        if key in body:
            setattr(meta, key, bool(body[key]))
    if "protect" in body:
        if body["protect"] not in ("", "confirm_off", "confirm", "lock"):
            raise HTTPException(400, "防呆設定不對")
        meta.protect = body["protect"]
    if "max_on_s" in body:
        value = body["max_on_s"]
        if value in (None, "", 0):
            meta.max_on_s = None
        else:
            try:
                value = round(float(value))
            except (TypeError, ValueError):
                raise HTTPException(400, "最長開啟時間要是秒數") from None
            if not 1 <= value <= 24 * 3600:
                raise HTTPException(400, "最長開啟時間要在 1 秒到 24 小時之間")
            meta.max_on_s = value
            hub.store.data["timers"].pop(plug_id, None)  # 重新依新的上限算
    # 「常開」和「最長開啟時間」互相矛盾，後設定的為準
    if body.get("keep_on"):
        meta.max_on_s = None
        hub.store.data["timers"].pop(plug_id, None)  # 還在倒數的定時也取消，不然時間到了照樣被關
    elif meta.max_on_s:
        meta.keep_on = False
    if meta.max_on_s and hub.plugs[plug_id].is_on:
        hub._cap_on_time(plug_id)
    if "led" in body:
        try:
            await hub.set_led(plug_id, bool(body["led"]))
        except Exception as err:  # noqa: BLE001
            raise HTTPException(502, f"插座沒有回應：{err}") from err
    store.save()
    hub.mark_native()  # 常開／最長開啟時間會影響寫進插座的排程
    return await _done()


def _batch(done: Any) -> dict[str, Any]:
    """整批動作的回答：做了幾個、哪幾個沒有回應、哪幾個早就連不上所以沒動（畫面要講是哪一顆）。"""
    def names(ids: list[str]) -> list[str]:
        return [hub.name(hub.plugs[p]) for p in ids if p in hub.plugs]
    return {"ok": True, "count": len(done), "failed": names(getattr(done, "failed", [])), "away": names(getattr(done, "away", []))}


@app.post("/api/off")
async def turn_off(body: dict = Body(default={})) -> dict[str, Any]:
    done = await hub.turn_off(
        room=body.get("room"), standby_only=bool(body.get("standby_only")), remember="undo"
    )
    await hub.changed()
    return _batch(done)


@app.post("/api/on")
async def turn_on(body: dict = Body(default={})) -> dict[str, Any]:
    room = body.get("room")
    if not room or not store.room(room):
        raise HTTPException(404, "找不到這個區域")
    done = await hub.turn_on(room, remember="undo")
    await hub.changed()
    return _batch(done)


@app.post("/api/restore")
async def restore() -> dict[str, Any]:
    done = await hub.restore("undo")
    await hub.changed()
    return _batch(done)


@app.post("/api/discover")
async def discover() -> dict[str, Any]:
    await hub.discover()
    return await _done()


# ---- 房間與順序 ----


@app.post("/api/rooms")
async def add_room(body: dict = Body(...)) -> dict[str, Any]:
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "請輸入區域名稱")
    room = store.add_room(name, body.get("icon"))
    await hub.changed()
    return room


@app.patch("/api/rooms/{room_id}")
async def update_room(room_id: str, body: dict = Body(...)) -> dict[str, Any]:
    room = store.room(room_id)
    if not room:
        raise HTTPException(404, "沒有這個區域")
    if body.get("name", "").strip():
        room["name"] = body["name"].strip()
        # 同一個房間在地圖上也有一份名字：一起改，免得兩邊對不上
        for r in (store.data.get("floorplan") or {}).get("rooms") or []:
            if r.get("id") == room_id:
                r["name"] = room["name"][:20]
    if body.get("icon"):
        room["icon"] = body["icon"]
    store.save()
    return await _done()


@app.delete("/api/rooms/{room_id}")
async def delete_room(room_id: str) -> dict[str, Any]:
    store.delete_room(room_id)
    return await _done()


@app.post("/api/order")
async def set_order(body: dict = Body(...)) -> dict[str, Any]:
    if "plugs" in body:
        store.data["plug_order"] = list(dict.fromkeys(body["plugs"]))
    if "rooms" in body:
        by_id = {r["id"]: r for r in store.rooms}
        ordered = [by_id[i] for i in dict.fromkeys(body["rooms"]) if i in by_id]
        ordered += [r for r in store.rooms if r not in ordered]
        store.data["rooms"] = ordered
    if "scenes" in body:
        by_id = {x["id"]: x for x in store.scenes}
        ordered = [by_id[i] for i in dict.fromkeys(body["scenes"]) if i in by_id]
        store.data["scenes"] = ordered + [x for x in store.scenes if x not in ordered]
    store.save()
    return await _done()




# ---- 情境 ----


def _scene_body(body: dict) -> tuple[str, str, dict[str, str], str]:
    name = (body.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "請輸入情境名稱")
    actions = body.get("actions") or {}
    if not isinstance(actions, dict):
        raise HTTPException(400, "actions 格式不對")
    return name, str(body.get("icon") or ""), {str(k): str(v) for k, v in actions.items()}, str(body.get("others") or "keep")


@app.post("/api/scenes")
async def add_scene(body: dict = Body(...)) -> dict[str, Any]:
    scene = store.save_scene(None, *_scene_body(body))
    hub.mark_native()
    await hub.changed()
    return scene


@app.put("/api/scenes/{scene_id}")
async def update_scene(scene_id: str, body: dict = Body(...)) -> dict[str, Any]:
    if not store.scene(scene_id):
        raise HTTPException(404, "沒有這個情境")
    scene = store.save_scene(scene_id, *_scene_body(body))
    hub.mark_native()
    await hub.changed()
    return scene


@app.delete("/api/scenes/{scene_id}")
async def delete_scene(scene_id: str) -> dict[str, Any]:
    store.delete_scene(scene_id)
    for sched in store.schedules:  # 用到這個情境的排程先停用
        if sched["action"] == "scene" and sched.get("scene") == scene_id:
            store.save_schedule(sched["id"], {"enabled": False, "scene": None})
    hub.mark_native()
    return await _done()


@app.post("/api/scenes/{scene_id}/run")
async def run_scene(scene_id: str) -> dict[str, Any]:
    if not store.scene(scene_id):
        raise HTTPException(404, "沒有這個情境")
    done = await hub.run_scene(scene_id, remember="undo")
    await hub.changed()
    return _batch(done)


# ---- 排程 ----


@app.post("/api/schedules")
async def add_schedule(body: dict = Body(...)) -> dict[str, Any]:
    sched = store.save_schedule(None, body)
    hub.mark_native()
    hub.recheck_calendar()  # 剛打開「下雨不執行」：馬上查天氣
    hub.refresh_habits()  # 剛照建議建的排程，建議馬上消失
    await hub.changed()
    return sched


@app.put("/api/schedules/{sched_id}")
async def update_schedule(sched_id: str, body: dict = Body(...)) -> dict[str, Any]:
    try:
        sched = store.save_schedule(sched_id, body)
    except KeyError:
        raise HTTPException(404, "沒有這個排程") from None
    hub.mark_native()
    hub.recheck_calendar()
    await hub.changed()
    return sched


@app.delete("/api/schedules/{sched_id}")
async def delete_schedule(sched_id: str) -> dict[str, Any]:
    store.delete_schedule(sched_id)
    hub.mark_native()
    return await _done()


# ---- 插座本身的功能 ----


# ---- 訊號地圖 ----

FLOORPLAN_IMAGE = DATA_DIR / "floorplan.img"
IMAGE_MAGIC = ((b"\xff\xd8\xff", "image/jpeg"), (b"\x89PNG\r\n\x1a\n", "image/png"), (b"RIFF", "image/webp"))
IMAGE_HEADERS = {"Cache-Control": "no-cache", "X-Content-Type-Options": "nosniff", "Content-Security-Policy": "default-src 'none'; sandbox"}


def _num(v: Any, lo: float, hi: float) -> float:
    try:
        return max(lo, min(hi, float(v)))
    except (TypeError, ValueError):
        raise HTTPException(400, "座標不對") from None


@app.get("/api/floorplan")
async def get_floorplan() -> dict[str, Any]:
    return store.data["floorplan"]


def _fp_room(r: dict, w: float, h: float) -> dict[str, Any]:
    """地圖上的區域；pts = 不是長方形時的轉角（4～24 個點），外框照轉角算。"""
    room: dict[str, Any] = {"id": str(r.get("id"))[:20], "name": str(r.get("name", ""))[:20],
                            "x": _num(r.get("x"), 0, w), "y": _num(r.get("y"), 0, h), "w": _num(r.get("w"), 20, w), "h": _num(r.get("h"), 20, h)}
    pts = r.get("pts")
    if isinstance(pts, list) and 4 < len(pts) <= 24 and all(isinstance(p, (list, tuple)) and len(p) == 2 for p in pts):
        room["pts"] = [[_num(p[0], 0, w), _num(p[1], 0, h)] for p in pts]
        xs, ys = [p[0] for p in room["pts"]], [p[1] for p in room["pts"]]
        room.update(x=min(xs), y=min(ys), w=max(20, max(xs) - min(xs)), h=max(20, max(ys) - min(ys)))
    lb = r.get("label")  # 自己拖過的名稱位置：離區域外框左上角多遠
    if isinstance(lb, (list, tuple)) and len(lb) == 2:
        room["label"] = [_num(lb[0], 0, room["w"]), _num(lb[1], 0, room["h"])]
    return room


@app.put("/api/floorplan")
async def put_floorplan(body: dict = Body(...)) -> dict[str, Any]:
    """{"w","h","meters","objs":[{id,kind,name,x,y,w,d,h,rot,z}],"rooms":[{id,name,x,y,w,h,pts}],"walls":[{id,x1,y1,x2,y2,h,th}],"doors":[{id,wall,t,w,flip}],"items":{key:{x,y,z}},"aps":[{id,name,ssid,z}]}

    meters = 地圖寬度是幾公尺（算距離用）；z = 離地高度（公尺），None = 用預設值。
    """
    fp = store.data["floorplan"]
    w = _num(body.get("w", fp["w"]), 200, 4000)
    h = _num(body.get("h", fp["h"]), 200, 4000)
    if "rooms" in body:
        before = {r.get("id"): r.get("name") for r in fp.get("rooms") or []}
        fp["rooms"] = [_fp_room(r, w, h) for r in body["rooms"][:40]] if body["rooms"] is not None else None
        # 房間的名字有兩份（插座的房間、地圖上的房間，同一個代碼）：在地圖上改了名字，插座那邊跟著改；
        # 地圖送來的是舊名字（沒在這裡改過）就用插座那邊的，兩邊永遠一樣
        for r in fp["rooms"] or []:
            plug_room = store.room(r["id"])
            if plug_room and r["name"] and r["name"] != plug_room["name"]:
                if r["name"] != before.get(r["id"]):
                    plug_room["name"] = r["name"]
                else:
                    r["name"] = plug_room["name"][:20]
    if "walls" in body:  # 實牆：線段
        fp["walls"] = [{"id": str(x.get("id"))[:20], "x1": _num(x.get("x1"), 0, w), "y1": _num(x.get("y1"), 0, h),
                        "x2": _num(x.get("x2"), 0, w), "y2": _num(x.get("y2"), 0, h),
                        **({"h": _num(x["h"], 0.1, 6)} if x.get("h") is not None else {}),
                        **({"th": _num(x["th"], 0.03, 0.6)} if x.get("th") is not None else {})}  # h：這道牆多高（公尺）；沒有 = 到天花板
                       for x in (body["walls"] or [])[:300] if isinstance(x, dict)]
        # 沒有長度的牆（拖出畫布、兩端被壓到同一點）丟掉：畫面上點不到，只會在立體圖留一根柱子
        fp["walls"] = [x for x in fp["walls"] if math.hypot(x["x2"] - x["x1"], x["y2"] - x["y1"]) >= 1]
    if "doors" in body:  # 門窗：開在哪道牆、在牆的哪裡（0～1）、多寬、往哪開；kind：win 一般窗、fwin 落地窗，沒有就是門
        walls = {x["id"] for x in fp.get("walls") or []}
        fp["doors"] = [{"id": str(x.get("id"))[:20], "wall": str(x.get("wall"))[:20], "t": _num(x.get("t"), 0, 1),
                        "w": _num(x.get("w"), 10, 600), "flip": int(_num(x.get("flip") or 0, 0, 3)),
                        **({"kind": x["kind"]} if x.get("kind") in ("win", "fwin") else {}),
                        # 窗：z 窗台離地多高、h 窗本身多高（公尺）；沒填就用預設（一般窗離地 0.9、高 1.2）
                        **({k: _num(x[k], lo, hi) for k, lo, hi in (("z", 0, 2.5), ("h", 0.2, 3))
                            if x.get(k) is not None and (k == "h" or x.get("kind") in ("win", "fwin"))})}  # 門只有高度 h
                       for x in (body["doors"] or [])[:150] if isinstance(x, dict) and str(x.get("wall")) in walls]
    z = lambda v: None if v is None else _num(v, 0, 5)  # noqa: E731
    if "items" in body:
        fp["items"] = {str(k)[:80]: {"x": _num(v.get("x"), 0, w), "y": _num(v.get("y"), 0, h), "z": z(v.get("z"))}
                       for k, v in list((body["items"] or {}).items())[:100]}
    if "aps" in body:
        fp["aps"] = [{"id": str(a.get("id"))[:20], "name": str(a.get("name", ""))[:30],
                      "ssid": str(a["ssid"])[:32] if a.get("ssid") else None,
                      "node": _mac(a.get("node")), "z": z(a.get("z"))}
                     for a in (body["aps"] or [])[:10]]
    if "objs" in body:  # 家具、物件：中心 x,y（地圖單位）；寬 w、深 d、高 h（公尺）；rot 角度；kind 種類（畫成什麼樣子）
        fp["objs"] = [{"id": str(x.get("id"))[:20], "kind": str(x.get("kind") or "box")[:12], "name": str(x.get("name") or "")[:20],
                       "x": _num(x.get("x"), 0, w), "y": _num(x.get("y"), 0, h), "w": _num(x.get("w"), 0.1, 10),
                       "d": _num(x.get("d"), 0.1, 10), "h": _num(x.get("h"), 0.05, 4), "rot": _num(x.get("rot") or 0, 0, 359),
                       "z": _num(x.get("z") or 0, 0, 3),  # z：離地多高（釘在牆上的電視、吊櫃）
                       "plug": str(x["plug"])[:80] if x.get("plug") else None, "manual": bool(x.get("manual")),
                       "watts": _num(x["watts"], 0.5, 5000) if x.get("watts") else None,  # 物件（電器、燈）的瓦數：燈拿來算晚上多亮，之後估用電；瓦數記在物件上，不記在插座上
                       "cct": x.get("cct") if x.get("cct") in ("warm", "neutral", "cool") else None,
                       "cast": str(x["cast"])[:40] if x.get("cast") else None}  # 連到哪台 Chromecast（電視、智慧螢幕照它在不在播）  # 插在哪個插座（那個插座開著，物件就亮、就轉）
                      for x in (body["objs"] or [])[:200] if isinstance(x, dict)]
    if "meters" in body:
        fp["meters"] = _num(body["meters"], 2, 100)
    if body.get("ceil") is not None:  # 天花板多高（公尺）：立體地圖的牆畫到這裡
        fp["ceil"] = _num(body["ceil"], 2, 6)
    if "auto_nodes" in body:  # 已經自動放過的路由器（使用者刪掉的不會再出現）
        fp["auto_nodes"] = [m for m in (_mac(x) for x in (body["auto_nodes"] or [])[:10]) if m]
    fp["w"], fp["h"] = w, h
    store.save()
    return fp


@app.post("/api/floorplan/image")
async def put_floorplan_image(body: dict = Body(...)) -> dict[str, Any]:
    """平面圖底圖：{"data": "data:image/png;base64,..."}（最大 5 MB）。"""
    import base64
    import binascii
    data = str(body.get("data", ""))
    if ";base64," not in data:
        raise HTTPException(400, "請上傳圖片")
    try:
        raw = base64.b64decode(data.split(",", 1)[1], validate=True)
    except (binascii.Error, ValueError):
        raise HTTPException(400, "請上傳圖片") from None
    if len(raw) > 5 * 1024 * 1024:
        raise HTTPException(400, "圖片太大（最大 5 MB）")
    # 只收點陣圖，而且看檔案內容判斷，不相信上傳者說的格式（SVG 之類能夾帶程式碼的一律不收）
    mime = next((m for sig, m in IMAGE_MAGIC if raw.startswith(sig)), None)
    if mime == "image/webp" and raw[8:12] != b"WEBP":
        mime = None
    if not mime:
        raise HTTPException(400, "只能上傳 JPEG、PNG 或 WebP 圖片")
    FLOORPLAN_IMAGE.write_bytes(raw)
    store.data["floorplan"]["image"] = mime + "|" + str(int(time.time()))
    store.save()
    return store.data["floorplan"]


@app.delete("/api/floorplan/image")
async def delete_floorplan_image() -> dict[str, Any]:
    FLOORPLAN_IMAGE.unlink(missing_ok=True)
    store.data["floorplan"]["image"] = None
    store.save()
    return store.data["floorplan"]


@app.get("/api/floorplan/image")
async def floorplan_image() -> Response:
    img = store.data["floorplan"].get("image")
    if not img or not FLOORPLAN_IMAGE.exists():
        raise HTTPException(404, "沒有平面圖")
    mime = img.split("|")[0]
    if mime not in {m for _, m in IMAGE_MAGIC}:
        raise HTTPException(404, "沒有平面圖")
    return FileResponse(FLOORPLAN_IMAGE, media_type=mime, headers=IMAGE_HEADERS)


@app.post("/api/habits/dismiss")
async def dismiss_habit(body: dict = Body(...)) -> dict[str, Any]:
    """排程建議按「不用」：之後不再建議。"""
    key = str(body.get("key", ""))[:120]
    lst = store.data["settings"].setdefault("habit_dismissed", [])
    if key and key not in lst:
        lst.append(key)
        del lst[:-200]
        store.save()
    hub.habits = [s for s in hub.habits if s["key"] != key]
    await hub.changed()
    return {"ok": True}


@app.get("/manifest.webmanifest")
async def manifest() -> Response:
    """加入主畫面用；長按圖示會出現前 4 個情境的捷徑（Android、電腦版 Chrome）。"""
    data = json.loads((STATIC / "manifest.webmanifest").read_text("utf-8"))
    data["shortcuts"] = [
        {"name": sc["name"], "short_name": sc["name"], "url": f"/?run={sc['id']}",
         "icons": [{"src": "/static/icon-192.png", "sizes": "192x192", "type": "image/png"}]}
        for sc in store.scenes[:4]
    ]
    return Response(json.dumps(data, ensure_ascii=False), media_type="application/manifest+json", headers={"Cache-Control": "no-cache"})


@app.get("/api/sensing")
async def sensing(minutes: int = 60, range: str = "1h", lite: bool = False) -> dict[str, Any]:  # noqa: A002
    """Wi-Fi 感測（實驗）：每台插座每分鐘的訊號強度和擾動；range = 24h／7d／30d 看長期紀錄。

    lite=1（地圖每 10 秒用）：只要現在的擾動、房間動靜、網路裝置的連線摘要，不要每分鐘的紀錄。
    """
    if range in hub.SENSE_RANGES:
        return await hub.sense_history(range)
    return hub.sensing_report(max(5, min(60, minutes)), lite=lite)


@app.get("/api/motion-rules")
async def motion_rules() -> dict[str, Any]:
    """動靜自動化：房間有人走動就開插座，沒動靜幾分鐘後關掉。"""
    return {"rules": store.data.get("motion_rules") or [], "state": hub.motion_rules_state()}


def _hm(v: Any) -> str:
    v = str(v or "")
    return v if re.fullmatch(r"([01]\d|2[0-3]):[0-5]\d", v) else ""


@app.put("/api/motion-rules")
async def set_motion_rules(body: dict = Body(...)) -> dict[str, Any]:
    rooms = {r["id"] for r in (store.data.get("floorplan") or {}).get("rooms") or []}
    rules = []
    for x in (body.get("rules") or [])[:20]:
        if not isinstance(x, dict) or x.get("room") not in rooms or x.get("plug") not in hub.plugs:
            continue
        start, end = _hm(x.get("start")), _hm(x.get("end"))
        if not start or not end:
            start = end = ""
        rules.append({"id": str(x.get("id") or uuid.uuid4().hex[:8])[:20], "room": x["room"], "plug": x["plug"], "start": start, "end": end,
                      "off_min": int(_num(x.get("off_min") or 5, 1, 120)), "need_home": bool(x.get("need_home", True)),
                      "enabled": bool(x.get("enabled", True))})
    store.data["motion_rules"] = rules
    store.save()
    return await motion_rules()


# ---- 回家自動開：誰（的手機連上 Wi-Fi）回家 → 打開插座或執行情境 ----

def _arrive_out() -> dict[str, Any]:
    return {"rules": store.data.get("arrive_rules") or [], "suggestions": hub.arrive_suggestions()}


def _arrive_clean(x: dict[str, Any], old: dict[str, Any] | None = None) -> dict[str, Any]:
    """檢查、整理一條規則；不對的地方回 400（說明哪裡不對）。"""
    r = arrive_rule(**(old or {}))
    people = {p["id"] for p in store.data["people"]}
    if "who" in x:
        if x["who"] != "any" and x["who"] not in people:
            raise HTTPException(400, "找不到這位家人")
        r["who"] = x["who"]
    for k in ("enabled",):
        if k in x:
            r[k] = bool(x[k])
    if "when" in x:
        if x["when"] not in ("all", "dark", "range"):
            raise HTTPException(400, "時段不對")
        r["when"] = x["when"]
    if "start" in x or "end" in x:
        r["start"], r["end"] = _hm(x.get("start", r["start"])), _hm(x.get("end", r["end"]))
    if r["when"] == "range" and (not r["start"] or not r["end"] or r["start"] == r["end"]):
        raise HTTPException(400, "自訂時段要填開始和結束時間")
    if "days" in x:
        if x["days"] not in ("all", "weekday", "weekend"):
            raise HTTPException(400, "哪幾天不對")
        r["days"] = x["days"]
    if "kind" in x:
        if x["kind"] not in ("plugs", "scene"):
            raise HTTPException(400, "要做的事不對")
        r["kind"] = x["kind"]
    if "plugs" in x:
        r["plugs"] = [p for p in dict.fromkeys(x["plugs"] or []) if p in hub.plugs][:20]
    if "scene" in x:
        r["scene"] = x["scene"] if x["scene"] and store.scene(x["scene"]) else None
    if "for_min" in x:
        r["for_min"] = int(_num(x["for_min"] or 0, 0, 720))
    if "lights_dark" in x:
        r["lights_dark"] = bool(x["lights_dark"])
    if r["kind"] == "plugs" and not r["plugs"]:
        raise HTTPException(400, "至少選一個插座")
    if r["kind"] == "scene" and not r["scene"]:
        raise HTTPException(400, "請選一個情境")
    return r


@app.get("/api/arrive-rules")
async def arrive_rules() -> dict[str, Any]:
    return _arrive_out()


@app.post("/api/arrive-rules")
async def add_arrive_rule(body: dict = Body(...)) -> dict[str, Any]:
    rules = store.data.get("arrive_rules") or []
    if len(rules) >= 30:
        raise HTTPException(400, "規則最多 30 條")
    rules.append(_arrive_clean(body))
    store.data["arrive_rules"] = rules
    store.save()
    return _arrive_out()


@app.put("/api/arrive-rules/{rid}")
async def edit_arrive_rule(rid: str, body: dict = Body(...)) -> dict[str, Any]:
    rules = store.data.get("arrive_rules") or []
    for i, r in enumerate(rules):
        if r["id"] == rid:
            rules[i] = _arrive_clean(body, r)
            store.save()
            return _arrive_out()
    raise HTTPException(404, "找不到這條規則")


@app.delete("/api/arrive-rules/{rid}")
async def del_arrive_rule(rid: str) -> dict[str, Any]:
    rules = store.data.get("arrive_rules") or []
    store.data["arrive_rules"] = [r for r in rules if r["id"] != rid]
    if len(store.data["arrive_rules"]) == len(rules):
        raise HTTPException(404, "找不到這條規則")
    store.save()
    return _arrive_out()


@app.get("/api/sensing/replay")
async def sensing_replay(hours: int = 24) -> dict[str, Any]:
    """動靜回放：每 5 分鐘一格，每台裝置的擾動、每個房間的分數。"""
    return await hub.sensing_replay(max(1, min(48, hours)))


@app.get("/api/sensing/week")
async def sensing_week(days: int = 28) -> dict[str, Any]:
    """一週動靜：最近 days 天（7～30），每間房每個「星期幾 × 幾點」有動靜的比例。"""
    return await hub.sensing_week(max(7, min(30, days)))


# ---- 網路攝影機（認人）----
# 看畫面、改攝影機設定：只有「可以看攝影機」名單裡的裝置（樹莓派本機除外）。
# 名單是空的時候沒有人能看；用送到手機通知的驗證碼開通第一台，之後由有權限的人勾選。


def _me(request: Request) -> str | None:
    """發出請求的是哪台裝置：配對的裝置 ID、家人手機的「mac:…」；樹莓派本機回 "local"。"""
    if _is_local(request):
        return "local"
    device = getattr(request.state, "device", None)
    return device["id"] if device else None


def _same(dev_id: str) -> set[str]:
    """同一台裝置的所有代號：配對記錄（家裡 IP 那筆、網址那筆）↔ 它的 MAC（家人手機、不用配對的裝置用「mac:…」）。"""
    return devmod.same(dev_id, auth.devices, trusted_devices())


def _can_view(request: Request) -> bool:
    me = _me(request)
    return me == "local" or (me is not None and bool(_same(me) & set(hub.cameras.viewers)))


def _need_view(request: Request) -> None:
    if not _can_view(request):
        raise HTTPException(403, "這台裝置沒有看攝影機的權限")


def _camera_candidates() -> list[dict[str, Any]]:
    """可以給權限的裝置：配對過的、家人的手機和信任的裝置。同一支手機（配對時記下的 MAC 一樣）合併成一個。"""
    trusted = trusted_devices()
    out: list[dict[str, Any]] = []
    used: set[str] = set()
    for d in auth.devices:
        mac = d.get("mac")
        if mac and mac in trusted:
            used.add(mac)
            out.append({"id": d["id"], "name": f"{d['name']}（{trusted[mac]}）", "kind": "paired", "ids": [d["id"], f"mac:{mac}"]})
        else:
            out.append({"id": d["id"], "name": d["name"], "kind": "paired", "ids": [d["id"]]})
    out += [{"id": f"mac:{m}", "name": n, "kind": "trusted", "ids": [f"mac:{m}"]} for m, n in trusted.items() if m not in used]
    return out


def _camera_access(request: Request) -> dict[str, Any]:
    can = _can_view(request)
    cands = _camera_candidates()
    me = _me(request)
    me = next((c["id"] for c in cands if me in c["ids"]), me)  # 合併後的代號（畫面標「這台」用）
    acc: dict[str, Any] = {"can_view": can, "me": me, "count": len(hub.cameras.viewers)}
    if can:
        viewers = set(hub.cameras.viewers)
        # 名單用合併後的代號表示：同一台裝置任一個代號有權限就算有
        acc["viewers"] = [{"id": c["id"], "name": c["name"]} for c in cands if viewers & set(c["ids"])]
        known = {i for c in cands for i in c["ids"]}
        acc["viewers"] += [{"id": v, "name": "已移除的裝置"} for v in hub.cameras.viewers if v not in known]
        acc["candidates"] = [{k: c[k] for k in ("id", "name", "kind")} for c in cands]
    return acc


_cam_code_sent: float | None = None


@app.get("/api/cameras")
def cameras_list(request: Request) -> dict[str, Any]:
    """攝影機清單和現在有沒有看到人（不含帳密）；access：這台裝置能不能看畫面、誰可以看。"""
    cams = [{**c, "stuck": hub.stuck_report(c["id"])} for c in hub.cameras.public()]
    return {"cameras": cams, "access": _camera_access(request)}


@app.post("/api/cameras/{cam_id}/ignore-stuck")
async def cameras_ignore_stuck(cam_id: str, request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """把一直沒動的「人」那一塊加進「不要看的地方」：{"box": [x, y, w, h]}（用 /api/cameras 給的 stuck 框）。"""
    _need_view(request)
    cam = hub.cameras.get(cam_id)
    if not cam:
        raise HTTPException(404, "找不到這台攝影機")
    box = body.get("box")
    if not (isinstance(box, list) and len(box) == 4 and all(isinstance(v, (int, float)) and 0 <= v <= 1 for v in box)):
        raise HTTPException(400, "box 要是 0～1 的 [x, y, w, h]")
    if len(cam.get("ignore") or []) >= 6:
        raise HTTPException(409, "不要看的地方最多 6 塊：先到攝影機的「畫面」刪掉用不到的")
    cam["ignore"] = [*(cam.get("ignore") or []), stuck_mod.ignore_poly([float(v) for v in box])]
    hub.drop_stuck(cam_id, box)
    hub.cameras.save()
    return {"ok": True, "ignore": cam["ignore"]}


@app.put("/api/cameras/access")
async def cameras_access(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """改「可以看攝影機」的名單：{"viewers": [裝置 ID…]}（只有已經有權限的裝置能改）。"""
    _need_view(request)
    ids = {c["id"]: c["ids"] for c in _camera_candidates()}
    # 選了合併的那一個：同一台裝置的所有代號都算有權限
    hub.cameras.viewers = list(dict.fromkeys(i for v in body.get("viewers") or [] if str(v) in ids for i in ids[str(v)]))
    hub.cameras.save()
    return {"access": _camera_access(request)}


@app.post("/api/cameras/access/send-code")
async def cameras_access_code(request: Request) -> dict[str, Any]:
    """把開通看攝影機的驗證碼送到手機通知（LINE），也印在伺服器紀錄裡。"""
    global _cam_code_sent
    if _me(request) is None:
        raise HTTPException(401, "這台裝置還沒配對")
    if hub.cameras.viewers:  # 平常由已經有權限的裝置在「裝置」清單打開；驗證碼只在「沒有任何裝置能看」時救急
        raise HTTPException(409, "已經有裝置可以看攝影機：請在那台的「設定 → 裝置」把這台的「看攝影機」打開")
    if _cam_code_sent is not None and time.monotonic() - _cam_code_sent < 60:
        raise HTTPException(429, "剛剛送過了，1 分鐘後再試")
    _cam_code_sent = time.monotonic()
    code = hub.cameras.code.new()
    _LOGGER.warning("看攝影機的驗證碼：%s（10 分鐘內有效）", code)
    hub.notifier.send("看攝影機畫面的驗證碼", f"{code}\n10 分鐘內有效。不是你要求的話，不要告訴別人", "high")
    return {"ok": True}


@app.post("/api/cameras/access/claim")
async def cameras_access_claim(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """輸入驗證碼：對了就把這台裝置加進「可以看攝影機」的名單。"""
    me = _me(request)
    if me is None or me == "local":
        raise HTTPException(400, "這台裝置不能開通")
    if hub.cameras.viewers:
        raise HTTPException(409, "已經有裝置可以看攝影機：請在那台的「設定 → 裝置」把這台的「看攝影機」打開")
    if hub.cameras.code.locked_for():
        raise HTTPException(429, f"輸錯太多次，{hub.cameras.code.locked_for() // 60 + 1} 分鐘後再試")
    if not hub.cameras.code.claim(str(body.get("code") or "")):
        raise HTTPException(400, "驗證碼不對或已經過期")
    if me not in hub.cameras.viewers:
        hub.cameras.viewers.append(me)
        hub.cameras.save()
    name = next((c["name"] for c in _camera_candidates() if me in c["ids"]), me)
    hub.notifier.send("有裝置開通了攝影機畫面", f"{name} 現在可以看攝影機畫面了。不是你開通的話，到設定 → 攝影機把它拿掉")
    return {"access": _camera_access(request)}


@app.post("/api/cameras")
async def cameras_add(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """新增攝影機：{"host", "port", "user", "pwd", "name"}；先登入看看，帳密錯就不加。"""
    _need_view(request)
    host = str(body.get("host") or "").strip()
    if not host:
        raise HTTPException(400, "請填攝影機的 IP")
    if not _lan_ip(host):
        raise HTTPException(400, "攝影機要填家裡網路的 IP，例如 10.0.2.50")
    cam = {"host": host, "port": int(body.get("port") or 88), "user": str(body.get("user") or ""), "pwd": str(body.get("pwd") or "")}
    try:
        info = await asyncio.to_thread(camera_mod.dev_info, cam)
    except Exception as err:  # noqa: BLE001
        raise HTTPException(400, f"連不上攝影機：{err}") from None
    cam.update(id=uuid.uuid4().hex[:8], name=str(body.get("name") or info["name"] or host), model=info["model"],
               room=None, enabled=True, alert=True)
    hub.cameras.list.append(cam)
    hub.cameras.save()
    await hub.changed()
    return {"camera": next(c for c in hub.cameras.public() if c["id"] == cam["id"])}


@app.get("/api/cameras/{cam_id}/snapshot.jpg")
async def cameras_snapshot(cam_id: str, request: Request) -> Response:
    """看攝影機現在的畫面（一張 JPEG，不存檔）。只有「可以看攝影機」名單裡的裝置拿得到。"""
    _need_view(request)
    cam = hub.cameras.get(cam_id)
    if not cam:
        raise HTTPException(404, "找不到這台攝影機")
    hub.usage.hit("view:camera", every=300)  # 即時畫面一直抓圖：5 分鐘內算一次
    try:
        data = await asyncio.to_thread(camera_mod.snapshot, cam)
    except Exception as err:  # noqa: BLE001
        raise HTTPException(502, f"讀不到畫面：{err}") from None
    return Response(data, media_type="image/jpeg", headers={"Cache-Control": "no-store", "X-People": json.dumps(_people_boxes(cam_id))})


def _people_boxes(cam_id: str) -> list[list[float]]:
    return hub.people_boxes(cam_id)


@app.put("/api/cameras/{cam_id}")
async def cameras_update(cam_id: str, request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """改攝影機：{"name", "room"（地圖的區域 ID，null = 不指定）, "enabled", "alert", "user", "pwd"}"""
    _need_view(request)
    cam = hub.cameras.get(cam_id)
    if not cam:
        raise HTTPException(404, "找不到這台攝影機")
    if "name" in body:
        cam["name"] = str(body["name"]).strip() or cam["host"]
    if "room" in body:
        rooms = {r.get("id") for r in (store.data.get("floorplan") or {}).get("rooms") or []}
        cam["room"] = body["room"] if body["room"] in rooms else None
    for key in ("enabled", "alert", "faces", "pets", "fall", "pet_notify"):
        if key in body:
            cam[key] = bool(body[key])
    if body.get("role") in ("entry", "room"):
        cam["role"] = body["role"]
        if body.get("defaults"):  # 選了門口／房間：常用的功能先幫忙打開
            cam.update(camera_mod.ROLE_DEFAULTS[body["role"]])
    if isinstance(body.get("ignore"), list):  # 不要看的地方：每塊是多邊形頂點 [[x, y], …]（或舊的方框 [x, y, w, h]），0～1
        zones = []
        for z in body["ignore"][:6]:
            pts = _poly(z)
            if pts:
                zones.append(pts)
        cam["ignore"] = zones
    if "light" in body:
        cam["light"] = body["light"] if body["light"] in hub.plugs else None
    if isinstance(body.get("sound"), dict):  # 聽到這些就通知：{"on", "alarm"|"glass"|"scream"|"dog": "urgent"|"normal"|"off"}
        e = body["sound"]
        cam["sound"] = {"on": bool(e.get("on")), **{k: (e.get(k) if e.get(k) in ("urgent", "normal", "off") else d)
                                                    for k, d in (("alarm", "urgent"), ("glass", "urgent"), ("scream", "urgent"), ("dog", "normal"))}}
        hub.gpu._pushed = None
    if isinstance(body.get("still"), dict):  # 很久沒動靜提醒：{"on", "window": "07:00-22:00", "min": 0（自動）或分鐘}
        e = body["still"]
        win = str(e.get("window") or "")
        cam["still"] = {"on": bool(e.get("on")), "window": win if re.fullmatch(r"\d{2}:\d{2}-\d{2}:\d{2}", win) else "07:00-22:00",
                        "min": int(_num(e.get("min") or 0, 0, 480))}
    if isinstance(body.get("empty_off"), dict):  # 沒人一陣子就關掉：{"on", "plugs": [插座 ID], "min": 分鐘, "quiet": "23:00-07:00", "ask": 先問}
        e = body["empty_off"]
        quiet = str(e.get("quiet") or "")
        cam["empty_off"] = {"on": bool(e.get("on")), "plugs": [p for p in (e.get("plugs") or []) if p in hub.plugs][:8],
                            "min": int(_num(e.get("min") or 30, 5, 240)), "ask": bool(e.get("ask")),
                            "quiet": quiet if re.fullmatch(r"\d{2}:\d{2}-\d{2}:\d{2}", quiet) else ""}
    if "user" in body or "pwd" in body:
        test = {**cam, "user": str(body.get("user", cam.get("user", ""))), "pwd": str(body.get("pwd", cam.get("pwd", "")))}
        try:
            await asyncio.to_thread(camera_mod.dev_info, test)
        except Exception as err:  # noqa: BLE001
            raise HTTPException(400, f"登入失敗：{err}") from None
        cam.update(user=test["user"], pwd=test["pwd"])
        hub.cameras.state.pop(cam_id, None)
    if not cam.get("enabled"):
        hub.cameras.state.pop(cam_id, None)
    hub.cameras.save()
    await hub.changed()
    return {"cameras": hub.cameras.public()}


def _poly(z: Any) -> list[list[float]] | None:
    """畫面上的一塊區域 → 0～1 的多邊形頂點（3～12 個點；外框太小就不收）。舊的方框 [x, y, w, h] 也收。"""
    try:
        pts = camera_mod.zone_points(z)
        pts = [[round(min(1.0, max(0.0, float(x))), 4), round(min(1.0, max(0.0, float(y))), 4)] for x, y in pts][:12]
    except (TypeError, ValueError, IndexError):
        raise HTTPException(400, "框的位置不對") from None
    if len(pts) < 3:
        return None
    _, _, w, h = vision_mod.poly_bbox(pts)
    return pts if w >= 0.02 and h >= 0.02 else None


def _act(a: Any) -> dict[str, Any]:
    """觸發後要做什麼：{"notify": off/away/always, "scene": 情境 ID, "dark": 情境只在天黑後, "taken": 包裹、袋子被拿走也通知（預設要）}"""
    a = a if isinstance(a, dict) else {}
    return {"notify": a.get("notify") if a.get("notify") in ("off", "away", "always") else "off",
            "scene": a.get("scene") if a.get("scene") and store.scene(a.get("scene")) else None, "dark": bool(a.get("dark")),
            "taken": a.get("taken") is not False}


@app.put("/api/cameras/{cam_id}/zones")
async def cameras_zones(cam_id: str, request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """區域：{"zones": [{"id","name","kind": area/object/door,"poly","linger": 秒,"act": {...}}]}（整份換掉；記住的樣子會保留）"""
    _need_view(request)
    cam = hub.cameras.get(cam_id)
    if not cam:
        raise HTTPException(404, "找不到這台攝影機")
    old = {z["id"]: z for z in cam.get("zones") or []}
    out = []
    for z in (body.get("zones") or [])[:8]:
        pts = _poly(z.get("poly"))
        kind = z.get("kind")
        if not pts or kind not in ("area", "object", "door"):
            continue
        zid = str(z.get("id") or uuid.uuid4().hex[:6])[:12]
        prev = old.get(zid) or {}
        same = prev.get("poly") == pts and prev.get("kind") == kind
        out.append({"id": zid, "name": str(z.get("name") or "區域").strip()[:12], "kind": kind, "poly": pts,
                    "linger": int(_num(z.get("linger") or 0, 0, 600)), "act": _act(z.get("act")),
                    "refs": prev.get("refs") or [] if same else [], "ref_when": prev.get("ref_when") or [] if same else []})  # 形狀或種類改了：記住的樣子作廢
        if not same:
            hub.cameras.state.get(cam_id, {}).get("zones", {}).pop(zid, None)
    cam["zones"] = out
    hub.cameras.save()
    return {"cameras": hub.cameras.public()}


@app.post("/api/cameras/{cam_id}/zones/{zid}/ref")
async def cameras_zone_ref(cam_id: str, zid: str, request: Request) -> dict[str, Any]:
    """現在的樣子是正常的（門：關著的樣子；東西多了／不見了：正常的樣子）。"""
    _need_view(request)
    cam = hub.cameras.get(cam_id)
    if not cam or not any(z["id"] == zid for z in cam.get("zones") or []):
        raise HTTPException(404, "找不到這個區域")
    try:
        jpeg = await asyncio.to_thread(camera_mod.snapshot, cam)
        n = hub.zone_reference(cam, zid, jpeg)
    except Exception as err:  # noqa: BLE001
        raise HTTPException(502, f"記不起來：{err}") from None
    hub.cameras.save()
    z = next(x for x in cam["zones"] if x["id"] == zid)
    return {"cameras": hub.cameras.public(), "refs": n, "is_night": bool(hub.cameras.state.get(cam_id, {}).get("night")), **camera_mod.ref_counts(z)}


segmenter = segment_mod.Segmenter()


@app.post("/api/cameras/{cam_id}/segment")
async def cameras_segment(cam_id: str, request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """點一下就框：{"x", "y"}（0～1）→ {"shapes": [{"poly", "area", "score"}]}（由小到大）。第一次約 4 秒，60 秒內再點很快。"""
    _need_view(request)
    cam = hub.cameras.get(cam_id)
    if not cam:
        raise HTTPException(404, "找不到這台攝影機")
    if not segment_mod.available():
        raise HTTPException(503, "還沒有找邊的模型（要重新建置）")
    try:
        x, y = (min(1.0, max(0.0, float(body[k]))) for k in ("x", "y"))
    except (KeyError, TypeError, ValueError):
        raise HTTPException(400, "要給點的位置 x、y") from None
    t = time.monotonic()
    try:
        shapes = await _segment_gpu(cam, x, y, bool(body.get("fresh")))  # 先問 Jetson（GPU）
        if shapes is None:  # 沒設定、連不上：樹莓派自己算
            if body.get("fresh") or not segmenter.has_frame(cam_id):
                jpeg = await asyncio.to_thread(camera_mod.snapshot, cam)
                await asyncio.to_thread(segmenter.encode, cam_id, jpeg)
            shapes = await asyncio.to_thread(segmenter.segment, cam_id, x, y)
            asyncio.get_running_loop().call_later(segment_mod.IDLE_FREE + 5, segmenter.free_if_idle)
    except Exception as err:  # noqa: BLE001
        raise HTTPException(502, f"找不到邊：{err}") from None
    return {"shapes": shapes, "ms": round((time.monotonic() - t) * 1000)}


_seg_sent: dict[str, float] = {}  # 攝影機 → 上次把畫面送給 Jetson 編碼的時間


async def _segment_gpu(cam: dict[str, Any], x: float, y: float, fresh: bool) -> list[dict[str, Any]] | None:
    if not hub.gpu.url:
        return None
    cid = cam["id"]
    jpeg = None
    if fresh or time.time() - _seg_sent.get(cid, 0) > segment_mod.KEEP_EMB - 10:
        jpeg = await asyncio.to_thread(camera_mod.snapshot, cam)
    r = await asyncio.to_thread(hub.gpu.segment, cid, x, y, jpeg)
    if r == "need":  # Jetson 那邊的編碼過期了：送新畫面
        jpeg = await asyncio.to_thread(camera_mod.snapshot, cam)
        r = await asyncio.to_thread(hub.gpu.segment, cid, x, y, jpeg)
    if isinstance(r, list) and jpeg:
        _seg_sent[cid] = time.time()
    return r if isinstance(r, list) else None


CLIP_DIR = Path("/tmp/plughub-clips")


def _lan_ip(host: str) -> bool:
    """是不是家裡網路的 IPv4（不含本機、169.254.x.x）。"""
    import ipaddress

    if not re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", host):
        return False
    try:
        ip = ipaddress.ip_address(host)
    except ValueError:
        return False
    return ip.is_private and not ip.is_loopback and not ip.is_link_local and not ip.is_unspecified


def _lan_url(raw: Any) -> str:
    """家裡網路的 http://IP:port（空字串 = 不用）；其他的擋掉。"""
    import ipaddress

    url = str(raw or "").strip().rstrip("/")
    if url:
        m = re.fullmatch(r"http://(\d{1,3}(?:\.\d{1,3}){3}):(\d{2,5})", url)
        if not (m and _lan_ip(m.group(1))):
            raise HTTPException(400, "要是家裡網路的位址，例如 http://10.0.2.99:8200")
    return url


@app.post("/api/cameras/{cam_id}/empty-off/cancel")
async def cameras_empty_cancel(cam_id: str, request: Request) -> dict[str, Any]:
    """「沒人一陣子就關掉」先問的時候按「不要關」：這次不關（有人再出現、再離開才會重新算）。"""
    _need_view(request)
    if not hub.cameras.get(cam_id):
        raise HTTPException(404, "找不到這台攝影機")
    hub.empty_cancel(cam_id)
    return {"cameras": hub.cameras.public()}


@app.get("/api/activity")
async def activity_get(request: Request, range: str = "today") -> dict[str, Any]:  # noqa: A002
    """活動熱圖：每台攝影機的每小時有人秒數、畫面格子；每個區域（有攝影機的）加總；compare＝這週跟上週。"""
    _need_view(request)
    rng = range if range in ("today", "week", "lastweek", "compare") else "today"
    cams, rooms = {}, {}
    for c in hub.cameras.list:
        a = hub.activity.summary(c["id"], "week" if rng == "compare" else rng)
        cams[c["id"]] = {**a, "name": c.get("name"), "room": c.get("room")}
        if c.get("room"):
            r = rooms.setdefault(c["room"], {"seconds": 0, "last": 0})
            r["seconds"] += a["seconds"]
            if rng == "compare":
                r["last"] += hub.activity.summary(c["id"], "lastweek_same")["seconds"]
    return {"range": rng, "cams": cams, "rooms": rooms}


@app.get("/api/visitors")
async def visitors_get(request: Request) -> dict[str, Any]:
    """常來的人：自動分好的群（7 天內來 3 次以上、還沒取名字）和取了名字的。"""
    _need_view(request)
    v = hub.visitors
    return {"groups": [{k: g[k] for k in ("id", "count", "first", "last", "weekdays", "hours", "thumbs")} for g in v.groups()],
            "named": []}  # 以前取的名字（平均特徵）不準，不再拿來認人；人改在 /api/faces 的 guests


@app.put("/api/visitors/{gid}")
async def visitors_name(gid: str, request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """幫一群取名字：{"name": "清潔阿姨"} → 記成認得的人；之後在門口紀錄上可以選他。"""
    _need_view(request)
    name = str(body.get("name") or "").strip()
    if not name:
        raise HTTPException(400, "要給名字")
    if not any(g["id"] == gid for g in hub.visitors.groups()):
        raise HTTPException(404, "找不到這一群（可能已經過 7 天）")
    name = name[:20]
    pid = next((p["id"] for p in store.data["people"] if p["name"] == name), None) or next((k for k, g in hub.gallery.people.items() if g.get("name") == name), None)
    if not pid:
        pid = f"g-{uuid.uuid4().hex[:6]}"
        hub.gallery.set(pid, name, "guest", [], notify=False)
    hub.visitors.name_group(gid, pid)
    return await visitors_get(request)


@app.delete("/api/visitors/named/{nid}")
async def visitors_forget(nid: str, request: Request) -> dict[str, Any]:
    _need_view(request)
    if not hub.visitors.forget(nid):
        raise HTTPException(404, "找不到")
    return await visitors_get(request)


@app.get("/api/visitors/thumb/{name}")
async def visitors_thumb(name: str, request: Request) -> Response:
    _need_view(request)
    if not re.fullmatch(r"visitor_[0-9a-f]{10}\.jpg", name):
        raise HTTPException(404, "沒有這張")
    p = hub.visitors.thumbs / name
    if not p.exists():
        raise HTTPException(404, "沒有這張（可能已經過 7 天）")
    return Response(p.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@app.get("/api/claude-vision")
async def claude_vision_get(request: Request) -> dict[str, Any]:
    """Claude 看影像的設定和這個月看了幾次。"""
    _need_view(request)
    return hub.claude.status()


@app.put("/api/claude-vision")
async def claude_vision_put(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """{"on": 總開關, "describe"|"ask"|"second"|"story"|"classify": 每一項, "cams": [可以送的攝影機 ID]}（只改有給的）"""
    _need_view(request)
    cfg = dict(store.data["settings"].get("claude_vision") or {})
    for k in ("on", *CV_FEATURES):
        if k in body:
            cfg[k] = bool(body[k])
    if isinstance(body.get("cams"), list):
        ids = {c["id"] for c in hub.cameras.list}
        cfg["cams"] = [c for c in body["cams"] if c in ids]
    if cfg.get("on") and not cfg.get("cams"):  # 剛打開、還沒選：先開門口的攝影機
        cfg["cams"] = [c["id"] for c in hub.cameras.list if c.get("role") == "entry"]
    store.data["settings"]["claude_vision"] = cfg
    store.save()
    return hub.claude.status()


@app.get("/api/recorder")
async def recorder_get(request: Request) -> dict[str, Any]:
    """錄影機（另一台主機全天錄影）的狀態。"""
    _need_view(request)
    return hub.recorder.public()


@app.put("/api/recorder")
async def recorder_put(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """{"url": "http://10.0.2.99:8200"}（空字串＝不用錄影機；只能是家裡網路的位址）、{"keep_all": 天, "keep_event": 天}。"""
    _need_view(request)
    if "keep_all" in body or "keep_event" in body:
        st = store.data["settings"]
        if "keep_all" in body:
            st["rec_keep_all"] = int(_num(body["keep_all"], 1, 14))
        if "keep_event" in body:
            st["rec_keep_event"] = int(_num(body["keep_event"], 1, 90))
        st["rec_keep_event"] = max(int(st.get("rec_keep_event") or 30), int(st.get("rec_keep_all") or 3))
        store.save()
        if "url" not in body:
            await asyncio.to_thread(hub.recorder.refresh, hub.cameras.list)
            return hub.recorder.public()
    url = _lan_url(body.get("url"))
    store.data["settings"]["recorder_url"] = url
    store.save()
    await asyncio.to_thread(hub.recorder.refresh, hub.cameras.list)
    return hub.recorder.public()


@app.get("/api/vision")
async def vision_get(request: Request) -> dict[str, Any]:
    """GPU 辨識（另一台主機）的狀態；每台攝影機現在用哪個在認（gpu / cpu）。"""
    _need_view(request)
    engines = {cid: st.get("engine") for cid, st in hub.cameras.state.items()}
    return {**hub.gpu.public(), "engines": engines}


@app.put("/api/vision")
async def vision_put(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """{"url": "http://10.0.2.99:8210"}（空字串＝只用樹莓派自己的模型）。只能是家裡網路的位址。"""
    _need_view(request)
    url = _lan_url(body.get("url"))
    store.data["settings"]["vision_url"] = url
    store.save()
    hub.gpu.error, hub.gpu._fail_at = None, 0.0
    return {**hub.gpu.public(), "engines": {}}


def _clean_clips() -> None:
    """剪好的影片、錄影裡的畫面只暫存一小時。"""
    for old in CLIP_DIR.glob("*.*"):
        try:
            if time.time() - old.stat().st_mtime > 3600:
                old.unlink(missing_ok=True)
        except OSError:
            pass


@app.get("/api/cameras/{cam_id}/frame.jpg")
async def cameras_frame(cam_id: str, request: Request, t: float, w: int = 640) -> Response:
    """錄影裡 t（秒，epoch）那一刻的一張畫面（搜尋結果、摘要的縮圖）。只有「可以看攝影機」的裝置拿得到。"""
    _need_view(request)
    if not hub.cameras.get(cam_id) or not hub.recorder.url:
        raise HTTPException(404, "沒有錄影")
    w = 320 if w <= 320 else 640 if w <= 640 else 1280
    CLIP_DIR.mkdir(mode=0o700, exist_ok=True)
    safe = re.sub(r"[^\w-]", "", cam_id)
    path = CLIP_DIR / f"{safe}-{int(t)}-{w}.jpg"
    if not path.exists():
        _clean_clips()
        try:
            data = await asyncio.to_thread(hub.recorder.frame, cam_id, t, w)
        except Exception as err:  # noqa: BLE001
            code = getattr(err, "code", None)
            raise HTTPException(404 if code == 404 else 502, "那個時間沒有錄到" if code == 404 else "錄影機連不上") from None
        path.write_bytes(data)
    return FileResponse(path, media_type="image/jpeg", headers={"Cache-Control": "private, max-age=3600"})


@app.post("/api/recordings/warm")
async def recordings_warm(request: Request) -> dict[str, Any]:
    """點了「找錄影」的輸入框：先請 Jetson 準備，打完字就能找。不等它。"""
    _need_view(request)
    hub._spawn(asyncio.to_thread(hub.gpu.warm))
    return {"ok": True}


@app.get("/api/recordings/search")
async def recordings_search(request: Request, q: str, days: int = 7, cam: str | None = None) -> dict[str, Any]:
    """打字找錄影：{"hits": [{"cam", "name", "t", "cls", "box", "score"}]}。"""
    _need_view(request)
    q = q.strip()[:80]
    if not q:
        return {"hits": []}
    res = await asyncio.to_thread(hub.gpu.search, q, max(1, min(31, days)), cam)
    if res is None:
        raise HTTPException(503, "錄影分析連不上（Jetson）")
    names = {c["id"]: c.get("name") or c["id"] for c in hub.cameras.list}
    hub.usage.hit("view:search", every=0)
    return {"hits": [{**h, "name": names.get(h["cam"], h["cam"])} for h in res.get("hits") or [] if h["cam"] in names], "classes": res.get("classes") or []}


@app.get("/api/summary")
async def summary_get(request: Request, day: str | None = None) -> dict[str, Any]:
    """某一天（預設昨天）每台攝影機的摘要：紀錄裡的事件＋Jetson 半夜重看錄影的結果。"""
    _need_view(request)
    try:
        d = date.fromisoformat(day) if day else date.today() - timedelta(days=1)
    except ValueError:
        raise HTTPException(400, "日期格式是 YYYY-MM-DD") from None
    vis = await asyncio.to_thread(hub.gpu.summary, d.isoformat())
    out = build_summary(d, hub.cameras.list, hub.face_log.items, vis)
    stories = store.data.setdefault("summary_story", {})
    out["story"] = stories.get(d.isoformat())
    out["story_pending"] = False
    if out["story"] is None and d < date.today() and hub.claude.allowed("story"):
        out["story_pending"] = True
        if d.isoformat() not in _story_busy:
            _story_busy.add(d.isoformat())
            asyncio.get_running_loop().create_task(_write_story(d, out))
    return out


_story_busy: set[str] = set()


async def _write_story(d: date, summary: dict[str, Any]) -> None:
    """Claude 把那天的摘要寫成一段話（只用「可以送」的攝影機；值得看的事件各附一張錄影畫面）。存起來，一天只寫一次。"""
    try:
        cv = hub.claude
        cams = [c for c in summary["cams"] if c["id"] in (cv.cfg.get("cams") or [])]
        if not cams:
            return
        lines, frames = [], []
        for c in cams:
            hl = "、".join(f"{datetime.fromtimestamp(h['t']).strftime('%H:%M')} {h['text']}" for h in c["highlights"]) or "沒有特別的事"
            lines.append(f"{c['name']}：次數 {json.dumps(c['counts'], ensure_ascii=False)}；值得看的：{hl}")
            for h in c["highlights"][:2]:
                if len(frames) < 4 and hub.recorder.url:
                    with contextlib.suppress(Exception):
                        frames.append(await asyncio.to_thread(hub.recorder.frame, c["id"], h["t"], 640))
        prompt = (f"這是 {d.month}/{d.day} 家裡攝影機的紀錄（附的照片依序是值得看的事件那一刻）：\n" + "\n".join(lines) +
                  "\n用 2～3 句話寫成給家人看的當天摘要（像家人在講，先講重要的；平常的進出用一句帶過）。")
        text = await cv.look("story", None, frames, prompt, 400)  # 沒有錄影畫面就只用文字
        if text:
            stories = store.data.setdefault("summary_story", {})
            stories[d.isoformat()] = text[:500]
            for k in sorted(stories)[:-14]:
                del stories[k]
            store.save()
    finally:
        _story_busy.discard(d.isoformat())


@app.get("/api/cameras/{cam_id}/sound.wav")
async def cameras_sound(cam_id: str, request: Request, t: int) -> Response:
    """聽到警報、玻璃破掉…那一刻前後各 10 秒的聲音。只有「可以看攝影機」的裝置拿得到。"""
    _need_view(request)
    if not hub.cameras.get(cam_id):
        raise HTTPException(404, "找不到這台攝影機")
    data = await asyncio.to_thread(hub.gpu.sound_clip, cam_id, t)
    if not data:
        raise HTTPException(404, "沒有這段聲音（只留 7 天）")
    return Response(data, media_type="audio/wav", headers={"Cache-Control": "private, max-age=3600"})


@app.get("/api/cameras/{cam_id}/clip.mp4")
async def cameras_clip(cam_id: str, request: Request, t: float, before: float = 10, after: float = 20) -> Response:
    """錄影機剪出 t（秒，epoch）前 before 秒到後 after 秒的影片。只有「可以看攝影機」的裝置拿得到。"""
    _need_view(request)
    if not hub.cameras.get(cam_id):
        raise HTTPException(404, "找不到這台攝影機")
    if not hub.recorder.url:
        raise HTTPException(404, "還沒有設定錄影機")
    before, after = min(120.0, max(0.0, before)), min(180.0, max(1.0, after))
    if t + after > time.time() - 5:
        raise HTTPException(425, "影片還在錄，等一下再看")
    CLIP_DIR.mkdir(mode=0o700, exist_ok=True)
    await asyncio.to_thread(_clean_clips)
    safe = re.sub(r"[^\w-]", "", cam_id)
    path = CLIP_DIR / f"{safe}-{int(t)}-{int(before)}-{int(after)}.mp4"
    if not path.exists():
        try:
            data = await asyncio.to_thread(hub.recorder.clip, cam_id, t - before, t + after)
        except Exception as err:  # noqa: BLE001
            code = getattr(err, "code", None)
            raise HTTPException(404 if code == 404 else 502, "這段時間沒有錄到" if code == 404 else f"錄影機連不上：{getattr(err, 'reason', err)}") from None
        tmp = path.with_name(f"{path.stem}-{secrets.token_hex(4)}.tmp")  # 兩個人同時看同一段也不會寫到同一個檔
        await asyncio.to_thread(tmp.write_bytes, data)
        tmp.replace(path)
    hub.usage.hit("view:clip", every=60)
    return FileResponse(path, media_type="video/mp4", headers={"Cache-Control": "private, no-store"})


@app.put("/api/cameras/{cam_id}/lines")
async def cameras_lines(cam_id: str, request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """線：{"lines": [{"id","name","a": [x,y],"b": [x,y],"in": {...},"out": {...}}]}；從線的右邊走到左邊（畫面上箭頭指的方向）算「回來」"""
    _need_view(request)
    cam = hub.cameras.get(cam_id)
    if not cam:
        raise HTTPException(404, "找不到這台攝影機")
    out = []
    for ln in (body.get("lines") or [])[:4]:
        try:
            a = [round(min(1.0, max(0.0, float(v))), 4) for v in ln["a"]][:2]
            b = [round(min(1.0, max(0.0, float(v))), 4) for v in ln["b"]][:2]
        except (KeyError, TypeError, ValueError):
            raise HTTPException(400, "線的位置不對") from None
        if len(a) != 2 or len(b) != 2 or ((a[0] - b[0]) ** 2 + (a[1] - b[1]) ** 2) ** 0.5 < 0.05:
            continue
        out.append({"id": str(ln.get("id") or uuid.uuid4().hex[:6])[:12], "name": str(ln.get("name") or "線").strip()[:12], "a": a, "b": b,
                    "in": _act(ln.get("in")), "out": _act(ln.get("out"))})
    cam["lines"] = out
    hub.cameras.state.get(cam_id, {}).pop("lines", None)
    hub.cameras.save()
    return {"cameras": hub.cameras.public()}





@app.delete("/api/cameras/{cam_id}")
async def cameras_delete(cam_id: str, request: Request) -> dict[str, Any]:
    _need_view(request)
    cam = hub.cameras.get(cam_id)
    if not cam:
        raise HTTPException(404, "找不到這台攝影機")
    hub.cameras.list.remove(cam)
    hub.cameras.state.pop(cam_id, None)
    hub.cameras.save()
    await hub.changed()
    return {"cameras": hub.cameras.public()}


# ---- 認臉（都要「可以看攝影機」的權限）----


def _face_guess(x: dict[str, Any]) -> dict[str, Any]:
    """不認得的人：跟登記的比，夠像就附上建議（家人按了才算）。"""
    raw = hub.face_log.get(x["id"]) or {}
    pid = None
    if x["kind"] == "stranger" and x.get("thumb") and raw.get("_feat"):
        g = hub.gallery.guess(raw["_feat"])
        pid = g[0] if g else None
    elif x["kind"] == "visit" and raw.get("_emb"):  # 門口：臉拍不清楚，看穿著、身形
        pid = hub.visitors.guess(raw["_emb"])
    if pid:
        name = next((p["name"] for p in store.data["people"] if p["id"] == pid), None) or (hub.gallery.people.get(pid) or {}).get("name")
        if name:
            return {**x, "guess": {"id": pid, "name": name}}
    return x


def _visits_migrate() -> None:
    """以前門口用外觀自動寫的名字不準（不同的人都寫成同一個人）：改回「有人來」，從錄影補一張畫面，讓家人自己選。在執行緒裡跑。"""
    cams = {c.get("name") or c["id"]: c["id"] for c in hub.cameras.list}
    todo = [x for x in list(hub.face_log.items) if x.get("by") == "外觀"]
    for x in todo:
        x.pop("by", None)
        x.update(kind="visit", name=None)
        cid = cams.get(x.get("camera"))
        if cid and hub.recorder.url and not x.get("thumb"):
            try:
                hub.face_log.set_thumb(x, hub.recorder.frame(cid, x["t"] + 3, 640))
            except Exception as err:  # noqa: BLE001
                _LOGGER.info("從錄影補門口的畫面失敗：%s", err)
    if todo:
        hub.face_log.prune()  # 存檔
        _LOGGER.info("門口紀錄：%d 筆用外觀寫的名字改回「有人來」", len(todo))


def _faces_backfill() -> None:
    """以前的紀錄沒有存特徵：從臉的小圖算出來（在執行緒裡跑，一張約 0.1 秒）。算不出來記空的，不再試。"""
    for x in list(hub.face_log.items):
        if x["kind"] != "stranger" or not x.get("thumb") or "_feat" in x:
            continue
        p = hub.face_log.thumb_path(x["id"])
        try:
            x["_feat"] = hub.face_engine.from_thumb(p.read_bytes()) if p else []
        except Exception as err:  # noqa: BLE001
            _LOGGER.info("從小圖算臉的特徵失敗：%s", err)
            x["_feat"] = []


def _faces_report() -> dict[str, Any]:
    known = {p["id"]: p for p in hub.gallery.public()}
    family = [{"id": p["id"], "name": p["name"], "kind": "family", "samples": known.get(p["id"], {}).get("samples", 0),
               "at": known.get(p["id"], {}).get("at")} for p in store.data["people"]]
    guests = [g for g in known.values() if g["kind"] == "guest"]
    return {"family": family, "guests": guests, "actions": store.data["settings"].get("face_actions") or {},
            "enroll": hub.enroll_status(), "result": hub.enroll_result, "error": hub.face_error, "slot": hub.face_slot(),
            "log": [_face_guess(x) for x in hub.face_log.public()]}


@app.get("/api/faces")
def faces_get(request: Request) -> dict[str, Any]:
    """認得的人（家人、訪客）、認出家人時的動作、登記狀態、最近的認臉紀錄。"""
    _need_view(request)
    return _faces_report()


@app.post("/api/faces/enroll")
async def faces_enroll(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """開始登記臉：{"person": 家人 ID 或訪客 ID（空白 = 新訪客）, "name": 新訪客的名字, "camera": 攝影機 ID}"""
    _need_view(request)
    cam = hub.cameras.get(str(body.get("camera") or ""))
    if not cam or not cam.get("enabled"):
        raise HTTPException(400, "請選一台啟用中的攝影機")
    pid = str(body.get("person") or "")
    fam = next((p for p in store.data["people"] if p["id"] == pid), None)
    if fam:
        name, kind = fam["name"], "family"
    elif pid in hub.gallery.people and hub.gallery.people[pid].get("kind") == "guest":
        name, kind = hub.gallery.people[pid]["name"], "guest"
    else:
        name = str(body.get("name") or "").strip()[:20]
        if not name:
            raise HTTPException(400, "請填訪客的名字")
        pid, kind = f"g-{uuid.uuid4().hex[:6]}", "guest"
    hub.enroll_start(pid, name, kind, cam["id"])
    return _faces_report()


@app.post("/api/faces/photos")
async def faces_photos(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """用相片登記臉：{"person": 家人或訪客 ID, "images": [JPEG 的 base64, …]}（最多 12 張）。
    每張要剛好一張清楚的臉；加到這個人原本的特徵裡（不會蓋掉攝影機登記的）。相片本身不留，只存特徵。"""
    import base64  # noqa: PLC0415

    from . import faces as facesmod  # noqa: PLC0415

    _need_view(request)
    pid = str(body.get("person") or "")
    fam = next((p for p in store.data["people"] if p["id"] == pid), None)
    if fam:
        name, kind = fam["name"], "family"
    elif (hub.gallery.people.get(pid) or {}).get("kind") == "guest":
        name, kind = hub.gallery.people[pid]["name"], "guest"
    else:
        raise HTTPException(404, "找不到這個人")
    imgs = body.get("images")
    if not isinstance(imgs, list) or not imgs:
        raise HTTPException(400, "請選相片")
    if len(imgs) > 12:
        raise HTTPException(400, "一次最多 12 張")
    cands: list[tuple[float, Any]] = []
    skipped: list[str] = []
    for i, b64 in enumerate(imgs, 1):
        try:
            jpeg = base64.b64decode(str(b64), validate=True)
        except ValueError:
            skipped.append(f"第 {i} 張讀不出來")
            continue
        if not 100 < len(jpeg) <= 8_000_000:
            skipped.append(f"第 {i} 張檔案不對")
            continue
        try:
            found = await asyncio.to_thread(hub.analyze_faces, jpeg)
        except Exception as err:  # noqa: BLE001
            raise HTTPException(503, f"認臉的程式現在沒回應：{err}") from err
        if not found:
            skipped.append(f"第 {i} 張找不到臉")
        elif len(found) > 1:
            skipped.append(f"第 {i} 張有 {len(found)} 張臉（請用只有他一個人的）")
        elif found[0]["score"] < 0.8 or found[0]["w"] < facesmod.CLEAR_W:
            skipped.append(f"第 {i} 張臉太小或太模糊")
        else:
            cands.append((found[0]["w"] * found[0]["score"], found[0]["feat"]))
    old = (hub.gallery.people.get(pid) or {}).get("feats") or []
    if not cands or len(old) + len(cands) < 2:
        why = "、".join(skipped) or "臉不夠"
        raise HTTPException(400, f"沒有登記：{why}。請用正面、清楚、只有他一個人的相片，至少 2 張")
    import numpy as np  # noqa: PLC0415

    # 原本的特徵（攝影機拍的）全部留著排前面，相片裡跟原本太像的就不重複存；最多 2 倍的 SAMPLES 個
    picked = facesmod.pick_samples([(1e9, np.asarray(f, dtype=np.float32)) for f in old] + cands, n=facesmod.SAMPLES * 2)
    extra = {"notify": (hub.gallery.people.get(pid) or {}).get("notify", True)} if kind == "guest" else {}
    hub.gallery.set(pid, name, kind, picked, **extra)
    added = len(picked) - min(len(old), len(picked))
    msg = f"{name}：用了 {len(cands)} 張相片，加了 {added} 個角度（共 {len(picked)} 個）"
    if skipped:
        msg += f"。沒用到：{'、'.join(skipped)}"
    return {**_faces_report(), "photo": {"ok": True, "msg": msg}}


@app.delete("/api/faces/enroll")
async def faces_enroll_cancel(request: Request) -> dict[str, Any]:
    _need_view(request)
    hub.enroll = None
    return _faces_report()


@app.put("/api/faces/actions")
async def faces_actions(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """認出家人時：{家人 ID: {"notify": 回家時通知}}（回家要開什麼改在 /api/arrive-rules）"""
    _need_view(request)
    ids = {p["id"] for p in store.data["people"]}
    acts = dict(store.data["settings"].get("face_actions") or {})
    for pid, cfg in body.items():
        if pid not in ids or not isinstance(cfg, dict):
            continue
        cur = dict(acts.get(pid) or {})
        if "notify" in cfg:
            cur["notify"] = bool(cfg["notify"])
        acts[pid] = cur
    store.data["settings"]["face_actions"] = acts
    store.save()
    return _faces_report()


@app.put("/api/faces/{pid}")
async def faces_update(pid: str, request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """訪客：{"name", "notify": 來了要不要通知}"""
    _need_view(request)
    g = hub.gallery.people.get(pid)
    if not g:
        raise HTTPException(404, "找不到")
    if "name" in body and str(body["name"]).strip():
        g["name"] = str(body["name"]).strip()[:20]
    if "notify" in body:
        g["notify"] = bool(body["notify"])
    hub.gallery.save()
    return _faces_report()


@app.delete("/api/faces/{pid}")
async def faces_delete(pid: str, request: Request) -> dict[str, Any]:
    """刪掉這個人的臉部特徵（訪客整個移除）。"""
    _need_view(request)
    if not hub.gallery.remove(pid):
        raise HTTPException(404, "找不到")
    return _faces_report()


@app.put("/api/faces/log/{item_id}/who")
async def faces_who(item_id: str, request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """紀錄上選「這是誰」：{"person": 家人或訪客 ID} 或 {"name": 新的人} 或 {"person": null}（改回不認得）。
    照片看得清楚的話順便學起來，下次認得；選錯可以再改，會把學錯的那張拿掉。"""
    _need_view(request)
    x = hub.face_log.get(item_id)
    if not x or not (x["kind"] in ("stranger", "visit") or x.get("picked")):
        raise HTTPException(404, "找不到這筆紀錄（可能超過 7 天已經刪掉）")
    pid, name, extra = str(body.get("person") or ""), str(body.get("name") or "").strip()[:20], {}
    fam = next((p for p in store.data["people"] if p["id"] == pid), None)
    if fam:
        name, kind = fam["name"], "family"
    elif (hub.gallery.people.get(pid) or {}).get("kind") == "guest":
        name, kind = hub.gallery.people[pid]["name"], "guest"
    elif pid:
        raise HTTPException(404, "找不到這個人")
    elif name:
        same = next((p for p in store.data["people"] if p["name"] == name), None)
        if same or any(g.get("name") == name for g in hub.gallery.people.values()):
            raise HTTPException(400, f"已經有「{name}」了，直接選他")
        pid, kind, extra = f"g-{uuid.uuid4().hex[:6]}", "guest", {"notify": False}  # 多半是住在家裡或常來的人：先不要每次來都通知
    else:
        kind = x.get("_kind") or "stranger"
    await asyncio.to_thread(_faces_backfill)
    feat, emb = x.get("_feat") or [], x.get("_emb")
    door = bool(emb) or (x.get("_kind") or x["kind"]) == "visit"
    if kind == "guest" and extra and not feat and not door:
        raise HTTPException(400, "這張照片看不清楚臉，沒辦法用它新增一個人。換一張清楚的，或到「認出家人」用相片登記")
    before = x.get("picked")
    if before and before != pid and feat:
        hub.gallery.unlearn(before, feat)
    learned = False
    if not pid:
        x.update(kind=kind, name=x.pop("_was", None))
        x.pop("picked", None)
        x.pop("_kind", None)
    else:
        if feat:
            learned = hub.gallery.learn(pid, name, kind, feat, **extra)
        elif extra:  # 門口選的新的人：先只有名字，臉之後再學
            hub.gallery.set(pid, name, kind, [], **extra)
        if not before:
            x["_was"], x["_kind"] = x.get("name"), x["kind"]
        x.update(kind=kind, name=name, picked=pid)
    if emb:
        hub.visitors.pick(x["id"], pid or None, emb, x["t"])
        learned = bool(pid)
        if pid and time.strftime("%Y%m%d", time.localtime(x["t"])) == time.strftime("%Y%m%d"):
            hub.repeats.add_family(emb, time.time())  # 今天穿這樣的就是他：今天再來不當成「同一個不認得的人」
    if before and before != pid:  # 改掉以後，那個新增的人已經沒有臉、也沒有別筆紀錄是他：移除
        g = hub.gallery.people.get(before)
        if g and g.get("kind") == "guest" and not g.get("feats") and not any(i.get("picked") == before for i in hub.face_log.items):
            hub.gallery.remove(before)
    hub.face_log.prune()  # 存檔
    if not pid:
        return {**_faces_report(), "learned": False}
    return {**_faces_report(), "learned": learned}


@app.get("/api/faces/log/{item_id}.jpg")
async def faces_thumb(item_id: str, request: Request) -> Response:
    """認臉紀錄裡陌生人的小圖。"""
    _need_view(request)
    path = hub.face_log.thumb_path(item_id)
    if not path:
        raise HTTPException(404, "沒有這張圖（可能超過 7 天已經刪掉）")
    return Response(path.read_bytes(), media_type="image/jpeg", headers={"Cache-Control": "private, no-store"})


# ---- 安全連線（HTTPS）----


@app.get("/api/tls")
def tls_info(request: Request) -> dict[str, Any]:
    """HTTPS 的狀態：這次是不是用 HTTPS 連的、埠、根憑證的指紋、伺服器憑證的期限和包含的位址。"""
    try:
        data = tlsmod.info(DATA_DIR) if HTTPS_PORT else {"ready": False}
    except Exception as err:  # noqa: BLE001
        data = {"ready": False, "error": str(err)}
    return {**data, "port": HTTPS_PORT, "secure": request.url.scheme == "https"}


@app.get("/api/tls/ca.crt")
def tls_ca() -> Response:
    """下載家裡專用的根憑證（公開的；私鑰不會離開樹莓派）。"""
    path = DATA_DIR / "tls" / "ca.crt"
    if not path.exists():
        raise HTTPException(404, "還沒有憑證")
    return Response(path.read_bytes(), media_type="application/x-x509-ca-cert",
                    headers={"Content-Disposition": 'attachment; filename="homecontrol-ca.crt"', "Cache-Control": "no-store"})


@app.get("/api/net/plug-health")
def net_plug_health() -> dict[str, Any]:
    """插座連線健檢：最近 30 天每個插座斷了幾次、訊號多強、建議怎麼做。"""
    return {"plugs": hub.plug_health()}


@app.get("/api/report/monthly")
def report_monthly() -> dict[str, Any]:
    """每月報告的內容（設定頁預覽用）：上個月。"""
    return {"text": hub.monthly_text()}


@app.get("/api/net/events")
async def net_events(days: int = 30) -> dict[str, Any]:
    return hub.net_events_report(max(1, min(90, days)))


@app.put("/api/sensing")
async def set_sensing(body: dict = Body(...)) -> dict[str, Any]:
    store.data["settings"]["sensing"] = bool(body.get("enabled"))
    store.save()
    return await _done()


@app.get("/api/energy")
async def energy() -> dict[str, Any]:
    """用電頁的資料：插座自己記錄的開機時間 × 瓦數，近 30 天、近 12 個月、各裝置。"""
    await hub.fresh_usage()
    return hub.energy_report()


@app.get("/api/plugs/{plug_id}/usage")
async def plug_usage(plug_id: str) -> dict[str, Any]:
    """插座自己記錄的使用時間（每天開了幾分鐘）。"""
    _plug(plug_id)
    try:
        return await hub.usage(plug_id)
    except Exception as err:  # noqa: BLE001
        raise HTTPException(502, f"插座沒有回應：{err}") from err


@app.post("/api/plugs/{plug_id}/reboot")
async def plug_reboot(plug_id: str) -> dict[str, Any]:
    _plug(plug_id)
    try:
        await hub.reboot(plug_id)
    except Exception as err:  # noqa: BLE001
        raise HTTPException(502, f"插座沒有回應：{err}") from err
    return {"ok": True}


@app.delete("/api/plugs/{plug_id}")
async def plug_forget(plug_id: str) -> dict[str, Any]:
    """從清單移除連不上的插座（已經不用的）。之後它又連上網路的話會自動再出現。"""
    plug = _plug(plug_id)
    if plug.online:
        raise HTTPException(400, "插座還連得上，不能移除；先把它拔掉")
    await hub.forget(plug_id)
    return {"ok": True}


@app.put("/api/away")
async def set_away(body: dict = Body(...)) -> dict[str, Any]:
    """離家模式：{"enabled", "start": "HH:MM", "end": "HH:MM", "plugs": [...]}"""
    away = dict(store.data["settings"].get("away") or {})
    if "enabled" in body:
        away["enabled"] = bool(body["enabled"])
    for key in ("start", "end"):
        if key in body:
            hms = _hms(body[key])
            if not hms:
                raise HTTPException(400, "時間格式不對")
            away[key] = hms[:5]
    if "plugs" in body:
        away["plugs"] = [str(x) for x in body["plugs"] if str(x) in hub.plugs]
    if "auto_on" in body:  # 大家出門超過 auto_h 小時就自動打開
        away["auto_on"] = bool(body["auto_on"])
    if "auto_h" in body:
        away["auto_h"] = min(72.0, max(1.0, float(body["auto_h"])))
    if "auto_off" in body:  # 有人回家就自動關閉
        away["auto_off"] = bool(body["auto_off"])
    if "enabled" in body:
        away.pop("auto_started", None)
    if away.get("start") == away.get("end"):
        raise HTTPException(400, "開始和結束時間不能一樣")
    store.data["settings"]["away"] = away
    store.save()
    hub.mark_native()
    return await _done()


def _key(m: dict) -> tuple:
    """{"sact", "opt", "val", "wday"} → 規則的鍵。opt：0 固定時間（val = 第幾分鐘）、1 日出、2 日落（val = 提早／延後分鐘）。"""
    try:
        opt = int(m.get("opt", 0))
        val = int(m["val"])
        wday = tuple(1 if int(x) else 0 for x in m["wday"])
    except (KeyError, TypeError, ValueError):
        raise HTTPException(400, "排程內容不對") from None
    if opt not in (0, 1, 2) or len(wday) != 7 or (opt == 0 and not 0 <= val < 1440) or (opt and not -180 <= val <= 180):
        raise HTTPException(400, "排程內容不對")
    return (1 if int(m.get("sact", 0)) else 0, opt, val, wday)


def _kasa_plug(body: dict) -> str:
    pid = str(body.get("plug", ""))
    _plug(pid)
    return pid


@app.put("/api/kasa-rules")
async def edit_kasa_rule(body: dict = Body(...)) -> dict[str, Any]:
    """直接修改插座裡 Kasa App 設的排程：{"plug", "match": {sact, opt, val, wday}, "set": {sact, opt, val, wday, enable}}"""
    pid = _kasa_plug(body)
    key = _key(body.get("match") or {})
    new = {**dict(zip(("sact", "opt", "val", "wday"), key)), **(body.get("set") or {})}
    new_key = _key(new)
    if not any(new_key[3]):
        raise HTTPException(400, "請至少選一天")
    try:
        await hub.edit_kasa_rule(pid, key, new_key, bool(new.get("enable", True)))
    except Exception as err:  # noqa: BLE001
        raise HTTPException(502, f"沒有成功：{err}") from err
    return {"ok": True}


@app.delete("/api/kasa-rules")
async def delete_kasa_rule(body: dict = Body(...)) -> dict[str, Any]:
    pid = _kasa_plug(body)
    try:
        await hub.delete_kasa_rule(pid, _key(body.get("match") or {}))
    except Exception as err:  # noqa: BLE001
        raise HTTPException(502, f"沒有成功：{err}") from err
    return {"ok": True}


@app.post("/api/kasa-rules/adopt")
async def adopt_kasa_rule(body: dict = Body(...)) -> dict[str, Any]:
    """Kasa App 設的排程改由家庭中控管理：{"plug", "match": {sact, opt, val, wday}, "enabled"}"""
    pid = _kasa_plug(body)
    try:
        return await hub.adopt_kasa_rule(pid, _key(body.get("match") or {}), bool(body.get("enabled", True)))
    except ValueError as err:
        raise HTTPException(400, str(err)) from err
    except Exception as err:  # noqa: BLE001
        raise HTTPException(502, f"插座沒有回應：{err}") from err


def _away_match(body: dict) -> tuple[str, int, int, list[int]]:
    pid = _kasa_plug(body)
    m = body.get("match") or {}
    try:
        return pid, int(m["smin"]), int(m["emin"]), [1 if int(x) else 0 for x in m["wday"]]
    except (KeyError, TypeError, ValueError):
        raise HTTPException(400, "缺少要改哪一條") from None


@app.put("/api/kasa-away")
async def edit_kasa_away(body: dict = Body(...)) -> dict[str, Any]:
    """啟用／停用 Kasa App 設的離家模式：{"plug", "match": {smin, emin, wday}, "enable"}"""
    pid, smin, emin, wday = _away_match(body)
    try:
        await hub.set_kasa_away(pid, smin, emin, wday, bool(body.get("enable")))
    except Exception as err:  # noqa: BLE001
        raise HTTPException(502, f"沒有成功：{err}") from err
    return {"ok": True}


@app.delete("/api/kasa-away")
async def delete_kasa_away(body: dict = Body(...)) -> dict[str, Any]:
    pid, smin, emin, wday = _away_match(body)
    try:
        await hub.set_kasa_away(pid, smin, emin, wday, None)
    except Exception as err:  # noqa: BLE001
        raise HTTPException(502, f"沒有成功：{err}") from err
    return {"ok": True}


@app.post("/api/cloud/unbind")
async def cloud_unbind(body: dict = Body(...)) -> dict[str, Any]:
    """把所有插座和 TP-Link 雲端斷開。要帶 {"confirm": "斷開"} 才會做。"""
    if body.get("confirm") != "斷開":
        raise HTTPException(400, "需要確認")
    result = await hub.cloud_unbind_all()
    await hub.changed()
    return result


# ---- 設定 ----


@app.put("/api/settings")
async def set_settings(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    settings = store.data["settings"]
    if isinstance(body.get("router"), dict) and request.client and remotemod.is_outside(request.client.host):
        raise HTTPException(403, "路由器的位址只能在家裡或連 VPN 改")
    limits = {
        "household_monthly_kwh": (0, 5000),
        "standby_watts": (0, 100),
        "overload_watts": (50, 5000),
    }
    for key, (lo, hi) in limits.items():
        if key in body:
            settings[key] = min(hi, max(lo, float(body[key])))
    if "new_device_alert" in body:
        settings["new_device_alert"] = bool(body["new_device_alert"])
    if "power_restore" in body:
        settings["power_restore"] = bool(body["power_restore"])
    if "monthly" in body:  # 每月 1 號推播上個月的摘要
        settings["monthly"] = bool(body["monthly"])
    if isinstance(body.get("goodnight"), dict):  # 晚安檢查：{"at": "23:30", "mode": notify/off/none, "keep": [插座 ID…]}
        gn = settings.setdefault("goodnight", {})
        g = body["goodnight"]
        if "at" in g:
            hms = _hms(g["at"])
            if not hms:
                raise HTTPException(400, "時間格式不對")
            gn["at"] = hms[:5]
        if g.get("mode") in ("notify", "off", "none"):
            gn["mode"] = g["mode"]
        if isinstance(g.get("keep"), list):
            gn["keep"] = [str(x) for x in g["keep"] if str(x) in hub.plugs]
    if isinstance(body.get("remind"), dict):  # 主動提醒：用電異常
        rem = settings.setdefault("remind", {})
        for key in ("anomaly",):
            if key in body["remind"]:
                rem[key] = bool(body["remind"][key])
    if isinstance(body.get("presence"), dict):
        pres = settings.setdefault("presence", {})
        for key in ("away_scene",):  # 回家要做的事改在「回家自動開」（/api/arrive-rules）
            if key in body["presence"]:
                v = body["presence"][key]
                pres[key] = v if v and store.scene(v) else None
        if "grace_min" in body["presence"]:
            pres["grace_min"] = min(60, max(2, int(body["presence"]["grace_min"])))
        if body["presence"].get("left_on") in ("notify", "off", "none"):  # 沒人在家還有電器開著：通知／自動關／不管
            pres["left_on"] = body["presence"]["left_on"]
        if "risky_off" in body["presence"]:  # 高風險電器：大家出門就關（False = 只緊急通知）
            pres["risky_off"] = bool(body["presence"]["risky_off"])
    if "weather" in body:  # 首頁顯示天氣（每 10 分鐘向氣象署查一次）
        settings["weather"] = bool(body["weather"])
        if settings["weather"]:
            hub.recheck_calendar()
            hub.weather.reset()
    if "life_layout" in body:  # 生活頁的卡片排列：三欄，每欄是卡片代號的順序；hidden 是藏起來的
        lay = body["life_layout"]
        cards = {"alerts", "weather", "sun", "bike", "bus", "garbage", "outage"}
        if lay is None:
            settings.pop("life_layout", None)
        elif isinstance(lay, dict) and isinstance(lay.get("cols"), list):
            seen: set[str] = set()
            cols = []
            for col in lay["cols"][:3]:
                cols.append([c for c in (col if isinstance(col, list) else []) if c in cards and not (c in seen or seen.add(c))])
            while len(cols) < 3:
                cols.append([])
            for c in sorted(cards - seen):  # 漏掉的補在最後一欄
                cols[2].append(c)
            settings["life_layout"] = {"cols": cols, "hidden": sorted({c for c in lay.get("hidden") or [] if c in cards})}
    if "home_layout" in body:  # 首頁房間卡片的排列：{欄數: [[區域 id…], …]}；某個欄數給 null 就恢復自動排列
        lay = body["home_layout"]
        cur = dict(settings.get("home_layout") or {})
        if lay is None:
            cur = {}
        elif isinstance(lay, dict):
            ids = {r["id"] for r in store.rooms} | {"_none"}
            for n, cols in lay.items():
                if not (isinstance(n, str) and n.isdigit() and 2 <= int(n) <= 8):
                    continue
                if not isinstance(cols, list):
                    cur.pop(n, None)
                    continue
                seen: set[str] = set()
                cur[n] = [[x for x in (c if isinstance(c, list) else []) if isinstance(x, str) and x in ids and not (x in seen or seen.add(x))]
                          for c in cols[: int(n)]]
        if cur:
            settings["home_layout"] = cur
        else:
            settings.pop("home_layout", None)
    if "home_side" in body:  # 首頁右邊那一欄卡片的順序；null 恢復預設
        side = body["home_side"]
        cards = ("ask", "people", "energy", "next")
        if isinstance(side, list):
            order = [c for c in dict.fromkeys(x for x in side if isinstance(x, str)) if c in cards]
            settings["home_side"] = order + [c for c in cards if c not in order]
        else:
            settings.pop("home_side", None)
    if "weekly" in body:  # 每週日晚上的摘要推播
        settings["weekly"] = bool(body["weekly"])
    if "matter_scenes" in body:  # 情境也放到 Google Home（打開 = 執行）
        settings["matter_scenes"] = bool(body["matter_scenes"])
    if "night_enhance" in body:  # 夜間畫面增強（Jetson 辨識前先提亮；錄影和看到的畫面不變）
        settings["night_enhance"] = bool(body["night_enhance"])
        hub.gpu._pushed = None
    if isinstance(body.get("router"), dict):
        r = body["router"]
        host = str(r.get("host", "")).strip()
        user = str(r.get("user", "")).strip()
        if host and not re.fullmatch(r"(10|172|192)\.[0-9.]{3,11}", host):
            raise HTTPException(400, "路由器的位址要是家裡網路的 IP（例如 192.168.1.1）")
        if user and not re.fullmatch(r"[A-Za-z0-9._-]{1,32}", user):
            raise HTTPException(400, "帳號名稱只能有英文、數字和 . _ -")
        settings["router"] = {"host": host, "user": user, "port": min(65535, max(1, int(r.get("port") or 22)))}
    store.save()
    return await _done()


@app.post("/api/day-off")
async def day_off(body: dict = Body(...)) -> dict[str, Any]:
    """今天放假（颱風假、請假）：打開「國定假日不執行」的排程今天都跳過。"""
    if body.get("on"):
        store.data["day_off"] = date.today().isoformat()
    else:
        store.data.pop("day_off", None)
    store.save()
    hub.mark_native()
    return await _done()


# ---- 天氣（氣象署、環境部的授權碼）----


@app.put("/api/weather/keys")
async def weather_keys(body: dict = Body(...)) -> dict[str, Any]:
    """{"cwa": 氣象署授權碼, "moenv": 環境部 API 金鑰}（空字串 = 刪除）；不會回傳。"""
    cwa = body.get("cwa")
    moenv = body.get("moenv")
    if cwa and not re.fullmatch(r"CWA-[A-Fa-f0-9\-]{20,60}", str(cwa).strip()):
        raise HTTPException(400, "氣象署授權碼格式不對，應該是 CWA- 開頭")
    if moenv and not re.fullmatch(r"[A-Za-z0-9\-]{16,80}", str(moenv).strip()):
        raise HTTPException(400, "環境部 API 金鑰格式不對")
    hub.weather.set_keys(None if cwa is None else str(cwa), None if moenv is None else str(moenv))
    hub.recheck_calendar()
    await hub.changed()
    return {"cwa": bool(hub.weather.key()), "moenv": bool(hub.weather.air_key())}


@app.get("/api/sunlog")
async def sunlog_summary() -> dict[str, Any]:
    """日照紀錄記了多少（幾筆、幾天、最近一筆的太陽位置和直射比例）；亮度格子本身不回傳。"""
    return hub.sunlog.summary()


@app.get("/api/sunlog/today")
async def sunlog_today() -> dict[str, Any]:
    """今天的日照：每台室內攝影機每 5 分鐘照到幾成、幾點開始照到、照了多久；加上現在太陽在哪、日出日落。"""
    now = datetime.now().astimezone()
    start = now.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    out = hub.sunlog.day(start, start + 86400)
    for c in out["cams"]:
        cam = hub.cameras.get(c["cam"])
        c["name"] = (cam or {}).get("name") or c["cam"]
    loc = hub.location()
    out["sun"] = None
    if loc:
        az, el = sunpos.position(now, loc[0], loc[1])
        out["sun"] = {"az": round(az, 1), "el": round(el, 1), "sunrise": hub._sun_min(1, now.date()), "sunset": hub._sun_min(2, now.date())}
    return out


@app.get("/api/local/map")
async def local_map() -> dict[str, Any]:
    """家附近的街道（座標是離家幾公尺，不是經緯度）。"""
    return hub.local.map()


@app.put("/api/local")
async def local_settings(body: dict = Body(...)) -> dict[str, Any]:
    """生活資訊：{"stop": {"lineid", "rank"}, "roads": [路名], "garbage_notify", "outage_notify", "bus_routes": [路線名], "bus_pick": {"路線代碼:方向": 站牌代碼｜"off"}, "bike_station": 站號, "bike_show"}；只存在樹莓派上。"""
    cfg = store.data["settings"].setdefault("local", {})
    if isinstance(body.get("stop"), dict):
        cfg["stop"] = {"lineid": str(body["stop"].get("lineid", ""))[:20], "rank": str(body["stop"].get("rank", ""))[:6]}
    if isinstance(body.get("roads"), list):
        cfg["roads"] = [str(r).strip()[:20] for r in body["roads"] if str(r).strip()][:8]
        hub.local.recheck()
    for k in ("garbage_notify", "outage_notify", "fun"):
        if k in body:
            cfg[k] = bool(body[k])
    bike = cfg.setdefault("bike", {})
    if "bike_station" in body:  # 首頁顯示哪一站
        bike["station"] = str(body["bike_station"])[:12]
    if "bike_show" in body:
        bike["show"] = bool(body["bike_show"])
        hub.local.bike._tried = 0
    bus = cfg.setdefault("bus", {})
    if isinstance(body.get("bus_routes"), list):
        bus["routes"] = list(dict.fromkeys(str(r).strip()[:12] for r in body["bus_routes"] if str(r).strip()))[:10]
        hub.local.bus._tried = 0
    if isinstance(body.get("bus_pick"), dict):  # {"路線代碼:方向": 站牌代碼 或 "off"}
        bus.setdefault("pick", {}).update({str(k)[:20]: str(v)[:12] for k, v in body["bus_pick"].items()})
    store.save()
    hub.local._at.pop("truck", None)
    await hub.changed()
    return hub.local.report()


# ---- 問家裡（Claude）----


@app.get("/api/assistant")
async def assistant_status() -> dict[str, Any]:
    return assistant.status()


@app.put("/api/assistant")
async def assistant_settings(body: dict = Body(...)) -> dict[str, Any]:
    """{"key": API 金鑰（空字串 = 刪除）, "model": 模型}；金鑰不會回傳。"""
    if "key" in body:
        key = str(body["key"] or "").strip()
        if key and not re.fullmatch(r"sk-ant-[A-Za-z0-9_\-]{20,300}", key):
            raise HTTPException(400, "金鑰格式不對，應該是 sk-ant- 開頭")
        assistant.set_key(key or None)
    if "cap" in body:
        store.data["settings"].setdefault("assistant", {})["cap"] = max(0.0, min(500.0, float(body["cap"] or 0)))
        store.save()
    if body.get("model") in ASSISTANT_MODELS:
        store.data["settings"].setdefault("assistant", {})["model"] = body["model"]
        store.save()
    await hub.changed()
    return assistant.status()


async def _start(coro: Any) -> None:
    """要等很久的工作在背景做，馬上回答；畫面看 busy，做完自己更新（關掉畫面也不會做到一半停下來）。"""
    hub._spawn(coro)
    await asyncio.sleep(0.05)  # 讓它先開始，busy 才會是 True


@app.get("/api/patrol")
async def patrol_get() -> dict[str, Any]:
    """Claude 巡家：設定和最近一次的結果。"""
    return hub.patrol.status()


@app.put("/api/patrol")
async def patrol_set(body: dict = Body(...)) -> dict[str, Any]:
    """{"on", "time": "22:30", "items": [...], "extra": 另外交代, "notify": "issue"|"always"}"""
    try:
        return hub.patrol.set(body)
    except ValueError as err:
        raise HTTPException(400, str(err)) from err


@app.post("/api/patrol/run")
async def patrol_run() -> dict[str, Any]:
    """現在巡一次（在背景做，大約 10 秒；busy 變成 false 就是好了）。"""
    if not assistant.configured:
        raise HTTPException(400, "還沒設定 Anthropic API 金鑰")
    if hub.patrol.busy:
        raise HTTPException(409, "正在巡")
    await _start(hub.patrol.run())
    return hub.patrol.status()


@app.get("/api/netwatch")
async def netwatch_get() -> dict[str, Any]:
    """網路監測：每項檢查的結果、外網連線時間（7 天，每 5 分鐘一筆）、測速紀錄、AdGuard 每台裝置今天的查詢量。"""
    return hub.netwatch.status()


@app.post("/api/netwatch/check")
async def netwatch_check() -> dict[str, Any]:
    """現在重新檢查一次（會重讀路由器的設定）。"""
    hub.netwatch._router_at = 0.0
    if not hub.netwatch.recheck:
        async def go() -> None:
            hub.netwatch.recheck, hub.netwatch.check_err = True, None
            try:
                await hub.netwatch.check()
            except Exception as err:  # noqa: BLE001  畫面要講沒成功，不能說「檢查好了」
                hub.netwatch.check_err = str(err)[:200] or type(err).__name__
                raise
            finally:
                hub.netwatch.recheck = False
        await _start(go())
    return hub.netwatch.status()


@app.post("/api/netwatch/reboot")
async def netwatch_reboot(body: dict = Body(...)) -> dict[str, Any]:
    """{"who": "jetson"} 提醒說要重新開機的那一台，直接重開（只有 Jetson；只在家裡或 VPN）。"""
    try:
        await hub.netwatch.reboot(str(body.get("who") or ""))
    except ValueError as err:
        raise HTTPException(400, str(err)) from err
    return hub.netwatch.status()


@app.post("/api/netwatch/accept")
async def netwatch_accept(body: dict = Body(...)) -> dict[str, Any]:
    """{"id": 檢查項目} 「這是我改的」：用現在的設定當新的基準。"""
    try:
        hub.netwatch.accept(str(body.get("id") or ""))
    except ValueError as err:
        raise HTTPException(400, str(err)) from err
    return hub.netwatch.status()


@app.get("/api/todo/snooze")
async def todo_snooze_get() -> dict[str, Any]:
    """首頁鈴鐺裡被按「先不用提醒」的項目：{key: {tone, n, until}}。"""
    return {"items": todo_snooze.list()}


@app.post("/api/todo/snooze")
async def todo_snooze_set(body: dict = Body(...)) -> dict[str, Any]:
    """{"key", "tone", "n", "days"} 先不用提醒；{"key", "clear": true} 取消。變嚴重或數字變大會再出現。"""
    key = str(body.get("key") or "")
    try:
        if body.get("clear"):
            return {"items": todo_snooze.clear(key)}
        return {"items": todo_snooze.snooze(key, str(body.get("tone") or ""), float(body.get("n") or 0), float(body.get("days") or 30))}
    except (TypeError, ValueError) as err:
        raise HTTPException(400, str(err)) from err


@app.post("/api/netwatch/speedtest")
async def netwatch_speedtest() -> dict[str, Any]:
    """現在在路由器上測一次速度（在背景測，大約 30 秒，會用掉約 2 GB 流量）。"""
    if hub.netwatch.speed_busy:
        raise HTTPException(409, "正在測速")

    async def go() -> None:
        try:
            await hub.netwatch.speedtest()
        except Exception as err:  # noqa: BLE001
            hub.netwatch.speed_err = str(err)[:200] or "路由器沒有回應"

    hub.netwatch.speed_err = None
    await _start(go())
    return hub.netwatch.status()


@app.get("/api/secwatch")
async def secwatch_get() -> dict[str, Any]:
    """安全巡查（試用中）：掃埠、韌體和漏洞、被擋的裝置、半夜進門、門口徘徊、好幾個晚上出現的陌生人。"""
    return hub.secwatch.status()


@app.post("/api/secwatch/expect")
async def secwatch_expect(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    """預告等一下樹莓派上會有的變動（只收樹莓派本機來的）：{"what": "port"/"self", "value": 埠號, "why", "minutes"}。到時候那一筆標「預告過」、收起來。"""
    if not _is_local(request):
        raise HTTPException(403, "只能在樹莓派本機預告")
    try:
        return hub.secwatch.expect(str(body.get("what") or ""), str(body.get("value") or ""), str(body.get("why") or ""), int(body.get("minutes") or 15))
    except ValueError as err:
        raise HTTPException(400, str(err)) from err


@app.post("/api/secwatch/nas")
async def secwatch_nas(body: dict = Body(...)) -> dict[str, Any]:
    """加一台 NAS 讓樹莓派登入讀 DSM 版本：{"url", "user", "password"}（先登入試，成功才存）；{"url", "remove": true} 拿掉。"""
    try:
        if body.get("remove"):
            hub.secwatch.nas_del(str(body.get("url") or ""))
        else:
            await hub.secwatch.nas_set(str(body.get("url") or ""), str(body.get("user") or ""), str(body.get("password") or ""))
    except (ValueError, RuntimeError) as err:
        raise HTTPException(400, str(err)) from err
    return hub.secwatch.status()


@app.post("/api/secwatch/mark")
async def secwatch_mark(body: dict = Body(...)) -> dict[str, Any]:
    """標一筆紀錄是真的還是誤報：{"t", "title", "v": "real"/"false"/"mine"/null}。"""
    try:
        hub.secwatch.mark(int(body.get("t") or 0), str(body.get("title") or ""), body.get("v"))
    except ValueError as err:
        raise HTTPException(400, str(err)) from err
    return hub.secwatch.status()


@app.post("/api/secwatch/ai")
async def secwatch_ai(body: dict = Body(...)) -> dict[str, Any]:
    """每一筆新紀錄要不要請 Claude 看（只給意見）：{"on"}。"""
    try:
        hub.secwatch.set_ai(bool(body.get("on")))
    except ValueError as err:
        raise HTTPException(400, str(err)) from err
    return hub.secwatch.status()


@app.post("/api/secwatch/notify")
async def secwatch_notify(body: dict = Body(...)) -> dict[str, Any]:
    """某一項要不要發通知：{"kind", "on"}。"""
    try:
        hub.secwatch.set_notify(str(body.get("kind") or ""), bool(body.get("on")))
    except ValueError as err:
        raise HTTPException(400, str(err)) from err
    return hub.secwatch.status()


@app.get("/api/secwatch/notes")
async def secwatch_notes() -> dict[str, Any]:
    """攻擊者筆記：這週的結論、每個攻擊行動（要什麼、打什麼、家裡會不會中）。"""
    return notes.status()


@app.post("/api/secwatch/notes/run")
async def secwatch_notes_run() -> dict[str, Any]:
    """現在更新攻擊者筆記（要先打開「請 Claude 看」；在背景跑，約一分鐘）。"""
    if not (hub.secwatch.s.get("ai") or {}).get("on") or not hub.assistant.configured:
        raise HTTPException(400, "要先打開「請 Claude 看每一筆紀錄」")
    if notes.busy:
        raise HTTPException(409, "正在更新")
    hub._spawn(_notes_run())
    await asyncio.sleep(0.2)
    return notes.status()


@app.post("/api/secwatch/notes/state")
async def secwatch_notes_state(body: dict = Body(...)) -> dict[str, Any]:
    """攻擊者筆記建議的規則、假頁面：{"id", "state": "on"/"off"}。"""
    try:
        notes.set_state(str(body.get("id") or ""), str(body.get("state") or ""))
    except ValueError as err:
        raise HTTPException(400, str(err)) from err
    return notes.status()


@app.post("/api/secwatch/run")
async def secwatch_run(body: dict = Body(...)) -> dict[str, Any]:
    """現在掃（{"what": "scan"}，在背景跑，幾分鐘到半小時）、現在查韌體和漏洞（{"what": "cve"}），
    或現在重跑今天的每天總結（{"what": "daily"}，例如早上因為金鑰失效失敗了）。"""
    what = body.get("what")
    sw = hub.secwatch
    if what == "scan":
        if sw.scan_busy:
            raise HTTPException(409, "正在掃")
        hub._spawn(sw.scan())
    elif what == "cve":
        if sw.cve_busy:
            raise HTTPException(409, "正在查")
        hub._spawn(sw.check_versions())
    elif what == "daily":
        if not sw.daily_fn or not assistant.configured:
            raise HTTPException(400, "還沒設定 Claude 金鑰")
        if sw.daily_busy:
            raise HTTPException(409, "正在整理")
        sw.daily_busy = True
        hub._spawn(sw._daily())
    else:
        raise HTTPException(400, "what 要是 scan、cve 或 daily")
    await asyncio.sleep(0.2)
    return sw.status()


@app.get("/api/ideas")
async def ideas_get() -> dict[str, Any]:
    """Claude 從習慣建議的自動化（草稿；前端按「建立」時呼叫原本的 API）。"""
    return hub.ideas.status()


@app.post("/api/ideas/run")
async def ideas_run() -> dict[str, Any]:
    if not assistant.configured:
        raise HTTPException(400, "還沒設定 Anthropic API 金鑰")
    if hub.ideas.busy:
        raise HTTPException(409, "正在想")
    await _start(hub.ideas.run())
    return hub.ideas.status()


@app.post("/api/ideas/{item_id}/{what}")
async def ideas_drop(item_id: str, what: str) -> dict[str, Any]:
    """建立了（done）或按「不要」（dismiss，之後不再建議）：從清單拿掉。"""
    if what not in ("done", "dismiss"):
        raise HTTPException(404, "沒有這個")
    hub.ideas.drop(item_id[:20], what == "dismiss")
    return hub.ideas.status()


@app.post("/api/assistant/chat")
async def assistant_chat(request: Request, body: dict = Body(...)) -> Any:
    """{"messages": [{"role": "user"|"assistant", "content": 文字}]} → {"reply", "actions", "usd"}；"stream": true → 一行一個 JSON（text／clear／doing／done／error）"""
    msgs, can_view = list(body.get("messages") or []), _can_view(request)
    if not body.get("stream"):
        return await _ask(msgs, can_view)
    # 一邊寫一邊送：一行一個 JSON。工作在背景做完，畫面關掉也不會做到一半停下來
    q: asyncio.Queue[dict[str, Any] | None] = asyncio.Queue()

    async def work() -> None:
        try:
            q.put_nowait({"done": await _ask(msgs, can_view, q.put_nowait)})
        except HTTPException as err:
            q.put_nowait({"error": err.detail})
        except Exception:  # noqa: BLE001
            _LOGGER.exception("問家裡出錯")
            q.put_nowait({"error": "家庭中控出錯了，等一下再試"})
        finally:
            q.put_nowait(None)
    hub._spawn(work())

    async def lines():
        while (ev := await q.get()) is not None:
            yield json.dumps(ev, ensure_ascii=False) + "\n"
    return StreamingResponse(lines(), media_type="application/x-ndjson", headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})


@app.post("/api/assistant/warm")
async def assistant_warm() -> dict[str, Any]:
    """打開「問家裡」：先接好連線，第一句才不用多等。"""
    hub._spawn(assistant.warm())
    return {"ok": True}


async def _ask(msgs: list[dict[str, Any]], can_view: bool, emit: Any = None) -> dict[str, Any]:
    import anthropic  # noqa: PLC0415

    try:
        result = await assistant.chat(msgs, can_view=can_view, emit=emit)
    except anthropic.AuthenticationError:
        raise HTTPException(400, "API 金鑰無效，請到設定重新貼上") from None
    except anthropic.PermissionDeniedError:
        raise HTTPException(403, "這把金鑰沒有權限，或帳戶沒有額度") from None
    except anthropic.RateLimitError:
        raise HTTPException(429, "用得太快了，等一下再試") from None
    except anthropic.APIConnectionError:
        raise HTTPException(503, "連不上 Anthropic，確認樹莓派有網路") from None
    except anthropic.APIStatusError as err:
        _LOGGER.warning("Claude API 錯誤：%s", err)
        raise HTTPException(502, f"Claude 那邊出錯了（{err.status_code}），等一下再試") from None
    except (RuntimeError, ValueError) as err:
        raise HTTPException(400, str(err)) from None
    await hub.changed()
    return result


@app.get("/api/weekly")
async def weekly() -> dict[str, Any]:
    """每週摘要的內容（預覽用）。"""
    return {"text": hub.weekly_text()}


# ---- 路由器：連線裝置、誰在家 ----


def _mac(v: Any) -> str | None:
    v = str(v or "").strip().upper()
    return v if re.fullmatch(r"([0-9A-F]{2}:){5}[0-9A-F]{2}", v) else None


def _locate_person(pid: str) -> dict[str, Any]:
    p = next((x for x in store.data["people"] if x["id"] == pid), None)
    if p is None:
        raise HTTPException(404, "找不到這個人")
    return p


@app.get("/api/locate/{pid}")
async def locate_get(pid: str) -> dict[str, Any]:
    """人在哪個房間（實驗）：每個房間教了幾筆、現在的判斷、是不是正在教。"""
    p = _locate_person(pid)
    counts = hub.locator.counts(p["macs"])
    return {"rooms": [{**r, "count": counts.get(r["id"], 0)} for r in hub.locate_rooms()],
            "where": hub.person_where(p), "training": hub.locator.training_left(p["macs"]),
            "min": LOCATE_MIN, "train_s": LOCATE_TRAIN_S, "train_choices": list(LOCATE_CHOICES), "online": any(hub.router.online(m) for m in p["macs"])}


@app.post("/api/locate/{pid}/train")
async def locate_train(pid: str, body: dict = Body(...)) -> dict[str, Any]:
    """拿著這個人的手機站在某個房間：記幾分鐘訊號（seconds 從 TRAIN_CHOICES 選，預設 5 分鐘）。"""
    p = _locate_person(pid)
    room = str(body.get("room") or "")
    if room not in {r["id"] for r in hub.locate_rooms()}:
        raise HTTPException(400, "沒有這個房間")
    if not any(hub.router.online(m) for m in p["macs"]):
        raise HTTPException(409, "這個人的手機現在沒連著 Wi-Fi")
    try:
        seconds = int(body.get("seconds") or LOCATE_TRAIN_S)
    except (TypeError, ValueError):
        seconds = 0
    if seconds not in LOCATE_CHOICES:
        raise HTTPException(400, "記的時間只能選 " + "、".join(f"{s // 60}" for s in LOCATE_CHOICES) + " 分鐘")
    hub.locator.train(p["macs"], room, seconds)
    return {"ok": True, "training": hub.locator.training_left(p["macs"])}


@app.delete("/api/locate/{pid}/train")
async def locate_cancel(pid: str) -> dict[str, Any]:
    hub.locator.cancel(_locate_person(pid)["macs"])
    return {"ok": True}


@app.delete("/api/locate/{pid}")
async def locate_forget(pid: str, room: str | None = None) -> dict[str, Any]:
    """清掉教過的訊號（room 不給就全部清掉）。"""
    hub.locator.forget(_locate_person(pid)["macs"], room)
    store.save()
    return {"ok": True}


@app.get("/api/net")
async def net() -> dict[str, Any]:
    return hub.net_report()


@app.patch("/api/net/devices/{mac}")
async def edit_net_device(mac: str, body: dict = Body(...)) -> dict[str, Any]:
    """{"label": 自己取的名字 或 null, "map": 放到訊號地圖, "trusted": 不用配對, "same_as": 跟哪台是同一台（MAC；null 拆開）}"""
    m = _mac(mac)
    if not m:
        raise HTTPException(400, "MAC 格式不對")
    d = store.data["net_devices"].setdefault(m, {"first": time.time()})
    if "label" in body:
        label = str(body["label"] or "").strip()[:30]
        d["label"] = label or None
    if "trusted" in body:
        d["trusted"] = bool(body["trusted"])
    if body.get("not_same"):  # 「可能是同一台」按了「不是」：這兩台不再建議
        o = _mac(body["not_same"])
        if o and o not in (d.get("not_same") or []):
            d["not_same"] = [*(d.get("not_same") or []), o][-20:]
    if "same_as" in body:
        t = _mac(body["same_as"]) if body["same_as"] else None
        if body["same_as"] and (not t or t == m):
            raise HTTPException(400, "要選另一台裝置")
        if t:
            if (store.data["net_devices"].get(t) or {}).get("same_as"):
                t = store.data["net_devices"][t]["same_as"]  # 選到已經併進別台的：併到那台
            for v in store.data["net_devices"].values():
                if v.get("same_as") == m:
                    v["same_as"] = t  # 原本併到這台的，跟著一起過去
            store.data["net_devices"].setdefault(t, {"first": time.time()})
        d["same_as"] = t if t != m else None
    if "map" in body:
        d["map"] = bool(body["map"])
        if not d["map"]:
            hub.sensing.forget(m)
            store.data["floorplan"]["items"].pop(m, None)
    store.save()
    await hub.changed()
    return hub.net_report()


def _person(body: dict[str, Any]) -> dict[str, Any]:
    name = str(body.get("name", "")).strip()[:20]
    if not name:
        raise HTTPException(400, "請填名字")
    macs = [m for m in (_mac(x) for x in (body.get("macs") or [])[:6]) if m]
    return {"name": name, "macs": list(dict.fromkeys(macs))}


@app.post("/api/people")
async def add_person(body: dict = Body(...)) -> dict[str, Any]:
    if len(store.data["people"]) >= 12:
        raise HTTPException(400, "最多 12 個人")
    store.data["people"].append({"id": uuid.uuid4().hex[:8], **_person(body)})
    store.save()
    return await _done()


@app.put("/api/people/{pid}")
async def edit_person(pid: str, body: dict = Body(...)) -> dict[str, Any]:
    p = next((x for x in store.data["people"] if x["id"] == pid), None)
    if p is None:
        raise HTTPException(404, "找不到這個人")
    p.update(_person(body))
    store.save()
    return await _done()


@app.post("/api/people/{pid}/presence")
async def override_presence(pid: str, body: dict = Body(...)) -> dict[str, Any]:
    """判斷錯了，手動改：{"home": true}＝其實在家、{"home": false}＝其實出門了。"""
    try:
        hub.presence_override(pid, bool(body.get("home")))
    except KeyError:
        raise HTTPException(404, "找不到這個人") from None
    store.save()
    return await _done()


@app.post("/api/presence/away-now")
async def away_now() -> dict[str, Any]:
    """不等了，現在就執行「出門」。"""
    try:
        hub.away_now()
    except ValueError as err:
        raise HTTPException(409, str(err)) from None
    store.save()
    return await _done()


@app.delete("/api/people/{pid}")
async def delete_person(pid: str) -> dict[str, Any]:
    store.data["people"] = [x for x in store.data["people"] if x["id"] != pid]
    hub._presence.pop(pid, None)
    store.save()
    return await _done()


@app.post("/api/test-notify")
async def test_notify() -> dict[str, Any]:
    n = hub.notifier
    if n.status()["line"]:
        try:
            await asyncio.to_thread(n.push_now, "測試通知", "收到這則訊息，就代表家庭中控的通知設定好了")
        except LineError as err:
            raise HTTPException(502, str(err)) from None
    else:
        raise HTTPException(400, "還沒有設定 LINE 通知")
    return {"ok": True}


@app.get("/api/kasa/auth")
async def kasa_auth_get() -> dict[str, Any]:
    """新款插座的 TP-Link 帳號：有沒有設定、哪些插座在等帳密。密碼不回傳。"""
    return hub.kasa_auth.status()


@app.put("/api/kasa/auth")
async def kasa_auth_set(body: dict = Body(...)) -> dict[str, Any]:
    """{"username": TP-Link 帳號（Email）, "password"}；都空白 = 刪除。存好馬上重新找一次插座。"""
    user, pw = str(body.get("username", "")).strip()[:120], str(body.get("password", ""))[:200]
    if not user and not pw:
        await asyncio.to_thread(hub.kasa_auth.clear)
    elif not user or not pw or "@" not in user:
        raise HTTPException(400, "要填 TP-Link 帳號（Email）和密碼")
    else:
        await asyncio.to_thread(hub.kasa_auth.set, user, pw)
        await hub.discover()
    await hub.changed()
    return hub.kasa_auth.status()


@app.put("/api/notify")
async def notify_set(body: dict = Body(...)) -> dict[str, Any]:
    """{"line_token": LINE 的 Channel access token}（空字串 = 刪除）；只存在樹莓派上，不會回傳。
    {"line_on": false}：先不用 LINE 送（權杖留著，之後可以再打開），通知只靠手機推播。"""
    if "line_on" in body and "line_token" not in body:
        store.data["settings"].setdefault("notify", {})["line"] = bool(body["line_on"])
        store.save()
        await hub.changed()
        return hub.notifier.status()
    token = str(body.get("line_token", "")).strip()
    if token and not re.fullmatch(r"[A-Za-z0-9+/=]{100,300}", token):
        raise HTTPException(400, "格式不對：要貼的是 Messaging API 分頁最下面的 Channel access token（很長的一串）")
    try:
        out = await asyncio.to_thread(hub.notifier.set_token, token)
    except LineError as err:
        raise HTTPException(400, str(err)) from None
    await hub.changed()
    return out


@app.get("/api/notify/usage")
async def notify_usage() -> dict[str, Any]:
    try:
        return await asyncio.to_thread(hub.notifier.usage)
    except LineError as err:
        return {"error": str(err)}


# ---- Google Home 串接（Matter） ----


@app.put("/api/matter")
async def matter_report(request: Request, body: dict = Body(...)) -> dict[str, Any]:
    # 只有樹莓派上的 Matterbridge 外掛可以回報，區網裡的其他裝置不行
    if not request.client or request.client.host not in LOCAL:
        raise HTTPException(403, "只接受本機回報")
    status = {
        "online": bool(body.get("online")),
        "commissioned": bool(body.get("commissioned")),
        "manual_code": str(body.get("manual_code") or "")[:20],
        "qr_code": str(body.get("qr_code") or "")[:64],
        "fabrics": [
            {"vendor": str(f.get("vendor") or "")[:40], "label": str(f.get("label") or "")[:40]}
            for f in (body.get("fabrics") or [])[:8]
            if isinstance(f, dict)
        ],
        "plugs": int(body.get("plugs") or 0),
    }
    was_running = (hub.matter_status() or {}).get("running")
    changed = status != hub.matter
    hub.matter = status
    hub.matter_seen = time.monotonic()
    if changed or not was_running:
        await hub.changed()
    return {"ok": True}


@app.get("/api/matter/qr.svg")
async def matter_qr() -> Response:
    status = hub.matter_status()
    # 配對好之後就不再提供配對碼
    if not status or status["commissioned"] or not status["qr_code"]:
        raise HTTPException(404, "目前不需要配對")
    out = io.BytesIO()
    segno.make(status["qr_code"], error="m").save(out, kind="svg", scale=6, border=2, dark="#000", light="#fff")
    return Response(out.getvalue(), media_type="image/svg+xml", headers={"Cache-Control": "no-store"})


# Matterbridge 管理頁的通行證：從插座 App 點連結才發，12 小時有效。
# :8283 的 nginx 每個請求都會來問 /api/matterbridge/auth。
# cookie 不分連接埠，所以 :8443 發的 cookie 瀏覽器到 :8283 也會帶著。
MB_COOKIE = "plughub_mb"
MB_TTL = 12 * 3600
mb_passes: dict[str, float] = {}


@app.get("/matterbridge")
async def open_matterbridge(request: Request) -> RedirectResponse:
    now = time.time()
    for token, expires in list(mb_passes.items()):
        if expires < now:
            del mb_passes[token]
    token = secrets.token_urlsafe(32)
    mb_passes[token] = now + MB_TTL
    host = request.url.hostname or "localhost"
    if ":" in host:
        host = f"[{host}]"
    response = RedirectResponse(f"http://{host}:8283/", status_code=303)
    # 管理頁在 http 的 8283，這張不能加 Secure；它只開放家裡網路、12 小時就失效
    response.set_cookie(MB_COOKIE, token, max_age=MB_TTL, httponly=True, samesite="lax", path="/")
    return response


@app.get("/api/matterbridge/auth")
async def matterbridge_auth(request: Request) -> Response:
    if not request.client or request.client.host not in LOCAL:
        raise HTTPException(403, "只接受本機")
    expires = mb_passes.get(request.cookies.get(MB_COOKIE, ""))
    return Response(status_code=204 if expires and expires > time.time() else 401)


# ---- 網頁 ----


# 畫面（React，app/web 編譯出來的）
WEB = Path(__file__).parent / "web"


@app.get("/")
async def index() -> Response:
    page = WEB / "index.html"
    if not page.exists():  # 沒有經過 Docker 編譯（例如直接跑測試）
        return Response("<!doctype html><meta charset=utf-8><title>家庭中控</title><p>畫面還沒編譯：到 app/web 執行 npm run build，或用 ./deploy.sh。",
                        media_type="text/html", headers={"Cache-Control": "no-cache"})
    return FileResponse(page, headers={"Cache-Control": "no-cache"})


@app.get("/sw.js")
async def service_worker() -> Response:
    """推播用的 service worker：要放在網站根目錄才管得到整個 App。只處理推播，不快取任何東西。"""
    path = WEB / "sw.js"
    if not path.exists():
        raise HTTPException(404, "還沒編譯新版畫面")
    return FileResponse(path, media_type="text/javascript", headers={"Cache-Control": "no-cache"})


@app.get("/old")
@app.get("/old/")
@app.get("/new")
@app.get("/new/")
async def new_redirect() -> RedirectResponse:
    # 以前試用期間的網址（/new）和舊版畫面的網址（/old，已經移除）：書籤都改到首頁
    return RedirectResponse("/")


class _Immutable(StaticFiles):
    """檔名有內容雜湊（改了就換檔名），瀏覽器可以放心存一年、不用每次回來問。"""

    def file_response(self, *args: Any, **kwargs: Any) -> Response:
        resp = super().file_response(*args, **kwargs)
        resp.headers["Cache-Control"] = "public, max-age=31536000, immutable"
        return resp


if (WEB / "assets").is_dir():
    app.mount("/assets", _Immutable(directory=WEB / "assets"), name="web")

app.mount("/static", StaticFiles(directory=STATIC), name="static")


# ---- 功能使用統計、設定進度 ----

USAGE_SKIP = {"usage_hit", "setup_skip"}  # 統計本身不算


@app.post("/api/usage")
async def usage_hit(body: dict = Body(...)) -> dict[str, Any]:
    """畫面回報看了哪些頁：{"keys": ["page:map", …]}（只收 page: 開頭，一次最多 20 個）。"""
    n = 0
    for key in list(body.get("keys") or [])[:20]:
        if isinstance(key, str) and key.startswith("page:") and hub.usage.hit(key):
            n += 1
    return {"ok": True, "count": n}


@app.get("/api/usage")
async def usage_get() -> dict[str, Any]:
    return hub.usage.summary()


def _setup_items() -> list[dict[str, Any]]:
    """還沒設定完的功能：做好了沒、去哪裡設定。畫面另外加「這台裝置用 HTTPS」。"""
    data = store.data
    live = [pid for pid in hub.plugs]
    fp = data["floorplan"]
    placed = {k.replace(":", "").lower() for k in (fp.get("items") or {})}
    placed |= {k[2:].lower() for k in (fp.get("items") or {}) if k.startswith("o:")}
    cams = [c for c in hub.cameras.list if c.get("enabled", True)]
    rooms_cams = [c for c in cams if c.get("role", "room") == "room"]
    entry_cams = [c for c in cams if c.get("role") == "entry"]
    b = hub.backup.report()
    items = [
        {"id": "line", "title": "LINE 通知", "hint": "提醒、攝影機、異常都靠它送到手機", "done": hub.notifier.status()["line"], "href": "#settings/s-notify"},
        {"id": "people", "title": "登記家人的手機", "hint": "知道誰在家：出門自動關、回家開燈、沒人在家時的通知", "done": any(p.get("macs") for p in data["people"]), "href": "#net"},
        {"id": "rooms", "title": "每個插座分好房間", "hint": f"還有 {sum(1 for pid in live if not store.meta(pid).room)} 個沒分", "done": all(store.meta(pid).room for pid in live), "href": "#edit"},
        {"id": "map", "title": "畫家中地圖", "hint": "畫房間、把插座放上去，地圖上就能直接開關", "done": bool(fp.get("rooms")) and all(pid.split("-")[0].lower() in placed or pid.lower() in placed for pid in live), "href": "#map"},
        {"id": "scene", "title": "建一個情境", "hint": "例如「睡覺」一次關掉好幾個插座", "done": bool(data["scenes"]), "href": "#edit"},
        {"id": "schedule", "title": "建一個排程", "hint": "固定時間、日出日落自動開關", "done": bool(store.schedules), "href": "#schedule"},
        {"id": "backup", "title": "自動備份", "hint": "設定壞掉、換樹莓派時可以還原", "done": bool(b.get("configured")) and bool(b.get("count")), "href": "#settings/s-sys"},
    ]
    if cams:
        items.append({"id": "cam_view", "title": "設定誰可以看攝影機", "hint": "只有勾選的裝置能看畫面", "done": bool(hub.cameras.viewers), "href": "#cameras"})
    if rooms_cams:
        left = [c["name"] for c in rooms_cams if not c.get("room")]
        items.append({"id": "cam_room", "title": "攝影機選房間", "hint": f"還沒選：{'、'.join(left)}" if left else "有人就開燈、地圖上顯示有人", "done": not left, "href": "#cameras"})
    if entry_cams:
        doors = [(c, z) for c in entry_cams for z in c.get("zones") or [] if z.get("kind") == "door"]
        left = [f"{c['name']}的{z['name']}" for c, z in doors if not all(camera_mod.ref_counts(z).values())]
        hint = (f"{'、'.join(left)}：門關著時，白天、晚上各記一次" if left else "開門偵測已經可以用") if doors else "在門口攝影機「新增偵測」選「門」，點出門的形狀"
        items.append({"id": "cam_door", "title": "門口攝影機：圈出門、記住關門的樣子", "hint": hint, "done": bool(doors) and not left, "href": "#cameras"})
    if cams:
        items.append({"id": "faces", "title": "登錄家人的臉", "hint": "認出家人就做對應的事，陌生人才通知", "done": any(p.get("kind") == "family" for p in hub.gallery.people.values()), "href": "#cameras"})
    skip = set(data["settings"].get("setup_skip") or [])
    for it in items:
        it["skipped"] = it["id"] in skip and not it["done"]
    return items


@app.get("/api/setup")
async def setup_get() -> dict[str, Any]:
    return {"items": _setup_items()}


@app.put("/api/setup/skip")
async def setup_skip(body: dict = Body(...)) -> dict[str, Any]:
    """{"id": 項目, "skip": true/false}：這項不需要（不再算進進度）。"""
    sid = str(body.get("id") or "")[:20]
    skip = [x for x in store.data["settings"].get("setup_skip") or [] if x != sid]
    if body.get("skip"):
        skip.append(sid)
    store.data["settings"]["setup_skip"] = skip
    store.save()
    return {"items": _setup_items()}

