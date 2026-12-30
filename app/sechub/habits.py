"""機器的習慣：插座、攝影機、NAS… 平常只連固定幾個地方，連到新的地方就提醒。

只看「機器」。手機、筆電、平板、電視不看：家人上什麼網站是隱私，而且連到新網站本來就正常。
- 查了哪些網址：樹莓派 AdGuard 的紀錄（家庭中控每小時整理）。每台先學 7 天：這一週看到的都當作平常，不通知
  （原本以為一開始就有 7 天的歷史，其實只有最近查過的；一天才連一次的更新伺服器就被當成新的地方）
- 直接連哪裡、用哪個埠、傳出多少：路由器的連線表，每 5 分鐘看一次。沒有歷史，也先學 7 天
- 不用學就能判斷的：機器往外連挖礦、IRC、Telnet、寄信這類的埠，馬上緊急通知
對時（NTP）不算新的地方：公用的對時服務每次給的主機都不一樣，背後是哪家公司沒有意義。傳出去的量不像對時的才算
同一家公司的新網址不提醒（廠商自己換網址很常見）；好幾台一起連到同一個新地方合成一則（多半是韌體更新）。
"""
from __future__ import annotations

import json
import os
import re
import time
from pathlib import Path
from typing import Any, Callable

LEARN_S = 7 * 86400
KEEP = 200
KEEP_S = 90 * 86400
GAP = 6 * 3600
UP_MIN = 200 * 1024 * 1024
UP_TIMES = 8
NTP_MAX = 64 * 1024  # 對時一次只傳 76 位元組；同一條連線傳出超過這麼多就不是在對時（可能拿 123 埠偷傳東西）
TIME_CO = "時間校正"  # dnsflow 給 ntp.org 這些網址的名稱
KINDS = {"plug": "插座", "camera": "攝影機", "nas": "NAS", "router": "路由器節點", "switch": "網路交換器", "jetson": "Jetson", "speaker": "Google 音箱"}
BAD_PORTS = {23: "Telnet（殭屍網路最常用）", 2323: "Telnet（殭屍網路最常用）", 25: "寄信（發垃圾信）", 445: "網路芳鄰（往外擴散）", 1433: "資料庫", 3333: "挖礦", 4444: "挖礦或後門", 5555: "挖礦或後門",
             6667: "IRC（被遠端控制）", 6697: "IRC（被遠端控制）", 7777: "挖礦", 9050: "Tor", 14433: "挖礦", 14444: "挖礦", 45700: "挖礦"}
_LAN = re.compile(r"^(10\.|127\.|192\.168\.|172\.(1[6-9]|2\d|3[01])\.|169\.254\.|22[4-9]\.|23\d\.|255\.|0\.)")
FLOW_CMD = ("awk '/src=10\\./{n=0;for(i=1;i<=NF;i++)if($i~/^(src|dst|sport|dport|bytes)=/&&n<5){n++;split($i,k,\"=\");a[n]=k[2]};"
            "if(n>=4&&a[1]~/^10\\./)print $3,a[1],a[2],a[3],a[4],(n>4?a[5]:0)}' /proc/net/nf_conntrack")


def kind_of(d: dict[str, Any]) -> str | None:
    """這台是哪一種機器；不是機器（或看不出來）就 None，不看它。"""
    if d.get("personal"):
        return None
    if d.get("plug"):
        return "plug"
    if d.get("kind") == "camera":
        return "camera"
    text = f"{d.get('name') or ''} {d.get('vendor') or ''}".lower()
    for word, k in (("synology", "nas"), ("nvidia", "jetson"), ("zyxel", "switch"), ("rt-a", "router"), ("rt-b", "router"), ("google, inc", "speaker")):
        if word in text:
            return k
    return None


def parse_flows(text: str) -> list[tuple[str, str, str, int, int, int]]:
    """路由器的連線表 → [(協定, 裝置 IP, 對方 IP, 來源埠, 對方埠, 傳出位元組)]，只要往外面的。"""
    out = []
    for ln in text.splitlines():
        f = ln.split()
        if len(f) == 6 and f[0] in ("tcp", "udp") and not _LAN.match(f[2]) and all(x.isdigit() for x in f[3:]):
            out.append((f[0], f[1], f[2], int(f[3]), int(f[4]), int(f[5])))
    return out


class Habits:
    def __init__(self, data_dir: Path) -> None:
        self.path = data_dir / "habits.json"
        # dev：MAC → {"name", "kind", "sites": {網域: 第一次看到}, "orgs": {公司|埠: 第一次}, "up": {日期: 位元組}, "since", "flow_since"}
        self.s: dict[str, Any] = {"dev": {}, "events": [], "told": {}, "off": [], "flows_at": 0}
        self._last: dict[tuple[Any, ...], int] = {}
        try:
            self.s.update(json.loads(self.path.read_text("utf-8")))
            self.s["events"] = [e for e in self.s["events"] if e.get("site") != "" and not (e["what"] == "org" and e.get("port") == 123 and "sent" not in e)]  # 以前把對時當成新的地方
        except (OSError, ValueError):
            pass

    def save(self) -> None:
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.s, ensure_ascii=False), "utf-8")
        os.chmod(tmp, 0o600)
        tmp.replace(self.path)

    def machines(self, devs: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
        out = {}
        for d in devs:
            k = kind_of(d)
            if k and d.get("mac") and d["mac"] not in self.s["off"]:
                out[d["mac"]] = {**d, "machine": k}
        return out

    def _dev(self, mac: str, m: dict[str, Any], now: float) -> dict[str, Any]:
        d = self.s["dev"].setdefault(mac, {"sites": {}, "orgs": {}, "up": {}, "since": None, "flow_since": None})
        d.update(name=m["name"], kind=m["machine"], ip=m.get("ip"))
        return d

    def _event(self, now: float, what: str, macs: list[str], **kw: Any) -> dict[str, Any]:
        e = {"id": f"{int(now)}-{len(self.s['events'])}", "t": round(now), "what": what, "macs": macs, "names": [self.s["dev"][m]["name"] for m in macs], **kw}
        self.s["events"] = [x for x in [*self.s["events"], e] if now - x["t"] < KEEP_S][-KEEP:]
        return e

    # ---- 查了哪些網址 ----
    def sites(self, flows: dict[str, Any], macs: dict[str, str], devs: list[dict[str, Any]], company: Callable[[str], str], country: Callable[[str], str | None], now: float) -> list[dict[str, Any]]:
        """AdGuard 的整理（IP → 查過的網域）→ 新的事件。每台從第一次出現起學 7 天，這段時間看到的都當作平常。"""
        if not flows.get("devices") or flows.get("at", 0) <= self.s["flows_at"]:
            return []
        self.s["flows_at"] = flows["at"]
        ms = self.machines(devs)
        seen: dict[str, dict[str, list[Any]]] = {}
        for ip, f in flows["devices"].items():
            mac = macs.get(ip)
            if mac in ms:
                for site, n, blocked, addr in f.get("top") or []:
                    if n > 0 and site:  # 空的是查「.」（根網域），不是網站
                        t = seen.setdefault(mac, {}).setdefault(site, [0, 0, None])
                        t[0] += n
                        t[1] += blocked
                        t[2] = t[2] or addr
        new: dict[str, list[tuple[str, list[Any]]]] = {}
        for mac, got in seen.items():
            d = self._dev(mac, ms[mac], now)
            d["since"] = d["since"] or round(now)
            learning = now - d["since"] < LEARN_S
            known = {company(s) for s in d["sites"]}
            for site, v in got.items():
                if site in d["sites"]:
                    continue
                d["sites"][site] = round(now)
                if not learning and company(site) not in known and company(site) != TIME_CO:
                    new.setdefault(site, []).append((mac, v))
        out = []
        for site, who in new.items():
            addr = next((v[2] for _m, v in who if v[2]), None)
            n = max(v[0] for _m, v in who)
            out.append(self._event(now, "site", [m for m, _v in who], site=site, country=country(addr) if addr else None, n=n, blocked=all(v[1] >= v[0] for _m, v in who)))
        self.save()
        return out

    # ---- 直接連哪裡、傳出多少 ----
    def flows(self, rows: list[tuple[str, str, str, int, int, int]], devs: list[dict[str, Any]], org: Callable[[str], str | None], country: Callable[[str], str | None], now: float) -> list[dict[str, Any]]:
        ms = self.machines(devs)
        by_ip = {m["ip"]: mac for mac, m in ms.items() if m.get("ip")}
        day = time.strftime("%Y-%m-%d", time.localtime(now))
        out: list[dict[str, Any]] = []
        last: dict[tuple[Any, ...], int] = {}
        for proto, src, dst, sport, port, sent in rows:
            mac = by_ip.get(src)
            if not mac:
                continue
            d = self._dev(mac, ms[mac], now)
            d["flow_since"] = d["flow_since"] or round(now)
            key = (proto, src, dst, sport, port)
            last[key] = sent
            before = self._last.get(key)
            d["up"][day] = d["up"].get(day, 0) + (sent - before if before is not None and sent >= before else sent if self._last else 0)
            if port in BAD_PORTS and f"!{port}" not in d["orgs"]:
                d["orgs"][f"!{port}"] = round(now)
                out.append(self._event(now, "port", [mac], port=port, why=BAD_PORTS[port], ip=dst, country=country(dst), org=org(dst)))
                continue
            if proto == "udp" and port == 123:
                if sent > NTP_MAX and "!ntp" not in d["orgs"]:
                    d["orgs"]["!ntp"] = round(now)
                    out.append(self._event(now, "org", [mac], org=org(dst) or dst, port=port, ip=dst, country=country(dst), sent=sent))
                continue
            name = org(dst) or dst
            k = f"{name}|{proto} {port}" if port not in (80, 443, 123, 53) else name
            if k not in d["orgs"]:
                d["orgs"][k] = round(now)
                if now - d["flow_since"] >= LEARN_S and port not in BAD_PORTS:
                    out.append(self._event(now, "org", [mac], org=name, port=port, ip=dst, country=country(dst)))
        self._last = last
        for mac in ms:
            d = self.s["dev"].get(mac)
            if not d:
                continue
            d["up"] = dict(sorted(d["up"].items())[-30:])
            past = [v for k, v in d["up"].items() if k != day]
            if len(past) >= 7 and d["up"].get(day, 0) > max(UP_MIN, UP_TIMES * max(past)) and d.get("up_told") != day:
                d["up_told"] = day
                out.append(self._event(now, "upload", [mac], mb=round(d["up"][day] / 1048576), usual=round(max(past) / 1048576)))
        self.save()
        return out

    # ---- 通知 ----
    def notes(self, events: list[dict[str, Any]], now: float) -> list[tuple[str, str, str]]:
        out = []
        for e in events:
            who = "、".join(e["names"][:3]) + (f" 等 {len(e['names'])} 台" if len(e["names"]) > 3 else "")
            place = f"（{e['country']}）" if e.get("country") else ""
            if e["what"] == "port":
                out.append((f"{who} 在做不該做的事", f"{who} 往外連 {e['ip']}{place}的 {e['port']} 埠：{e['why']}。機器不會用到這個。先把它斷電或斷網，再查是不是中毒。", "urgent"))
                continue
            key = f"{e['what']}:{','.join(e['macs'][:3])}"
            if now - self.s["told"].get(key, 0) < GAP:
                continue
            self.s["told"][key] = round(now)
            if e["what"] == "site":
                often = f"，已經查了 {e['n']} 次" if e["n"] >= 20 else ""
                text = f"{who} 以前沒連過 {e['site']}{place}{often}。" + ("AdGuard 已經擋下了。" if e.get("blocked") else "")
                text += "好幾台一起出現，多半是廠商更新。" if len(e["macs"]) >= 3 else "如果你剛更新它或改了設定就沒關係；不是的話要查一下。"
                out.append((f"{who} 連到新的地方", text, "high"))
            elif e["what"] == "org":
                out.append((f"{who} 連到新的地方", f"{who} 以前沒連過 {e['org']}{place}（{e['ip']}，{e['port']} 埠）。如果你剛更新它或改了設定就沒關係；不是的話要查一下。", "high"))
            else:
                out.append((f"{who} 今天傳出很多資料", f"{who} 今天往外傳了 {e['mb']} MB，平常最多 {e['usual']} MB。如果不是你在備份或看遠端畫面，要查它傳去哪裡。", "high"))
        self.s["told"] = {k: t for k, t in self.s["told"].items() if now - t < 7 * 86400}
        self.save()
        return out

    def ack(self, eid: str) -> bool:
        e = next((x for x in self.s["events"] if x["id"] == eid), None)
        if e:
            e["ok"] = True
            self.save()
        return bool(e)

    def ack_range(self, names: set[str], a: float, b: float) -> int:
        """在「事件」整件結案：這幾台那段時間的一起記成正常。"""
        hit = [e for e in self.s["events"] if not e.get("ok") and a <= e["t"] <= b and names & set(e["names"])]
        for e in hit:
            e["ok"] = True
        if hit:
            self.save()
        return len(hit)

    def watch(self, mac: str, on: bool) -> None:
        """不要看這台（或恢復）。不看的時候連以前學到的也刪掉。"""
        self.s["off"] = [m for m in self.s["off"] if m != mac] + ([] if on else [mac])
        if not on:
            self.s["dev"].pop(mac, None)
        self.save()

    def status(self, devs: list[dict[str, Any]], now: float | None = None) -> dict[str, Any]:
        now = now or time.time()
        rows, ends = [], []
        for mac, m in self.machines(devs).items():
            d = self.s["dev"].get(mac) or {}
            mine = [d[k] + LEARN_S for k in ("since", "flow_since") if d.get(k) and now - d[k] < LEARN_S]  # 這台還在學到什麼時候
            ends += mine
            up = list((d.get("up") or {}).values())
            rows.append({"mac": mac, "name": m["name"], "kind": m["machine"], "label": KINDS[m["machine"]], "sites": sorted(d.get("sites") or {}),
                         "orgs": sorted({k.split("|")[0] for k in d.get("orgs") or {} if not k.startswith("!")}), "up_day": round(sum(up) / len(up) / 1048576, 1) if up else None,
                         "learned": bool(d.get("since")) and not mine, "learning": bool(mine)})
        order = list(KINDS)
        return {"machines": sorted(rows, key=lambda r: (order.index(r["kind"]), r["name"])), "off": [{"mac": m, "name": next((d["name"] for d in devs if d.get("mac") == m), m)} for m in self.s["off"]],
                "events": list(reversed(self.s["events"]))[:50], "learn_until": max(ends, default=None),
                "learning": sum(1 for r in rows if r["learning"])}
