// Install-and-claim only. There is no fetch handler on purpose:
// the home-screen shortcut should always hit the live studio.
self.addEventListener("install", () => {
  self.skipWaiting();
});

self.addEventListener("activate", (event) => {
  event.waitUntil(self.clients.claim());
});
