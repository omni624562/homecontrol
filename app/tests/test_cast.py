import io
import json

from plughub import cast


def test_probe_reads_eureka(monkeypatch):
    info = {"name": "客廳的電視", "ssdp_udn": "bd901909-d7b2-1bff-21d8-c5bf52de8354", "device_info": {"model_name": "BRAVIA"}}
    monkeypatch.setattr(cast.urllib.request, "urlopen", lambda url, timeout: io.BytesIO(json.dumps(info).encode() if "eureka" in url else b"<modelName>X</modelName>"))
    assert cast.probe("192.0.2.5") == {"id": "bd901909-d7b2-1bff-21d8-c5bf52de8354", "ip": "192.0.2.5", "name": "客廳的電視", "model": "BRAVIA"}


def test_probe_not_cast(monkeypatch):
    def boom(url, timeout):
        raise OSError("refused")
    monkeypatch.setattr(cast.urllib.request, "urlopen", boom)
    assert cast.probe("192.0.2.6") is None


def test_scan_remembers_hosts(tmp_path, monkeypatch):
    monkeypatch.setattr(cast, "probe", lambda ip: {"id": "bd901909-d7b2-1bff-21d8-c5bf52de8354", "ip": ip, "name": "電視", "model": None} if ip == "192.0.2.5" else None)
    c = cast.Casts(tmp_path)
    c.scan({"192.0.2.5", "192.0.2.7"})
    assert [h["ip"] for h in cast.Casts(tmp_path).hosts.values()] == ["192.0.2.5"]
    # 還沒連上：列出來但是離線
    assert c.snapshot()[0]["online"] is False and c.snapshot()[0]["name"] == "電視"


def test_probe_model_from_device_desc(monkeypatch):
    info = {"name": "Hub", "ssdp_udn": "bd901909-d7b2-1bff-21d8-c5bf52de8354"}
    monkeypatch.setattr(cast.urllib.request, "urlopen", lambda url, timeout: io.BytesIO(json.dumps(info).encode() if "eureka" in url else b"<root><modelName>Google Nest Hub</modelName></root>"))
    assert cast.probe("192.0.2.5")["model"] == "Google Nest Hub"


def test_add_from_listener_saves_and_renames_dongle(tmp_path):
    c = cast.Casts(tmp_path)
    c._add([cast._host("461a6ce1-1f9e-3ab5-f8d8-7670969f2891", "192.0.2.9", "Living Room TV", "Eureka Dongle")])
    assert c.hosts["461a6ce1-1f9e-3ab5-f8d8-7670969f2891"]["model"] == "Chromecast"
    assert cast.Casts(tmp_path).hosts.keys() == c.hosts.keys()
