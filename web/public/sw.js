// Kill switch. The dashboard has no service worker, but Homarr (on this host until 2026-11-06)
// registered one at /sw.js, and browsers keep checking it for updates. When that check lands mid-login,
// the Authentik outpost answers it with a new session cookie and the login callback fails with
// HTTP 400 ("auth callback without a valid session cookie"). Serving this file lets the old
// registration update to it, and it unregisters itself, so the checks stop.
self.addEventListener("install", () => self.skipWaiting());
self.addEventListener("activate", (event) => {
  event.waitUntil(self.registration.unregister());
});
