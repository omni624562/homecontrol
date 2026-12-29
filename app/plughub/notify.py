"""通知：用 LINE 官方的 Messaging API 推播到手機（不用另外裝 App）。

在 LINE Developers 建一個自己的機器人（Messaging API channel），把 Channel access token
貼到儀表板的「設定 → 通知」，再用 LINE 加這個機器人好友。加了好友的人都會收到。
權杖只存在樹莓派（data/secrets.json），不會回傳給瀏覽器。
"""

from __future__ import annotations

import json
import logging
import threading
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Callable

_LOGGER = logging.getLogger(__name__)
LINE_API = "https://api.line.me/v2/bot"
SEC = "🛡 資安中心｜"  # 資安中心的通知：標題都這樣開頭（LINE 和推播），跟家裡的事分得開
_MARK = {"high": "❗ ", "urgent": "🚨 "}


class LineError(Exception):
    pass


class LineQuota(LineError):
    """這個月的免費則數用完了。"""


def _line(token: str, path: str, body: dict | None = None) -> dict:
    req = urllib.request.Request(
        f"{LINE_API}/{path}",
        data=None if body is None else json.dumps(body).encode("utf-8"),
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        method="GET" if body is None else "POST",
    )
    try:
        raw = urllib.request.urlopen(req, timeout=10).read()
        return json.loads(raw or b"{}")
    except urllib.error.HTTPError as err:
        try:
            msg = json.loads(err.read()).get("message", "")
        except Exception:  # noqa: BLE001
            msg = ""
        if err.code == 401:
            raise LineError("LINE 不接受這組權杖，請確認貼的是 Channel access token（長期）") from None
        if err.code == 429:
            raise LineQuota("這個月的 LINE 免費則數用完了，下個月才會恢復") from None
        raise LineError(f"LINE 回覆錯誤 {err.code}{f'：{msg}' if msg else ''}") from None
    except Exception as err:  # noqa: BLE001
        raise LineError(f"連不上 LINE：{type(err).__name__}") from None


class Notifier:
    def __init__(self, secrets_path: Path) -> None:
        self._path = secrets_path
        self.error: str | None = None  # 最近一次 LINE 推播失敗的原因
        self._info: tuple[float, dict] | None = None
        self._asking = False
        self.on_send: Callable[[str], None] | None = None  # 使用統計：送了哪一種通知
        # 其他通道（網頁推播）：每則通知都會叫一次 (標題, 內容, 重要程度, 分類, 點了要開哪裡)
        self.listeners: list[Callable[[str, str, str, str | None, str | None], None]] = []
        self._mark = threading.local()
        self.covered: Callable[[], bool] = lambda: False  # 有手機用推播收「其他通知」：LINE 則數用完也不用處理
        self.line_on: Callable[[], bool] = lambda: True  # 設定頁的「用 LINE 送」：關掉就只靠手機推播（權杖留著）
        self._line_off: str | None = None  # LINE 則數用完的月份（"2026-12"）：這個月先不送 LINE，只靠推播；下個月自動恢復

    def mark(self, cat: str, link: str | None = None) -> None:
        """下一則通知（同一個執行緒裡的下一次 send）是哪一類、點了要開哪個畫面。給推播用；LINE 不看這個。"""
        self._mark.v = (cat, link)

    def _fan(self, title: str, message: str, priority: str) -> None:
        cat, link = getattr(self._mark, "v", (None, None))
        self._mark.v = (None, None)
        for f in self.listeners:
            try:
                f(title, message, priority, cat, link)
            except Exception:  # noqa: BLE001  別的通道出錯不能影響 LINE
                _LOGGER.exception("通知的其他通道出錯")

    # ---- 權杖 ----
    def _secrets(self) -> dict:
        try:
            return json.loads(self._path.read_text("utf-8"))
        except Exception:  # noqa: BLE001
            return {}

    def _token(self) -> str:
        return self._secrets().get("line_token") or ""

    def set_token(self, token: str) -> dict[str, Any]:
        """空字串 = 刪掉。存之前先問 LINE 這組權杖對不對。"""
        token = token.strip()
        name = ""
        if token:
            name = _line(token, "info").get("displayName", "")
        data = self._secrets()
        if token:
            data["line_token"] = token
            data["line_name"] = name
        else:
            data.pop("line_token", None)
            data.pop("line_name", None)
        tmp = self._path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data), "utf-8")
        tmp.chmod(0o600)
        tmp.replace(self._path)
        self.error = None
        self._info = None
        return self.status()

    def status(self) -> dict[str, Any]:
        s = self._secrets()
        return {"line": bool(s.get("line_token")), "name": s.get("line_name") or "", "error": self.error, "covered": self.covered(),
                "paused": self._line_off == time.strftime("%Y-%m"), "line_on": self.line_on()}

    def usage(self) -> dict[str, Any]:
        """這個月用了幾則、上限幾則、幾個好友會收到（問 LINE，10 分鐘內不重問）。"""
        token = self._token()
        if not token:
            return {}
        if self._info and time.time() - self._info[0] < 600:
            return self._info[1]
        if self._info and not self._asking:  # 有上次的就先給，在背景重問
            self._asking = True

            def again() -> None:
                try:
                    self._ask_line(token)
                except Exception as err:  # noqa: BLE001
                    _LOGGER.debug("問 LINE 用量失敗：%s", err)
                finally:
                    self._asking = False
            threading.Thread(target=again, daemon=True).start()
        return self._info[1] if self._info else self._ask_line(token)

    def _ask_line(self, token: str) -> dict[str, Any]:
        out: dict[str, Any] = {}
        quota = _line(token, "message/quota")
        out["limit"] = quota.get("value") if quota.get("type") == "limited" else None
        out["used"] = _line(token, "message/quota/consumption").get("totalUsage")
        self._info = (time.time(), out)
        return out

    # ---- 送出 ----
    def _name(self, title: str) -> str:
        """是資安中心的就在標題前面寫明。"""
        return SEC + title if getattr(self._mark, "v", (None, None))[0] == "sec" and not title.startswith(SEC) else title

    def sec(self, title: str, message: str, priority: str = "default", tab: str = "story") -> None:
        """資安中心的通知（tab：點了打開它的哪一頁）。"""
        self.mark("sec", tab)
        self.send(title, message, priority)

    def _count(self, title: str) -> None:
        if self.on_send:
            try:
                self.on_send(title)
            except Exception:  # noqa: BLE001
                pass

    def send(self, title: str, message: str, priority: str = "default") -> None:
        """可以從任何執行緒呼叫（垃圾車、停水停電是在背景執行緒裡查的）。"""
        self._count(title)
        title = self._name(title)
        _LOGGER.info("通知：%s｜%s", title, message)
        self._fan(title, message, priority)
        if self._token() and self.line_on():
            threading.Thread(target=self._push, args=(title, message, priority), daemon=True).start()

    def send_sync(self, title: str, message: str, priority: str = "high") -> None:
        """在這個執行緒裡送完才回來（程式馬上要結束時用）。"""
        self._count(title)
        title = self._name(title)
        _LOGGER.info("通知：%s｜%s", title, message)
        self._fan(title, message, priority)
        if self._token() and self.line_on():
            self._push(title, message, priority)

    def push_now(self, title: str, message: str) -> None:
        """馬上送、失敗就丟出原因（測試用）。"""
        token = self._token()
        if not token:
            raise LineError("還沒有設定 LINE 權杖")
        _line(token, "message/broadcast", {"messages": [{"type": "text", "text": f"{title}\n{message}"[:4900]}]})
        self.error = None
        self._info = None
        self._line_off = None  # 送得出去了（例如換了方案）：恢復

    def _push(self, title: str, message: str, priority: str) -> None:
        month = time.strftime("%Y-%m")
        if self._line_off == month:
            return  # 這個月則數用完了：只靠推播（每則都去問 LINE 只會一直失敗）
        try:
            self.push_now(_MARK.get(priority, "") + title, message)
        except LineQuota as err:
            self._line_off = month
            self.error = f"{err}；這個月先只用手機推播，下個月 1 日自動恢復 LINE"
            _LOGGER.warning("LINE 這個月的則數用完了：到下個月之前只用手機推播")
        except LineError as err:
            self.error = str(err)
            _LOGGER.warning("LINE 通知失敗：%s", err)

