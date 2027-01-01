const app = document.querySelector("#app");
const isLoginPage = window.location.pathname.startsWith("/login");
let catalog = null;
// "live" from the server, "saved" while the bundled copy stands in and the
// live library is still being retried, "offline" once retries are spent.
let catalogSource = "live";
const LIVE_CATALOG_TIMEOUT_MS = 8000;
const LIVE_CATALOG_RETRY_DELAYS_MS = [8000, 12000, 20000, 30000, 30000, 30000];
const PALETTE_RESULT_LIMIT = 8;
const SUBJECT_CARD_FOLDERS = 3;
const VIEW_STORAGE_KEY = "cs-core-portal-view";

const ICONS = {
  search: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.6-3.6"/></svg>',
  arrow: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
  open: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 5h5v5M19 5l-8 8M11 6H6a1 1 0 0 0-1 1v11a1 1 0 0 0 1 1h11a1 1 0 0 0 1-1v-5"/></svg>',
  download: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11M7 11l5 5 5-5M5 20h14"/></svg>',
  folder: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"/></svg>',
  chevron: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>',
  star: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m12 3.5 2.6 5.4 5.9.8-4.3 4.1 1 5.9-5.2-2.8-5.2 2.8 1-5.9-4.3-4.1 5.9-.8z"/></svg>',
  check: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg>',
  back: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 12H5M11 6l-6 6 6 6"/></svg>',
  minus: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M6 12h12"/></svg>',
  plus: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 6v12M6 12h12"/></svg>',
  book: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 6.5C10 5 7 4.5 4 5v13c3-.5 6 0 8 1.5 2-1.5 5-2 8-1.5V5c-3-.5-6 0-8 1.5zM12 6.5v13"/></svg>',
  enter: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 6v6a2 2 0 0 1-2 2H6M10 10l-4 4 4 4"/></svg>',
  grid: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="4" y="4" width="7" height="7" rx="1.5"/><rect x="13" y="4" width="7" height="7" rx="1.5"/><rect x="4" y="13" width="7" height="7" rx="1.5"/><rect x="13" y="13" width="7" height="7" rx="1.5"/></svg>',
  list: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 6h11M9 12h11M9 18h11M4.5 6h.01M4.5 12h.01M4.5 18h.01"/></svg>',
};

function escapeHtml(value) {
  return String(value).replace(/[&<>"']/g, (character) => {
    const entities = {
      "&": "&amp;",
      "<": "&lt;",
      ">": "&gt;",
      '"': "&quot;",
      "'": "&#39;",
    };
    return entities[character];
  });
}

// Neighbouring subjects get clearly different colours.
const SUBJECT_HUES = [232, 158, 24, 328, 196, 268, 44, 350];

function subjectHue(subject) {
  const position = catalog
    ? catalog.subjects.findIndex((entry) => entry.name === subject.name)
    : -1;
  if (position >= 0) return SUBJECT_HUES[position % SUBJECT_HUES.length];
  const identity = subject.code || subject.name;
  let hash = 0;
  for (const character of identity) {
    hash = (hash * 31 + character.codePointAt(0)) % 360;
  }
  return hash;
}

function subjectTile(subject) {
  return '<span class="subject-tile" style="--hue:' + subjectHue(subject) +
    '" aria-hidden="true">' + escapeHtml(subject.icon) + "</span>";
}

function plural(count, word) {
  return count + " " + word + (count === 1 ? "" : "s");
}

function formatSize(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${Math.max(1, Math.round(bytes / 1024))} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function formatDate(value) {
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) return "";
  return new Intl.DateTimeFormat(undefined, {
    day: "numeric",
    month: "short",
    year: "numeric",
  }).format(date);
}

function subjectUrl(subject, folderIndex) {
  return "/?subject=" + encodeURIComponent(subject.name) +
    (folderIndex === undefined ? "" : "#folder-" + folderIndex);
}

function subjectDocuments(subjectName) {
  return catalog.materials.filter(
    (document) => document.subject === subjectName,
  );
}

function findDocument(id) {
  return catalog.materials.find((item) => item.id === id);
}

// Files this site stores open in the built-in reader; anything hosted
// elsewhere opens in a new tab, because the page may not fetch it.
function canRead(item) {
  return item.pdfUrl.startsWith("/");
}

function readerUrl(item) {
  return "/?doc=" + encodeURIComponent(item.id);
}

function readCount(documents) {
  return documents.filter((item) => Library.isRead(item.id)).length;
}

// How far through a document the reader is, from 0 to 1.
function readFraction(item) {
  if (Library.isRead(item.id)) return 1;
  const progress = Library.progress(item.id);
  if (!progress || !(progress.pages > 1)) return 0;
  return Math.min(Math.max((progress.page - 1) / (progress.pages - 1), 0), 1);
}

// The picture of a document's first page, when the site has one. Only
// pictures this site serves itself are ever shown.
function coverUrl(item) {
  const url = item.coverUrl;
  return typeof url === "string" && url.startsWith("/") && !url.startsWith("//")
    ? url
    : "";
}

// Covers or a plain list on subject pages; the choice stays in this browser.
function documentView() {
  try {
    return window.localStorage.getItem(VIEW_STORAGE_KEY) === "list" ? "list" : "grid";
  } catch (error) {
    return "grid";
  }
}

function setDocumentView(view) {
  try {
    window.localStorage.setItem(VIEW_STORAGE_KEY, view === "list" ? "list" : "grid");
  } catch (error) {
    // Without storage the choice lasts until the page is reloaded.
  }
}

function findSubject(name) {
  return catalog.subjects.find((subject) => subject.name === name);
}

function normalizeSearchText(value) {
  return String(value || "")
    .normalize("NFKD")
    .replace(/[\u0300-\u036f]/g, "")
    .toLowerCase()
    .trim();
}

function matchesSearch(query, values) {
  const terms = normalizeSearchText(query).split(/\s+/).filter(Boolean);
  if (!terms.length) return true;
  const searchableText = normalizeSearchText(values.join(" "));
  return terms.every((term) => searchableText.includes(term));
}

// ---------- Rendering ----------

function renderCatalogNotice() {
  if (catalogSource === "live") return "";
  return catalogSource === "saved"
    ? '<div class="catalog-notice" role="status"><span>' + (navigator.onLine === false
      ? "You are offline. Documents you saved still open; the rest need a connection."
      : "Showing a saved copy of the library while the live library starts up. The latest documents will appear shortly.") + "</span></div>"
    : '<div class="catalog-notice" role="status"><span>The live library could not be reached, so this saved copy may be out of date.</span><button type="button" data-retry-catalog>Try again</button></div>';
}

function documentState(item) {
  return (Library.isSaved(item.id) ? " data-saved" : "") +
    (Library.isRead(item.id) ? " data-read" : "") +
    (OfflineShelf.has(item) ? " data-offline" : "");
}

function renderSaveButton(item, extraClass = "") {
  const saved = Library.isSaved(item.id);
  return '<button class="btn btn-icon doc-save' + extraClass +
    '" type="button" data-save-doc="' + escapeHtml(item.id) +
    '" aria-pressed="' + saved + '" aria-label="Save ' + escapeHtml(item.title) +
    (OfflineShelf.canKeep(item) ? " for offline reading" : "") +
    '" title="' + (saved ? "Remove from saved" : "Save") + '">' +
    ICONS.star + "</button>";
}

function renderDocumentRow(item, { showLocation = false } = {}) {
  const added = formatDate(item.createdAt);
  const location = showLocation
    ? "<span>" + escapeHtml(item.subject) + " / " +
      escapeHtml(item.folder) + "</span>"
    : "";
  const readable = canRead(item);
  // Only files this site stores can be offered as a direct download.
  const download = readable
    ? '<a class="btn btn-icon" href="' + escapeHtml(item.pdfUrl) +
      '" download="' + escapeHtml(item.fileName) +
      '" aria-label="Download ' + escapeHtml(item.title) +
      '" title="Download">' + ICONS.download + "</a>"
    : "";
  const titleLink = readable
    ? '<a href="' + escapeHtml(readerUrl(item)) + '" data-nav>'
    : '<a href="' + escapeHtml(item.pdfUrl) +
      '" target="_blank" rel="noopener noreferrer">';
  return [
    '<article class="doc-row" data-doc-id="' + escapeHtml(item.id) + '"' +
      documentState(item) + ">",
    coverUrl(item)
      ? '<span class="doc-thumb" aria-hidden="true">' + renderCoverPicture(item) + "</span>"
      : '<span class="doc-icon" aria-hidden="true">PDF</span>',
    "<div>",
    '<div class="doc-headline"><h3 class="doc-title">' + titleLink +
      escapeHtml(item.title) + "</a></h3>" +
      '<span class="doc-flag doc-flag-read">' + ICONS.check + "Read</span>" +
      '<span class="doc-flag doc-flag-offline">Offline</span></div>',
    item.description
      ? '<p class="doc-desc">' + escapeHtml(item.description) + "</p>"
      : "",
    '<p class="doc-meta">' + location +
      "<span>" + escapeHtml(item.fileName) + "</span>" +
      (item.pageCount ? "<span>" + plural(item.pageCount, "page") + "</span>" : "") +
      "<span>" + formatSize(item.fileSize) + "</span>" +
      (added ? "<span>Added " + escapeHtml(added) + "</span>" : "") + "</p>",
    "</div>",
    '<div class="doc-actions">' + renderSaveButton(item) + download +
      '<a class="btn" href="' + escapeHtml(item.pdfUrl) +
      '" target="_blank" rel="noopener noreferrer" aria-label="Open ' +
      escapeHtml(item.title) + ' in a new tab">' +
      (readable ? "New tab " : "Open ") + ICONS.open + "</a></div>",
    "</article>",
  ].join("");
}

// A drawn stand-in for a first page, in the subject's colour, for documents
// that have no picture of their own.
function renderGeneratedCover(item, subject) {
  return '<span class="cover-gen" aria-hidden="true"><span class="cover-gen-band">' +
    (subject ? subjectArt(subject, subjectHue(subject)) : "") +
    "<b>" + escapeHtml(subject ? subject.code : "PDF") + "</b><strong>" +
    escapeHtml(item.title) + "</strong></span>" +
    '<span class="cover-gen-lines">' + "<i></i>".repeat(7) + "</span></span>";
}

function renderCoverPicture(item, { eager = false } = {}) {
  const url = coverUrl(item);
  if (!url) return renderGeneratedCover(item, findSubject(item.subject));
  return '<img class="cover-img" src="' + escapeHtml(url) +
    '" alt="" width="600" height="849" decoding="async"' +
    (eager ? "" : ' loading="lazy"') + ' data-cover-for="' +
    escapeHtml(item.id) + '">';
}

// A document shown as its first page, with its state drawn on top.
function renderCoverCard(item) {
  const subject = findSubject(item.subject);
  const readable = canRead(item);
  const link = readable
    ? '<a href="' + escapeHtml(readerUrl(item)) + '" data-nav>'
    : '<a href="' + escapeHtml(item.pdfUrl) +
      '" target="_blank" rel="noopener noreferrer">';
  const fraction = readFraction(item);
  const details = [
    item.pageCount ? plural(item.pageCount, "page") : "",
    formatSize(item.fileSize),
  ].filter(Boolean).join(" · ");
  return [
    '<article class="cover-card" data-doc-id="' + escapeHtml(item.id) + '"' +
      documentState(item) + ' style="--hue:' +
      (subject ? subjectHue(subject) : 232) + '">',
    '<div class="cover-frame">' + renderCoverPicture(item) +
      '<span class="cover-flags"><span class="doc-flag doc-flag-read">' +
      ICONS.check + 'Read</span><span class="doc-flag doc-flag-offline">Offline</span></span>' +
      (fraction > 0 && fraction < 1
        ? '<span class="read-progress cover-progress" style="--done:' +
          fraction.toFixed(3) + '"><i></i></span>'
        : "") +
      '<span class="cover-open" aria-hidden="true">' + (readable ? "Read " : "Open ") +
      (readable ? ICONS.arrow : ICONS.open) + "</span></div>",
    '<h3 class="cover-title">' + link + escapeHtml(item.title) + "</a></h3>",
    '<p class="cover-sub">' + escapeHtml(item.subject) + " · " +
      escapeHtml(item.folder) + "</p>",
    '<p class="cover-meta">' + details + "</p>",
    renderSaveButton(item, " cover-save"),
    "</article>",
  ].join("");
}

// A document on a subject page: its first page beside what it is about.
function renderDocumentCard(item) {
  const subject = findSubject(item.subject);
  const readable = canRead(item);
  const added = formatDate(item.createdAt);
  const fraction = readFraction(item);
  const link = readable
    ? '<a href="' + escapeHtml(readerUrl(item)) + '" data-nav>'
    : '<a href="' + escapeHtml(item.pdfUrl) +
      '" target="_blank" rel="noopener noreferrer">';
  return [
    '<article class="doc-card" data-doc-id="' + escapeHtml(item.id) + '"' +
      documentState(item) + ' style="--hue:' +
      (subject ? subjectHue(subject) : 232) + '">',
    '<div class="doc-card-cover">' + renderCoverPicture(item) +
      (fraction > 0 && fraction < 1
        ? '<span class="read-progress cover-progress" style="--done:' +
          fraction.toFixed(3) + '"><i></i></span>'
        : "") + "</div>",
    '<div class="doc-card-body">',
    '<h3 class="doc-card-title">' + link + escapeHtml(item.title) + "</a></h3>",
    item.description
      ? '<p class="doc-card-desc">' + escapeHtml(item.description) + "</p>"
      : "",
    '<p class="doc-meta">' +
      (item.pageCount ? "<span>" + plural(item.pageCount, "page") + "</span>" : "") +
      "<span>" + formatSize(item.fileSize) + "</span>" +
      (added ? "<span>Added " + escapeHtml(added) + "</span>" : "") + "</p>",
    '<div class="doc-card-actions"><span class="doc-card-read" aria-hidden="true">' +
      (readable ? "Read " + ICONS.arrow : "Open " + ICONS.open) + "</span>" +
      '<span class="doc-flag doc-flag-read">' + ICONS.check + "Read</span>" +
      '<span class="doc-flag doc-flag-offline">Offline</span>' +
      '<span class="doc-card-buttons">' + renderSaveButton(item) +
      (readable
        ? '<a class="btn btn-icon" href="' + escapeHtml(item.pdfUrl) +
          '" download="' + escapeHtml(item.fileName) + '" aria-label="Download ' +
          escapeHtml(item.title) + '" title="Download">' + ICONS.download + "</a>" +
          '<a class="btn btn-icon" href="' + escapeHtml(item.pdfUrl) +
          '" target="_blank" rel="noopener noreferrer" aria-label="Open ' +
          escapeHtml(item.title) + ' in a new tab" title="Open in a new tab">' +
          ICONS.open + "</a>"
        : "") + "</span></div>",
    "</div></article>",
  ].join("");
}

function renderProgress(documents) {
  const read = readCount(documents);
  if (!documents.length || !read) return "";
  return '<span class="read-progress" style="--done:' +
    (read / documents.length).toFixed(3) + '"><i></i></span>';
}

function renderSubjectCard(subject) {
  const documents = subjectDocuments(subject.name);
  const documentCount = documents.length;
  const read = readCount(documents);
  const folders = subject.folders.slice(0, SUBJECT_CARD_FOLDERS);
  const more = subject.folders.length - folders.length;
  return [
    '<a class="subject-card" href="' + escapeHtml(subjectUrl(subject)) +
      '" data-nav data-spot data-tilt data-reveal style="--hue:' +
      subjectHue(subject) + '">',
    '<span class="subject-cover">' + subjectArt(subject, subjectHue(subject)) +
      '<span class="subject-code">' + escapeHtml(subject.code) + "</span></span>",
    '<span class="subject-card-top">' + subjectTile(subject) +
      '<span class="subject-count">' + plural(documentCount, "document") + "</span></span>",
    '<div class="subject-card-copy"><h3>' + escapeHtml(subject.name) + "</h3>" +
      (subject.description
        ? "<p>" + escapeHtml(subject.description) + "</p>"
        : "") + "</div>",
    folders.length
      ? '<span class="subject-folders">' + folders.map((name) =>
        "<span>" + escapeHtml(name) + "</span>").join("") +
        (more > 0 ? "<span>+" + more + "</span>" : "") + "</span>"
      : "",
    '<span class="subject-card-foot"><span>' +
      plural(subject.folders.length, "folder") +
      (read ? " · " + read + " of " + documentCount + " read" : "") +
      "</span><b>Open " + ICONS.arrow + "</b></span>",
    renderProgress(documents),
    "</a>",
  ].join("");
}

function renderFolderSections(subject, query) {
  const documents = subjectDocuments(subject.name);
  const filtering = Boolean(normalizeSearchText(query));
  const sections = subject.folders.map((folderName, index) => {
    const inFolder = documents.filter((item) => item.folder === folderName);
    const folderMatches = matchesSearch(query, [folderName]);
    const visible = filtering && !folderMatches
      ? inFolder.filter((item) =>
        matchesSearch(query, [item.title, item.fileName, item.description]))
      : inFolder;
    if (filtering && !folderMatches && !visible.length) return "";
    return [
      '<section class="folder-section" id="folder-' + index +
        '" aria-labelledby="folder-title-' + index + '">',
      '<div class="folder-section-head">' + ICONS.folder +
        '<h2 id="folder-title-' + index + '">' + escapeHtml(folderName) +
        "</h2><span>" + plural(visible.length, "document") + "</span></div>",
      !visible.length
        ? '<p class="folder-empty">No documents in this folder yet.</p>'
        : documentView() === "list"
          ? '<div class="doc-list">' +
            visible.map((item) => renderDocumentRow(item)).join("") + "</div>"
          : '<div class="doc-cards">' +
            visible.map((item) => renderDocumentCard(item)).join("") + "</div>",
      "</section>",
    ].join("");
  }).join("");

  if (sections) return sections;
  return filtering
    ? '<p class="empty">Nothing in ' + escapeHtml(subject.name) +
      " matches “" + escapeHtml(query) + "”.</p>"
    : '<p class="empty">This subject has no documents yet.</p>';
}

function renderSubject(subject, query = "") {
  const documents = subjectDocuments(subject.name);
  document.title = subject.name + " — CS Core Portal";
  app.innerHTML = [
    '<div class="page">',
    renderCatalogNotice(),
    '<nav class="breadcrumb" aria-label="Breadcrumb"><a href="/" data-nav>Library</a>' +
      ICONS.chevron + '<span aria-current="page">' +
      escapeHtml(subject.name) + "</span></nav>",
    '<header class="subject-head" data-spot style="--hue:' + subjectHue(subject) +
      '"><span class="subject-head-art">' +
      subjectArt(subject, subjectHue(subject)) + "</span>" + subjectTile(subject) +
      '<div class="subject-head-copy"><h1 id="subject-title" tabindex="-1">' +
      escapeHtml(subject.name) + "</h1>" +
      (subject.description
        ? "<p>" + escapeHtml(subject.description) + "</p>"
        : "") +
      '<p class="subject-head-meta"><span>' + escapeHtml(subject.code) +
      "</span><span>" + plural(subject.folders.length, "folder") +
      "</span><span>" + plural(documents.length, "document") + "</span>" +
      (readCount(documents)
        ? "<span>" + readCount(documents) + " read</span>"
        : "") + "</p>" + renderProgress(documents) +
      "</div></header>",
    '<div class="subject-layout">',
    subject.folders.length
      ? '<nav class="folder-nav" aria-label="Folders in ' +
        escapeHtml(subject.name) + '"><p class="folder-nav-title">Folders</p><ul>' +
        subject.folders.map((folderName, index) =>
          '<li><a class="folder-link" href="#folder-' + index +
          '" data-folder-link="' + index + '"><span>' +
          escapeHtml(folderName) + '</span><span class="folder-count">' +
          documents.filter((item) => item.folder === folderName).length +
          "</span></a></li>").join("") + "</ul></nav>"
      : "<span></span>",
    "<div>",
    '<div class="subject-tools"><label class="filter">' + ICONS.search +
      '<input id="subject-filter" type="search" autocomplete="off" value="' +
      escapeHtml(query) + '" placeholder="Filter documents in ' +
      escapeHtml(subject.name) + '" aria-label="Filter documents in ' +
      escapeHtml(subject.name) + '"></label>' +
      '<div class="view-toggle" role="group" aria-label="Show documents as">' +
      [["grid", "Cards"], ["list", "List"]].map(([view, label]) =>
        '<button type="button" data-view="' + view + '" aria-pressed="' +
        (documentView() === view) + '" title="' + label + '" aria-label="' +
        label + '">' + ICONS[view] + "</button>").join("") + "</div></div>",
    '<div id="folder-sections">' + renderFolderSections(subject, query) + "</div>",
    "</div></div></div>",
  ].join("");

  const sections = app.querySelector("#folder-sections");
  app.querySelector("#subject-filter").addEventListener("input", (event) => {
    sections.innerHTML = renderFolderSections(subject, event.target.value);
    observeFolders();
  });
  observeFolders();
}

let folderObserver = null;

// Highlights the folder being read in the side list.
function observeFolders() {
  folderObserver?.disconnect();
  const links = new Map(
    [...app.querySelectorAll("[data-folder-link]")].map((link) =>
      ["folder-" + link.dataset.folderLink, link]),
  );
  links.forEach((link) => link.classList.remove("is-active"));
  if (!links.size || !("IntersectionObserver" in window)) return;
  const visible = new Set();
  folderObserver = new IntersectionObserver((entries) => {
    entries.forEach((entry) => {
      if (entry.isIntersecting) visible.add(entry.target.id);
      else visible.delete(entry.target.id);
    });
    const first = [...app.querySelectorAll(".folder-section")]
      .find((section) => visible.has(section.id));
    links.forEach((link, id) => {
      link.classList.toggle("is-active", Boolean(first) && id === first.id);
    });
  }, { rootMargin: "-80px 0px -55% 0px" });
  app.querySelectorAll(".folder-section").forEach((section) => {
    folderObserver.observe(section);
  });
}

// ---------- Routing ----------

function currentSubject() {
  const name = new URLSearchParams(window.location.search).get("subject");
  return name ? findSubject(name) : null;
}

// ---------- Reader page ----------

function renderReaderPage(item) {
  const subject = findSubject(item.subject);
  const folderIndex = subject ? subject.folders.indexOf(item.folder) : -1;
  const backUrl = subject
    ? subjectUrl(subject, folderIndex >= 0 ? folderIndex : undefined)
    : "/";
  const read = Library.isRead(item.id);
  document.title = item.title + " — CS Core Portal";
  app.innerHTML = [
    '<div class="reader" data-doc-id="' + escapeHtml(item.id) + '"' +
      documentState(item) + ' style="--hue:' +
      (subject ? subjectHue(subject) : 232) + '">',
    '<div class="reader-bar"><div class="reader-bar-inner">',
    '<a class="btn btn-ghost btn-icon" href="' + escapeHtml(backUrl) +
      '" data-nav aria-label="Back to ' + escapeHtml(item.subject) +
      '" title="Back">' + ICONS.back + "</a>",
    '<div class="reader-title"><h1 id="reader-title" tabindex="-1">' +
      escapeHtml(item.title) + "</h1><p>" + escapeHtml(item.subject) + " / " +
      escapeHtml(item.folder) +
      '<span class="doc-flag doc-flag-offline">Offline</span></p></div>',
    '<div class="reader-tools">',
    '<div class="reader-group"><button class="btn btn-ghost btn-icon" type="button" data-reader-zoom="-1" aria-label="Zoom out" title="Zoom out" disabled>' +
      ICONS.minus + '</button><span class="reader-zoom" data-reader-zoom-label aria-live="polite">100%</span>' +
      '<button class="btn btn-ghost btn-icon" type="button" data-reader-zoom="1" aria-label="Zoom in" title="Zoom in" disabled>' +
      ICONS.plus + "</button></div>",
    '<label class="reader-group reader-pages"><span class="visually-hidden">Page</span>' +
      '<input type="number" inputmode="numeric" min="1" value="1" data-reader-page disabled>' +
      '<span aria-hidden="true">/</span><span data-reader-total>–</span></label>',
    '<button class="btn reader-read" type="button" data-read-toggle aria-pressed="' +
      read + '">' + ICONS.check + '<span data-read-label>' +
      (read ? "Read" : "Mark as read") + "</span></button>",
    renderSaveButton(item),
    '<a class="btn btn-icon hide-sm" href="' + escapeHtml(item.pdfUrl) +
      '" download="' + escapeHtml(item.fileName) + '" aria-label="Download" title="Download">' +
      ICONS.download + "</a>",
    "</div></div>",
    '<div class="reader-progress" data-reader-progress aria-hidden="true"><i></i></div></div>',
    '<div class="reader-stage" data-reader-stage aria-busy="true">' +
      '<div class="reader-page reader-loading"><span>Opening document…</span></div></div>',
    "</div>",
  ].join("");

  const saved = Library.progress(item.id);
  const asked = /^#page=(\d+)$/.exec(window.location.hash);
  openReader(item, app.querySelector(".reader"), {
    startPage: asked ? Number(asked[1]) : saved?.page || 1,
    onPage(page, pages) {
      Library.setProgress(item.id, page, pages);
      // Reaching the last page counts as having read the document.
      if (page === pages && !Library.isRead(item.id)) Library.setRead(item.id, true);
    },
    onError(error) {
      console.error("Could not open the document:", error);
      const stage = app.querySelector("[data-reader-stage]");
      if (!stage) return;
      stage.removeAttribute("aria-busy");
      stage.innerHTML = '<section class="state-card"><h2 class="state-title">This document could not be opened</h2>' +
        '<p class="state-message">' + (navigator.onLine === false
          ? "You are offline and this document has not been saved to this device."
          : "The file may have been removed, or the library is still starting up.") +
        '</p><p class="state-message"><a class="btn btn-primary" href="' +
        escapeHtml(item.pdfUrl) + '" target="_blank" rel="noopener noreferrer">Open in a new tab ' +
        ICONS.open + "</a></p></section>";
    },
  });
}

// Shows the saved / read / offline state on every row for one document
// without redrawing the page.
function updateDocumentStates() {
  document.querySelectorAll("[data-doc-id]").forEach((element) => {
    const item = findDocument(element.dataset.docId);
    if (!item) return;
    element.toggleAttribute("data-saved", Library.isSaved(item.id));
    element.toggleAttribute("data-read", Library.isRead(item.id));
    element.toggleAttribute("data-offline", OfflineShelf.has(item));
  });
  document.querySelectorAll("[data-save-doc]").forEach((button) => {
    const saved = Library.isSaved(button.dataset.saveDoc);
    button.setAttribute("aria-pressed", String(saved));
    button.title = saved ? "Remove from saved" : "Save";
  });
  document.querySelectorAll("[data-read-toggle]").forEach((button) => {
    const id = button.closest("[data-doc-id]")?.dataset.docId;
    const read = Boolean(id) && Library.isRead(id);
    button.setAttribute("aria-pressed", String(read));
    button.querySelector("[data-read-label]").textContent = read ? "Read" : "Mark as read";
  });
  const savedSection = document.querySelector("#saved-section");
  if (savedSection) {
    // Rebuild only when the list itself changed, so focus stays put.
    const shown = [...savedSection.querySelectorAll("[data-saved-list] [data-doc-id]")]
      .map((row) => row.dataset.docId).join("|");
    if (shown !== Library.savedIds().filter(findDocument).join("|")) {
      savedSection.innerHTML = renderShelf();
    }
  }
}

let toastTimer = 0;

function showToast(message) {
  let toast = document.querySelector(".toast");
  if (!toast) {
    toast = document.createElement("div");
    toast.className = "toast";
    toast.setAttribute("role", "status");
    document.body.append(toast);
  }
  toast.textContent = message;
  toast.classList.add("is-visible");
  window.clearTimeout(toastTimer);
  toastTimer = window.setTimeout(() => toast.classList.remove("is-visible"), 3200);
}

async function toggleSaved(id) {
  const item = findDocument(id);
  if (!item) return;
  const saved = Library.setSaved(id);
  if (!saved) {
    await OfflineShelf.drop(item);
    updateDocumentStates();
    showToast("Removed from saved");
    return;
  }
  if (!OfflineShelf.canKeep(item)) {
    showToast("Saved");
    return;
  }
  showToast("Saved. Downloading for offline reading…");
  try {
    await OfflineShelf.keep(item);
    // The reader may have removed it again while it was downloading.
    if (!Library.isSaved(id)) await OfflineShelf.drop(item);
    updateDocumentStates();
    if (Library.isSaved(id)) showToast("Saved and ready to read offline");
  } catch (error) {
    showToast("Saved, but the offline copy could not be downloaded");
  }
}

function renderFooterSubjects() {
  const list = document.querySelector("[data-footer-subjects]");
  if (!list) return;
  list.innerHTML = catalog.subjects.slice(0, 6).map((subject) =>
    '<li><a href="' + escapeHtml(subjectUrl(subject)) + '" data-nav>' +
    escapeHtml(subject.name) + "</a></li>").join("");
}

// The address the page on screen was drawn for, without its fragment.
let renderedRoute = "";

// Follows a URL fragment: "#page=3" turns the open document to that page,
// anything else scrolls to the element with that id. A fragment is free
// text, so it is looked up by id and never used as a selector.
function followHash(hash) {
  const page = /^#page=(\d+)$/.exec(hash);
  if (page) {
    readerGoToPage(Number(page[1]));
    return;
  }
  let target = null;
  try {
    target = document.getElementById(decodeURIComponent(hash.slice(1)));
  } catch {
    // Not valid percent-encoding, so there is nothing to scroll to.
  }
  target?.scrollIntoView({ block: "start" });
}

function renderRoute({ query = "" } = {}) {
  closeReader();
  renderedRoute = window.location.pathname + window.location.search;
  renderFooterSubjects();
  const parameters = new URLSearchParams(window.location.search);
  const requested = parameters.get("subject");
  const requestedDocument = parameters.get("doc");
  const item = requestedDocument ? findDocument(requestedDocument) : null;
  const subject = currentSubject();
  if (item && canRead(item)) {
    renderReaderPage(item);
  } else if (requestedDocument) {
    document.title = "Document not found — CS Core Portal";
    app.innerHTML = [
      '<div class="page"><section class="state-card">',
      '<h1 class="state-title" tabindex="-1">Document not found</h1>',
      '<p class="state-message">This document is not in the library. It may have been moved or removed.</p>',
      '<p class="state-message"><a class="btn btn-primary" href="/" data-nav>Back to the library</a></p>',
      "</section></div>",
    ].join("");
  } else if (subject) {
    renderSubject(subject, query);
  } else if (requested) {
    document.title = "Subject not found — CS Core Portal";
    app.innerHTML = [
      '<div class="page"><section class="state-card">',
      '<h1 class="state-title" tabindex="-1">Subject not found</h1>',
      '<p class="state-message">“' + escapeHtml(requested) +
        "” is not in the library. It may have been renamed or removed.</p>",
      '<p class="state-message"><a class="btn btn-primary" href="/" data-nav>Back to the library</a></p>',
      "</section></div>",
    ].join("");
  } else {
    renderHome();
  }
  setShortcutLabels();
}

function navigate(url) {
  const target = new URL(url, window.location.href);
  const samePage = target.pathname === window.location.pathname &&
    target.search === window.location.search;
  if (!samePage || target.hash !== window.location.hash) {
    window.history.pushState(null, "", target);
  }
  if (!samePage) {
    renderRoute();
    window.scrollTo({ top: 0, behavior: "instant" });
  }
  if (target.hash) {
    followHash(target.hash);
  } else if (samePage) {
    // A link to the page already on screen goes back to its top.
    window.scrollTo({ top: 0 });
  } else {
    // Tell keyboard and screen-reader users the page changed.
    app.querySelector("h1")?.focus({ preventScroll: true });
  }
}

// Re-renders around the reader: same page and the same filter text.
function refreshPortal() {
  if (activeReader && findDocument(app.querySelector(".reader")?.dataset.docId)) {
    updateDocumentStates();
    return;
  }
  const filter = document.querySelector("#subject-filter");
  const wasTyping = document.activeElement === filter;
  renderRoute({ query: filter?.value || "" });
  if (wasTyping) document.querySelector("#subject-filter")?.focus();
}

// ---------- Command palette ----------

let palette = null;
let paletteItems = [];
let paletteIndex = 0;

// Words inside documents are looked up on the server while the reader
// types. `inside` holds the search for the text now in the box.
const INSIDE_MIN_QUERY_LENGTH = 3;
const INSIDE_MAX_QUERY_LENGTH = 80;
const INSIDE_DELAY_MS = 250;
const INSIDE_TIMEOUT_MS = 12000;
const INSIDE_CACHE_LIMIT = 40;
const insideCache = new Map();
let inside = { query: "", pending: false, results: [] };
let insideTimer = 0;
let insideRequest = null;

function cancelInsideSearch() {
  window.clearTimeout(insideTimer);
  insideRequest?.abort();
  insideRequest = null;
}

async function fetchInsideResults(query) {
  const request = new AbortController();
  insideRequest = request;
  const timeout = window.setTimeout(() => request.abort(), INSIDE_TIMEOUT_MS);
  try {
    const response = await fetch("/api/search?q=" + encodeURIComponent(query), {
      headers: { Accept: "application/json" },
      signal: request.signal,
    });
    if (!response.ok) return null;
    const payload = await response.json();
    return Array.isArray(payload.results) ? payload.results : null;
  } catch {
    // Offline, a sleeping server, or a newer search took over.
    return null;
  } finally {
    window.clearTimeout(timeout);
  }
}

// Starts looking for the words inside the documents. The palette is drawn
// again when the answer arrives; a search that fails just shows nothing,
// because the other groups never need the server.
function searchInside(rawQuery) {
  cancelInsideSearch();
  const query = rawQuery.trim().replace(/\s+/g, " ");
  const search = { query, pending: false, results: [] };
  inside = search;
  if (catalogSource !== "live" || query.length < INSIDE_MIN_QUERY_LENGTH ||
      query.length > INSIDE_MAX_QUERY_LENGTH) {
    return;
  }
  const key = query.toLowerCase();
  if (insideCache.has(key)) {
    search.results = insideCache.get(key);
    return;
  }
  search.pending = true;
  insideTimer = window.setTimeout(async () => {
    const results = await fetchInsideResults(query);
    if (results) {
      if (insideCache.size >= INSIDE_CACHE_LIMIT) {
        insideCache.delete(insideCache.keys().next().value);
      }
      insideCache.set(key, results);
    }
    // The reader has typed something else since.
    if (inside !== search) return;
    search.pending = false;
    search.results = results || [];
    if (palette?.open) renderPaletteResults();
  }, INSIDE_DELAY_MS);
}

// The matches inside documents that are still in the library.
function insideItems() {
  const items = [];
  inside.results.forEach((result) => {
    const item = result && findDocument(result.id);
    const subject = item && findSubject(item.subject);
    const page = Math.floor(Number(result?.page));
    if (!subject || !(page >= 1)) return;
    items.push({
      type: "inside",
      subject,
      document: item,
      page,
      pages: Math.max(1, Math.floor(Number(result.pages)) || 1),
      snippet: typeof result.snippet === "string" ? result.snippet : "",
    });
  });
  return items;
}

// A piece of page text as HTML, with the words searched for marked.
function markWords(snippet, query) {
  const words = [...new Set(query.toLowerCase().split(/\s+/))]
    .filter((word) => word.length >= 2)
    .sort((first, second) => second.length - first.length)
    .map((word) => word.replace(/[.*+?^${}()|[\]\\]/g, "\\$&"));
  if (!words.length) return escapeHtml(snippet);
  let pattern;
  try {
    pattern = new RegExp(words.join("|"), "giu");
  } catch {
    return escapeHtml(snippet);
  }
  let html = "";
  let end = 0;
  for (const match of snippet.matchAll(pattern)) {
    html += escapeHtml(snippet.slice(end, match.index)) + "<mark>" +
      escapeHtml(match[0]) + "</mark>";
    end = match.index + match[0].length;
  }
  return html + escapeHtml(snippet.slice(end));
}

function searchCatalog(query) {
  const results = [];
  catalog.subjects.forEach((subject) => {
    if (matchesSearch(query, [subject.name, subject.code, subject.description])) {
      results.push({ type: "subject", subject });
    }
  });
  if (!normalizeSearchText(query)) return results;

  catalog.subjects.forEach((subject) => {
    subject.folders.forEach((folderName, folderIndex) => {
      if (matchesSearch(query, [folderName])) {
        results.push({ type: "folder", subject, folderName, folderIndex });
      }
    });
  });
  catalog.materials.forEach((document) => {
    const subject = findSubject(document.subject);
    if (subject && matchesSearch(query, [
      document.title,
      document.fileName,
      document.description,
      document.folder,
      subject.name,
      subject.code,
    ])) {
      results.push({ type: "document", subject, document });
    }
  });
  return results;
}

function renderPaletteItem(item, index) {
  let visual = subjectTile(item.subject);
  let title = item.subject.name;
  let detail = item.subject.code + " · " +
    plural(item.subject.folders.length, "folder");
  if (item.type === "folder") {
    visual = '<span class="folder-tile" aria-hidden="true">' + ICONS.folder + "</span>";
    title = item.folderName;
    detail = "Folder in " + item.subject.name;
  } else if (item.type === "document" || item.type === "inside") {
    visual = coverUrl(item.document)
      ? '<span class="doc-thumb" aria-hidden="true">' +
        renderCoverPicture(item.document) + "</span>"
      : '<span class="doc-icon" aria-hidden="true">PDF</span>';
    title = item.document.title;
    detail = item.subject.name + " / " + item.document.folder + " · " +
      formatSize(item.document.fileSize);
  }
  let snippet = "";
  if (item.type === "inside") {
    detail = "Page " + item.page +
      (item.pages > 1 ? " and " + plural(item.pages - 1, "more page") : "") +
      " · " + item.subject.name;
    snippet = '<small class="palette-snippet">' +
      markWords(item.snippet, inside.query) + "</small>";
  }
  return '<button class="palette-item" type="button" role="option" id="palette-item-' +
    index + '" data-palette-index="' + index + '" aria-selected="' +
    (index === paletteIndex) + '" tabindex="-1">' + visual +
    "<span><strong>" + escapeHtml(title) + "</strong><small>" +
    escapeHtml(detail) + "</small>" + snippet + "</span>" + ICONS.enter + "</button>";
}

function renderPaletteResults() {
  const input = palette.querySelector("input");
  const list = palette.querySelector(".palette-results");
  const query = input.value;
  // Matches inside documents arrive later, so they are listed last and
  // never move the rows already on screen.
  const groups = [
    ["subject", "Subjects"],
    ["folder", "Folders"],
    ["document", "Documents"],
    ["inside", "Inside documents"],
  ];
  const all = searchCatalog(query).concat(insideItems());
  // Keep each group short so every kind of match stays visible.
  paletteItems = groups.flatMap(([type]) =>
    all.filter((item) => item.type === type).slice(0, PALETTE_RESULT_LIMIT));
  paletteIndex = Math.min(paletteIndex, Math.max(0, paletteItems.length - 1));

  if (!paletteItems.length && !inside.pending) {
    list.innerHTML = '<p class="palette-empty">No matches for “' +
      escapeHtml(query) + "”. Try a subject, a title, or a word from inside a document.</p>";
    input.removeAttribute("aria-activedescendant");
    return;
  }
  list.innerHTML = groups.map(([type, label]) => {
    let rows = paletteItems
      .map((item, index) => (item.type === type ? renderPaletteItem(item, index) : ""))
      .join("");
    if (type === "inside" && inside.pending) {
      rows = '<p class="palette-pending" role="status"><i aria-hidden="true"></i>Looking inside the documents…</p>';
    }
    return rows ? '<p class="palette-group">' + label + "</p>" + rows : "";
  }).join("") + (query.trim() && query.trim().length < INSIDE_MIN_QUERY_LENGTH &&
      catalogSource === "live"
    ? '<p class="palette-hint">Type ' + INSIDE_MIN_QUERY_LENGTH +
      " or more letters to search the words inside documents too.</p>"
    : "");
  if (paletteItems.length) {
    input.setAttribute("aria-activedescendant", "palette-item-" + paletteIndex);
    list.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
  } else {
    input.removeAttribute("aria-activedescendant");
  }
}

function choosePaletteItem(item) {
  if (!item) return;
  palette.close();
  if (item.type === "document" || item.type === "inside") {
    // A match inside a document opens it at the page with the words.
    const page = item.type === "inside" ? "#page=" + item.page : "";
    if (canRead(item.document)) {
      navigate(readerUrl(item.document) + page);
    } else {
      window.open(item.document.pdfUrl + page, "_blank", "noopener,noreferrer");
    }
  } else {
    navigate(subjectUrl(item.subject, item.folderIndex));
  }
}

function buildPalette() {
  palette = document.createElement("dialog");
  palette.className = "palette";
  palette.setAttribute("aria-label", "Search the library");
  palette.innerHTML = [
    '<label class="palette-input">' + ICONS.search,
    '<input type="search" autocomplete="off" spellcheck="false" role="combobox"',
    ' aria-expanded="true" aria-controls="palette-results" aria-autocomplete="list"',
    ' aria-label="Search the library">',
    '<button class="kbd palette-close" type="button" data-close-palette aria-label="Close search">Esc</button></label>',
    '<div class="palette-results" id="palette-results" role="listbox" aria-label="Search results"></div>',
    '<div class="palette-foot" aria-hidden="true"><span><kbd class="kbd">↑</kbd><kbd class="kbd">↓</kbd> to move</span>',
    '<span><kbd class="kbd">↵</kbd> to open</span><span><kbd class="kbd">Esc</kbd> to close</span></div>',
  ].join("");
  document.body.append(palette);

  const input = palette.querySelector("input");
  input.addEventListener("input", () => {
    paletteIndex = 0;
    searchInside(input.value);
    renderPaletteResults();
  });
  palette.addEventListener("close", () => {
    // The event arrives a moment later; the search may be open again by then.
    if (palette.open) return;
    cancelInsideSearch();
    if (palette.contains(document.activeElement)) document.activeElement.blur();
  });
  input.addEventListener("keydown", (event) => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      if (!paletteItems.length) return;
      const step = event.key === "ArrowDown" ? 1 : -1;
      paletteIndex = (paletteIndex + step + paletteItems.length) % paletteItems.length;
      renderPaletteResults();
    } else if (event.key === "Enter") {
      event.preventDefault();
      choosePaletteItem(paletteItems[paletteIndex]);
    } else if (event.key === "Escape") {
      // One press closes; some browsers would only empty the box first.
      event.preventDefault();
      palette.close();
    }
  });
  palette.addEventListener("click", (event) => {
    // A click on the dialog element itself is a click on the backdrop.
    if (event.target === palette || event.target.closest("[data-close-palette]")) {
      palette.close();
      return;
    }
    const row = event.target.closest("[data-palette-index]");
    if (row) choosePaletteItem(paletteItems[Number(row.dataset.paletteIndex)]);
  });
  palette.addEventListener("pointermove", (event) => {
    const row = event.target.closest("[data-palette-index]");
    if (!row || Number(row.dataset.paletteIndex) === paletteIndex) return;
    palette.querySelector('[aria-selected="true"]')?.setAttribute("aria-selected", "false");
    paletteIndex = Number(row.dataset.paletteIndex);
    row.setAttribute("aria-selected", "true");
    input.setAttribute("aria-activedescendant", row.id);
  });
}

function openPalette() {
  if (!catalog) return;
  if (!palette) buildPalette();
  if (palette.open) return;
  const input = palette.querySelector("input");
  input.value = "";
  // The longer wording does not fit the box on a phone.
  input.placeholder = window.matchMedia("(max-width: 640px)").matches
    ? "Search the library"
    : "Search titles and words inside documents";
  paletteIndex = 0;
  searchInside("");
  renderPaletteResults();
  palette.showModal();
  input.focus();
}

function setShortcutLabels() {
  const isApple = /Mac|iPhone|iPad/.test(navigator.platform);
  document.querySelectorAll("[data-shortcut-key]").forEach((element) => {
    element.textContent = isApple ? "⌘" : "Ctrl";
  });
}

function bindPortalEvents() {
  document.addEventListener("click", (event) => {
    if (!(event.target instanceof Element)) return;
    if (event.target.closest("[data-open-search]")) {
      openPalette();
      return;
    }
    const saveButton = event.target.closest("[data-save-doc]");
    if (saveButton) {
      toggleSaved(saveButton.dataset.saveDoc);
      return;
    }
    const readButton = event.target.closest("[data-read-toggle]");
    if (readButton) {
      const id = readButton.closest("[data-doc-id]")?.dataset.docId;
      if (id) Library.setRead(id);
      return;
    }
    const zoomButton = event.target.closest("[data-reader-zoom]");
    if (zoomButton) {
      readerZoomStep(Number(zoomButton.dataset.readerZoom));
      return;
    }
    if (event.target.closest("[data-install-app]")) {
      installPrompt?.prompt();
      return;
    }
    const viewButton = event.target.closest("[data-view]");
    if (viewButton) {
      setDocumentView(viewButton.dataset.view);
      refreshPortal();
      document.querySelector('[data-view="' + documentView() + '"]')?.focus();
      return;
    }
    if (event.target.closest("[data-retry-catalog]")) {
      catalogSource = "saved";
      refreshPortal();
      retryLiveCatalog(0);
      return;
    }
    const link = event.target.closest("a[data-nav], a[data-folder-link]");
    // Leave new-tab and modified clicks to the browser.
    if (!link || event.defaultPrevented || event.button !== 0 ||
        event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) {
      return;
    }
    event.preventDefault();
    navigate(link.href);
  });

  document.addEventListener("keydown", (event) => {
    // Just after the search closes, focus can still sit on its hidden box.
    const typing = event.target instanceof Element &&
      event.target.closest("input, textarea, select, [contenteditable]") &&
      !event.target.closest("dialog:not([open])");
    const paletteKey = (event.key === "k" || event.key === "K") &&
      (event.metaKey || event.ctrlKey);
    if (paletteKey || (event.key === "/" && !typing)) {
      event.preventDefault();
      openPalette();
    }
  });

  document.addEventListener("change", (event) => {
    if (event.target instanceof Element && event.target.matches("[data-reader-page]")) {
      readerGoToPage(Number(event.target.value));
      event.target.blur();
    }
  });

  document.addEventListener("library-change", updateDocumentStates);

  // A picture that will not load gives way to the drawn cover.
  document.addEventListener("error", (event) => {
    const image = event.target;
    if (!(image instanceof HTMLImageElement) || !image.dataset.coverFor) return;
    const item = findDocument(image.dataset.coverFor);
    if (item) image.outerHTML = renderGeneratedCover(item, findSubject(item.subject));
    else image.remove();
  }, true);

  // A landscape first page, such as a lecture slide, is shown whole
  // instead of being cropped to fit an upright frame.
  document.addEventListener("load", (event) => {
    const image = event.target;
    if (image instanceof HTMLImageElement && image.dataset.coverFor &&
        image.naturalWidth > image.naturalHeight) {
      image.dataset.wide = "";
    }
  }, true);

  // Back online: fetch the live library again straight away.
  window.addEventListener("online", () => {
    if (catalogSource !== "live") retryLiveCatalog(0, 0);
  });

  window.addEventListener("popstate", () => {
    // Back or forward between two places on one page needs no redraw.
    if (window.location.pathname + window.location.search !== renderedRoute) {
      renderRoute();
    }
    if (window.location.hash) followHash(window.location.hash);
  });
}

// ---------- Loading ----------

async function fetchCatalog(url, timeoutMs) {
  const response = await fetch(url, { signal: AbortSignal.timeout(timeoutMs) });
  if (!response.ok) {
    throw new Error(`Catalog request failed (${response.status})`);
  }
  const data = await response.json();
  if (!Array.isArray(data.subjects) || !data.subjects.length ||
      !Array.isArray(data.materials)) {
    throw new Error("The catalog does not contain any subjects.");
  }
  return data;
}

// Students see only folders that hold a document. The content manager loads
// its own catalog, so teachers still see the empty ones and can fill them.
function withoutEmptyFolders(data) {
  const filled = new Set(data.materials.map((item) =>
    JSON.stringify([item.subject, item.folder])));
  return {
    ...data,
    subjects: data.subjects.map((subject) => ({
      ...subject,
      folders: subject.folders.filter((name) =>
        filled.has(JSON.stringify([subject.name, name]))),
    })),
  };
}

// A fresh live catalog: remember it for offline visits and drop shelf
// entries for documents that no longer exist.
function acceptLiveCatalog(data) {
  catalog = withoutEmptyFolders(data);
  catalogSource = "live";
  // Answers found in the library as it was may no longer be right.
  insideCache.clear();
  CatalogCopy.store(data);
  SavedCovers.prune(data.materials);
  Library.prune(data.materials.map((item) => item.id));
}

function retryLiveCatalog(attempt, delay) {
  if (attempt >= LIVE_CATALOG_RETRY_DELAYS_MS.length) {
    catalogSource = "offline";
    refreshPortal();
    return;
  }
  window.setTimeout(async () => {
    try {
      // A sleeping server can take about a minute to answer its first request.
      if (catalogSource === "live") return;
      acceptLiveCatalog(await fetchCatalog("/api/catalog", 60000));
      refreshPortal();
    } catch {
      retryLiveCatalog(attempt + 1);
    }
  }, delay ?? LIVE_CATALOG_RETRY_DELAYS_MS[attempt]);
}

async function loadCatalog() {
  app.innerHTML = '<div class="page" aria-busy="true"><div class="skeleton-hero" aria-hidden="true"><div><i></i><i></i><i></i><i></i></div><b></b></div>' +
    '<div class="skeleton-grid" aria-label="Loading the study library">' +
    '<div class="skeleton"></div>'.repeat(3) + "</div></div>";

  try {
    await OfflineShelf.load();
    try {
      acceptLiveCatalog(await fetchCatalog("/api/catalog", LIVE_CATALOG_TIMEOUT_MS));
    } catch {
      // The server may be waking up, the reader may be offline, or this is
      // a static-only deployment. Show the last library this browser saw,
      // or the bundled copy, and keep trying for the live one.
      catalog = withoutEmptyFolders(await CatalogCopy.read() ||
        await fetchCatalog("/catalog.json", LIVE_CATALOG_TIMEOUT_MS));
      catalogSource = "saved";
      retryLiveCatalog(0);
    }
    bindPortalEvents();
    renderRoute();
    if (window.location.hash) followHash(window.location.hash);
  } catch (error) {
    app.innerHTML = [
      '<div class="page"><section class="state-card">',
      '<h1 class="state-title">The study library is unavailable</h1>',
      '<p class="state-message">The catalog could not be loaded. Please try again in a minute.</p>',
      "</section></div>",
    ].join("");
    console.error("Could not load the catalog:", error);
  }
}

// ---------- Teacher sign-in ----------

function renderLogin() {
  app.innerHTML = `
    <div class="login-wrap">
      <div class="login-shell">
      <aside class="login-art" aria-hidden="true" style="--hue:232">
        <div class="login-art-glow"></div>
        <p class="login-art-title">Your course library, always in order.</p>
        <ul class="login-art-list">
          <li>Organise by subject and folder</li>
          <li>Upload PDFs up to 25 MiB</li>
          <li>Replace or move a document any time</li>
        </ul>
        <div class="login-art-stack">
          <div class="float-card float-file"><span class="doc-icon">PDF</span><span><strong>Lecture 4</strong><small>Uploaded</small></span><span class="float-check"><svg class="icon" viewBox="0 0 24 24"><path d="m5 12.5 4.5 4.5L19 7.5"/></svg></span></div>
          <div class="float-card float-art">${subjectArt({ name: "network" }, 232)}</div>
        </div>
      </aside>
      <section class="login-card" aria-labelledby="auth-title">
        <span class="brand-mark" aria-hidden="true">CS</span>
        <h1 id="auth-title">Teacher sign in</h1>
        <p class="login-copy" id="auth-copy">
          Sign in to manage subjects, folders and study documents.
        </p>
        <form class="login-form" id="login-form">
          <div class="form-field">
            <label for="teacher-username">Username</label>
            <input id="teacher-username" name="username" type="text"
              autocomplete="username" autocapitalize="none" required />
          </div>
          <div class="form-field">
            <label for="teacher-password">Password</label>
            <input id="teacher-password" name="password" type="password"
              autocomplete="current-password" required />
          </div>
          <button class="login-submit" type="submit">Sign in</button>
        </form>
        <form class="login-form" id="register-form" hidden>
          <div class="form-field">
            <label for="teacher-name">Your name</label>
            <input id="teacher-name" name="name" type="text"
              autocomplete="name" minlength="2" maxlength="80" required />
          </div>
          <div class="form-field">
            <label for="new-teacher-username">Choose a username</label>
            <input id="new-teacher-username" name="username" type="text"
              autocomplete="username" autocapitalize="none" minlength="3" maxlength="32"
              pattern="[A-Za-z0-9][A-Za-z0-9._\\-]{2,31}"
              title="Use 3–32 letters, numbers, dots, underscores, or hyphens."
              required />
          </div>
          <div class="form-field">
            <label for="new-teacher-password">Create password (10 characters or more)</label>
            <input id="new-teacher-password" name="password" type="password"
              autocomplete="new-password" minlength="10" maxlength="256"
              required />
          </div>
          <div class="form-field">
            <label for="confirm-teacher-password">Confirm password</label>
            <input id="confirm-teacher-password" name="confirmPassword"
              type="password" autocomplete="new-password" minlength="10"
              maxlength="256" required />
          </div>
          <div class="form-field">
            <label for="teacher-invite-code">Teacher invite code</label>
            <input id="teacher-invite-code" name="inviteCode" type="password"
              autocomplete="off" required />
          </div>
          <button class="login-submit" type="submit">Create account</button>
        </form>
        <div class="login-notice" id="login-notice" role="alert"></div>
        <div class="login-links">
          <button class="login-mode-toggle" id="auth-mode-toggle" type="button" hidden>
            New teacher? Create an account
          </button>
          <a class="login-back" href="/">← Back to the library</a>
        </div>
      </section>
      </div>
    </div>
  `;

  const loginForm = document.querySelector("#login-form");
  const registerForm = document.querySelector("#register-form");
  const title = document.querySelector("#auth-title");
  const copy = document.querySelector("#auth-copy");
  const toggle = document.querySelector("#auth-mode-toggle");
  const notice = document.querySelector("#login-notice");

  toggle.addEventListener("click", () => {
    const registering = registerForm.hidden;
    registerForm.hidden = !registering;
    loginForm.hidden = registering;
    title.textContent = registering
      ? "Create teacher account"
      : "Teacher sign in";
    copy.textContent = registering
      ? "Use the invite code from your administrator to create an account."
      : "Sign in to manage subjects, folders and study documents.";
    toggle.textContent = registering
      ? "Already have an account? Sign in"
      : "New teacher? Create an account";
    notice.classList.remove("visible");
    notice.textContent = "";
  });

  async function submitAuthForm(event, endpoint, getPayload) {
    event.preventDefault();
    const form = event.currentTarget;
    const submit = form.querySelector("button[type=submit]");
    notice.classList.remove("visible");
    submit.disabled = true;
    try {
      let response;
      try {
        response = await fetch(endpoint, {
          method: "POST",
          headers: { "Content-Type": "application/json" },
          body: JSON.stringify(getPayload(new FormData(form))),
        });
      } catch (error) {
        throw new Error(
          "The server could not be reached. Check your connection and try again.",
        );
      }
      let result = null;
      try {
        result = await response.json();
      } catch (error) {
        // A proxy error page is not JSON; the status decides what to say.
      }
      if (!response.ok || !result) {
        throw new Error(
          result?.error ||
            "The sign-in service is not responding. Try again in a minute.",
        );
      }
      window.location.replace("/admin/");
    } catch (error) {
      notice.textContent = error.message;
      notice.classList.add("visible");
      submit.disabled = false;
    }
  }

  loginForm.addEventListener("submit", (event) => {
    submitAuthForm(event, "/api/session", (formData) => ({
      username: formData.get("username"),
      password: formData.get("password"),
    }));
  });
  registerForm.addEventListener("submit", (event) => {
    submitAuthForm(event, "/api/teachers", (formData) => ({
      name: formData.get("name"),
      username: formData.get("username"),
      password: formData.get("password"),
      confirmPassword: formData.get("confirmPassword"),
      inviteCode: formData.get("inviteCode"),
    }));
  });

  fetch("/api/session")
    .then((response) => response.json())
    .then((session) => {
      if (session.authenticated) window.location.replace("/admin/");
      toggle.hidden = !session.registrationEnabled;
    })
    .catch(() => {});
}

// ---------- Install and offline ----------

let installPrompt = null;

window.addEventListener("beforeinstallprompt", (event) => {
  event.preventDefault();
  installPrompt = event;
  document.querySelectorAll("[data-install-app]").forEach((button) => {
    button.hidden = false;
  });
});

window.addEventListener("appinstalled", () => {
  installPrompt = null;
  document.querySelectorAll("[data-install-app]").forEach((button) => {
    button.hidden = true;
  });
});

if ("serviceWorker" in navigator) {
  navigator.serviceWorker.register("/sw.js").catch((error) => {
    console.warn("Offline support is unavailable:", error);
  });
}

if (isLoginPage) {
  renderLogin();
} else {
  loadCatalog();
}
