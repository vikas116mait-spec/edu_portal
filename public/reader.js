// In-site PDF reader. Pages are drawn by PDF.js (self-hosted under
// /vendor/pdfjs) only when they scroll near the screen, so long documents
// open quickly and stay light on memory.

const READER_ZOOM_STEPS = [0.5, 0.67, 0.8, 1, 1.25, 1.5, 2, 2.5];
const READER_MAX_DRAWN_PAGES = 10;
const READER_MAX_PIXEL_RATIO = 2;

let pdfjsPromise = null;
let activeReader = null;

function loadPdfJs() {
  if (!pdfjsPromise) {
    pdfjsPromise = import("/vendor/pdfjs/pdf.min.mjs").then((pdfjs) => {
      pdfjs.GlobalWorkerOptions.workerSrc = "/vendor/pdfjs/pdf.worker.min.mjs";
      return pdfjs;
    });
    // A failed download should be retried on the next open.
    pdfjsPromise.catch(() => {
      pdfjsPromise = null;
    });
  }
  return pdfjsPromise;
}

// Stops drawing and frees the open document. Safe to call at any time.
function closeReader() {
  if (!activeReader) return;
  const reader = activeReader;
  activeReader = null;
  reader.closed = true;
  reader.observer?.disconnect();
  window.removeEventListener("scroll", reader.onScroll);
  window.removeEventListener("resize", reader.onResize);
  reader.drawn.forEach((entry) => entry.task?.cancel());
  reader.loadingTask?.destroy();
}

// Opens `item` inside `root`, which must already hold the reader markup.
// `onPage(page, pages)` fires as the reader moves through the document.
async function openReader(item, root, { startPage = 1, onPage, onError } = {}) {
  closeReader();
  const stage = root.querySelector("[data-reader-stage]");
  const pageInput = root.querySelector("[data-reader-page]");
  const pageTotal = root.querySelector("[data-reader-total]");
  const zoomLabel = root.querySelector("[data-reader-zoom-label]");
  const progressBar = root.querySelector("[data-reader-progress]");

  const reader = {
    closed: false,
    drawn: new Map(),
    zoom: 1,
    current: 0,
    pages: [],
  };
  activeReader = reader;

  try {
    const pdfjs = await loadPdfJs();
    if (reader.closed) return;
    reader.loadingTask = pdfjs.getDocument({
      url: item.pdfUrl,
      // One plain download, so a copy kept for offline use can answer it.
      disableRange: true,
      disableStream: true,
      isEvalSupported: false,
    });
    const pdf = await reader.loadingTask.promise;
    if (reader.closed) return;
    reader.pdf = pdf;

    const first = await pdf.getPage(1);
    if (reader.closed) return;
    const firstView = first.getViewport({ scale: 1 });

    stage.textContent = "";
    stage.removeAttribute("aria-busy");
    for (let number = 1; number <= pdf.numPages; number += 1) {
      const holder = document.createElement("div");
      holder.className = "reader-page";
      holder.dataset.page = String(number);
      holder.style.setProperty("--ratio", firstView.width + " / " + firstView.height);
      holder.setAttribute("role", "img");
      holder.setAttribute("aria-label", "Page " + number + " of " + pdf.numPages);
      stage.append(holder);
      reader.pages.push(holder);
    }
    pageTotal.textContent = String(pdf.numPages);
    pageInput.max = String(pdf.numPages);
    pageInput.disabled = false;
    root.querySelectorAll("[data-reader-zoom]").forEach((button) => {
      button.disabled = false;
    });

    reader.observer = new IntersectionObserver((entries) => {
      entries.forEach((entry) => {
        if (entry.isIntersecting) drawPage(reader, Number(entry.target.dataset.page));
      });
    }, { rootMargin: "700px 0px" });
    reader.pages.forEach((holder) => reader.observer.observe(holder));

    const track = () => {
      if (reader.closed) return;
      const middle = window.innerHeight / 2;
      let current = reader.pages.length;
      for (let index = 0; index < reader.pages.length; index += 1) {
        if (reader.pages[index].getBoundingClientRect().bottom >= middle) {
          current = index + 1;
          break;
        }
      }
      const scrollable = document.documentElement.scrollHeight - window.innerHeight;
      const done = scrollable > 0 ? Math.min(window.scrollY / scrollable, 1) : 1;
      progressBar.style.setProperty("--done", done.toFixed(4));
      if (current === reader.current) return;
      reader.current = current;
      if (document.activeElement !== pageInput) pageInput.value = String(current);
      onPage?.(current, pdf.numPages);
    };
    let trackQueued = false;
    reader.onScroll = () => {
      if (trackQueued) return;
      trackQueued = true;
      window.requestAnimationFrame(() => {
        trackQueued = false;
        track();
      });
    };
    let resizeTimer = 0;
    reader.onResize = () => {
      window.clearTimeout(resizeTimer);
      resizeTimer = window.setTimeout(() => redrawVisible(reader), 200);
    };
    window.addEventListener("scroll", reader.onScroll, { passive: true });
    window.addEventListener("resize", reader.onResize);

    reader.goToPage = (number) => {
      const target = reader.pages[Math.max(1, Math.min(number, pdf.numPages)) - 1];
      target?.scrollIntoView({ block: "start" });
    };
    reader.setZoom = (zoom) => {
      const anchor = reader.current || 1;
      reader.zoom = zoom;
      stage.style.setProperty("--zoom", String(zoom));
      zoomLabel.textContent = Math.round(zoom * 100) + "%";
      reader.goToPage(anchor);
      redrawVisible(reader);
    };

    if (startPage > 1 && startPage <= pdf.numPages) reader.goToPage(startPage);
    track();
  } catch (error) {
    if (reader.closed) return;
    closeReader();
    onError?.(error);
  }
}

function redrawVisible(reader) {
  if (reader.closed) return;
  reader.pages.forEach((holder, index) => {
    const box = holder.getBoundingClientRect();
    if (box.bottom > -700 && box.top < window.innerHeight + 700) {
      drawPage(reader, index + 1);
    }
  });
}

async function drawPage(reader, number) {
  const holder = reader.pages[number - 1];
  if (!holder || reader.closed) return;
  const width = holder.clientWidth;
  if (!width) return;
  const existing = reader.drawn.get(number);
  if (existing && existing.width === width) {
    existing.used = performance.now();
    return;
  }
  existing?.task?.cancel();
  const entry = { width, used: performance.now(), task: null };
  reader.drawn.set(number, entry);

  try {
    const page = await reader.pdf.getPage(number);
    if (reader.closed || reader.drawn.get(number) !== entry) return;
    const base = page.getViewport({ scale: 1 });
    holder.style.setProperty("--ratio", base.width + " / " + base.height);
    const ratio = Math.min(window.devicePixelRatio || 1, READER_MAX_PIXEL_RATIO);
    const viewport = page.getViewport({ scale: (width / base.width) * ratio });
    const canvas = document.createElement("canvas");
    canvas.width = Math.floor(viewport.width);
    canvas.height = Math.floor(viewport.height);
    entry.task = page.render({
      canvasContext: canvas.getContext("2d", { alpha: false }),
      viewport,
    });
    await entry.task.promise;
    if (reader.closed || reader.drawn.get(number) !== entry) return;
    holder.replaceChildren(canvas);
    holder.classList.add("is-drawn");
    releaseFarPages(reader, number);
  } catch (error) {
    // A cancelled draw is expected when the reader zooms or leaves.
    if (error?.name !== "RenderingCancelledException" && !reader.closed) {
      if (reader.drawn.get(number) === entry) reader.drawn.delete(number);
      console.error("Could not draw page " + number + ":", error);
    }
  }
}

// Keeps memory flat on long documents by blanking pages far from view.
function releaseFarPages(reader, around) {
  if (reader.drawn.size <= READER_MAX_DRAWN_PAGES) return;
  [...reader.drawn.keys()]
    .sort((a, b) => Math.abs(b - around) - Math.abs(a - around))
    .slice(0, reader.drawn.size - READER_MAX_DRAWN_PAGES)
    .forEach((number) => {
      reader.drawn.get(number)?.task?.cancel();
      reader.drawn.delete(number);
      const holder = reader.pages[number - 1];
      holder.replaceChildren();
      holder.classList.remove("is-drawn");
    });
}

function readerZoomStep(direction) {
  if (!activeReader?.setZoom) return;
  const index = READER_ZOOM_STEPS.indexOf(activeReader.zoom);
  const next = READER_ZOOM_STEPS[index + direction];
  if (next) activeReader.setZoom(next);
}

function readerGoToPage(number) {
  activeReader?.goToPage?.(number);
}
