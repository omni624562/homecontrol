"""問家裡：不用問 Claude 的馬上答；要問的邊寫邊送（假的 Anthropic 伺服器）。"""
import asyncio
import json
import sys
import threading
import time
from datetime import datetime
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

NOW = datetime(2026, 12, 30, 21, 0)  # 星期三


class Local:
    """星期二、四、六有垃圾車。"""
    report = staticmethod(dict)
    def my_stop(self):
        return {"name": "巷口", "time": "20:17"}

    def usual(self, s):
        return 20 * 60 + 10

    def today_kinds(self, s, day):
        return ["一般垃圾"] if day.weekday() in (1, 3, 5) else []

    def off_reason(self, s, day):
        return None

    def done_today(self, s, now):
        return False


def ask(hub, text, before=None):
    from plughub import quickask  # noqa: PLC0415
    actions = []
    tools = {t.name: t for t in hub.assistant._tools(actions)}
    hist = ([{"role": "user", "content": "x"}, {"role": "assistant", "content": before}] if before else []) + [{"role": "user", "content": text}]
    return asyncio.run(quickask.answer(hist, hub, tools, NOW)), actions


@pytest.fixture
def hub(app_module, monkeypatch):
    h = app_module.hub
    Plug = sys.modules["plughub.hub"].Plug
    for pid, name, on in (("p1", "客廳立燈", False), ("p2", "風扇", True)):
        h.plugs[pid] = Plug(id=pid, device_key=pid, kasa_name=name, model="HS103", host="10.0.0.9", is_on=on, online=True)
    monkeypatch.setattr(h, "local", Local())
    return h


def test_garbage(hub):
    r, _ = ask(hub, "今天有垃圾車嗎？")
    assert "今天沒有垃圾車" in r and "12/31" in r and "20:10" in r
    assert "明天有垃圾車" in ask(hub, "明天垃圾車幾點來")[0]
    for t in ("提醒我倒垃圾", "昨天垃圾車幾點來", "不要倒垃圾"):
        assert ask(hub, t)[0] is None


def test_unsure_goes_to_claude(hub):
    for t in ("不要全部關掉", "十點全部關掉", "客廳立燈打開了嗎", "關燈", "全部關掉然後開電視"):
        r, actions = ask(hub, t)
        assert r is None and actions == []
    assert ask(hub, "全部關掉", before="要現在關嗎？")[0] is None


def test_on_off_and_left_on(hub, monkeypatch):
    did = []

    async def set_power(pid, on, *a, **k):
        did.append((pid, on))
    monkeypatch.setattr(hub, "set_power", set_power)
    r, _ = ask(hub, "幫我打開客廳立燈")
    assert did == [("p1", True)] and "客廳立燈" in r
    assert ask(hub, "客廳立燈十點關")[0] is None and ask(hub, "不要關風扇")[0] is None and len(did) == 1
    r, _ = ask(hub, "還有哪些東西開著？")
    assert "開著 1 個：風扇" in r
    r, actions = ask(hub, "全部關掉")
    assert [a["kind"] for a in actions] == ["all_off"] and "確認" in r and len(did) == 1  # 要按了才做


def test_stream_route(app_module, hub, monkeypatch):
    from fastapi.testclient import TestClient  # noqa: PLC0415
    monkeypatch.setattr(hub.assistant, "_secrets", dict)
    c = TestClient(app_module.app, client=("127.0.0.1", 5), headers={"X-Hub-App": "1"})

    def go(text):
        r = c.post("/api/assistant/chat", json={"messages": [{"role": "user", "content": text}], "stream": True})
        return [json.loads(x) for x in r.text.splitlines()]
    assert go("今天有垃圾車嗎")[-1]["done"]["quick"]  # 沒有金鑰也能答
    assert "金鑰" in go("天氣如何")[-1]["error"]


def _sse(blocks, stop):
    ev = [("message_start", {"message": {"id": "m", "type": "message", "role": "assistant", "model": "claude-haiku-5-5", "content": [],
                                         "stop_reason": None, "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}})]
    for i, b in enumerate(blocks):
        if b["type"] == "text":
            ev.append(("content_block_start", {"index": i, "content_block": {"type": "text", "text": ""}}))
            ev += [("content_block_delta", {"index": i, "delta": {"type": "text_delta", "text": x}}) for x in b["parts"]]
        else:
            ev.append(("content_block_start", {"index": i, "content_block": {"type": "tool_use", "id": "t1", "name": b["name"], "input": {}}}))
            ev.append(("content_block_delta", {"index": i, "delta": {"type": "input_json_delta", "partial_json": "{}"}}))
        ev.append(("content_block_stop", {"index": i}))
    ev += [("message_delta", {"delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 5}}), ("message_stop", {})]
    return "".join(f"event: {k}\ndata: {json.dumps({'type': k, **v})}\n\n" for k, v in ev).encode()


@pytest.fixture
def fake_api():
    seen = []

    class H(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, *a):
            pass

        def do_POST(self):
            seen.append((self.client_address, json.loads(self.rfile.read(int(self.headers["Content-Length"])))))
            body = (_sse([{"type": "text", "parts": ["我查一下"]}, {"type": "tool_use", "name": "get_neighborhood"}], "tool_use") if len(seen) == 1
                    else _sse([{"type": "text", "parts": ["公車", "還有 5 分鐘"]}], "end_turn"))
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

    srv = ThreadingHTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}", seen
    srv.shutdown()


def test_stream(hub, fake_api, monkeypatch):
    url, seen = fake_api
    monkeypatch.setattr(hub.assistant, "_secrets", lambda: {"anthropic_api_key": "sk-ant-x", "anthropic_base_url": url})
    hub.store.data["presence_log"] = [{"t": time.time() - 60, "name": "小明", "home": True}]
    got = []
    r = asyncio.run(hub.assistant.chat([{"role": "user", "content": "公車還要多久到我家門口那一站"}], emit=got.append))
    assert r["reply"] == "公車還有 5 分鐘" and r["usd"] > 0
    assert got == [{"text": "我查一下"}, {"doing": "看公車、YouBike"}, {"clear": True}, {"text": "公車"}, {"text": "還有 5 分鐘"}]
    system = seen[0][1]["system"]
    assert "cache_control" in system[0] and "cache_control" not in system[1]  # 會變的那段不進快取
    assert "小明 回家" in system[1]["text"] and "垃圾車" in system[1]["text"]
    assert seen[0][0] == seen[1][0]  # 同一條連線


def test_sense_reads_beside_writes(tmp_path):
    from plughub.store import EnergyLog  # noqa: PLC0415
    e = EnergyLog(tmp_path / "energy.db")
    assert e.db.execute("PRAGMA journal_mode").fetchone()[0] == "wal"
    assert e.sense_buckets(0, 60) == {}
