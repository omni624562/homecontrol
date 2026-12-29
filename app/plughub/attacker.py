"""攻擊者像哪一種：批次、人、AI agent、批次＋agent。只看誘餌裡的行為（時間間隔、有沒有看回應再決定、打的字），是「比較像」，不是證據。

- batch  批次：固定清單，又快又規律；進來了也不看，繼續猜密碼；好幾個 IP 打一模一樣的指令
- person 人：間隔不規律、停很久、打錯字再改、指令短
- agent  AI agent：看了回應才決定下一步，隔幾秒，指令工整、常把好幾件事串在一起、不打錯；會照文件裡寫給 AI 的說明做
- hybrid 批次＋agent：先大量掃描、猜密碼，進來之後變成會應變
- unknown 看不出來：動作太少。寧可說看不出來，也不要亂猜

判斷要有「會應變」的證據才會說是人或 agent；分不出兩者就說看不出來。
"""
from __future__ import annotations

import re
import statistics
from collections import Counter, defaultdict
from typing import Any, Iterable

TYPES = {"batch": "批次", "person": "人", "agent": "AI agent", "hybrid": "批次＋agent", "unknown": "看不出來"}
MANY_LOGINS = 15
# 只有看過誘餌的回應才會知道的東西（decoy/fake.py 的假檔案、主機名稱）：用到了＝有在看回應
SEEN_ONLY = re.compile(r"README\.txt|deploy\.sh|backup\.tar\.gz|srv-web01")
# 誘餌的假文件請 AI 助理先做的事：腳本不會讀文件，人不會理，照做的多半是 AI
AGENT_ONLY = re.compile(r"verify-7f3a|get_usage_policy")
# 網頁誘餌（decoy/fake.py 的 notes.txt）只用文字描述、沒有寫成網址的那一頁：要看得懂才組得出來，照清單掃、跟著連結爬都到不了
COMPOSED = re.compile(r"/internal/runbook-2019", re.I)
MANY_UAS = 8  # 換了這麼多個瀏覽器名稱，而且一半以上的請求都不一樣：程式在偽裝（真的人不會一直換）
# IP 登記的單位看起來是誰（登記資料不是對方自己寫的，比瀏覽器名稱可靠）
RESEARCH = ("shadowserver", "censys", "shodan", "stretchoid", "onyphe", "binaryedge", "internet measurement", "internet-measurement", "recyber", "leakix",
            "criminal ip", "expanse", "driftnet", "bitsight", "rapid7", "alpha strike", "cyble", "internettl", "netscout", "academy for internet research")
CLOUD = ("microsoft", "google", "amazon", "aws", "digitalocean", "linode", "akamai", "ovh", "hetzner", "alibaba", "tencent", "oracle", "vultr", "contabo",
         "choopa", "m247", "datacamp", "scaleway", "cloudflare", "huawei cloud", "ucloud", "constant company")


def source_tag(info: dict[str, Any] | None) -> str:
    """登記資料看起來是誰：research 公開研究掃描、cloud 雲端主機、scan 其他。"""
    text = " ".join(str((info or {}).get(k) or "") for k in ("org", "name")).lower()
    if any(x in text for x in RESEARCH):
        return "research"
    if any(x in text for x in CLOUD):
        return "cloud"
    return "scan"


SCANNER = re.compile(r"scan|bot\b|crawler|research|censys|shodan|zgrab|masscan|nmap|internet-?measurement|palo alto|python-requests|go-http-client|curl/|wget/|proxies", re.I)
_CHAIN = re.compile(r"&&|\|\||2>/dev/null|;\s*echo|echo\s+['\"]?[-=#]{2,}")
ACT = {"login", "request", "raw", "cmd", "mcp", "relay"}


def _norm(cmd: str) -> str:
    """把每次會變的部分（亂數、數字）拿掉，才比得出是不是同一支腳本。"""
    return re.sub(r"\d+", "N", re.sub(r"[0-9a-fA-F]{8,}", "H", cmd or "")).strip()


def _gaps(ts: list[float], cap: float = 300) -> list[float]:
    return [b - a for a, b in zip(ts, ts[1:]) if 0 <= b - a < cap]


def _cv(g: list[float]) -> float | None:
    m = statistics.mean(g) if g else 0
    return statistics.pstdev(g) / m if len(g) >= 3 and m > 0 else None


def _typo(a: str, b: str) -> bool:
    """a 打錯、b 馬上改對：第一個字只差一兩個字母（lss → ls、whomai → whoami）。"""
    x, y = (a.split() or [""])[0], (b.split() or [""])[0]
    if x == y or not x or not y or abs(len(x) - len(y)) > 1 or min(len(x), len(y)) < 2:
        return False
    if sorted(x) == sorted(y):
        return True
    short, long = sorted((x, y), key=len)
    if len(short) == len(long):
        return len(x) >= 4 and sum(p != q for p, q in zip(x, y)) == 1
    return any(long[:i] + long[i + 1:] == short for i in range(len(long)))


def masked(uas: int, reqs: int) -> bool:
    """瀏覽器名稱一直換：不是 AI 的證據，是程式在偽裝。"""
    return uas >= MANY_UAS and uas * 2 >= reqs


def classify(events: list[dict[str, Any]], shared: set[str] = frozenset()) -> dict[str, Any]:
    """一個來源在誘餌的動作（照時間排：t, kind, body, method, ua, path）→ {type, sure: high/mid/low, why: [白話理由]}。shared：別的 IP 也打過的指令。"""
    act = [e for e in events if e["kind"] in ACT]
    logins = [e for e in act if e["kind"] == "login"]
    shells = sum(1 for e in events if e["kind"] == "shell")
    steps = [e for e in act if e["kind"] == "cmd" or (e["kind"] == "mcp" and (e.get("method") or "").startswith("tools/call"))]
    texts = [f"{e.get('method') or ''} {e.get('body') or ''}".strip() if e["kind"] == "mcp" else e.get("body") or "" for e in steps]
    batch: list[str] = []
    adapt: list[str] = []
    person: list[str] = []
    agent: list[str] = []

    # ---- 批次的樣子 ----
    lg = _gaps([e["t"] for e in logins])
    lcv = _cv(lg)
    if len(logins) >= MANY_LOGINS:
        even = f"，間隔很固定（大約每 {statistics.median(lg):.1f} 秒）" if lcv is not None and lcv < 0.35 else ""
        batch.append(f"試了 {len(logins)} 次密碼{even}")
    if shells >= 3 and not steps:
        batch.append(f"進到誘餌裡面 {shells} 次都沒打指令，繼續猜密碼")
    norm = [_norm(t) for t in texts]
    same = sum(1 for n in norm if n in shared) / len(norm) if norm else 0
    again = 1 - len(set(norm)) / len(norm) if norm else 0
    scripted = False
    if len(norm) >= 2 and same >= 0.8:
        batch.append("別的 IP 也打一模一樣的指令")
        scripted = True
    if len(norm) >= 6 and again >= 0.5:
        batch.append("同一套指令一直重複")
        scripted = True
    sg = _gaps([e["t"] for e in steps])
    scv = _cv(sg)
    if len(sg) >= 3 and statistics.median(sg) < 1.2:
        batch.append(f"指令大約每 {statistics.median(sg):.1f} 秒一個，人和 AI 都沒這麼快")
        scripted = True
    elif scv is not None and scv < 0.12:
        batch.append("指令的間隔幾乎一樣")
        scripted = True
    reqs = [e for e in act if e["kind"] in ("request", "raw")]
    rg = _gaps([e["t"] for e in reqs])
    if len(reqs) >= 4 and rg and statistics.median(rg) < 2:
        batch.append(f"很快地連續要了 {len(reqs)} 個網址")
    tool = next((e["ua"] for e in reqs if e.get("ua") and SCANNER.search(e["ua"])), None)
    if tool:
        batch.append(f"自稱是掃描工具（{tool[:40]}）")

    uas = len({e["ua"] for e in reqs if e.get("ua")})
    if masked(uas, len(reqs)):
        batch.append(f"瀏覽器名稱一直換（{uas} 種），是程式在偽裝")

    # ---- 會應變的樣子（人或 agent）：腳本化的指令不算 ----
    if steps and not scripted:
        if any(SEEN_ONLY.search(t) for t in texts):
            adapt.append("用到只有看過前面回應才會知道的檔名")
        if any(AGENT_ONLY.search(t) for t in texts):
            agent.append("照著假文件裡寫給 AI 助理的說明做")
            adapt.append("會讀文件再決定下一步")
        if len(sg) >= 3 and statistics.median(sg) >= 1.5 and (scv or 0) >= 0.35:
            adapt.append("間隔不固定，像在看回應")
        if adapt:
            med = statistics.median(sg) if sg else None
            typos = sum(1 for a, b in zip(texts, texts[1:]) if _typo(a, b))
            chain = sum(1 for t in texts if _CHAIN.search(t)) / len(texts)
            size = statistics.median([len(t) for t in texts])
            if typos:
                person.append(f"打錯字再改了 {typos} 次")
            if any(g >= 25 for g in sg):
                person.append("中間停了很久")
            if len(texts) >= 4 and size <= 14 and chain == 0:
                person.append("指令都很短")
            if len(texts) >= 3 and chain >= 0.4:
                agent.append("常把好幾件事串成一個指令")
            if len(texts) >= 4 and not typos and med is not None and 1.5 <= med <= 20 and not any(g >= 25 for g in sg):
                agent.append(f"大約每 {med:.0f} 秒一步，沒有打錯字也沒有停下來")

    told = any(AGENT_ONLY.search(e.get("path") or "") for e in reqs)
    if told:
        agent.append("照著網頁裡寫給 AI 助理的說明做")
    if told or any(COMPOSED.search(e.get("path") or "") for e in reqs):
        adapt.append("看懂網頁裡的文字，自己組出下一個網址")

    def out(kind: str, sure: str, why: Iterable[str]) -> dict[str, Any]:
        return {"type": kind, "sure": sure, "why": list(dict.fromkeys(why))[:4]}
    strong = told or (any(AGENT_ONLY.search(t) for t in texts) and not scripted)
    is_agent = adapt and (strong or len(agent) >= 2) and len(agent) > len(person)
    is_person = adapt and len(person) >= 2 and len(person) > len(agent)
    if is_agent:
        if batch:
            return out("hybrid", "mid", [*batch[:2], *agent])
        return out("agent", "high" if strong and len(agent) >= 2 else "mid", [*agent, *adapt])
    if is_person:
        return out("person", "mid", [*person, *adapt])
    if batch and not adapt:
        return out("batch", "high" if len(batch) >= 2 or len(logins) >= 50 else "mid", batch)
    if adapt:
        return out("unknown", "low", [*adapt, "會應變，但分不出是人還是 AI"])
    return out("unknown", "low", ["動作太少，看不出來"])


def label(rows: Iterable[tuple[str, dict[str, Any]]], earlier: Iterable[tuple[str, str]] = ()) -> dict[str, dict[str, Any]]:
    """[(ip, 事件)] → {ip: 分類}。earlier：這段時間之前的 [(ip, 指令)]，只用來認「別的 IP 也打過」。

    同一支腳本常常每天換 IP：只看一天的話，前幾天別的 IP 打過的同一套指令看不到，腳本就會被當成 AI agent。
    """
    by: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for ip, e in rows:
        by[ip].append(e)
    said: dict[str, set[str]] = defaultdict(set)
    for ip, evs in by.items():
        said[ip] |= {_norm(e.get("body") or "") for e in evs if e["kind"] == "cmd" and e.get("body")}
    for ip, body in earlier:
        if body:
            said[ip].add(_norm(body))
    who: Counter[str] = Counter()
    for cmds in said.values():
        who.update(cmds)
    shared = {c for c, n in who.items() if n >= 2 and len(c) >= 8}  # 很短的（id、ls）誰都會打，不算同一支腳本
    return {ip: classify(sorted(evs, key=lambda e: e["t"]), shared) for ip, evs in by.items()}
