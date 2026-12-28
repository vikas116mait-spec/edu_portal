// Service worker: lets the library open without a connection.
// - Pages, styles and scripts: fresh from the network, with the cached copy
//   as fallback.
// - Cover pictures of uploads: the cached copy first, because a picture
//   that changes gets a new address.
// - Saved PDFs: served from the reader's offline shelf when present.
// - Sign-in, the content manager and every other API call: never touched.

const SHELL_CACHE = "portal-shell-v2";
const DOCUMENT_CACHE = "portal-documents-v1";
const KEEP = new Set([SHELL_CACHE, DOCUMENT_CACHE, "portal-catalog-v1"]);
const SHELL_FILES = [
  "/",
  "/site.css",
  "/home.css",
  "/fonts.css",
  "/theme.js",
  "/library.js",
  "/reader.js",
  "/home.js",
  "/app.js",
  "/catalog.json",
  "/favicon.svg",
  "/manifest.webmanifest",
  "/icons/icon-192.png",
  "/fonts/source-sans-3-latin-wght-normal.woff2",
  "/fonts/source-serif-4-latin-wght-normal.woff2",
  "/fonts/geist-mono-latin.woff2",
  "/vendor/pdfjs/pdf.min.mjs",
  "/vendor/pdfjs/pdf.worker.min.mjs",
];

self.addEventListener("install", (event) => {
  event.waitUntil((async () => {
    const cache = await caches.open(SHELL_CACHE);
    // One missing file must not stop the rest from being stored.
    await Promise.allSettled(SHELL_FILES.map((file) => cache.add(file)));
    await self.skipWaiting();
  })());
});

self.addEventListener("activate", (event) => {
  event.waitUntil((async () => {
    const names = await caches.keys();
    await Promise.all(names
      .filter((name) => name.startsWith("portal-") && !KEEP.has(name))
      .map((name) => caches.delete(name)));
    await self.clients.claim();
  })());
});

async function networkFirst(request, fallbackUrl) {
  const cache = await caches.open(SHELL_CACHE);
  try {
    const response = await fetch(request);
    if (response.ok && response.type === "basic") {
      cache.put(fallbackUrl || request, response.clone());
    }
    return response;
  } catch (error) {
    const cached = await cache.match(fallbackUrl || request);
    if (cached) return cached;
    throw error;
  }
}

async function cachedFirst(request) {
  const cache = await caches.open(SHELL_CACHE);
  const cached = await cache.match(request);
  if (cached) return cached;
  const response = await fetch(request);
  if (response.ok && response.type === "basic") {
    cache.put(request, response.clone());
  }
  return response;
}

async function savedDocumentFirst(request) {
  const cache = await caches.open(DOCUMENT_CACHE);
  const cached = await cache.match(new URL(request.url).pathname);
  return cached || fetch(request);
}

self.addEventListener("fetch", (event) => {
  const request = event.request;
  if (request.method !== "GET") return;
  const url = new URL(request.url);
  if (url.origin !== self.location.origin) return;

  // Documents: uploads under /api/files/ and the notes shipped with the site.
  if (url.pathname.startsWith("/api/files/") ||
      (url.pathname.startsWith("/starter/") && url.pathname.endsWith(".pdf"))) {
    event.respondWith(savedDocumentFirst(request));
    return;
  }
  // Cover pictures of uploaded documents, so the shelf has them offline.
  if (url.pathname.startsWith("/api/covers/")) {
    event.respondWith(cachedFirst(request));
    return;
  }
  if (url.pathname.startsWith("/api/") || url.pathname.startsWith("/admin") ||
      url.pathname.startsWith("/login")) {
    return;
  }
  if (request.mode === "navigate") {
    // Every library address (/?subject=…, /?doc=…) is the same page.
    event.respondWith(networkFirst(request, "/"));
    return;
  }
  event.respondWith(networkFirst(request));
});
