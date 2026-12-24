"""風險判讀：每一件事一個分數（0～100），並列出每一條理由加減幾分。

方法是資安界評估風險的基本算法（發生的可能 × 造成的損害，NIST SP 800-30 那一類），拆成家裡看得懂的四個問題：
1. 做到哪一步了？（tactics 的六步；家裡面的事看是哪一種跡象）
2. 是不是衝著你家來的？（碰了真的 App、打的是你家有的設備、好幾天都回來、像真人在操作）
3. 碰到的東西重不重要？（樹莓派、路由器、NAS 比插座重要；那台本來就有弱點更糟）
4. 擋下了沒？（只碰到誘餌、已經封鎖、你確認過是自己做的）
分數只用來排順序和決定要不要請你看，不是業界標準；每一條都對得到紀錄，畫面上會列出來。
"""
from __future__ import annotations

from typing import Any

from . import tactics

HIGH, MID, LOW = 60, 30, 10
LEVELS = (("high", HIGH, "高"), ("mid", MID, "中"), ("low", LOW, "低"), ("info", 0, "記錄"))
STAGE_PTS = [5, 10, 20, 28, 34, 34]
# 家裡面的跡象：代號 → (分數, 這是哪一類偵測)
SIGNS: dict[str, tuple[int, str]] = {
    "lure_login": (55, "誘餌"), "lure_scan": (38, "誘餌"), "lure_touch": (12, "誘餌"),
    "link": (65, "連線"), "port": (60, "連線"), "block_out": (35, "連線"), "jet_port": (20, "連線"), "upload": (25, "連線"), "new_place": (12, "連線"),
    "miner": (70, "電腦"), "threat": (45, "電腦"), "account": (45, "電腦"), "key": (48, "電腦"), "login_abroad": (45, "電腦"), "login_new": (22, "電腦"),
    "av_off": (35, "電腦"), "fw_off": (30, "電腦"), "busy": (20, "電腦"), "silent": (15, "電腦"), "risky_on": (15, "電腦"), "autostart": (12, "電腦"), "new_port": (12, "電腦"),
    "stale": (10, "電腦"), "note": (4, "電腦"),
    "host_high": (52, "主機"), "host_mid": (25, "主機"), "tripwire": (55, "入口"), "router_ssh": (45, "路由器"), "router_web": (15, "路由器"), "infected": (60, "路由器"),
    "bad_site": (20, "路由器"), "ips": (25, "路由器"), "night_in": (50, "門口"), "loiter": (25, "門口"), "nights": (30, "門口"), "other": (15, "巡查"),
}
MACHINE = {"miner": "miner", "threat": "threat", "admins": "account", "users": "account", "keys": "key", "av_off": "av_off", "av_old": "stale", "fw_off": "fw_off", "busy": "busy",
           "silent": "silent", "checkup": "risky_on", "auto": "autostart", "ports": "new_port", "containers": "autostart", "updates": "stale", "secup": "stale", "rdp": "note"}
# 重要的東西：名字裡有這些字的
ASSETS = (("樹莓派", 10, "這台管全家的電器和攝影機"), ("路由器", 10, "全家的網路都經過它"), ("RT-", 10, "全家的網路都經過它"), ("NAS", 8, "放著重要的檔案"), ("Synology", 8, "放著重要的檔案"),
          ("攝影機", 6, "看得到家裡的畫面"), ("Foscam", 6, "看得到家裡的畫面"), ("LAPTOP", 6, "裡面有帳號和個人資料"), ("筆電", 6, "裡面有帳號和個人資料"), ("jetson", 6, "負責攝影機的辨識和錄影"))


def level(score: int) -> tuple[str, str]:
    return next((k, word) for k, least, word in LEVELS if score >= least)


def _out(score: float, why: list[dict[str, Any]]) -> dict[str, Any]:
    n = max(0, min(100, round(score)))
    k, word = level(n)
    return {"score": n, "level": k, "word": word, "why": why}


def machine_sign(e: dict[str, Any]) -> str:
    """電腦回報的一筆 → 是哪一種跡象。"""
    if e["what"] == "logins":
        return "login_abroad" if e["level"] == "high" else "login_new"
    return MACHINE.get(e["what"], "note")


def finding_sign(f: dict[str, Any]) -> str:
    """安全巡查的一筆 → 是哪一種跡象。"""
    k, t = f["kind"], f.get("title") or ""
    if k == "host":
        return "host_high" if (f.get("sev") or "high") == "high" else "host_mid"
    if k == "router":
        return "infected" if "挖礦" in t else "router_ssh" if "SSH" in t else "router_web" if "登入" in t else "bad_site" if "連到" in t else "ips"
    return k if k in SIGNS else "other"


def outside(an: dict[str, Any], f: dict[str, Any]) -> dict[str, Any]:
    """外面來的一件事。an：tactics.merge 的分析；f：{"days", "quiet_days"（幾天沒再來）, "ips", "actor", "blocked", "research", "linked": [裝置], "real_ips": n（路由器在真的裝置前面擋下）, "own": {代號: 名稱}}。"""
    why: list[dict[str, Any]] = []

    def add(pts: float, text: str) -> None:
        if round(pts):
            why.append({"pts": round(pts), "text": text})
    s = an["stage"]
    add(STAGE_PTS[s], f"做到第 {s + 1} 步「{tactics.STAGES[s]}」")
    for own in an["own"]:
        add(20, f"打的是你家有的設備：{f['own'].get(own, own)}")
    if any(t["id"] == "canary" for t in an["tech"]):
        add(35, "拿陷阱裡的假密碼回來用，有人在看結果")
    elif an["real_try"]:
        add(15, "在你家真的入口也試了（都擋在門外）")
    elif an["real"]:
        add(5, "看了一下你家真的入口")
    if f.get("real_ips"):
        add(15, "路由器在真的裝置前面擋下它的攻擊")
    if f.get("days", 0) >= 3:
        add(10, f"{f['days']} 天都回來")
    if (f.get("actor") or {}).get("type") in ("person", "agent", "hybrid") and f["actor"].get("sure") != "low":
        add(10, {"person": "像真人在操作，不是亂掃的程式", "agent": "像 AI 在操作，會看回應再決定下一步", "hybrid": "程式加 AI 在操作，會看回應再決定下一步"}[f["actor"]["type"]])
    if f.get("ips", 1) >= 5:
        add(5, f"同一套工具換了 {f['ips']} 個 IP")
    score = sum(w["pts"] for w in why)
    for dev in f.get("linked") or []:
        add(50, f"家裡的 {dev} 連過這個來源")
        score += 50
    if not f.get("linked"):
        if f.get("research"):
            add(-score + 3, "公開的研究單位在普查，不是攻擊")
            score = 3
        elif not an["real"] and not f.get("real_ips") and score > 0:
            cut = score / 2
            add(-cut, "只碰到誘餌，沒有碰到你家真的東西")
            score -= cut
        for cut, text in ((10 if f.get("blocked") else 0, "路由器已經封鎖它"), (10 if f.get("quiet_days", 0) >= 7 else 0, f"已經 {f.get('quiet_days', 0)} 天沒再來")):
            cut = min(cut, max(0, score - LOW))  # 做過事的至少留在「低」，不會扣到變成「記錄」
            if cut:
                add(-cut, text)
                score -= cut
    return _out(score, why)


def inside(who: str, steps: list[dict[str, Any]], weak: list[str]) -> dict[str, Any]:
    """家裡面的一件事。steps：還沒處理的那幾步（有 sign）；weak：這台本來就有的弱點（健檢、沒補的漏洞）。"""
    why: list[dict[str, Any]] = []
    rows = sorted(((SIGNS.get(s.get("sign") or "other", SIGNS["other"]), s) for s in steps), key=lambda x: -x[0][0])
    if not rows:
        return _out(0, [])
    (top, _kind), first = rows[0]
    why.append({"pts": top, "text": first["text"][:60]})
    more = min(20, round(sum(p for (p, _k), _s in rows[1:]) * 0.3))
    if more:
        why.append({"pts": more, "text": f"同一台還有 {len(rows) - 1} 個跡象"})
    kinds = {k for (p, k), _s in rows if p >= 12}
    if len(kinds) >= 2:
        why.append({"pts": 15, "text": f"{'、'.join(sorted(kinds))}這 {len(kinds)} 種不同的偵測都指向這一台"})
    asset = next(((pts, text) for word, pts, text in ASSETS if word.lower() in who.lower()), None)
    if asset and top >= 20:
        why.append({"pts": asset[0], "text": asset[1]})
    if weak and top >= 20:
        why.append({"pts": 8, "text": f"它本來就有弱點：{weak[0][:30]}"})
    return _out(sum(w["pts"] for w in why), why)
