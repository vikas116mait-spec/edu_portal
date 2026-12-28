// The home page: the library's front desk. Everything it shows is drawn
// from the catalog and from the reader's own shelf, so it stays true as
// teachers add documents. app.js supplies the shared helpers.

const RAIL_DOCUMENT_COUNT = 12;
const SUBJECT_ROW_FOLDERS = 4;

const HOME_ICONS = {
  left: '<svg class="icon" viewBox="0 0 24 24" aria-hidden="true"><path d="m15 6-6 6 6 6"/></svg>',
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
    "Teachers. They sign in to a content manager to create subjects and folders and to upload PDFs. Documents marked “Starter notes” are short reference sheets that come with the site."],
  ["Does anyone see what I read?",
    "No. Your saved list and reading progress never leave your browser, so they are not shared with teachers or with anyone else. Clearing your browser data removes them."],
  ["Why does it sometimes say it is showing a saved copy?",
    "The server rests when nobody has used it for a while, and waking it can take up to a minute. Until it answers you see the last copy this browser saved, and the page refreshes by itself as soon as the live library is ready."],
];

const GUIDE_ITEMS = [
  ["Reading",
    "Open a document and it is shown on the page, with zoom and page numbers. The reader remembers the page you stopped at."],
  ["Searching",
    "The search box looks through subjects, folders, titles and, from three letters on, the words inside the documents."],
  ["Without internet",
    "Star a document while you are online and a copy stays on this device. It opens later with no connection."],
  ["Keeping track",
    "Mark a document as read when you finish it. Each subject shows how many of its documents you have covered."],
];

function newestDocuments() {
  return [...catalog.materials].sort((a, b) =>
    String(b.createdAt).localeCompare(String(a.createdAt)));
}

function folderTotal() {
  return catalog.subjects.reduce(
    (total, subject) => total + subject.folders.length, 0);
}

function sectionTop({ id, title, copy = "", aside = "" }) {
  return '<div class="section-top"><div class="section-top-copy">' +
    '<h2 id="' + id + '">' + title + "</h2>" +
    (copy ? "<p>" + copy + "</p>" : "") + "</div>" + aside + "</div>";
}

// ---------- Masthead ----------

function renderMasthead() {
  const documents = catalog.materials.length;
  return [
    '<header class="masthead"><div class="wrap">',
    renderCatalogNotice(),
    '<p class="masthead-label">Computer science · Study library</p>',
    '<h1 id="hero-title" tabindex="-1">Course notes, kept in order.</h1>',
    '<p class="masthead-lede">Lecture notes and reference sheets for ' +
      plural(catalog.subjects.length, "subject") +
      ", put here by your teachers. Read them on this page, or keep a copy on your phone for when there is no signal.</p>",
    '<button class="hero-search" type="button" data-open-search aria-label="Search the library">' +
      ICONS.search + "<span>Search titles and the words inside documents</span>" +
      '<span class="kbd-group" aria-hidden="true"><kbd class="kbd" data-shortcut-key></kbd><kbd class="kbd">K</kbd></span></button>',
    '<p class="hero-stats"><span class="eyebrow-dot' +
      (catalogSource === "live" ? "" : " is-saved") + '"></span>' +
      "<strong>" + documents + "</strong> " + (documents === 1 ? "document" : "documents") +
      " · <strong>" + catalog.subjects.length + "</strong> subjects · <strong>" +
      folderTotal() + "</strong> folders</p>",
    "</div></header>",
  ].join("");
}

// ---------- The reader's own shelf ----------

function renderContinueReading() {
  const last = Library.lastOpened();
  const item = last && findDocument(last.id);
  if (!item || !canRead(item)) return "";
  const subject = findSubject(item.subject);
  return [
    '<a class="continue-card" href="' + escapeHtml(readerUrl(item)) +
      '" data-nav style="--hue:' +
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
      title: "Your shelf",
      copy: "Kept in this browser, on this device.",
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

// ---------- Subjects ----------

// One line of the subject index: code, name, folders, how much is there.
function renderSubjectRow(subject) {
  const documents = subjectDocuments(subject.name);
  const read = readCount(documents);
  const folders = subject.folders.slice(0, SUBJECT_ROW_FOLDERS);
  const more = subject.folders.length - folders.length;
  return [
    '<li><a class="subject-row" href="' + escapeHtml(subjectUrl(subject)) +
      '" data-nav style="--hue:' + subjectHue(subject) + '">',
    '<span class="subject-row-code">' + escapeHtml(subject.code) + "</span>",
    '<span class="subject-row-main"><strong>' + escapeHtml(subject.name) + "</strong>" +
      (subject.description
        ? "<span>" + escapeHtml(subject.description) + "</span>"
        : "") + "</span>",
    '<span class="subject-row-folders">' +
      (folders.length
        ? escapeHtml(folders.join(" · ")) + (more > 0 ? " · +" + more + " more" : "")
        : "No folders yet") + "</span>",
    '<span class="subject-row-count">' + plural(documents.length, "document") +
      (read ? "<small>" + read + " read</small>" : "") + "</span>",
    '<span class="subject-row-go" aria-hidden="true">' + ICONS.arrow + "</span>",
    "</a></li>",
  ].join("");
}

function renderSubjectsBand() {
  return [
    '<section class="band" id="subjects" aria-labelledby="subjects-title"><div class="wrap">',
    sectionTop({
      id: "subjects-title",
      title: "Subjects",
      aside: '<p class="section-count">' + plural(catalog.subjects.length, "subject") +
        " · " + plural(catalog.materials.length, "document") + "</p>",
    }),
    '<ol class="subject-index">' + catalog.subjects.map(renderSubjectRow).join("") + "</ol>",
    "</div></section>",
  ].join("");
}

function renderLatestBand() {
  const latest = newestDocuments().slice(0, RAIL_DOCUMENT_COUNT);
  if (!latest.length) return "";
  return [
    '<section class="band" id="latest" aria-labelledby="latest-title"><div class="wrap">',
    sectionTop({
      id: "latest-title",
      title: "Recently added",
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

// ---------- Guide, questions, teachers ----------

function renderGuideBand() {
  return [
    '<section class="band" id="features" aria-labelledby="features-title"><div class="wrap guide">',
    '<div class="guide-intro"><h2 id="features-title">How the library works</h2>' +
      "<p>There is nothing to set up and no account to make.</p>" +
      '<button class="btn" type="button" data-install-app' +
      (installPrompt ? "" : " hidden") + ">" + ICONS.download + "Install as an app</button></div>",
    '<dl class="guide-list">' + GUIDE_ITEMS.map(([term, text]) =>
      "<div><dt>" + term + "</dt><dd>" + text + "</dd></div>").join("") + "</dl>",
    "</div></section>",
  ].join("");
}

function renderFaqBand() {
  return [
    '<section class="band" id="faq" aria-labelledby="faq-title"><div class="wrap faq-grid">',
    '<div class="faq-intro"><h2 id="faq-title">Questions</h2>' +
      '<p class="faq-privacy">No adverts and no sign-up. What you save and read stays in your browser.</p></div>',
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
    '<section class="teacher-band" aria-labelledby="teacher-band-title">',
    '<div><h2 id="teacher-band-title">For teachers</h2>',
    "<p>Sign in to add subjects, organise folders and upload PDFs. Students see new documents straight away.</p></div>",
    '<a class="btn" href="/login/">Teacher sign in ' + ICONS.arrow + "</a>",
    "</section>",
  ].join("");
}

function renderHome() {
  document.title = "CS Core Portal — Computer science study library";
  app.innerHTML = [
    '<div class="home">',
    renderMasthead(),
    '<div id="saved-section">' + renderShelf() + "</div>",
    renderSubjectsBand(),
    renderLatestBand(),
    renderGuideBand(),
    renderFaqBand(),
    '<div class="wrap">' + renderTeacherBand() + "</div>",
    "</div>",
  ].join("");
  updateRails();
}

// ---------- Behaviour ----------

const homeMotion = window.matchMedia("(prefers-reduced-motion: reduce)");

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
