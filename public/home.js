// The home page: a landing page wrapped around the library. Everything it
// shows is drawn from the catalog and from the reader's own shelf, so it
// stays true as teachers add documents. app.js supplies the shared helpers.

const SHOWCASE_COUNT = 4;
const SHOWCASE_INTERVAL_MS = 6500;
const RAIL_DOCUMENT_COUNT = 12;
const DEMO_RESULT_COUNT = 3;

const HOME_ICONS = {
  spark: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.5 13.9 9l5.6 1.9-5.6 1.9L12 18.5l-1.9-5.7L4.5 10.9 10.1 9z"/><path d="M19 3.5v3M17.5 5h3"/></svg>',
  left: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m15 6-6 6 6 6"/></svg>',
  offline: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M3 4l18 17M8.6 16.3a5 5 0 0 1 6.8 0M5.3 12.7a9.8 9.8 0 0 1 3.2-2M19 12.9a9.8 9.8 0 0 0-5-2.6M2.2 9.2a14.5 14.5 0 0 1 3.5-2.5M22 9.4a14.5 14.5 0 0 0-11-4.2"/><path d="M12 19.8h.01"/></svg>',
  phone: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><rect x="7" y="2.5" width="10" height="19" rx="2.5"/><path d="M11 18.5h2"/></svg>',
  shield: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="M12 3.5 5 6v5.5c0 4.2 2.9 7.3 7 9 4.1-1.7 7-4.8 7-9V6z"/><path d="m9.2 12.2 2 2 3.6-4"/></svg>',
};

const FAQ_ITEMS = [
  ["Do I need an account?",
    "No. Students never sign in. The documents you save and how far you have read are kept in this browser, on this device."],
  ["Is it free?",
    "Yes. There is nothing to pay for, and the site carries no adverts and no tracking scripts."],
  ["Can I read without internet?",
    "Yes. While you are online, tap the star on a document and a copy is kept on your device. Later, open the site as usual: the library, your saved list and those documents all open without a connection."],
  ["Can I search inside the documents?",
    "Yes. Type three or more letters in the search box and it also looks through the words on every page, then opens the document at the page that matches. Pages that are only a scanned picture have no words to find, so those documents are found by their title."],
  ["Can I install it like an app?",
    "On Android, and on a computer with Chrome or Edge, use the Install button or the install icon in the address bar. On an iPhone or iPad, tap Share and then Add to Home Screen. Firefox on a computer cannot install websites, but everything else works there."],
  ["Who adds the documents?",
    "Teachers. They sign in to a content manager to create subjects and folders and to upload PDFs. Documents marked “Starter notes” (short reference sheets) and “Course notes” (full chapters) come with the site."],
  ["Does anyone see what I read?",
    "No. Your saved list and reading progress never leave your browser, so they are not shared with teachers or with anyone else. Clearing your browser data removes them."],
  ["Why does it sometimes say it is showing a saved copy?",
    "The server rests when nobody has used it for a while, and waking it can take up to a minute. Until it answers you see the last copy this browser saved, and the page refreshes by itself as soon as the live library is ready."],
];

function newestDocuments() {
  return [...catalog.materials].sort((a, b) =>
    String(b.createdAt).localeCompare(String(a.createdAt)));
}

// The fullest subjects first; equally full ones keep the catalog's order.
function subjectsByDocuments() {
  const counts = new Map();
  catalog.materials.forEach((item) =>
    counts.set(item.subject, (counts.get(item.subject) || 0) + 1));
  return [...catalog.subjects].sort((a, b) =>
    (counts.get(b.name) || 0) - (counts.get(a.name) || 0));
}

function folderTotal() {
  return catalog.subjects.reduce(
    (total, subject) => total + subject.folders.length, 0);
}

function sectionTop({ id, kicker, title, copy = "", aside = "" }) {
  return '<div class="section-top"><div class="section-top-copy">' +
    '<p class="kicker">' + kicker + "</p>" +
    '<h2 id="' + id + '">' + title + "</h2>" +
    (copy ? "<p>" + copy + "</p>" : "") + "</div>" + aside + "</div>";
}

// ---------- Hero ----------

// Up to four documents for the big preview: ones with a picture first,
// newest first, and one per subject before any subject repeats.
function showcaseDocuments() {
  const readable = newestDocuments().filter(canRead);
  const pool = [
    ...readable.filter((item) => coverUrl(item)),
    ...readable.filter((item) => !coverUrl(item)),
  ];
  const firstOfSubject = pool.filter((item, index) =>
    pool.findIndex((other) => other.subject === item.subject) === index);
  const rest = pool.filter((item) => !firstOfSubject.includes(item));
  return [...firstOfSubject, ...rest].slice(0, SHOWCASE_COUNT);
}

// One slide of the preview: a real first page when there is a picture of
// it, otherwise a drawn page in the subject's colour.
function showcaseSlides() {
  const documents = showcaseDocuments();
  if (documents.length) {
    return documents.map((item) => {
      const subject = findSubject(item.subject);
      return {
        title: item.title,
        hue: subject ? subjectHue(subject) : 232,
        href: readerUrl(item),
        pages: item.pageCount ? "1 / " + item.pageCount : "PDF",
        action: "Open " + item.title + " in the reader",
        picture: renderCoverPicture(item, { eager: true }),
      };
    });
  }
  // An empty library still gets a preview: one drawn page per subject.
  return catalog.subjects.slice(0, SHOWCASE_COUNT).map((subject) => ({
    title: subject.name,
    hue: subjectHue(subject),
    href: subjectUrl(subject),
    pages: subject.code,
    action: "Open " + subject.name,
    picture: renderGeneratedCover({ title: subject.name }, subject),
  }));
}

function renderShowpiece() {
  const slides = showcaseSlides();
  if (!slides.length) return "";
  const first = slides[0];
  const back = slides.slice(1, 3);
  return [
    '<div class="showpiece" data-showpiece style="--hue:' + first.hue + '">',
    '<div class="showpiece-glow" aria-hidden="true"></div>',
    '<div class="showpiece-tilt">',
    back.map((slide, index) =>
      '<span class="sheet sheet-' + (index ? "b" : "a") + '" style="--hue:' +
      slide.hue + '" aria-hidden="true">' + slide.picture + "</span>").join(""),
    '<a class="reader-mock" href="' + escapeHtml(first.href) +
      '" data-nav data-showpiece-link aria-label="' + escapeHtml(first.action) + '">',
    '<span class="mock-bar" aria-hidden="true"><span class="mock-dots"><i></i><i></i><i></i></span>' +
      '<span class="mock-title" data-showpiece-title>' + escapeHtml(first.title) + "</span>" +
      '<span class="mock-chip" data-showpiece-pages>' + escapeHtml(first.pages) + "</span>" +
      '<span class="mock-star">' + ICONS.star + "</span></span>",
    '<span class="mock-progress" aria-hidden="true"><i></i></span>',
    '<span class="mock-stage" aria-hidden="true">' +
      slides.map((slide, index) =>
        '<span class="mock-page' + (index ? "" : " is-active") +
        '" data-slide data-hue="' + slide.hue + '" data-title="' +
        escapeHtml(slide.title) + '" data-pages="' + escapeHtml(slide.pages) +
        '" data-href="' + escapeHtml(slide.href) + '" data-action="' +
        escapeHtml(slide.action) + '">' + slide.picture + "</span>").join("") +
      "</span>",
    '<span class="mock-cta" aria-hidden="true">Open in the reader ' + ICONS.arrow + "</span>",
    "</a>",
    '<span class="chip chip-search" aria-hidden="true"><span class="hide-sm"><kbd class="kbd" data-shortcut-key></kbd><kbd class="kbd">K</kbd></span>' +
      '<span class="show-sm">' + ICONS.search + "</span>Search everything</span>",
    '<span class="chip chip-offline" aria-hidden="true"><i class="chip-tick">' +
      ICONS.check + "</i>Saved for offline</span>",
    '<span class="chip chip-resume" aria-hidden="true"><i class="chip-ring"></i>Picks up where you stopped</span>',
    "</div>",
    slides.length > 1
      ? '<div class="showpiece-dots">' + slides.map((slide, index) =>
        '<button type="button" data-slide-dot aria-pressed="' + (index === 0) +
        '" style="--hue:' + slide.hue + '" aria-label="Preview ' +
        escapeHtml(slide.title) + '"></button>').join("") + "</div>"
      : "",
    "</div>",
  ].join("");
}

function searchExamples() {
  const names = [];
  newestDocuments().slice(0, 5).forEach((item) => names.push(item.title));
  catalog.subjects.forEach((subject) => {
    names.push(subject.name);
    if (subject.folders[0]) names.push(subject.folders[0]);
  });
  return [...new Set(names)].filter((name) => name.length <= 28).slice(0, 8);
}

function renderHero() {
  const documents = catalog.materials.length;
  return [
    '<section class="hero-band" data-parallax aria-labelledby="hero-title">',
    '<div class="hero-backdrop" aria-hidden="true"><i></i><i></i><i></i><b></b></div>',
    '<div class="wrap">' + renderCatalogNotice() + "</div>",
    '<div class="wrap hero-grid">',
    '<div class="hero-copy-col">',
    '<a class="hero-pill" href="#features" data-nav><span class="hero-pill-tag">' +
      HOME_ICONS.spark + "New</span><span>Read PDFs right here and keep them offline</span>" +
      ICONS.arrow + "</a>",
    '<h1 id="hero-title" tabindex="-1">Stop hunting for notes. <em>Start studying.</em></h1>',
    '<p class="hero-lede">Every subject, unit and study PDF from your teachers in one searchable library. Read in the browser, save for offline, and pick up where you stopped.</p>',
    '<button class="hero-search" type="button" data-open-search aria-label="Search subjects, folders and documents">' +
      ICONS.search + '<span aria-hidden="true" data-typewriter="' +
      escapeHtml(JSON.stringify(searchExamples())) +
      '">Search subjects, folders and documents</span>' +
      '<span class="kbd-group" aria-hidden="true"><kbd class="kbd" data-shortcut-key></kbd><kbd class="kbd">K</kbd></span></button>',
    '<div class="hero-actions"><a class="btn btn-primary btn-lg" href="#subjects" data-nav>Browse subjects ' +
      ICONS.arrow + "</a>" +
      '<p class="hero-stats"><span class="eyebrow-dot' +
      (catalogSource === "live" ? "" : " is-saved") + '"></span>' +
      "<strong>" + documents + "</strong> " + (documents === 1 ? "document" : "documents") +
      " · <strong>" + catalog.subjects.length + "</strong> subjects · <strong>" +
      folderTotal() + "</strong> folders</p></div>",
    '<ul class="hero-trust"><li>' + ICONS.check + "Free to use</li><li>" +
      ICONS.check + "No sign-up</li><li>" + ICONS.check + "Works offline</li></ul>",
    "</div>",
    renderShowpiece(),
    "</div>",
    "</section>",
  ].join("");
}

// ---------- Topic ticker ----------

function renderTicker() {
  const topics = [];
  const longest = Math.max(0, ...catalog.subjects.map((subject) => subject.folders.length));
  // Deal the folders out subject by subject so neighbours differ in colour.
  for (let row = 0; row < longest; row += 1) {
    catalog.subjects.forEach((subject) => {
      if (subject.folders[row] !== undefined) {
        topics.push({ subject, name: subject.folders[row], index: row });
      }
    });
  }
  if (topics.length < 4) return "";
  const run = (hidden) => topics.map((topic) =>
    '<a class="ticker-item" href="' + escapeHtml(subjectUrl(topic.subject, topic.index)) +
    '" data-nav style="--hue:' + subjectHue(topic.subject) + '"' +
    (hidden ? ' tabindex="-1"' : "") + "><i></i>" + escapeHtml(topic.name) +
    "<small>" + escapeHtml(topic.subject.name) + "</small></a>").join("");
  return '<nav class="ticker" aria-label="Topics in the library"><div class="ticker-track" style="--items:' +
    topics.length + '"><div class="ticker-run">' + run(false) +
    '</div><div class="ticker-run" aria-hidden="true">' + run(true) + "</div></div></nav>";
}

// ---------- The reader's own shelf ----------

function renderContinueReading() {
  const last = Library.lastOpened();
  const item = last && findDocument(last.id);
  if (!item || !canRead(item)) return "";
  const subject = findSubject(item.subject);
  return [
    '<a class="continue-card" href="' + escapeHtml(readerUrl(item)) +
      '" data-nav data-spot style="--hue:' +
      (subject ? subjectHue(subject) : 232) + '">',
    '<span class="continue-cover" aria-hidden="true">' + renderCoverPicture(item) + "</span>",
    '<span class="continue-copy"><small>Continue reading</small><strong>' +
      escapeHtml(item.title) + "</strong><span>" + escapeHtml(item.subject) +
      " / " + escapeHtml(item.folder) + " · page " + last.page + " of " +
      last.pages + "</span>" +
      '<span class="read-progress" style="--done:' +
      readFraction(item).toFixed(3) + '"><i></i></span></span>',
    '<span class="continue-go" aria-hidden="true">Resume ' + ICONS.arrow + "</span>",
    "</a>",
  ].join("");
}

function renderShelf() {
  const saved = Library.savedIds().map(findDocument).filter(Boolean);
  const resume = renderContinueReading();
  if (!saved.length && !resume) return "";
  return [
    '<section class="band band-shelf" aria-labelledby="shelf-title"><div class="wrap">',
    sectionTop({
      id: "shelf-title",
      kicker: "On this device",
      title: "Your shelf",
      aside: saved.length
        ? '<p class="section-count">' + saved.length + " saved</p>"
        : "",
    }),
    resume,
    saved.length
      ? '<div class="cover-grid" data-saved-list>' +
        saved.map((item) => renderCoverCard(item)).join("") + "</div>"
      : "",
    "</div></section>",
  ].join("");
}

// ---------- Subjects and new documents ----------

function renderSubjectsBand() {
  const documents = catalog.materials.length;
  return [
    '<section class="band" id="subjects" aria-labelledby="subjects-title"><div class="wrap">',
    sectionTop({
      id: "subjects-title",
      kicker: "Browse",
      title: "Pick a subject",
      copy: "Each course keeps its units and chapters together, in its own colour.",
      aside: '<p class="section-count">' + plural(catalog.subjects.length, "subject") +
        " · " + plural(documents, "document") + "</p>",
    }),
    '<div class="subject-grid">' + subjectsByDocuments().map(renderSubjectCard).join("") + "</div>",
    "</div></section>",
  ].join("");
}

function renderLatestBand() {
  const latest = newestDocuments().slice(0, RAIL_DOCUMENT_COUNT);
  if (!latest.length) return "";
  return [
    '<section class="band band-tint" id="latest" aria-labelledby="latest-title"><div class="wrap">',
    sectionTop({
      id: "latest-title",
      kicker: "Fresh",
      title: "New in the library",
      copy: "The most recent documents, newest first.",
      aside: '<div class="rail-buttons" data-rail-buttons="latest-rail" hidden>' +
        '<button class="btn btn-icon" type="button" data-rail-step="-1" aria-label="Show earlier documents">' +
        HOME_ICONS.left + '</button><button class="btn btn-icon" type="button" data-rail-step="1" aria-label="Show more documents">' +
        ICONS.chevron + "</button></div>",
    }),
    '<div class="rail" id="latest-rail" data-rail>' +
      latest.map((item) => renderCoverCard(item)).join("") + "</div>",
    "</div></section>",
  ].join("");
}

// ---------- Feature tiles ----------

function demoQueries() {
  const words = [];
  const firstWord = (text) =>
    (String(text).split(/[^\p{L}\p{N}+#-]+/u).find((word) => word.length >= 3) || "")
      .toLowerCase();
  newestDocuments().slice(0, 4).forEach((item) => words.push(firstWord(item.title)));
  catalog.subjects.slice(0, 3).forEach((subject) => words.push(firstWord(subject.name)));
  return [...new Set(words)].filter(Boolean).slice(0, 6);
}

function renderDemoResults(query) {
  const found = searchCatalog(query);
  const ordered = [
    ...found.filter((entry) => entry.type === "document"),
    ...found.filter((entry) => entry.type === "folder"),
    ...found.filter((entry) => entry.type === "subject"),
  ].slice(0, DEMO_RESULT_COUNT);
  if (!ordered.length) return '<li class="mini-empty">No matches</li>';
  return ordered.map((entry) => {
    let visual = subjectTile(entry.subject);
    let title = entry.subject.name;
    let detail = entry.subject.code;
    if (entry.type === "folder") {
      visual = '<span class="folder-tile">' + ICONS.folder + "</span>";
      title = entry.folderName;
      detail = "Folder in " + entry.subject.name;
    } else if (entry.type === "document") {
      visual = '<span class="doc-icon">PDF</span>';
      title = entry.document.title;
      detail = entry.subject.name + " / " + entry.document.folder;
    }
    return "<li>" + visual + "<span><strong>" + escapeHtml(title) +
      "</strong><small>" + escapeHtml(detail) + "</small></span></li>";
  }).join("");
}

function renderProgressVisual() {
  const total = catalog.materials.length;
  const read = readCount(catalog.materials);
  const rows = catalog.subjects
    .map((subject) => ({ subject, documents: subjectDocuments(subject.name) }))
    .filter((entry) => entry.documents.length)
    .slice(0, 4);
  return [
    '<div class="progress-visual">',
    '<div class="ring" style="--done:' + (total ? read / total : 0).toFixed(3) +
      '"><span><strong>' + read + "</strong><small>of " + total + " read</small></span></div>",
    '<ul class="progress-rows">' + rows.map((entry) =>
      '<li style="--hue:' + subjectHue(entry.subject) + '"><span>' +
      escapeHtml(entry.subject.name) + '</span><span class="read-progress" style="--done:' +
      (readCount(entry.documents) / entry.documents.length).toFixed(3) +
      '"><i></i></span></li>').join("") + "</ul>",
    "</div>",
  ].join("");
}

function renderFeaturesBand() {
  const sample = showcaseDocuments()[0];
  const sampleSubject = sample ? findSubject(sample.subject) : null;
  const sampleHue = sampleSubject ? subjectHue(sampleSubject) : 232;
  const firstQuery = demoQueries()[0] || "";
  return [
    '<section class="band" id="features" aria-labelledby="features-title"><div class="wrap">',
    sectionTop({
      id: "features-title",
      kicker: "What it does",
      title: "Built for the night before the exam",
      copy: "Less time finding the right file, more time reading it.",
    }),
    '<div class="bento">',

    '<article class="tile tile-reader" data-spot data-reveal style="--hue:' + sampleHue + '">',
    '<div class="tile-copy"><p class="tile-kicker">' + ICONS.book + "Built-in reader</p>" +
      "<h3>Read without leaving the page</h3>" +
      "<p>Open any PDF right here. Zoom in, jump to a page, and the reader remembers where you stopped.</p>" +
      (sample
        ? '<a class="tile-link" href="' + escapeHtml(readerUrl(sample)) +
          '" data-nav>Open “' + escapeHtml(sample.title) + "” " + ICONS.arrow + "</a>"
        : '<a class="tile-link" href="#subjects" data-nav>Browse subjects ' + ICONS.arrow + "</a>") +
      "</div>",
    '<div class="tile-visual mini-reader" aria-hidden="true"><div class="mini-bar"><span class="mini-group">' +
      ICONS.minus + "<b>100%</b>" + ICONS.plus + '</span><span class="mini-group"><b>1</b> / ' +
      (sample && sample.pageCount ? sample.pageCount : 12) +
      '</span><span class="mini-read">' + ICONS.check + "Mark as read</span></div>" +
      '<div class="mini-page">' + (sample
        ? renderCoverPicture(sample)
        : renderGeneratedCover({ title: catalog.subjects[0].name }, catalog.subjects[0])) +
      "</div></div>",
    "</article>",

    '<article class="tile tile-search" data-spot data-reveal style="--hue:232">',
    '<div class="tile-copy"><p class="tile-kicker">' + ICONS.search + "Search</p>" +
      "<h3>Find anything in a keystroke</h3>" +
      '<p>Subjects, folders, documents and the words inside them, in one box.<span class="key-hint"> Press <kbd class="kbd" data-shortcut-key></kbd> <kbd class="kbd">K</kbd> or <kbd class="kbd">/</kbd> on any page.</span></p></div>',
    '<div class="tile-visual mini-palette" data-search-demo aria-hidden="true"><div class="mini-input">' +
      ICONS.search + '<span data-demo-query>' + escapeHtml(firstQuery) +
      '</span><b class="caret"></b></div><ul data-demo-results>' +
      renderDemoResults(firstQuery) + "</ul></div>",
    '<button class="btn tile-button" type="button" data-open-search>' + ICONS.search + "Try the search</button>",
    "</article>",

    '<article class="tile tile-offline" data-spot data-reveal style="--hue:44">',
    '<div class="tile-visual offline-visual" aria-hidden="true"><span class="offline-star">' +
      ICONS.star + '</span><span class="offline-card"><span class="doc-icon">PDF</span><span><strong>Saved</strong><small>Opens with no signal</small></span><i>' +
      HOME_ICONS.offline + "</i></span></div>",
    '<div class="tile-copy"><p class="tile-kicker">' + HOME_ICONS.offline + "Offline</p>" +
      "<h3>Save it, read it anywhere</h3>" +
      "<p>Tap the star and a copy stays on your device, ready for the bus, the hostel or a dead Wi-Fi zone.</p></div>",
    "</article>",

    '<article class="tile tile-progress" data-spot data-reveal style="--hue:158">',
    '<div class="tile-visual">' + renderProgressVisual() + "</div>",
    '<div class="tile-copy"><p class="tile-kicker">' + ICONS.check + "Progress</p>" +
      "<h3>Know what you have covered</h3>" +
      "<p>Finished documents get a tick, and every subject shows how far along you are.</p></div>",
    "</article>",

    '<article class="tile tile-install" data-spot data-reveal style="--hue:268">',
    '<div class="tile-visual install-visual" aria-hidden="true"><span class="phone"><span class="phone-notch"></span><span class="phone-grid"><i></i><i></i><i></i><i></i><i class="phone-app">CS</i><i></i><i></i><i></i><i></i></span></span></div>',
    '<div class="tile-copy"><p class="tile-kicker">' + HOME_ICONS.phone + "App</p>" +
      "<h3>Put it on your home screen</h3>" +
      "<p>Install the library like an app. It opens in its own window and still works offline.</p>" +
      '<button class="btn btn-primary tile-install-button" type="button" data-install-app' +
      (installPrompt ? "" : " hidden") + ">" + ICONS.download + "Install app</button>" +
      '<a class="tile-link" href="#faq" data-nav>How to install ' + ICONS.arrow + "</a></div>",
    "</article>",

    "</div></div></section>",
  ].join("");
}

// ---------- How it works, questions, teachers ----------

function renderStepsBand() {
  const steps = [
    ["pick", "Pick a subject", "Every course has its own page, colour and artwork, so it is easy to spot."],
    ["open", "Open a folder", "Units and chapters keep each topic's documents together."],
    ["read", "Read or save", "Open a PDF in the reader, or star it to keep a copy for offline."],
  ];
  return [
    '<section class="band band-tint" id="how" aria-labelledby="steps-title"><div class="wrap">',
    sectionTop({ id: "steps-title", kicker: "How it works", title: "Three steps to the right page" }),
    '<ol class="steps">',
    steps.map(([art, title, copy], index) =>
      '<li class="step-card" data-spot data-reveal style="--hue:' +
      [232, 268, 158][index] + '"><span class="step-art">' + STEP_ART[art] +
      '</span><span class="step-number">' + (index + 1) + "</span><h3>" +
      title + "</h3><p>" + copy + "</p></li>").join(""),
    "</ol></div></section>",
  ].join("");
}

function renderFaqBand() {
  return [
    '<section class="band" id="faq" aria-labelledby="faq-title"><div class="wrap faq-grid">',
    '<div class="faq-intro"><p class="kicker">Questions</p><h2 id="faq-title">Good to know</h2>' +
      "<p>Short answers about accounts, offline reading and where the documents come from.</p>" +
      '<p class="faq-privacy">' + HOME_ICONS.shield + "No adverts. No sign-up. Nothing leaves your browser.</p></div>",
    '<div class="faq-list">' + FAQ_ITEMS.map(([question, answer], index) =>
      '<details class="faq-item" name="faq"' + (index === 0 ? " open" : "") +
      "><summary><span>" + question + '</span><i aria-hidden="true">' + ICONS.plus +
      '</i></summary><div class="faq-answer"><p>' + answer + "</p></div></details>").join("") +
      "</div>",
    "</div></section>",
  ].join("");
}

function renderTeacherBand() {
  return [
    '<section class="teacher-band" data-reveal aria-labelledby="teacher-band-title">',
    '<div class="teacher-band-glow" aria-hidden="true"></div>',
    '<div><h2 id="teacher-band-title">Teaching one of these courses?</h2>',
    "<p>Sign in to add subjects, organise folders and upload PDFs. Students see new documents straight away.</p></div>",
    '<a class="btn btn-on-accent btn-lg" href="/login/">Teacher sign in ' + ICONS.arrow + "</a>",
    "</section>",
  ].join("");
}

function renderHome() {
  document.title = "CS Core Portal — Computer science study library";
  app.innerHTML = [
    '<div class="home">',
    renderHero(),
    renderTicker(),
    '<div id="saved-section">' + renderShelf() + "</div>",
    renderSubjectsBand(),
    renderLatestBand(),
    renderFeaturesBand(),
    renderStepsBand(),
    renderFaqBand(),
    '<div class="wrap">' + renderTeacherBand() + "</div>",
    "</div>",
  ].join("");
  startShowpiece();
  startSearchDemo();
  updateRails();
}

// ---------- Behaviour ----------

const homeMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

// Cycles the big preview through its documents. Stops by itself once the
// home page has been replaced by another page.
function startShowpiece() {
  const root = app.querySelector("[data-showpiece]");
  if (!root) return;
  const slides = [...root.querySelectorAll("[data-slide]")];
  const dots = [...root.querySelectorAll("[data-slide-dot]")];
  if (slides.length < 2) return;
  const link = root.querySelector("[data-showpiece-link]");
  let index = 0;
  let paused = false;

  function show(next) {
    index = (next + slides.length) % slides.length;
    const slide = slides[index];
    slides.forEach((entry) => entry.classList.toggle("is-active", entry === slide));
    dots.forEach((dot, position) => {
      dot.setAttribute("aria-pressed", String(position === index));
    });
    root.style.setProperty("--hue", slide.dataset.hue);
    root.querySelector("[data-showpiece-title]").textContent = slide.dataset.title;
    root.querySelector("[data-showpiece-pages]").textContent = slide.dataset.pages;
    link.href = slide.dataset.href;
    link.setAttribute("aria-label", slide.dataset.action);
  }

  dots.forEach((dot, position) => {
    dot.addEventListener("click", () => show(position));
  });
  root.addEventListener("pointerenter", () => { paused = true; });
  root.addEventListener("pointerleave", () => { paused = false; });
  root.addEventListener("focusin", () => { paused = true; });
  root.addEventListener("focusout", () => { paused = false; });

  const timer = window.setInterval(() => {
    if (!root.isConnected) {
      window.clearInterval(timer);
      return;
    }
    if (!paused && !document.hidden && !homeMotion.matches) show(index + 1);
  }, SHOWCASE_INTERVAL_MS);
}

// Types example searches into the small search box on the feature tile and
// lists what the real search finds for each one.
function startSearchDemo() {
  const root = app.querySelector("[data-search-demo]");
  if (!root || homeMotion.matches) return;
  const words = demoQueries();
  if (words.length < 2) return;
  const text = root.querySelector("[data-demo-query]");
  const list = root.querySelector("[data-demo-results]");
  let word = 0;
  let length = words[0].length;
  let deleting = true;

  function tick() {
    if (!root.isConnected) return;
    if (document.hidden) {
      window.setTimeout(tick, 1000);
      return;
    }
    length += deleting ? -1 : 1;
    const shown = words[word].slice(0, length);
    text.textContent = shown;
    let wait = deleting ? 45 : 110;
    if (deleting && length === 0) {
      deleting = false;
      word = (word + 1) % words.length;
      wait = 420;
    } else if (!deleting) {
      list.innerHTML = renderDemoResults(shown);
      if (length === words[word].length) {
        deleting = true;
        wait = 2600;
      }
    }
    window.setTimeout(tick, wait);
  }
  window.setTimeout(tick, 2600);
}

// Shows the arrow buttons of a rail only when it has more than fits.
function updateRails() {
  document.querySelectorAll("[data-rail-buttons]").forEach((buttons) => {
    const rail = document.getElementById(buttons.dataset.railButtons);
    if (!rail) return;
    buttons.hidden = rail.scrollWidth <= rail.clientWidth + 4;
    const [back, forward] = buttons.querySelectorAll("[data-rail-step]");
    const sync = () => {
      const atStart = rail.scrollLeft <= 2;
      const atEnd = rail.scrollLeft + rail.clientWidth >= rail.scrollWidth - 2;
      back.disabled = atStart;
      forward.disabled = atEnd;
      // Lets the styles fade whichever edge still hides covers.
      rail.dataset.more = atStart && atEnd ? "none" : atStart ? "end" : atEnd ? "start" : "both";
    };
    if (!rail.dataset.bound) {
      rail.dataset.bound = "true";
      rail.addEventListener("scroll", sync, { passive: true });
    }
    sync();
  });
}

document.addEventListener("click", (event) => {
  if (!(event.target instanceof Element)) return;
  const step = event.target.closest("[data-rail-step]");
  if (!step) return;
  const rail = document.getElementById(
    step.closest("[data-rail-buttons]")?.dataset.railButtons);
  rail?.scrollBy({
    left: Number(step.dataset.railStep) * rail.clientWidth * 0.8,
    behavior: homeMotion.matches ? "auto" : "smooth",
  });
});

window.addEventListener("resize", () => {
  if (document.querySelector("[data-rail-buttons]")) updateRails();
});
