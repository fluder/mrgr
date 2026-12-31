// mrgr service worker: Web Push only (no caching, so deploys are never served stale).
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => event.waitUntil(self.clients.claim()));

// An app tab asks for its client id, to hold the lock named after it (see notificationclick).
self.addEventListener("message", (event) => {
    if (event.data?.type === "app_tab") event.source.postMessage({ type: "app_tab_id", id: event.source.id });
});

self.addEventListener("push", (event) => {
    let data = {};
    try { data = event.data ? event.data.json() : {}; } catch (e) { data = { title: "mrgr", body: event.data && event.data.text() }; }
    const title = data.title || "mrgr";
    event.waitUntil(self.registration.showNotification(title, {
        body: data.body || "",
        icon: "/icon-192.png",
        // The status bar draws only the badge's shape, in one colour.
        badge: "/badge.png",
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
        let tabs = all.filter(c => new URL(c.url).origin === self.location.origin);
        // The website is on the same address and can not open the message: only a tab that holds the app's
        // lock can. A browser without the Web Locks API takes any tab.
        if (self.navigator.locks) {
            const { held } = await self.navigator.locks.query();
            const names = new Set(held.map(l => l.name));
            tabs = tabs.filter(c => names.has("mrgr-app:" + c.id));
        }
        const client = tabs[0];
        if (client) {
            // An open mrgr tab handles the deep link itself (keeps its state and connection).
            client.postMessage({ type: "notification_click", id, url: target });
            return client.focus();
        }
        return self.clients.openWindow(target);
    })());
});
