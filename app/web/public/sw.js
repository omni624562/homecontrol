// 家庭中控的 service worker：只負責顯示推播通知、點了之後打開 App。不攔截網路、不快取任何東西。
self.addEventListener("install", () => self.skipWaiting());
// 舊版的 service worker 會快取畫面：換成這個之後把那些快取清掉
self.addEventListener("activate", (e) =>
  e.waitUntil(caches.keys().then((keys) => Promise.all(keys.map((k) => caches.delete(k)))).then(() => self.clients.claim())),
);

self.addEventListener("push", (e) => {
  let d = {};
  try {
    d = e.data.json();
  } catch {
    /* 不是 JSON：用預設文字 */
  }
  e.waitUntil(
    self.registration.showNotification(d.title || "家庭中控", {
      body: d.body || "",
      tag: d.tag,
      timestamp: d.t || Date.now(),
      renotify: !!d.tag, // 同一種通知再來一次也要響（例如重送驗證碼）
      // 資安中心的：盾牌圖示，狀態列的小圖示也不一樣
      icon: d.sec ? "/static/sec-192.png" : "/static/icon-192.png",
      badge: d.sec ? "/static/badge-sec.png" : "/static/badge-home.png",
      actions: Array.isArray(d.actions) ? d.actions.slice(0, 2) : [], // 按鈕（看錄影、打開）：按了都是開到 url 那個畫面
      data: { url: d.url || "/", sec: d.sec },
    }),
  );
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const data = e.notification.data || {};
  const url = data.url || "/";
  // 資安中心是另一個網站（同一台、8444 埠），只在家裡打得開：連得到就直接開那一頁，連不到就開家庭中控的說明
  const sec = typeof data.sec === "string" && /^#[a-z]+$/.test(data.sec) ? `https://${self.location.hostname}:8444/` : null;
  const reach = sec ? fetch(`${sec}api/health`, { mode: "no-cors", signal: AbortSignal.timeout(2500) }).then(() => true, () => false) : Promise.resolve(false);
  e.waitUntil(
    reach.then((ok) => (ok ? self.clients.openWindow(sec + data.sec) :
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(async (cs) => {
      for (const c of cs) {
        if ("navigate" in c) {
          const w = await c.navigate(url).catch(() => null);
          if (w) return w.focus();
        }
      }
      return self.clients.openWindow(url);
    }))),
  );
});
