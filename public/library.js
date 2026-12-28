// The reader's own shelf: saved documents, what has been read and where
// they stopped. It lives in this browser only, so no account is needed.
// Saved documents are also copied into the browser cache for offline use.

const OFFLINE_DOCUMENT_CACHE = "portal-documents-v1";
const CATALOG_CACHE = "portal-catalog-v1";
// Where the service worker keeps pages and cover pictures; see sw.js.
const SHELL_CACHE = "portal-shell-v2";

const Library = (() => {
  const storageKey = "cs-core-portal-library";
  let state = load();

  function load() {
    let stored = null;
    try {
      stored = JSON.parse(window.localStorage.getItem(storageKey));
    } catch (error) {
      stored = null;
    }
    const list = (value) =>
      Array.isArray(value) ? value.filter((item) => typeof item === "string") : [];
    return {
      saved: list(stored?.saved),
      read: list(stored?.read),
      progress: stored?.progress && typeof stored.progress === "object"
        ? stored.progress
        : {},
    };
  }

  function persist(announce = true) {
    try {
      window.localStorage.setItem(storageKey, JSON.stringify(state));
    } catch (error) {
      // Private windows may refuse storage; the shelf then lasts for this visit.
    }
    if (announce) document.dispatchEvent(new CustomEvent("library-change"));
  }

  // Another tab changed the shelf.
  window.addEventListener("storage", (event) => {
    if (event.key !== storageKey) return;
    state = load();
    document.dispatchEvent(new CustomEvent("library-change"));
  });

  function toggle(list, id, on) {
    const has = list.includes(id);
    const next = on === undefined ? !has : on;
    if (next && !has) list.unshift(id);
    if (!next && has) list.splice(list.indexOf(id), 1);
    return next;
  }

  return {
    isSaved: (id) => state.saved.includes(id),
    isRead: (id) => state.read.includes(id),
    savedIds: () => [...state.saved],

    setSaved(id, on) {
      const saved = toggle(state.saved, id, on);
      persist();
      return saved;
    },

    setRead(id, on) {
      const read = toggle(state.read, id, on);
      persist();
      return read;
    },

    progress: (id) => state.progress[id] || null,

    // Called while scrolling, so it saves quietly without a redraw.
    setProgress(id, page, pages) {
      state.progress[id] = { page, pages, at: Date.now() };
      persist(false);
    },

    // The document opened most recently, for "Continue reading".
    lastOpened() {
      return Object.entries(state.progress)
        .map(([id, entry]) => ({ id, ...entry }))
        .sort((a, b) => b.at - a.at)[0] || null;
    },

    // Forget documents that are no longer in the catalog.
    prune(knownIds) {
      const known = new Set(knownIds);
      const before = JSON.stringify(state);
      state.saved = state.saved.filter((id) => known.has(id));
      state.read = state.read.filter((id) => known.has(id));
      Object.keys(state.progress).forEach((id) => {
        if (!known.has(id)) delete state.progress[id];
      });
      if (JSON.stringify(state) !== before) persist(false);
    },
  };
})();

// ---------- Offline copies ----------

const OfflineShelf = (() => {
  const supported = "caches" in window;
  const kept = new Set();

  // Only files this site serves itself can be copied.
  const canKeep = (item) => supported && item.pdfUrl.startsWith("/");

  return {
    canKeep,
    has: (item) => kept.has(item.pdfUrl),

    async load() {
      if (!supported) return;
      try {
        const cache = await window.caches.open(OFFLINE_DOCUMENT_CACHE);
        (await cache.keys()).forEach((request) =>
          kept.add(new URL(request.url).pathname));
      } catch (error) {
        // No cache access: documents simply stay online-only.
      }
    },

    async keep(item) {
      if (!canKeep(item)) return false;
      const cache = await window.caches.open(OFFLINE_DOCUMENT_CACHE);
      const response = await fetch(item.pdfUrl);
      if (!response.ok) throw new Error("Download failed: " + response.status);
      await cache.put(item.pdfUrl, response);
      kept.add(item.pdfUrl);
      return true;
    },

    async drop(item) {
      kept.delete(item.pdfUrl);
      if (!supported) return;
      try {
        const cache = await window.caches.open(OFFLINE_DOCUMENT_CACHE);
        await cache.delete(item.pdfUrl);
      } catch (error) {
        // Nothing to remove.
      }
    },
  };
})();

// The last live catalog, kept so the library still lists documents offline
// or while the server is waking up.
const CatalogCopy = {
  async store(data) {
    if (!("caches" in window)) return;
    try {
      const cache = await window.caches.open(CATALOG_CACHE);
      await cache.put("/api/catalog", new Response(JSON.stringify(data), {
        headers: { "Content-Type": "application/json" },
      }));
    } catch (error) {
      // Keeping a copy is a bonus, never a requirement.
    }
  },

  async read() {
    if (!("caches" in window)) return null;
    try {
      const cache = await window.caches.open(CATALOG_CACHE);
      const response = await cache.match("/api/catalog");
      return response ? await response.json() : null;
    } catch (error) {
      return null;
    }
  },
};

// Cover pictures the service worker kept for offline use. A cover that
// changes gets a new address, so old ones would otherwise pile up.
const SavedCovers = {
  async prune(materials) {
    if (!("caches" in window)) return;
    try {
      const shown = new Set(materials.map((item) => item.coverUrl));
      const cache = await window.caches.open(SHELL_CACHE);
      const requests = await cache.keys();
      await Promise.all(requests.filter((request) => {
        const path = new URL(request.url).pathname;
        return path.startsWith("/api/covers/") && !shown.has(path);
      }).map((request) => cache.delete(request)));
    } catch (error) {
      // Tidying up can wait for the next visit.
    }
  },
};
