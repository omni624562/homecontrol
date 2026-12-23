import asyncio
import logging
import os

from .server import serve

os.umask(0o077)  # 自己的資料只有自己看得到
logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
asyncio.run(serve())
