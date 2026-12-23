# 家裡的誘餌（假的 NAS）：在家裡網路上自己一個 IP。平常沒有人該碰它，碰了就代表有東西在找目標。
# entry.sh 先設好「只能回應、不能主動連線」的規則，再丟掉所有權限才跑程式。
FROM python:3.12-slim
RUN apt-get update && apt-get install -y --no-install-recommends nftables && rm -rf /var/lib/apt/lists/* && pip install --no-cache-dir asyncssh==2.18.0
COPY lure.py entry.sh /
CMD ["sh", "/entry.sh"]
