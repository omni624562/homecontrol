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
      renotify: !!d.tag, // 同一種通知再來一次也要響（例如重送驗證碼）
      icon: "/static/icon-192.png",
      actions: Array.isArray(d.actions) ? d.actions.slice(0, 2) : [], // 按鈕（看錄影、打開）：按了都是開到 url 那個畫面
      data: { url: d.url || "/" },
    }),
  );
});

self.addEventListener("notificationclick", (e) => {
  e.notification.close();
  const url = (e.notification.data && e.notification.data.url) || "/";
  e.waitUntil(
    self.clients.matchAll({ type: "window", includeUncontrolled: true }).then(async (cs) => {
      for (const c of cs) {
        if ("navigate" in c) {
          const w = await c.navigate(url).catch(() => null);
          if (w) return w.focus();
        }
      }
      return self.clients.openWindow(url);
    }),
  );
});
