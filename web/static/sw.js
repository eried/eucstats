/* eucstats service worker. Served at /sw.js so its scope is the whole site.

   It exists for two things only: receiving push alerts, and being the service worker that
   lets the site be installed as an app. It deliberately does not cache pages; offline use
   is not a goal, and a cache is one more thing that can serve a stale site after a deploy. */

self.addEventListener("install", function () { self.skipWaiting(); });
self.addEventListener("activate", function (e) { e.waitUntil(self.clients.claim()); });

self.addEventListener("push", function (e) {
  var d = {};
  try { d = e.data ? e.data.json() : {}; } catch (err) { d = { title: "EUC Stats" }; }
  e.waitUntil(self.registration.showNotification(d.title || "EUC Stats", {
    body: d.body || "",
    icon: "/static/icons/icon-192.png",
    badge: "/static/icons/badge-96.png",
    tag: d.tag || undefined,
    data: { url: d.url || "/" }
  }));
});

// A tap goes to the alert's place. An open eucstats window (a tab or the installed app) is
// brought forward and told where to go, so it can route without a reload; only when there
// is none is a new window opened.
self.addEventListener("notificationclick", function (e) {
  e.notification.close();
  var url = (e.notification.data && e.notification.data.url) || "/";
  e.waitUntil(self.clients.matchAll({ type: "window", includeUncontrolled: true })
    .then(function (list) {
      var mine = list.filter(function (c) { return new URL(c.url).origin === self.location.origin; });
      // The map page, if one is open: it listens for "open" and routes without a reload.
      var map = mine.filter(function (c) { return new URL(c.url).pathname === "/"; })[0];
      if (map) {
        return map.focus().then(function (fc) {
          (fc || map).postMessage({ type: "open", url: url });
          return fc;
        });
      }
      // Another of our pages (admin, a crew's own page): nothing there listens, so move it.
      var other = mine[0];
      if (other && other.navigate) {
        return other.navigate(url).then(function (c) { return (c || other).focus(); })
          .catch(function () { return self.clients.openWindow(url); });
      }
      return self.clients.openWindow(url);
    }));
});
