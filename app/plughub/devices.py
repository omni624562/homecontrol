"""裝置：把同一台裝置的各種身分合成一台，權限（在家不用配對、在外面用、看攝影機）都掛在它身上。

以前同一台裝置散在四份清單裡，各有各的身分：
- 配對記錄（auth.json 的裝置 ID）；同一台可能有兩筆（用家裡 IP 配對的、換到網址那邊的）
- MAC：家人的手機（誰在家）、網路裝置裡勾了「不用配對」的
- 攝影機的「誰可以看」名單裡放的是上面那些代號

這裡只負責「哪些代號是同一台」和整理成一列給畫面看；資料還是存在原本的地方。
怎麼知道是同一台：配對記錄的 from（換到網址時記的來源、或手動合併）、配對時在家記下的 MAC。
"""

from __future__ import annotations

from typing import Any, Callable

SUFFIX = "（網址）"


def base_name(name: str) -> str:
    return name[: -len(SUFFIX)] if name.endswith(SUFFIX) else name


def groups(paired: list[dict[str, Any]], trusted: dict[str, str]) -> list[tuple[list[dict[str, Any]], list[str]]]:
    """分組：每組是（這台的配對記錄，這台的 MAC）。沒有配對記錄的 MAC 只有「不用配對」的才列。"""
    parent: dict[str, str] = {}

    def find(x: str) -> str:
        parent.setdefault(x, x)
        while parent[x] != x:
            parent[x] = parent[parent[x]]
            x = parent[x]
        return x

    def union(a: str, b: str) -> None:
        parent[find(a)] = find(b)

    by_id = {d["id"]: d for d in paired}
    for d in paired:
        find("p:" + d["id"])
        if d.get("from") in by_id:
            union("p:" + d["id"], "p:" + d["from"])
        if d.get("mac"):
            union("p:" + d["id"], "mac:" + d["mac"])
    for mac in trusted:
        find("mac:" + mac)
    comps: dict[str, tuple[list[dict[str, Any]], list[str]]] = {}
    for node in list(parent):
        recs, macs = comps.setdefault(find(node), ([], []))
        if node.startswith("p:"):
            recs.append(by_id[node[2:]])
        else:
            macs.append(node[4:])
    out = []
    for recs, macs in comps.values():
        if recs or any(m in trusted for m in macs):
            out.append((sorted(recs, key=lambda d: d.get("created", 0)), sorted(macs)))
    return out


def ids_of(recs: list[dict[str, Any]], macs: list[str]) -> list[str]:
    return [d["id"] for d in recs] + [f"mac:{m}" for m in macs]


def same(dev_id: str, paired: list[dict[str, Any]], trusted: dict[str, str]) -> set[str]:
    """跟這個代號是同一台裝置的所有代號（配對 ID、mac:…）。"""
    for recs, macs in groups(paired, trusted):
        ids = ids_of(recs, macs)
        if dev_id in ids:
            return set(ids)
    return {dev_id}


def build(paired: list[dict[str, Any]], trusted: dict[str, str], owners: dict[str, str], viewers: set[str], *,
          has_key: Callable[[str], bool], pk_left: Callable[[dict[str, Any]], int], booting: Callable[[dict[str, Any]], bool],
          me: str | None = None) -> list[dict[str, Any]]:
    """畫面用的裝置清單：一台一列。"""
    out = []
    for recs, macs in groups(paired, trusted):
        ids = ids_of(recs, macs)
        auto = [m for m in macs if m in trusted]
        key_rec = next((d for d in recs if has_key(d["id"])), None)
        # 外面那一邊的記錄：有通行金鑰的那筆；沒有的話是換到網址的那筆、最新的那筆
        outside = key_rec or next((d for d in reversed(recs) if d.get("from")), None) or (recs[-1] if recs else None)
        last_remote = max((d["last_remote"] for d in recs if d.get("last_remote")), key=lambda x: x["t"], default=None)
        out.append({
            "id": recs[0]["id"] if recs else ids[0],
            "name": base_name(recs[-1]["name"]) if recs else trusted[auto[0]],
            "owner": next((owners[m] for m in macs if m in owners), None),
            "ids": ids,
            "current": me in ids if me else False,
            "paired": bool(recs),
            "records": [{"id": d["id"], "created": d.get("created"), "last_seen": d.get("last_seen"), "url": bool(d.get("from"))} for d in recs],
            "auto": bool(auto),  # 在家不用配對
            "auto_fixed": any(m in owners for m in auto),  # 家人的手機：在「誰在家」登記的，這裡關不掉
            "mac": bool(macs),  # 知道它的 MAC 才能設成不用配對（在家連過一次就會知道）
            "remote": any(d.get("remote") for d in recs),
            "key": key_rec is not None,
            "pk_left": max((pk_left(d) for d in recs), default=0),
            "push": any(d.get("push") for d in recs),
            "boot": any(booting(d) for d in recs),
            "outside": outside["id"] if outside else None,
            "last_remote": last_remote,
            "view": bool(viewers & set(ids)),
            "created": min((d.get("created", 0) for d in recs), default=None),
            "last_seen": max((d.get("last_seen", 0) for d in recs), default=None),
        })
    out.sort(key=lambda x: (not x["current"], not x["remote"], not x["paired"], -(x["last_seen"] or 0)))
    return out
