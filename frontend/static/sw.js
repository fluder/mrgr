// mrgr service worker: Web Push only (no caching, so deploys are never served stale).
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

self.addEventListener("push", (event) => {
    let data = {};
    try { data = event.data ? event.data.json() : {}; } catch (e) { data = { title: "mrgr", body: event.data && event.data.text() }; }
    const title = data.title || "mrgr";
    event.waitUntil(self.registration.showNotification(title, {
        body: data.body || "",
        icon: "/icon-192.png",
        badge: "/icon-192.png",
        // Same tag replaces the previous notification of the same session/category.
        tag: data.tag || data.id || undefined,
        renotify: !!(data.tag || data.id),
        data: { id: data.id, url: data.url || "/" },
    }));
});

self.addEventListener("notificationclick", (event) => {
    event.notification.close();
    const { id, url } = event.notification.data || {};
    const target = new URL(url || "/", self.location.origin).href;
    event.waitUntil((async () => {
        const all = await self.clients.matchAll({ type: "window", includeUncontrolled: true });
        const client = all.find(c => new URL(c.url).origin === self.location.origin);
        if (client) {
            // An open mrgr tab handles the deep link itself (keeps its state and connection).
            client.postMessage({ type: "notification_click", id, url: target });
            return client.focus();
        }
        return self.clients.openWindow(target);
    })());
});
