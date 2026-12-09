"""裝置足跡：每台裝置往外連到哪裡（隱私標籤、連線關係圖）。

資料來自樹莓派上 AdGuard 的查詢紀錄（hosttools/hoststatus.py 每小時整理成 data/dnsflows.json，最近 7 天）。
- 次數是「查了幾次網址」，不是連線次數，也不是傳了多少資料
- 國家：解析到的 IP 用樹莓派上的離線資料庫查（常常是最近的機房，不一定是公司所在地）
- 服務類別、公司：自己整理的對照表，沒列到的算「其他」
- 隱私等級：自己訂的算法（被擋的比例、連到幾個國家、幾家公司），只是參考
全部在樹莓派上算，不送出去。
"""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Callable

BLOCKED = "廣告追蹤（已擋）"
OTHER = "其他"
# 主網域 → (公司, 服務類別)
SITES: dict[str, tuple[str, str]] = {}


def _add(company: str, cat: str, *sites: str) -> None:
    for s in sites:
        SITES[s] = (company, cat)


_add("Google", "搜尋與一般服務", "google.com", "google.com.tw", "googleapis.com", "gstatic.com", "googleusercontent.com", "dns.google", "pki.goog", "gvt1.com", "gvt2.com", "gvt3.com", "googlezip.net", "ggpht.com", "android.com", "1e100.net")
_add("Google", "串流影音", "youtube.com", "googlevideo.com", "ytimg.com", "youtu.be")
_add("Google", "廣告與分析", "doubleclick.net", "googlesyndication.com", "google-analytics.com", "googletagmanager.com", "app-measurement.com", "adtrafficquality.google", "googleadservices.com")
_add("Microsoft", "系統與更新", "microsoft.com", "msftncsi.com", "msftconnecttest.com", "windows.com", "windowsupdate.com", "windows.net", "azure.com", "msn.com", "bing.com", "sfx.ms", "exp-tas.com", "cloud.microsoft", "akadns.net")
_add("Microsoft", "工作與雲端硬碟", "office.com", "office.net", "live.com", "onedrive.com", "sharepoint.com", "microsoftpersonalcontent.com", "skype.com", "outlook.com", "office365.com")
_add("Microsoft", "廣告與分析", "clarity.ms")
_add("Microsoft", "遊戲", "gamepass.com", "xbox.com", "xboxlive.com")
_add("Apple", "系統與更新", "apple.com", "icloud.com", "aaplimg.com", "icloud-content.com", "apple-dns.net", "cdn-apple.com", "mzstatic.com")
_add("Meta", "社群通訊", "facebook.com", "fbcdn.net", "instagram.com", "cdninstagram.com", "whatsapp.com", "whatsapp.net", "messenger.com", "facebook.net", "threads.net")
_add("LINE", "社群通訊", "line.me", "line-apps.com", "line-scdn.net", "naver.jp", "linecorp.com")
_add("Discord", "社群通訊", "discord.com", "discordapp.com", "discord.gg", "discordapp.net")
_add("X", "社群通訊", "x.com", "twitter.com", "twimg.com")
_add("Telegram", "社群通訊", "telegram.org", "t.me")
_add("TikTok", "社群通訊", "tiktok.com", "tiktokcdn.com", "tiktokv.com")
_add("Netflix", "串流影音", "netflix.com", "nflxvideo.net", "nflximg.net", "nflxext.com", "nflxso.net")
_add("Spotify", "串流影音", "spotify.com", "scdn.co")
_add("Disney", "串流影音", "disneyplus.com", "disney-plus.net", "bamgrid.com")
_add("Twitch", "串流影音", "twitch.tv", "ttvnw.net")
_add("Anthropic", "AI 助理", "anthropic.com", "claude.ai", "claudeusercontent.com")
_add("OpenAI", "AI 助理", "openai.com", "chatgpt.com", "oaistatic.com", "oaiusercontent.com")
_add("TP-Link", "廠商雲端", "tplinkcloud.com", "tplinkra.com", "tp-link.com", "tplinknbu.com")
_add("Synology", "廠商雲端", "synology.com", "quickconnect.to", "myds.me", "synologydownload.com", "dscloud.me")
_add("ASUS", "廠商雲端", "asuscomm.com", "asus.com")
_add("Foscam", "廠商雲端", "myfoscam.com", "foscam.com")
_add("NVIDIA", "廠商雲端", "nvidia.com")
_add("Intel", "廠商雲端", "intel.com")
_add("Logitech", "廠商雲端", "logitech.io", "logitech.com", "logi.com")
_add("Samsung", "廠商雲端", "samsung.com", "samsungcloud.com", "samsungqbe.com")
_add("Xiaomi", "廠商雲端", "xiaomi.com", "mi.com", "miui.com")
_add("Sony", "廠商雲端", "sony.com", "playstation.net", "sonyentertainmentnetwork.com")
_add("趨勢科技", "防毒與憑證", "trendmicro.com")
_add("Let's Encrypt", "防毒與憑證", "lencr.org", "letsencrypt.org")
_add("DigiCert", "防毒與憑證", "digicert.com")
_add("Ubuntu", "系統與更新", "ubuntu.com", "snapcraft.io", "fwupd.org", "canonical.com")
_add("Debian", "系統與更新", "debian.org", "raspberrypi.com", "raspberrypi.org")
_add("Mozilla", "系統與更新", "mozilla.org", "mozilla.net", "mozilla.com", "firefox.com")
_add("時間校正", "系統與更新", "ntp.org", "nist.gov")
_add("GitHub", "開發工具", "github.com", "githubusercontent.com", "github.io", "githubassets.com")
_add("Docker", "開發工具", "docker.com", "docker.io")
_add("Postman", "開發工具", "postman.com", "getpostman.com")
_add("Desktop Commander", "開發工具", "desktopcommander.app")
_add("TeamViewer", "遠端控制", "teamviewer.com")
_add("Amazon", "購物與金融", "amazon.co.jp", "amazon.com")
_add("國泰世華", "購物與金融", "cathaybk.com.tw")
_add("Kobo", "購物與金融", "kobo.com")
_add("Adobe", "工作與雲端硬碟", "adobe.com")
_add("地震速報", "搜尋與一般服務", "earthquake.tw")
_add("Yahoo", "搜尋與一般服務", "yahoo.com")
_add("內容傳遞網路", "搜尋與一般服務", "akamai.net", "akamaiedge.net", "fastly.net", "amazonaws.com", "cloudfront.net", "cloudflare.com", "cloudflare.net")
for _s in ("datadoghq.com", "launchdarkly.com", "sentry.io", "amplitude.com", "intercom.io", "criteo.com", "dable.io", "appier.net", "taboola.com", "rubiconproject.com", "app-analytics-services.com", "giphy.com"):
    SITES.setdefault(_s, (_s.split(".")[0].capitalize(), "廣告與分析"))
SITES["giphy.com"] = ("Giphy", "社群通訊")

COUNTRY = {"TW": "台灣", "US": "美國", "JP": "日本", "SG": "新加坡", "HK": "香港", "CN": "中國", "KR": "韓國", "DE": "德國", "GB": "英國", "FR": "法國", "NL": "荷蘭", "IE": "愛爾蘭",
           "AU": "澳洲", "CA": "加拿大", "IN": "印度", "SE": "瑞典", "FI": "芬蘭", "CH": "瑞士", "IT": "義大利", "ES": "西班牙", "BR": "巴西", "RU": "俄羅斯", "MY": "馬來西亞",
           "TH": "泰國", "VN": "越南", "PH": "菲律賓", "ID": "印尼", "BE": "比利時", "AT": "奧地利", "PL": "波蘭", "DK": "丹麥", "NO": "挪威", "AE": "阿聯"}
HOME = "家裡內網"
UNKNOWN = "不知道"
MIN_N = 50  # 查不到這麼多次：還在觀察，不給等級


def classify(site: str) -> tuple[str, str]:
    """主網域 → (公司, 服務類別)；沒列到的：公司就是網域，類別「其他」。"""
    return SITES.get(site) or (site, OTHER)


def grade(n: int, blocked: int, countries: int, companies: int) -> tuple[str, int]:
    """隱私等級 A～E（自己訂的）：被擋的追蹤比例、連到幾個國家、幾家公司，越多越後面。資料太少給「?」。"""
    if n < MIN_N:
        return "?", 0
    share = blocked / n
    pts = (2 if share > 0.3 else 1 if share > 0.1 else 0) + (2 if countries > 8 else 1 if countries > 4 else 0) + (2 if companies > 40 else 1 if companies > 15 else 0)
    return "ABCDDEE"[pts], pts


def merge(raw: dict[str, Any], key_of: Callable[[str], str | None]) -> dict[str, Any]:
    """同一台裝置的好幾個 IP（有線＋無線）合成一筆：key_of(ip) 一樣的合在一起，IP 用「、」連起來。網站次數相加。"""
    if not raw or not raw.get("devices"):
        return raw
    groups: dict[str, list[str]] = {}
    for ip in raw["devices"]:
        groups.setdefault(key_of(ip) or ip, []).append(ip)
    if all(len(v) == 1 for v in groups.values()):
        return raw
    out: dict[str, Any] = {}
    for ips in groups.values():
        if len(ips) == 1:
            out[ips[0]] = raw["devices"][ips[0]]
            continue
        ds = [raw["devices"][ip] for ip in ips]
        top: dict[str, list[Any]] = {}
        for d in ds:
            for site, n, blocked, addr in d.get("top") or []:
                t = top.setdefault(site, [0, 0, None])
                t[0] += n
                t[1] += blocked
                t[2] = t[2] or addr
        rest = [sum((d.get("rest") or [0, 0])[i] for d in ds) for i in (0, 1)]
        out["、".join(ips)] = {"n": sum(d.get("n") or 0 for d in ds), "blocked": sum(d.get("blocked") or 0 for d in ds),
                               "sites": max(len(top), *(d.get("sites") or 0 for d in ds)),
                               "top": sorted(([k, *v] for k, v in top.items()), key=lambda x: -x[1]), "rest": rest}
    return {**raw, "devices": out}


def build(raw: dict[str, Any], name_of: Callable[[str], str | None], country_of: Callable[[str], str | None]) -> dict[str, Any]:
    """dnsflows.json → 畫面用的：每台裝置的隱私標籤（devices）和連線關係圖的線（links：裝置 → 類別 → 國家）。"""
    if not raw or raw.get("error") or not raw.get("devices"):
        return {"ready": False, "error": (raw or {}).get("error"), "devices": [], "links": []}
    devices, links = [], []
    for ip, d in raw["devices"].items():
        if ip in ("?", "127.0.0.1", "::1") or not d.get("n"):
            continue
        name = name_of(ip) or ip
        comps: dict[str, int] = {}
        ctry: dict[str, int] = {}
        cats: dict[str, int] = {}
        trackers: dict[str, int] = {}
        flow: dict[tuple[str, str], int] = {}
        fsites: dict[tuple[str, str], list[list[Any]]] = {}  # 每條線背後的網站（top 已經照次數排好，各留前 6 個）
        for site, n, blocked, addr in d.get("top") or []:
            comp, cat = classify(site)
            ok = n - blocked
            if blocked:
                trackers[site] = blocked
                cats[BLOCKED] = cats.get(BLOCKED, 0) + blocked
                flow[(BLOCKED, "沒有連出去")] = flow.get((BLOCKED, "沒有連出去"), 0) + blocked
                fsites.setdefault((BLOCKED, "沒有連出去"), []).append([site, blocked])
            if ok > 0:
                cc = country_of(addr) if addr else None
                where = COUNTRY.get(cc, cc) if cc else (HOME if addr and _private(addr) else UNKNOWN)
                if addr:  # 沒有解析到位址的（查不到、裝置自己在測試的怪網域）連不出去，不算「連到的公司」
                    comps[comp] = comps.get(comp, 0) + ok
                cats[cat] = cats.get(cat, 0) + ok
                if where not in (HOME, UNKNOWN):
                    ctry[where] = ctry.get(where, 0) + ok
                flow[(cat, where)] = flow.get((cat, where), 0) + ok
                fsites.setdefault((cat, where), []).append([site, ok])
        rest_n, rest_b = (d.get("rest") or [0, 0])[:2]
        if rest_b:
            flow[(BLOCKED, "沒有連出去")] = flow.get((BLOCKED, "沒有連出去"), 0) + rest_b
        if rest_n - rest_b > 0:
            flow[(OTHER, UNKNOWN)] = flow.get((OTHER, UNKNOWN), 0) + rest_n - rest_b
        g, pts = grade(d["n"], d.get("blocked") or 0, len(ctry), len(comps))
        top = lambda m, k=5: [[a, b] for a, b in sorted(m.items(), key=lambda x: -x[1])[:k]]  # noqa: E731
        devices.append({"ip": ip, "name": name, "grade": g, "pts": pts, "n": d["n"], "per_day": round(d["n"] / max(1, raw.get("days") or 7)),
                        "blocked": d.get("blocked") or 0, "sites": d.get("sites") or 0,
                        "countries": top(ctry, 6), "n_countries": len(ctry), "companies": top(comps, 6), "n_companies": len(comps),
                        "trackers": top(trackers, 4), "n_trackers": len(trackers), "cats": top(cats, 4), "tip": _tip(g, d, ctry, trackers)})
        links += [{"d": name, "c": c, "w": w, "n": n, "sites": sorted(fsites.get((c, w)) or [], key=lambda x: -x[1])[:6]} for (c, w), n in flow.items()]
    devices.sort(key=lambda x: (-x["pts"], -x["n"]))
    return {"ready": True, "at": raw.get("at"), "since": raw.get("since"), "days": raw.get("days"), "devices": devices, "links": links}


def _private(addr: str) -> bool:
    import ipaddress  # noqa: PLC0415

    try:
        return ipaddress.ip_address(addr).is_private
    except ValueError:
        return False


def _tip(g: str, d: dict[str, Any], ctry: dict[str, int], trackers: dict[str, int]) -> str:
    if g == "?":
        return "查詢次數還太少，再觀察幾天才有等級。"
    share = (d.get("blocked") or 0) / max(1, d["n"])
    if share > 0.3 and trackers:
        return f"有 {round(share * 100)}% 的查詢是廣告或追蹤（都擋下了），最多的是 {max(trackers, key=trackers.get)}。"
    if len(ctry) > 8:
        return f"連到 {len(ctry)} 個國家，比一般裝置多；看看是不是都是你認得的服務。"
    if not trackers:
        return "沒有看到被擋的追蹤。"
    return "追蹤的部分都擋下了，其他連到的服務數量正常。"


def load(data_dir: Path) -> dict[str, Any]:
    try:
        return json.loads((data_dir / "dnsflows.json").read_text("utf-8"))
    except (OSError, ValueError):
        return {}
