/* Keeps the app shell on the phone so it opens with no signal. Data is cached by the app itself. */
const V = "florence-v11";
const SHELL = ["/static/style.css", "/static/app.js", "/static/page.js", "/manifest.webmanifest"];

self.addEventListener("install", (e) => {
  e.waitUntil(caches.open(V).then((c) => c.addAll(SHELL)).then(() => self.skipWaiting()));
});

self.addEventListener("activate", (e) => {
  e.waitUntil(caches.keys().then((ks) => Promise.all(ks.filter((k) => k !== V).map((k) => caches.delete(k)))).then(() => self.clients.claim()));
});

function networkFirst(req) {
  return fetch(req).then((r) => {
    if (r.ok) { const copy = r.clone(); caches.open(V).then((c) => c.put(req, copy)); }
    return r;
  }).catch(() => caches.match(req).then((r) => r || new Response("Offline and not cached yet.", { status: 503 })));
}

self.addEventListener("fetch", (e) => {
  const url = new URL(e.request.url);
  if (e.request.method !== "GET" || url.origin !== self.location.origin) return;
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/p/")) return;
  if (url.pathname.startsWith("/f/") || url.pathname.startsWith("/static/") || url.pathname === "/manifest.webmanifest") {
    e.respondWith(networkFirst(e.request));
  }
});
