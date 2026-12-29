"""Jetson 的部署清單：複製過去的程式用到的檔案，一個都不能漏（漏了服務會起不來）。"""

import re
from pathlib import Path

APP = Path(__file__).resolve().parents[1]


def test_deploy_copies_everything_the_jetson_imports():
    sh = (APP / "vision/deploy.sh").read_text()
    copied = set(re.findall(r"\.\./plughub/(\w+)\.py", sh))
    need = set(re.findall(r"^\s*from plughub import (\w+)", (APP / "vision/server.py").read_text(), re.M))
    assert need
    todo = set(need)
    while todo:
        src = (APP / f"plughub/{todo.pop()}.py").read_text()
        new = set(re.findall(r"^\s*from \.(\w+) import", src, re.M)) | set(re.findall(r"^\s*from \. import (\w+)", src, re.M))
        todo |= new - need
        need |= new
    assert need <= copied, f"deploy.sh 漏了：{need - copied}"
    local = {p.stem for p in (APP / "vision").glob("*.py")}
    used = {m for p in (APP / "vision").glob("*.py") for m in re.findall(r"^\s*(?:import|from) (\w+)", p.read_text(), re.M)} & local
    docker = (APP / "vision/Dockerfile").read_text()
    assert all(f"{m}.py" in sh and f"{m}.py" in docker for m in used)
