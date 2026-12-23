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
    d = src["decoy"].get(ip or "")
    if d and d["first"] - NEAR <= f["t"] and f["t"] - 2 * 3600 <= d["last"] + NEAR:
        return ip
    ports = ((src["knock"].get(ip or "") or {}).get("days") or {}).get(time.strftime("%Y-%m-%d", time.localtime(f["t"])))
    return ip if ports and set(ports) <= DECOY_PORTS and ip not in src["door"] else None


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
    return _step(f["t"], "安全巡查", f["title"] + note, level, done=bool(m or hit or f.get("bg")), detail=(f.get("detail") or "")[:600], ref={"t": f["t"], "title": f["title"]})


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
            steps.append(_step(a, "誘餌", f"看了誘餌的假網頁 {n['reqs']} 次" if n["reqs"] else "碰了一下誘餌就走", end=b))
        if n["shells"]:
            did = "、".join(x for x in (f"打了 {n['cmds']} 個指令" if n["cmds"] else "", f"想拿它當跳板 {n['relays']} 次" if n["relays"] else "") if x)
            steps.append(_step(min(d["in"] for d in ds if d["in"]), "誘餌", f"進到假系統 {n['shells']} 次" + (f"，{did}" if did else "，沒做什麼"), end=b))
        if n["mcp"]:
            steps.append(_step(a, "誘餌", f"用了假的 AI 工具 {n['mcp']} 次", end=b))
    dr = [src["door"][ip] for ip in ips if ip in src["door"]]
    if dr:
        kinds = Counter()
        for d in dr:
            kinds.update(d["kinds"])
        paths = list(dict.fromkeys(p for d in dr for p in d["paths"] if p and p not in ("/", "/favicon.ico")))[:3]
        bad = "canary" in kinds or "trip" in kinds or "peek" in kinds
        text = f"敲了家裡的 App {sum(kinds.values())} 次，被送進陷阱" if set(kinds) <= {"trap", "cred", "canary", "ban"} else f"敲了家裡的 App {sum(kinds.values())} 次，沒有通行證，全部擋下"
        steps.append(_step(min(d["first"] for d in dr), "入口", text + (f"（試過 {'、'.join(paths)[:80]}）" if paths else ""), "mid" if bad else "low", end=max(d["last"] for d in dr)))
        if "canary" in kinds:
            steps.append(_step(max(d["last"] for d in dr), "入口", "拿陷阱裡的假密碼回來用：有人在認真研究你家", "mid"))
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
            ins.setdefault(name(who), []).append(s)
    for who, s in src["inside"]:
        ins.setdefault(name(who), []).append(s)
    linked: set[str] = set()
    for ln in src["links"]:
        linked.add(ln["ip"])
        ins.setdefault(name(ln["name"]), []).append(_step(ln["t"], "串起來看", f"連到 {ln['ip']}（{ln['port']} 埠），這個 IP 攻擊過你家：{ln['did']}", "high", done=bool(ln.get("ok"))))

    pick = set(out_f) | linked | {ip for ip, d in src["decoy"].items() if d["shells"] or d["relays"] or d["mcp"]} | (set(src["door"]) & set(src["decoy"])) \
        | {ip for ip, d in src["door"].items() if {"canary", "trip", "peek", "cred"} & set(d["kinds"])}
    groups: dict[str, list[str]] = {}
    for ip in pick:
        groups.setdefault(_p24(ip), []).append(ip)
    made = []
    for net, ips in groups.items():
        steps = _outside(ips, src) + [s for ip in ips for s in out_f.get(ip, [])]
        real = [s for s in steps if not s.get("act")]
        for part in _split(steps, GAP_OUT) if real else []:
            if all(s.get("act") for s in part):
                continue
            made.append({"side": "out", "who": ips[0] if len(ips) == 1 else f"{net}.*（{len(ips)} 個 IP）", "ips": sorted(ips)[:12], "key": f"out:{net}", "steps": part})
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
        open_ = [s for s in st if not s["done"] and s["level"] != "low"]
        todo = [s for s in open_ if not any(a <= s["t"] and (s.get("end") or s["t"]) <= b for a, b in mine)]
        m["open"] = bool(todo)
        m["level"] = max((s["level"] for s in (todo or st)), key=LEVEL.__getitem__) if m["open"] else "low"
        m["closed"] = bool(open_) and not todo
        m["title"], m["result"] = _words(m, src)
        m["steps"] = st[-30:]
        out.append(m)
    return sorted(out, key=lambda m: (not m["open"], -LEVEL[m["level"]], -m["last"]))


def _words(m: dict[str, Any], src: dict[str, Any]) -> tuple[str, str]:
    st = m["steps"]
    main = max(st, key=lambda s: (not s["done"], LEVEL[s["level"]], s["by"] in ("誘餌", "入口"), len(s["text"])))
    if m["side"] == "out":
        door = any(s["by"] == "入口" for s in st)
        decoy = any(s["by"] in ("誘餌",) or "打的是誘餌" in s["text"] for s in st)
        blocked = any(s.get("act") for s in st)
        end = "已經封鎖。" if blocked else ""
        if m["open"]:
            return main["text"], end + "還沒進來，但比一般掃描認真，看一下經過。"
        if decoy and not door:
            return main["text"], end + "只碰到誘餌，沒有碰到你家。不用處理。"
        return main["text"], end + ("誘餌和入口都試過，都沒有進來。不用處理。" if decoy else "沒有進來。不用處理。")
    if m["open"]:
        return main["text"], "要看一下是不是你或家人做的。不是的話，先把它斷網。" if m["who"] != "樹莓派" else "要確認是不是你或 Claude 做的。"
    return main["text"], "你處理過了。" if m["closed"] else "已經確認過，不用處理。" if any(s["done"] for s in st) else "記錄用，不用處理。"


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

    def link(self, rows: list[tuple[str, str, str, int, int, int]], bad: dict[str, str], devs: list[dict[str, Any]], now: float) -> list[dict[str, Any]]:
        """家裡的裝置主動連到攻擊過我們的 IP。只記對上的那一筆，其他連到哪裡都不留（手機、電腦也一樣）。
        從誘餌的埠出去的不算（那是誘餌在回應攻擊者）；UDP 不算（點對點軟體什麼 IP 都會連）。"""
        by_ip = {d["ip"]: d for d in devs if d.get("ip")}
        out = []
        for proto, src, dst, sport, port, _sent in rows:
            if proto != "tcp" or dst not in bad or sport in DECOY_PORTS:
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
