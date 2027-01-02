"""事件：把散在各處的紀錄串成一件一件的事（誰、試了什麼、被什麼擋下、要不要處理）。

來源：誘餌、家庭中控的入口和陷阱、安全巡查、家裡的誘餌、機器的習慣、路由器擋下的、封鎖。
- 外面：同一個 IP（同一個 /24 有好幾個的合在一起）是同一件；只碰到誘餌的自動結案
- 裡面：同一台裝置一天內的合成一件
- 家裡的裝置連到「攻擊過你家的 IP」：兩邊串起來，馬上通知
文字是照規則寫的，不是 AI 寫的：每一句都對得到紀錄。
"""
from __future__ import annotations

import ipaddress
import json
import os
import re
import time
from collections import Counter
from pathlib import Path
from typing import Any

from . import risk, tactics

DAYS = 14
GAP_IN = 86400
GAP_OUT = 3 * 86400
NEAR = 1800  # 路由器擋下的和誘餌記到的差這麼久以內：同一次
LINK_GAP = 7 * 86400
LEVEL = {"high": 2, "mid": 1, "low": 0}
SEV = {"trap": "mid", "tripwire": "high", "host": "high", "campaign": "mid", "router": "mid", "night_in": "high", "recon": "low", "rule": "low", "loiter": "mid", "nights": "mid", "callout": "low", "ports": "low"}
SKIP = {"cve", "daily"}  # 漏洞在「家裡的裝置」；每天總結本來就是別的紀錄的整理
DECOY_PORTS = {12222, 12323, 18080}  # 路由器把外面的 22／23／8080 轉到樹莓派的這幾個埠（誘餌）
OTHER = {"router": "路由器", "recon": "外面的人", "campaign": "外面的人", "trap": "外面的人", "rule": "外面的人", "tripwire": "絆線"}
CAMERA = {"night_in", "loiter", "nights"}
_IP = re.compile(r"\b\d{1,3}(?:\.\d{1,3}){3}\b")


def outside_ips(text: str) -> list[str]:
    out = []
    for x in _IP.findall(text or ""):
        try:
            if ipaddress.IPv4Address(x).is_global and x not in out:
                out.append(x)
        except ValueError:
            continue
    return out


def _p24(ip: str) -> str:
    return ip.rsplit(".", 1)[0]


def aimed_at_decoy(f: dict[str, Any], src: dict[str, Any]) -> str | None:
    """「路由器擋下外面對樹莓派的攻擊」其實是在打誘餌。回傳那個 IP。
    證據：同一個 IP 差不多同時也在誘餌的紀錄裡，或那天它只敲過誘餌的埠（還沒碰到誘餌就被路由器擋掉）。"""
    if f.get("kind") != "router" or "對樹莓派的攻擊" not in (f.get("title") or ""):
        return None
    ip = next(iter(outside_ips(f.get("detail") or "")), None)
    if not ip or ip in src["door"]:  # 同一個來源也碰過真的 App：路由器擋下的那一次不能算成「只是在打誘餌」（紀錄裡看不出它打的是哪個埠）
        return None
    ports = ((src["knock"].get(ip) or {}).get("days") or {}).get(time.strftime("%Y-%m-%d", time.localtime(f["t"])))
    if ports and not set(ports) <= DECOY_PORTS:
        # 那天它也敲了誘餌以外的埠：路由器擋下的那一次可能是打別的地方，就算它同時也在誘餌的紀錄裡，也不能算成「只是在打誘餌」
        return None
    d = src["decoy"].get(ip)
    if d and d["first"] - NEAR <= f["t"] and f["t"] - 2 * 3600 <= d["last"] + NEAR:
        return ip
    return ip if ports else None


def _who(name: str) -> str:
    return "樹莓派" if name in ("Raspberry Pi", "樹莓派自己") else name


def _split(steps: list[dict[str, Any]], gap: float) -> list[list[dict[str, Any]]]:
    out: list[list[dict[str, Any]]] = []
    end = 0.0
    for s in sorted(steps, key=lambda x: x["t"]):
        if not out or s["t"] - end > gap:
            out.append([])
            end = 0
        out[-1].append(s)
        end = max(end, s.get("end") or s["t"])
    return out


def _step(t: float, by: str, text: str, level: str = "low", done: bool = False, end: float | None = None, **kw: Any) -> dict[str, Any]:
    return {"t": round(t), "by": by, "text": text, "level": level, "done": done, **({"end": round(end)} if end and end - t > 60 else {}), **kw}


def _finding(f: dict[str, Any], src: dict[str, Any]) -> dict[str, Any]:
    m = (f.get("mark") or {}).get("v")
    hit = aimed_at_decoy(f, src)
    level = "low" if hit or m in ("false", "drill", "mine") or f.get("bg") else f.get("sev") or SEV.get(f["kind"], "low")
    note = {"real": "（你標成真的）", "false": "（你標成誤報）", "drill": "（演習或自己的改動）", "mine": "（你說是你做的）"}.get(m or "", "") or ("（打的是誘餌）" if hit else "")
    return _step(f["t"], "安全巡查", f["title"] + note, level, done=bool(m or hit or f.get("bg")), detail=(f.get("detail") or "")[:600], ref={"t": f["t"], "title": f["title"]}, sign=risk.finding_sign(f),
                 **({"real": True} if m == "real" else {}), **({"decoy": True} if hit else {}))


def _outside(ips: list[str], src: dict[str, Any]) -> list[dict[str, Any]]:
    steps: list[dict[str, Any]] = []
    kn = [src["knock"][ip] for ip in ips if ip in src["knock"]]
    if kn and sum(k["ports"] for k in kn) >= 3:
        steps.append(_step(min(k["first"] for k in kn), "路由器", f"敲了路由器 {sum(k['ports'] for k in kn)} 個埠，找有沒有開著的"))
    ds = [src["decoy"][ip] for ip in ips if ip in src["decoy"]]
    if ds:
        a, b = min(d["first"] for d in ds), max(d["last"] for d in ds)
        n = {k: sum(d[k] for d in ds) for k in ("logins", "shells", "cmds", "relays", "reqs", "mcp")}
        if n["logins"]:
            steps.append(_step(a, "誘餌", f"在誘餌猜了 {n['logins']:,} 次密碼", end=b))
        elif n["reqs"] or not any(n.values()):
            steps.append(_step(a, "誘餌", f"看了誘餌的網頁 {n['reqs']} 次" if n["reqs"] else "碰了一下誘餌就走", end=b))
        if n["shells"]:
            did = "、".join(x for x in (f"打了 {n['cmds']} 個指令" if n["cmds"] else "", f"想拿它當跳板 {n['relays']} 次" if n["relays"] else "") if x)
            steps.append(_step(min(d["in"] for d in ds if d["in"]), "誘餌", f"進到誘餌裡面 {n['shells']} 次" + (f"，{did}" if did else "，沒做什麼"), end=b))
        keys = sum(d.get("keys") or 0 for d in ds)
        if keys:
            steps.append(_step(max(d["last"] for d in ds if d.get("keys")), "誘餌", f"拿誘餌檔案裡的假密碼去登入或下指令 {keys} 次：有人在看內容，不是亂掃", "mid"))
        if n["mcp"]:
            steps.append(_step(a, "誘餌", f"用了誘餌的 AI 工具 {n['mcp']} 次", end=b))
    dr = [src["door"][ip] for ip in ips if ip in src["door"]]
    if dr:
        kinds = Counter()
        for d in dr:
            kinds.update(d["kinds"])
        paths = list(dict.fromkeys(p for d in dr for p in d["paths"] if p and p not in ("/", "/favicon.ico")))[:3]
        bad = "canary" in kinds or "trip" in kinds or "peek" in kinds
        text = f"敲了家裡的 App {sum(kinds.values())} 次，被送進 App 的誘餌" if set(kinds) <= {"trap", "cred", "canary", "ban"} else f"敲了家裡的 App {sum(kinds.values())} 次，沒有通行證，全部擋下"
        steps.append(_step(min(d["first"] for d in dr), "入口", text + (f"（試過 {'、'.join(paths)[:80]}）" if paths else ""), "mid" if bad else "low", end=max(d["last"] for d in dr)))
        if "canary" in kinds:
            steps.append(_step(max(d["last"] for d in dr), "入口", "拿誘餌裡的假密碼回來用：有人在認真研究你家", "mid"))
    for b in src["blocks"]:
        if any(ip in b["ips"] or any(ipaddress.ip_address(ip) in n for n in b["nets"]) for ip in ips):
            steps.append(_step(b["t"], "資安中心", b["text"], done=True, act=True))
    return steps


def build(src: dict[str, Any], closed: list[list[Any]], now: float) -> list[dict[str, Any]]:
    """src：{findings, decoy, door, knock, blocks, inside, links}（core.story_sources 整理好的）→ 事件，最近的在前。"""
    alias = src.get("alias") or {}
    closed = [[f"in:{alias.get(c[0][3:], c[0][3:])}" if c[0].startswith("in:") else c[0], c[1], c[2]] for c in closed]  # 合併前結案的還是結案
    ins: dict[str, list[dict[str, Any]]] = {}

    def name(n: str) -> str:
        return _who(alias.get(n, n))
    # 「家裡的裝置連過這個來源」只算最近 DAYS 天、還沒確認過的：你說那台沒問題（那件事結案了）之後，不會因為同一個來源又來敲門就再拿出來加分
    recent = [ln for ln in src["links"] if now - ln["t"] <= DAYS * 86400]
    live = [ln for ln in recent if not ln.get("ok") and not any(base == f"in:{name(ln['name'])}" and a <= ln["t"] <= b for base, a, b in closed)]
    src = {**src, "links": live}
    out_f: dict[str, list[dict[str, Any]]] = {}
    for f in src["findings"]:
        if f["kind"] in SKIP or (f.get("bg") and not aimed_at_decoy(f, src)) or now - f["t"] > DAYS * 86400:
            continue
        s = _finding(f, src)
        ip = next(iter(outside_ips(f.get("detail") or "")), None) if f["kind"] in ("router", "rule", "recon", "trap", "tripwire", "campaign") else None
        if ip and not re.search(r"(上可能有挖礦|連到)", f["title"]):
            out_f.setdefault(ip, []).append(s)
        elif f["kind"] in CAMERA:
            ins.setdefault("門口", []).append(s)
        else:
            who = next((n for n in src["names"] if f["title"].startswith(n)), None) or ("樹莓派" if f["kind"] == "host" or f["title"].startswith("樹莓派") else OTHER.get(f["kind"], "家裡"))
            s["text"] = s["text"].replace(who, name(who))
            if s.get("real") and name(who) != "外面的人":  # 你說不是你做的、真的有事：那才要處理，按「處理好了」才收起來
                s.update(done=False, level=max(s["level"], "mid", key=LEVEL.__getitem__))
            ins.setdefault(name(who), []).append(s)
    for who, s in src["inside"]:
        ins.setdefault(name(who), []).append(s)
    linked = {ln["ip"] for ln in live}
    for ln in recent:
        ins.setdefault(name(ln["name"]), []).append(_step(ln["t"], "串起來看", f"連到 {ln['ip']}（{ln['port']} 埠），這個 IP 攻擊過你家：{ln['did']}", "high", done=bool(ln.get("ok")), sign="link", ip=ln["ip"]))

    pick = set(out_f) | linked | {ip for ip, d in src["decoy"].items() if d["shells"] or d["relays"] or d["mcp"] or d.get("keys")} | (set(src["door"]) & set(src["decoy"])) \
        | {ip for ip, d in src["door"].items() if {"canary", "trip", "peek", "cred"} & set(d["kinds"])} \
        | {ip for ip, an in (src.get("an") or {}).items() if an["own"] or an["real_try"]}  # 找你家有的設備、在真的入口試東西的，也值得看
    acts = src.get("acts") or {}
    hot = set().union(*(a["used"] | {k for k in a["given"] if k.startswith("from:")} for a in acts.values()))
    pick |= {ip for ip, a in acts.items() if hot & a["given"]}  # 假密碼是先給了誰的
    made = []
    for ips in tactics.campaigns(acts, pick, _p24):
        nets = sorted({_p24(ip) for ip in ips})
        steps = _outside(ips, src) + [s for ip in ips for s in out_f.get(ip, [])]
        if any(not s.get("act") for s in steps):  # 分析是看這個來源 14 天做過的全部，所以一個來源（一夥）只有一件
            who = ips[0] if len(ips) == 1 else f"{nets[0]}.*（{len(ips)} 個 IP）" if len(nets) == 1 else f"{ips[0]} 等 {len(ips)} 個 IP"
            made.append({"side": "out", "who": who, "ips": ips, "key": f"out:{nets[0]}", "steps": sorted(steps, key=lambda s: s["t"])})
    for who, steps in ins.items():
        for part in _split(steps, GAP_IN):
            made.append({"side": "out" if who == "外面的人" else "in", "who": who, "ips": [], "key": f"in:{who}", "steps": part})
    out = []
    for m in made:
        st = m["steps"]
        last = max(s.get("end") or s["t"] for s in st)
        if now - last > DAYS * 86400:
            continue
        m["base"], m["key"] = m["key"], f"{m['key']}:{st[0]['t']}"
        m["t"], m["last"] = st[0]["t"], last
        mine = [(a, b) for base, a, b in closed if base == m["base"]]
        shut = lambda s: any(a <= s["t"] and (s.get("end") or s["t"]) <= b for a, b in mine)  # noqa: E731
        open_ = [s for s in st if not s["done"] and s["level"] != "low"]
        todo = [s for s in open_ if not shut(s)]
        if m["side"] == "out" and m["ips"]:
            _analyse(m, src, now)
            fresh = [s for s in st if not s["done"] and not s.get("act") and not shut(s)]  # 風險不低的，要你看過（結案）才收起來
            recent = now - last <= RECENT or m["risk"]["level"] == "high"  # 很久以前、之後沒再來的：留著看，不再請你處理
            m["open"] = bool(todo) or (m["risk"]["level"] in ("high", "mid") and bool(fresh) and recent)
            m["closed"] = not m["open"] and any(shut(s) for s in st)
        else:
            left = [s for s in st if not s["done"] and not shut(s)]
            m["risk"] = risk.inside(m["who"], left, (src.get("weak") or {}).get(m["who"]) or [])
            m["open"] = bool(todo)
            m["closed"] = bool(open_) and not todo
        m["level"] = {"info": "low"}.get(m["risk"]["level"], m["risk"]["level"]) if m["open"] else "low"
        if m["open"] and m["level"] == "low":
            m["level"] = "mid"  # 還要你看的，至少是「中」
        m["title"], m["result"], m["need"] = _words(m, src)
        m["steps"], m["n_ips"], m["all_ips"], m["ips"] = st[-30:], len(m["ips"]), m["ips"], m["ips"][:60]  # all_ips：完整的名單，只在這邊查「這個 IP 屬於哪一件」用，不送到畫面
        out.append(m)
    plain = [m for m in out if _plain(m)]
    if len(plain) >= 3:
        out = [m for m in out if not _plain(m)] + [_fold(plain)]
    # 要看的照風險排；不用處理的：在你家真的東西上試過的排最前面，再來照做到哪一步排（最認真的在前）；家裡的照時間
    return sorted(out, key=lambda m: (list(NEED).index(m["need"]), -m["risk"]["score"] if m["open"] else 0, not (m.get("an") or {}).get("engaged") if not m["open"] else 0,
                                      -(m.get("an") or {}).get("stage", -1) if not m["open"] else 0, m["key"] == "out:plain", -m["last"]))


def _plain(m: dict[str, Any]) -> bool:
    """很普通的：猜密碼的程式進到假系統，最多看一下系統就走，沒碰真的東西。太多了，合成一列。
    只收看得懂、而且只有誘餌和敲門紀錄的：打過對不上任何規則的指令、有安全巡查的紀錄（打誘餌被路由器擋下的除外）、你標成真的，都要自己一列。"""
    an = m.get("an")
    return (bool(an) and not m["open"] and not m["closed"] and not an["intent"] and an["stage"] <= tactics.LOOK and not an["real"] and not an["linked"] and not an["own"]
            and not an["unknown"] and not any(s.get("real") for s in m["steps"]) and all(s["by"] in ("誘餌", "路由器", "資安中心") or s.get("decoy") for s in m["steps"]))


def _fold(ms: list[dict[str, Any]]) -> dict[str, Any]:
    n = sum(m["n_ips"] for m in ms)
    t, last = min(m["t"] for m in ms), max(m["last"] for m in ms)
    tries = sum(x["n"] for m in ms for x in m["an"]["tech"] if x["id"] == "guess")
    got = sum(1 for m in ms if m["an"]["stage"] >= tactics.LOOK)
    typed = any(m["an"]["cmds"] for m in ms)
    text = f"一共猜了 {tries:,} 次密碼" + (f"，其中 {got} 組進到誘餌裡面，" + ("最多只看了一下是什麼系統就走了" if typed else "進去之後什麼都沒做") if got else "")
    stage = max(m["an"]["stage"] for m in ms)
    ips = [ip for m in sorted(ms, key=lambda m: -m["last"]) for ip in m["all_ips"]]
    return {"side": "out", "who": f"另外 {n} 個來源", "ips": ips[:60], "all_ips": ips, "n_ips": n, "key": "out:plain", "base": "out:plain", "t": t, "last": last,
            "open": False, "closed": False, "level": "low", "need": "none", "title": "猜密碼的程式，沒有做別的", "result": "只碰到誘餌，沒有碰到你家。不用處理。",
            "risk": {"score": LOW_SCORE, "level": "low", "word": "低", "why": [{"pts": LOW_SCORE, "text": "只碰到誘餌，沒有碰到你家真的東西"}]},
            "an": {"stage": stage, "reached": [s <= stage for s in range(6)], "goal": tactics.PLAIN[stage], "intent": [], "own": [], "tech": [], "actor": None, "blocked": sum(m["an"]["blocked"] for m in ms), "linked": [],
                   "research": False, "real": False, "engaged": False, "cmds": sum(m["an"]["cmds"] for m in ms), "unknown": 0},
            "steps": [_step(t, "誘餌", text, end=last)]}


LOW_SCORE = risk.LOW
RECENT = 3 * 86400
# 要不要你動手：整個資安中心只用這三句（畫面上的標題、標籤、每件事最後那句話都是它）
# do：只有你能回答或動手；look：沒有進來，有空看一眼就好；none：記錄用
NEED = {"do": "要處理", "look": "看一下", "none": "不用處理"}


def _analyse(m: dict[str, Any], src: dict[str, Any], now: float) -> None:
    """外面來的一件事：做到哪一步、手法、目的（tactics），加上風險（risk）。"""
    ips, an_of, days = m["ips"], src.get("an") or {}, src.get("days") or {}
    knock = src["knock"]
    parts = [an_of.get(ip) or tactics.analyze({**tactics.empty(), "knocks": (knock.get(ip) or {}).get("ports", 0)}) for ip in ips]
    an = tactics.merge(parts)
    actors = [a for a in ((src.get("actor") or {}).get(ip) for ip in ips) if a]
    actor = next((a for a in actors if a["type"] in ("person", "agent", "hybrid") and a["sure"] != "low"), None) or next((a for a in actors if a["type"] == "batch"), None)
    blocked = [ip for ip in ips if (src.get("blocked") or (lambda _ip: None))(ip)]
    linked = sorted({ln["name"] for ln in src["links"] if ln["ip"] in ips})
    real_ips = sum(1 for s in m["steps"] if s.get("sign") == "ips" and s["level"] != "low")
    # 研究單位：照 IP 登記的單位判斷（自己在瀏覽器名稱寫 curl、scanner 的不算，那個誰都能寫）；而且只是看看、沒碰真的東西
    research = bool(ips) and all(ip in (src.get("research") or ()) for ip in ips) and an["stage"] <= tactics.TRY and not an["real"] and not real_ips and not linked
    own = src.get("own") or {}
    last = max(s.get("end") or s["t"] for s in m["steps"])
    m["risk"] = risk.outside(an, {"days": len(set().union(*(days.get(ip) or set() for ip in ips))), "quiet_days": int((now - last) // 86400), "ips": len(ips), "actor": actor, "blocked": len(blocked) == len(ips), "research": research,
                                  "linked": linked, "real_ips": real_ips, "own": own})
    goal = "、".join(tactics.INTENT[k] for k in an["intent"][:2]) or ("研究單位的普查" if research else tactics.PLAIN[an["stage"]])
    m["an"] = {"stage": an["stage"], "reached": an["reached"], "goal": goal, "intent": [tactics.INTENT[k] for k in an["intent"]], "own": [own.get(k, k) for k in an["own"]],
               "tech": [{k: t[k] for k in ("id", "stage", "text", "n")} for t in an["tech"][:8]], "actor": actor, "blocked": len(blocked), "linked": linked, "research": research, "real": an["real"],
               "engaged": bool(linked or real_ips or an["real_try"]), "cmds": an["cmds"], "unknown": an["unknown"]}


PLACES = ("門口", "家裡", "絆線")  # 不是一台裝置，不能斷網


def _words(m: dict[str, Any], src: dict[str, Any]) -> tuple[str, str, str]:
    """標題、結論那一句、要不要你動手（NEED 的代號）。結論最後一定是三級說法其中一句；沒有打開（open）的一律是「不用處理」。"""
    st = m["steps"]
    main = max(st, key=lambda s: (not s["done"], LEVEL[s["level"]], s["by"] in ("誘餌", "入口"), len(s["text"])))
    if m["side"] == "out" and m.get("an"):
        an = m["an"]
        head = f"{an['goal']}，做到「{tactics.STAGES[an['stage']]}」"
        end = "路由器已經封鎖。" if an["blocked"] >= len(m["ips"]) else ""
        if an["linked"]:
            who = f"家裡的 {'、'.join(an['linked'])} 連過這個來源。"
            return (head, who + "要處理：先把那台斷網，再查它裝了什麼。", "do") if m["open"] else (head, who + ("你處理過了，不用處理。" if m["closed"] else "之後沒有再來。不用處理。"), "none")
        if m["open"]:
            return (head, end + "打的是你家有的設備。要處理：確認它是最新版、沒有開給外面。", "do") if an["own"] else (head, end + "還沒進來，但比一般掃描認真。看一下經過就好。", "look")
        if an["research"]:
            return head, "公開的研究單位在看網路上有哪些設備，不是攻擊。不用處理。", "none"
        real = an["real"] or any(x.get("sign") == "ips" and x["level"] != "low" for x in st)  # 碰過真的東西（不是誘餌）
        return head, end + ("只碰到誘餌，沒有碰到你家。不用處理。" if not real else "誘餌和真的入口都試過，都沒有進來。不用處理。" if an["stage"] >= tactics.LOOK else "沒有進來。不用處理。"), "none"
    if m["side"] == "out":
        door = any(s["by"] == "入口" for s in st)
        decoy = any(s["by"] in ("誘餌",) or "打的是誘餌" in s["text"] for s in st)
        blocked = any(s.get("act") for s in st)
        end = "已經封鎖。" if blocked else ""
        if m["open"]:
            return main["text"], end + "還沒進來，但比一般掃描認真。看一下經過就好。", "look"
        if decoy and not door:
            return main["text"], end + "只碰到誘餌，沒有碰到你家。不用處理。", "none"
        return main["text"], end + ("誘餌和入口都試過，都沒有進來。不用處理。" if decoy else "沒有進來。不用處理。"), "none"
    if m["open"] and m["risk"]["level"] == "low" and all(s["done"] or s.get("sign") == "new_place" for s in st):
        return main["text"], "只是連到以前沒連過的地方，沒有別的可疑動作。看一下就好：你剛更新它或改過設定的話是正常的。", "look"
    if m["open"] and main.get("real"):
        how = "先拔掉樹莓派的網路線" if m["who"] == "樹莓派" else "先看是怎麼回事" if m["who"] in PLACES else "先把它斷網"
        return main["text"], f"你說這不是你做的。要處理：{how}，再找 Claude 一起查。查完按「處理好了」。", "do"
    if m["open"]:
        return main["text"], "要處理：確認是不是你或家人做的；不是的話，先把它斷網。" if m["who"] != "樹莓派" else "要處理：確認是不是你或 Claude 做的。", "do"
    return main["text"], "你處理過了，不用處理。" if m["closed"] else "已經確認過，不用處理。" if any(s["done"] for s in st) else "記錄用，不用處理。", "none"


class Story:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "story.json"
        self.s: dict[str, Any] = {"closed": [], "links": [], "told": []}
        try:
            self.s.update(json.loads(self.path.read_text("utf-8")))
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, ensure_ascii=False), "utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    def close(self, m: dict[str, Any], on: bool, now: float) -> None:
        """記的是「誰、從什麼時候到什麼時候」：舊紀錄過期不會讓它又打開，之後有新的動作才會。"""
        keep = [c for c in self.s["closed"] if now - c[2] < 90 * 86400 and not (c[0] == m["base"] and c[1] <= m["last"] and c[2] >= m["t"])]
        self.s["closed"] = [*keep, [m["base"], m["t"], m["last"]]] if on else keep
        self.save()

    def link(self, rows: list[tuple[str, str, str, int, int, int]], bad: dict[str, str], devs: list[dict[str, Any]], now: float, pi: Any = ()) -> list[dict[str, Any]]:
        """家裡的裝置主動連到攻擊過我們的 IP。只記對上的那一筆，其他連到哪裡都不留（手機、電腦也一樣）。
        樹莓派（pi：它的 IP）從誘餌的埠出去的不算（那是誘餌在回應攻擊者）；別台用同一個埠號出去的照算。UDP 不算（點對點軟體什麼 IP 都會連）。"""
        by_ip = {d["ip"]: d for d in devs if d.get("ip")}
        out = []
        for proto, src, dst, sport, port, _sent in rows:
            if proto != "tcp" or dst not in bad or (sport in DECOY_PORTS and src in pi):
                continue
            d = by_ip.get(src) or {"mac": src, "name": src}
            if any(x["mac"] == d["mac"] and x["ip"] == dst and now - x["t"] < LINK_GAP for x in self.s["links"]):
                continue
            x = {"t": round(now), "mac": d["mac"], "name": d["name"], "ip": dst, "port": port, "did": bad[dst]}
            self.s["links"] = [*self.s["links"], x][-100:]
            out.append(x)
        if out:
            self.save()
        return out
