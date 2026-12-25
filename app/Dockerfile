# 新版畫面（React + Tailwind + shadcn/ui）：先編譯成靜態檔
FROM node:22-alpine AS web
WORKDIR /web
COPY web/package.json web/package-lock.json ./
RUN npm ci --no-audit --no-fund
COPY web ./
RUN npm run build
# 畫面用到的 npm 套件和版本（不含開發用的）：安全巡查每月拿去查有沒有已知漏洞
RUN node -e "const l=require('./package-lock.json');const o=new Set();for(const[k,v]of Object.entries(l.packages||{})){if(!k.startsWith('node_modules/')||v.dev)continue;o.add(JSON.stringify([k.split('node_modules/').pop(),v.version]))}require('fs').writeFileSync('web-deps.json','['+[...o].join(',')+']')"

FROM python:3.12-slim
# 版本：deploy.sh 用 git describe 帶進來，設定頁和 /api/health 會顯示
ARG VERSION=dev
ENV PYTHONDONTWRITEBYTECODE=1 PYTHONUNBUFFERED=1 TZ=Asia/Taipei PLUGHUB_DATA=/data PLUGHUB_VERSION=$VERSION
WORKDIR /app
# 讀路由器的連線裝置清單用（SSH 金鑰登入，只讀）；nmap：安全巡查每週掃一次家裡裝置開的埠
RUN apt-get update && apt-get install -y --no-install-recommends openssh-client nmap && rm -rf /var/lib/apt/lists/*
COPY requirements.txt .
# pip 本身也有漏洞（D4 每月檢查會看到），一起升級
RUN pip install --no-cache-dir --upgrade "pip>=26.2" && pip install --no-cache-dir -r requirements.txt
# 攝影機用的模型（認人、找臉、認是誰），下載後核對 SHA-256
COPY fetch_models.py .
RUN python fetch_models.py models
COPY plughub ./plughub
COPY --from=web /web/dist ./plughub/web
COPY --from=web /web/web-deps.json ./plughub/web-deps.json
EXPOSE 8443
# 主程式卡住 2 分鐘 /api/health 會回 503（卡住時程式也會自己結束、由 Docker 重新啟動）
HEALTHCHECK --interval=60s --timeout=10s --start-period=90s --retries=3 \
  CMD python -c "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8100/api/health', timeout=8).status == 200 else 1)"
# http 8100 只給樹莓派自己（Matterbridge 外掛、nginx、健康檢查）；手機、電腦一律走 HTTPS 8443
CMD ["uvicorn", "plughub.main:app", "--host", "127.0.0.1", "--port", "8100", "--no-proxy-headers", "--timeout-graceful-shutdown", "3"]
