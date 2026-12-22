# 誘餌（只聽、只記錄，不執行任何東西、不主動往外連）：SSH 2222、Telnet 2323、網頁 8080
# 路由器把外面的 22／23／8080 轉到樹莓派的 12222／12323／18080，再進到這個容器。
FROM python:3.12-slim
RUN pip install --no-cache-dir asyncssh==2.18.0
COPY decoy.py /decoy.py
USER 65534:65534
CMD ["python", "-u", "/decoy.py"]
