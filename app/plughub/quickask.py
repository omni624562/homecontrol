"""問家裡：不用問 Claude 就答得出來的，樹莓派自己馬上答（不到 1 秒、不花錢，也不送任何資料出去）。

只收「一整句就是這個意思」的說法；有一點不確定（名字對不上、還有別的條件、上一句 Claude 正在問問題）就回 None，交給 Claude。
寧可慢一點也不要做錯：「不要關客廳立燈」「客廳立燈打開了嗎」「十點關客廳立燈」都不能在這裡執行。
"""
from __future__ import annotations

import re
import unicodedata
from datetime import date, datetime, timedelta
from typing import Any

DAYS = "一二三四五六日"
_HEAD = re.compile(r"^(?:請|麻煩|幫我|幫忙|你|可以)+")
_TAIL = re.compile(r"(?:謝謝|好嗎|吧|喔|哦)+$")
_ON = ("打開", "開啟", "開")
_OFF = ("關掉", "關閉", "關上", "關")
_LEFT_ON = re.compile(r"(?:現在|目前|家裡)*(?:還)?有?(?:哪些|哪個|什麼|哪幾個)(?:東西|插座|電器)?(?:還)?(?:是)?(?:開著|沒關)(?:的)?")
_ALL_OFF = re.compile(r"(?:把)?(?:全部|所有|全部的?插座|所有的?(?:插座|東西|電器))(?:都|全)?(?:關掉|關閉|關)")
_WHEN = r"(今天|今晚|今天晚上|明天|明晚|明天晚上|後天|(?:這|下)?(?:星期|禮拜|週)[一二三四五六日天])?"
_TRUCK = re.compile(_WHEN + r"(?:會|還會|可以|能|是)?(?:有沒有|會不會有|要不要|有)?(?:倒|丟|收|追)?垃圾車?(?:會|是)?(?:幾點|什麼時候|何時)?(?:會)?(?:來|到|有|倒)?(?:嗎|呢)?")


def norm(text: str) -> str:
    t = unicodedata.normalize("NFKC", text).lower()
    return "".join(ch for ch in t if not unicodedata.category(ch).startswith(("P", "Z", "C", "S")))


def _dur(minutes: int) -> str:
    if minutes >= 2880:
        return f"{minutes // 1440} 天"
    return f"{minutes // 60} 小時{f' {minutes % 60} 分' if minutes % 60 else ''}" if minutes >= 60 else f"{minutes} 分鐘"


def garbage_day(local: Any, day: date) -> dict[str, Any] | None:
    """這天垃圾車來不來：{date, day, comes, kinds, off, time, usual, stop}；還沒選清運點就是 None。"""
    s = local.my_stop()
    if not s:
        return None
    u = local.usual(s)
    kinds = local.today_kinds(s, day)
    return {"date": day.isoformat(), "day": f"星期{DAYS[day.weekday()]}", "comes": bool(kinds), "kinds": kinds, "off": local.off_reason(s, day),
            "time": s["time"], "usual": f"{u // 60:02d}:{u % 60:02d}" if u is not None else None, "stop": s["name"]}


def _pick_day(word: str | None, today: date) -> tuple[date, str] | None:
    if not word:
        return today, "今天"
    for k, n in (("今", 0), ("明", 1), ("後天", 2)):
        if word.startswith(k):
            return today + timedelta(days=n), ("今天", "明天", "後天")[n]
    wd = "一二三四五六日天".index(word[-1]) % 7 if word[-1] != "天" else 6
    ahead = (wd - today.weekday()) % 7
    if word.startswith("下"):  # 下星期三＝下一週的星期三
        ahead = wd - today.weekday() + 7
    elif word.startswith("這") and wd < today.weekday():
        return None  # 這星期已經過去的那天：不猜
    d = today + timedelta(days=ahead)
    return d, f"{d.month}/{d.day}（星期{DAYS[wd]}）"


def garbage(n: str, local: Any, now: datetime) -> str | None:
    m = _TRUCK.fullmatch(n)
    if not m:
        return None
    got = _pick_day(m.group(1), now.date())
    g = got and garbage_day(local, got[0])
    if not g:
        return None
    s, name = local.my_stop(), got[1]
    at = f"表定 {g['time']} 到「{g['stop']}」" + (f"，最近實際大約 {g['usual']} 就到" if g["usual"] and g["usual"] != g["time"] else "")
    kinds = "、".join(g["kinds"])
    if g["comes"] and got[0] == now.date() and local.done_today(s, now):
        head = "今天的垃圾車已經來過了。"
    elif g["comes"]:
        return f"{name}有垃圾車，{at}。收{kinds}。"
    else:
        head = f"{name}沒有垃圾車" + (f"（{g['off']}）" if g["off"] else "") + "。"
    for i in range(1, 15):
        nx = garbage_day(local, got[0] + timedelta(days=i))
        if nx and nx["comes"]:
            d = got[0] + timedelta(days=i)
            return head + f"下一次是 {d.month}/{d.day}（{nx['day']}），{at}。"
    return head


async def answer(history: list[dict[str, Any]], hub: Any, tools: dict[str, Any], now: datetime | None = None) -> str | None:
    """答得出來就回那句話；不然 None。tools：問家裡的工具（開關跟 Claude 走同一條路，防呆、鎖定、常開都照樣有效）。"""
    if not history or history[-1].get("role") != "user":
        return None
    n = norm(str(history[-1].get("content") or ""))
    if not n or len(n) > 24:
        return None
    before = next((str(m.get("content") or "") for m in reversed(history[:-1]) if m.get("role") == "assistant"), "")
    if "?" in before or "？" in before:  # 上一句在問問題：這句可能是在回答，不是新的命令
        return None
    if "垃圾" in n:
        return garbage(n, hub.local, now or datetime.now())
    if _LEFT_ON.fullmatch(n):
        on = [hub.assistant._plug_brief(p) for p in hub.ordered() if p.online and p.is_on]
        line = lambda p: p["name"] + (f"（{_dur(p['on_minutes'])}）" if p.get("on_minutes") else "")  # noqa: E731
        free, keep = [p for p in on if not p.get("keep_on")], [p for p in on if p.get("keep_on")]
        off = sum(1 for p in hub.ordered() if not p.online)
        out = f"現在開著 {len(free)} 個：{'、'.join(map(line, free))}。" if free else "現在沒有開著的插座。"
        return out + (f"\n另外 {'、'.join(p['name'] for p in keep)} 設成常開。" if keep else "") + (f"\n有 {off} 個插座連不上，不知道開著沒。" if off else "")
    n = _TAIL.sub("", _HEAD.sub("", n))
    if _ALL_OFF.fullmatch(n):
        r = str(await tools["turn_off_all"].call({}))
        return r + "。" + ("按下面的「確認」就會關。" if r.startswith("等") else "")
    names: dict[str, list[Any]] = {}
    for p in hub.ordered():
        names.setdefault(norm(hub.name(p)), []).append(p)
    taken = {norm(x["name"]) for x in [*hub.store.scenes, *hub.store.rooms]}
    core = n.removeprefix("把")
    for on, verbs in ((True, _ON), (False, _OFF)):
        for v in verbs:
            for name in ([core[len(v):]] if core.startswith(v) else []) + ([core[:-len(v)]] if core.endswith(v) else []):
                hit = names.get(name) or []
                if len(hit) == 1 and name not in taken:  # 同名、跟情境或房間同名：不猜
                    r = str(await tools["set_power"].call({"plug_ids": [hit[0].id], "on": on}))
                    return r.replace("：", " ", 1) + ("。按下面的「確認」就會做。" if "按確認" in r else "。")
    return None
