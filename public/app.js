const app = document.querySelector("#app");
const isLoginPage = window.location.pathname.startsWith("/login");
let catalog = null;
// "live" from the server, "saved" while the bundled copy stands in and the
// live library is still being retried, "offline" once retries are spent.
let catalogSource = "live";
const LIVE_CATALOG_TIMEOUT_MS = 8000;
const LIVE_CATALOG_RETRY_DELAYS_MS = [8000, 12000, 20000, 30000, 30000, 30000];
const RECENT_DOCUMENT_COUNT = 5;
const PALETTE_RESULT_LIMIT = 8;

const ICONS = {
  search: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.6-3.6"/></svg>',
  arrow: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M5 12h14M13 6l6 6-6 6"/></svg>',
  open: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M14 5h5v5M19 5l-8 8M11 6H6a1 1 0 0 0-1 1v11a1 1 0 0 0 1 1h11a1 1 0 0 0 1-1v-5"/></svg>',
  download: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 4v11M7 11l5 5 5-5M5 20h14"/></svg>',
  folder: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 7a1 1 0 0 1 1-1h5l2 2h9a1 1 0 0 1 1 1v9a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1z"/></svg>',
  chevron: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m9 6 6 6-6 6"/></svg>',
  enter: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M19 6v6a2 2 0 0 1-2 2H6M10 10l-4 4 4 4"/></svg>',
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

function subjectHue(subject) {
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
    ? '<div class="catalog-notice" role="status"><span>Showing a saved copy of the library while the live library starts up. The latest documents will appear shortly.</span></div>'
    : '<div class="catalog-notice" role="status"><span>The live library could not be reached, so this saved copy may be out of date.</span><button type="button" data-retry-catalog>Try again</button></div>';
}

function renderDocumentRow(document, { showLocation = false } = {}) {
  const added = formatDate(document.createdAt);
  const location = showLocation
    ? "<span>" + escapeHtml(document.subject) + " / " +
      escapeHtml(document.folder) + "</span>"
    : "";
  // Only files this site stores can be offered as a direct download.
  const download = document.pdfUrl.startsWith("/")
    ? '<a class="btn btn-icon" href="' + escapeHtml(document.pdfUrl) +
      '" download="' + escapeHtml(document.fileName) +
      '" aria-label="Download ' + escapeHtml(document.title) +
      '" title="Download">' + ICONS.download + "</a>"
    : "";
  return [
    '<article class="doc-row">',
    '<span class="doc-icon" aria-hidden="true">PDF</span>',
    "<div>",
    '<h3 class="doc-title"><a href="' + escapeHtml(document.pdfUrl) +
      '" target="_blank" rel="noopener noreferrer">' +
      escapeHtml(document.title) + "</a></h3>",
    document.description
      ? '<p class="doc-desc">' + escapeHtml(document.description) + "</p>"
      : "",
    '<p class="doc-meta">' + location +
      "<span>" + escapeHtml(document.fileName) + "</span>" +
      "<span>" + formatSize(document.fileSize) + "</span>" +
      (added ? "<span>Added " + escapeHtml(added) + "</span>" : "") + "</p>",
    "</div>",
    '<div class="doc-actions">' + download +
      '<a class="btn" href="' + escapeHtml(document.pdfUrl) +
      '" target="_blank" rel="noopener noreferrer" tabindex="-1" aria-hidden="true">Open ' +
      ICONS.open + "</a></div>",
    "</article>",
  ].join("");
}

function renderSubjectCard(subject) {
  const documentCount = subjectDocuments(subject.name).length;
  return [
    '<a class="subject-card" href="' + escapeHtml(subjectUrl(subject)) +
      '" data-nav data-spot data-tilt data-reveal style="--hue:' +
      subjectHue(subject) + '">',
    '<span class="subject-cover">' + subjectArt(subject, subjectHue(subject)) +
      '<span class="subject-code">' + escapeHtml(subject.code) + "</span></span>",
    '<span class="subject-card-top">' + subjectTile(subject) + "</span>",
    '<div class="subject-card-copy"><h3>' + escapeHtml(subject.name) + "</h3>" +
      (subject.description
        ? "<p>" + escapeHtml(subject.description) + "</p>"
        : "") + "</div>",
    '<span class="subject-card-foot"><span>' +
      plural(subject.folders.length, "folder") + " · " +
      plural(documentCount, "document") + "</span>" + ICONS.arrow + "</span>",
    "</a>",
  ].join("");
}

// Decorative cards that float beside the headline on wide screens.
function renderHeroFloats() {
  return [
    '<div class="hero-floats" aria-hidden="true">',
    '<div class="float float-a" style="--depth:22"><div class="float-card float-code">',
    '<p><i class="c1">def</i> <i class="c2">find</i>(notes, topic):</p>',
    '<p class="in"><i class="c1">for</i> page <i class="c1">in</i> notes:</p>',
    '<p class="in2"><i class="c1">if</i> topic <i class="c1">in</i> page:</p>',
    '<p class="in3"><i class="c1">return</i> page<b class="caret"></b></p>',
    "</div></div>",
    '<div class="float float-b" style="--depth:-14"><div class="float-card float-file">',
    '<span class="doc-icon">PDF</span><span><strong>Unit 3 notes</strong><small>Ready to read</small></span>',
    '<span class="float-check"><svg class="icon" viewBox="0 0 24 24"><path d="m5 12.5 4.5 4.500L19 7.5"/></svg></span>',
    "</div></div>",
    '<div class="float float-c" style="--depth:-20;--hue:265"><div class="float-card float-art">' +
      subjectArt({ name: "tree" }, 265) + "</div></div>",
    '<div class="float float-d" style="--depth:16"><div class="float-card float-folder">' +
      ICONS.folder + "<span><strong>Chapter 2</strong><small>6 documents</small></span>" +
      '<span class="float-bars"><i></i><i></i><i></i></span></div></div>',
    "</div>",
  ].join("");
}

function renderSteps() {
  const steps = [
    ["pick", "Pick a subject", "Every course has its own page, colour and artwork so it is easy to spot."],
    ["open", "Open a folder", "Units and chapters keep each topic's documents together."],
    ["read", "Read or download", "Open a PDF in the browser, or save it for when you are offline."],
  ];
  return [
    '<section class="section" aria-labelledby="steps-title">',
    '<div class="section-head"><h2 id="steps-title">How it works</h2><p>3 steps</p></div>',
    '<ol class="steps">',
    steps.map(([art, title, copy], index) =>
      '<li class="step-card" data-spot data-reveal style="--hue:' +
      [232, 268, 168][index] + '"><span class="step-art">' + STEP_ART[art] +
      '</span><span class="step-number">' + (index + 1) + "</span><h3>" +
      title + "</h3><p>" + copy + "</p></li>").join(""),
    "</ol></section>",
  ].join("");
}

function renderTeacherBand() {
  return [
    '<section class="teacher-band" data-reveal aria-labelledby="teacher-band-title">',
    '<div class="teacher-band-glow" aria-hidden="true"></div>',
    '<div><h2 id="teacher-band-title">Teaching one of these courses?</h2>',
    "<p>Sign in to add subjects, organise folders and upload PDFs. Students see new documents straight away.</p></div>",
    '<a class="btn btn-on-accent" href="/login/">Teacher sign in ' + ICONS.arrow + "</a>",
    "</section>",
  ].join("");
}

function searchExamples() {
  const names = [];
  catalog.subjects.forEach((subject) => {
    names.push(subject.name);
    if (subject.folders[0]) names.push(subject.folders[0]);
  });
  return names.filter((name) => name.length <= 28).slice(0, 8);
}

function renderHome() {
  const folderCount = catalog.subjects.reduce(
    (total, subject) => total + subject.folders.length,
    0,
  );
  const recent = [...catalog.materials]
    .sort((a, b) => String(b.createdAt).localeCompare(String(a.createdAt)))
    .slice(0, RECENT_DOCUMENT_COUNT);

  document.title = "CS Core Portal — Computer science study library";
  app.innerHTML = [
    '<div class="page">',
    renderCatalogNotice(),
    '<section class="hero" data-parallax aria-labelledby="hero-title">',
    '<div class="hero-aurora" aria-hidden="true"><i></i><i></i><i></i><b></b></div>',
    renderHeroFloats(),
    '<span class="eyebrow"><span class="eyebrow-dot' +
      (catalogSource === "live" ? "" : " is-saved") + '"></span>' +
      "Computer science study library</span>",
    '<h1 id="hero-title" tabindex="-1">Every note, <em>one search</em> away.</h1>',
    '<p class="hero-copy">Subjects, units and study PDFs from your teachers, organised so you can find the right page in seconds.</p>',
    '<button class="hero-search" type="button" data-open-search aria-label="Search subjects, folders and documents">' +
      ICONS.search + '<span aria-hidden="true" data-typewriter="' +
      escapeHtml(JSON.stringify(searchExamples())) +
      '">Search subjects, folders and documents</span>' +
      '<span class="kbd-group" aria-hidden="true"><kbd class="kbd" data-shortcut-key></kbd><kbd class="kbd">K</kbd></span></button>',
    '<p class="stats" data-reveal>' + [
      [catalog.subjects.length, "subjects"],
      [folderCount, "folders"],
      [catalog.materials.length, "documents"],
    ].map(([count, label]) =>
      '<span><strong data-count="' + count + '">' + count + "</strong>" +
      label + "</span>").join("") + "</p>",
    "</section>",
    '<section class="section" aria-labelledby="subjects-title">',
    '<div class="section-head"><h2 id="subjects-title">Subjects</h2><p>' +
      catalog.subjects.length + " total</p></div>",
    '<div class="subject-grid">' +
      catalog.subjects.map(renderSubjectCard).join("") + "</div>",
    "</section>",
    recent.length
      ? '<section class="section" aria-labelledby="recent-title">' +
        '<div class="section-head"><h2 id="recent-title">Recently added</h2><p>Latest ' +
        recent.length + "</p></div>" +
        '<div class="doc-list" data-reveal>' +
        recent.map((item) => renderDocumentRow(item, { showLocation: true }))
          .join("") + "</div></section>"
      : "",
    renderSteps(),
    renderTeacherBand(),
    "</div>",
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
      visible.length
        ? '<div class="doc-list">' +
          visible.map((item) => renderDocumentRow(item)).join("") + "</div>"
        : '<p class="empty">No documents in this folder yet.</p>',
      "</section>",
    ].join("");
  }).join("");

  if (sections) return sections;
  return filtering
    ? '<p class="empty">Nothing in ' + escapeHtml(subject.name) +
      " matches “" + escapeHtml(query) + "”.</p>"
    : '<p class="empty">This subject has no folders yet.</p>';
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
      "</span><span>" + plural(documents.length, "document") + "</span></p>" +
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
    '<label class="filter">' + ICONS.search +
      '<input id="subject-filter" type="search" autocomplete="off" value="' +
      escapeHtml(query) + '" placeholder="Filter documents in ' +
      escapeHtml(subject.name) + '" aria-label="Filter documents in ' +
      escapeHtml(subject.name) + '"></label>',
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

function renderRoute({ query = "" } = {}) {
  const requested = new URLSearchParams(window.location.search).get("subject");
  const subject = currentSubject();
  if (subject) {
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
    window.scrollTo(0, 0);
  }
  if (target.hash) {
    document.querySelector(target.hash)?.scrollIntoView({ block: "start" });
  } else if (!samePage) {
    // Tell keyboard and screen-reader users the page changed.
    app.querySelector("h1")?.focus({ preventScroll: true });
  }
}

// Re-renders around the reader: same page and the same filter text.
function refreshPortal() {
  const filter = document.querySelector("#subject-filter");
  const wasTyping = document.activeElement === filter;
  renderRoute({ query: filter?.value || "" });
  if (wasTyping) document.querySelector("#subject-filter")?.focus();
}

// ---------- Command palette ----------

let palette = null;
let paletteItems = [];
let paletteIndex = 0;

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
  } else if (item.type === "document") {
    visual = '<span class="doc-icon" aria-hidden="true">PDF</span>';
    title = item.document.title;
    detail = item.subject.name + " / " + item.document.folder + " · " +
      formatSize(item.document.fileSize);
  }
  return '<button class="palette-item" type="button" role="option" id="palette-item-' +
    index + '" data-palette-index="' + index + '" aria-selected="' +
    (index === paletteIndex) + '" tabindex="-1">' + visual +
    "<span><strong>" + escapeHtml(title) + "</strong><small>" +
    escapeHtml(detail) + "</small></span>" + ICONS.enter + "</button>";
}

function renderPaletteResults() {
  const input = palette.querySelector("input");
  const list = palette.querySelector(".palette-results");
  const query = input.value;
  const groups = [
    ["subject", "Subjects"],
    ["folder", "Folders"],
    ["document", "Documents"],
  ];
  const all = searchCatalog(query);
  // Keep each group short so every kind of match stays visible.
  paletteItems = groups.flatMap(([type]) =>
    all.filter((item) => item.type === type).slice(0, PALETTE_RESULT_LIMIT));
  paletteIndex = Math.min(paletteIndex, Math.max(0, paletteItems.length - 1));

  if (!paletteItems.length) {
    list.innerHTML = '<p class="palette-empty">No matches for “' +
      escapeHtml(query) + "”. Try a subject, folder, title or file name.</p>";
    input.removeAttribute("aria-activedescendant");
    return;
  }
  list.innerHTML = groups.map(([type, label]) => {
    const rows = paletteItems
      .map((item, index) => (item.type === type ? renderPaletteItem(item, index) : ""))
      .join("");
    return rows ? '<p class="palette-group">' + label + "</p>" + rows : "";
  }).join("");
  input.setAttribute("aria-activedescendant", "palette-item-" + paletteIndex);
  list.querySelector('[aria-selected="true"]')?.scrollIntoView({ block: "nearest" });
}

function choosePaletteItem(item) {
  if (!item) return;
  palette.close();
  if (item.type === "document") {
    window.open(item.document.pdfUrl, "_blank", "noopener,noreferrer");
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
    ' placeholder="Search subjects, folders and documents" aria-label="Search the library">',
    '<kbd class="kbd">Esc</kbd></label>',
    '<div class="palette-results" id="palette-results" role="listbox" aria-label="Search results"></div>',
    '<div class="palette-foot" aria-hidden="true"><span><kbd class="kbd">↑</kbd><kbd class="kbd">↓</kbd> to move</span>',
    '<span><kbd class="kbd">↵</kbd> to open</span><span><kbd class="kbd">Esc</kbd> to close</span></div>',
  ].join("");
  document.body.append(palette);

  const input = palette.querySelector("input");
  input.addEventListener("input", () => {
    paletteIndex = 0;
    renderPaletteResults();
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
    }
  });
  palette.addEventListener("click", (event) => {
    // A click on the dialog element itself is a click on the backdrop.
    if (event.target === palette) {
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
  paletteIndex = 0;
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
    const typing = event.target instanceof Element &&
      event.target.closest("input, textarea, select, [contenteditable]");
    const paletteKey = (event.key === "k" || event.key === "K") &&
      (event.metaKey || event.ctrlKey);
    if (paletteKey || (event.key === "/" && !typing)) {
      event.preventDefault();
      openPalette();
    }
  });

  window.addEventListener("popstate", () => {
    renderRoute();
    if (window.location.hash) {
      document.querySelector(window.location.hash)?.scrollIntoView();
    }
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

function retryLiveCatalog(attempt) {
  if (attempt >= LIVE_CATALOG_RETRY_DELAYS_MS.length) {
    catalogSource = "offline";
    refreshPortal();
    return;
  }
  window.setTimeout(async () => {
    try {
      // A sleeping server can take about a minute to answer its first request.
      catalog = await fetchCatalog("/api/catalog", 60000);
      catalogSource = "live";
      refreshPortal();
    } catch {
      retryLiveCatalog(attempt + 1);
    }
  }, LIVE_CATALOG_RETRY_DELAYS_MS[attempt]);
}

async function loadCatalog() {
  app.innerHTML = '<div class="page" aria-busy="true"><div class="skeleton-grid" aria-label="Loading the study library">' +
    '<div class="skeleton"></div>'.repeat(6) + "</div></div>";

  try {
    try {
      catalog = await fetchCatalog("/api/catalog", LIVE_CATALOG_TIMEOUT_MS);
      catalogSource = "live";
    } catch {
      // The server may be waking up, or this is a static-only deployment.
      // Show the bundled copy now and keep trying for the live library.
      catalog = await fetchCatalog("/catalog.json", LIVE_CATALOG_TIMEOUT_MS);
      catalogSource = "saved";
      retryLiveCatalog(0);
    }
    bindPortalEvents();
    renderRoute();
    if (window.location.hash) {
      document.querySelector(window.location.hash)?.scrollIntoView();
    }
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
          <div class="float-card float-file"><span class="doc-icon">PDF</span><span><strong>Lecture 4</strong><small>Uploaded</small></span><span class="float-check"><svg class="icon" viewBox="0 0 24 24"><path d="m5 12.5 4.5 4.500L19 7.5"/></svg></span></div>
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

if (isLoginPage) {
  renderLogin();
} else {
  loadCatalog();
}
