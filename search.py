"""Search inside documents.

The text of every page is read in the teacher's browser when a PDF is
uploaded and kept here, so the server can find words without a PDF library
of its own. Matching is plain: every word of the query must appear on the
same page.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

MAX_TEXT_PAGES = 1500
MAX_PAGE_CHARACTERS = 8000
MAX_DOCUMENT_CHARACTERS = 300_000
# Every page text is held in memory, so the whole library has a ceiling too.
MAX_INDEX_CHARACTERS = 20_000_000
MIN_QUERY_LENGTH = 2
MAX_QUERY_LENGTH = 80
MAX_QUERY_WORDS = 6
MAX_RESULTS = 8
# How much text is shown on each side of a match.
SNIPPET_RADIUS = 70
# A page that repeats a word endlessly should not outrank everything else.
MAX_COUNTED_REPEATS = 20
PHRASE_BONUS = 50


@dataclass(frozen=True)
class DocumentText:
    """The text of a document's pages, with the copy that is searched."""

    pages: tuple[str, ...]
    folded: tuple[str, ...]

    @classmethod
    def from_pages(cls, pages: Iterable[str]) -> DocumentText:
        kept = tuple(pages)
        return cls(kept, tuple(page.casefold() for page in kept))

    @property
    def size(self) -> int:
        """How many characters of page text this document holds."""
        return sum(len(page) for page in self.pages)


def clean_pages(pages: object) -> tuple[str, ...]:
    """Tidy page texts sent by an uploader; () when there is no text.

    The uploader is a browser the server does not control, so everything
    is checked and capped here. Page positions are kept: an empty string
    stands for a page without text.
    """
    if not isinstance(pages, list):
        return ()
    cleaned: list[str] = []
    remaining = MAX_DOCUMENT_CHARACTERS
    for page in pages[:MAX_TEXT_PAGES]:
        if not isinstance(page, str):
            return ()
        text = " ".join(
            "".join(
                character if character.isprintable() else " "
                for character in page
            ).split()
        )[:min(MAX_PAGE_CHARACTERS, remaining)]
        cleaned.append(text)
        remaining -= len(text)
        if remaining <= 0:
            break
    while cleaned and not cleaned[-1]:
        cleaned.pop()
    return tuple(cleaned)


def clean_query(query: str) -> str:
    """Collapse the spacing of a query; "" when it cannot be searched."""
    cleaned = " ".join(query.split())
    if not MIN_QUERY_LENGTH <= len(cleaned) <= MAX_QUERY_LENGTH:
        return ""
    return cleaned


def query_words(query: str) -> tuple[str, ...]:
    """Return the distinct words to look for, longest first."""
    words = dict.fromkeys(
        word for word in query.casefold().split()
        if len(word) >= MIN_QUERY_LENGTH
    )
    # The rarest word is usually the longest, so it rules pages out soonest.
    return tuple(sorted(words, key=len, reverse=True)[:MAX_QUERY_WORDS])


def _snippet(page: str, folded: str, phrase: str, words: tuple[str, ...]) -> str:
    """Cut the part of a page around the first match."""
    position = folded.find(phrase)
    length = len(phrase)
    if position < 0:
        # The words are apart: show the longest, which says the most.
        position, length = folded.find(words[0]), len(words[0])
    # Folding can change the length of unusual letters; the positions then
    # only fit the folded text, which is still readable.
    source = page if len(page) == len(folded) else folded
    start = max(0, position - SNIPPET_RADIUS)
    end = min(len(source), position + length + SNIPPET_RADIUS)
    if start > 0:
        # Begin at a word, not in the middle of one.
        space = source.find(" ", start, position)
        start = space + 1 if space >= 0 else start
    if end < len(source):
        space = source.rfind(" ", position + length, end)
        end = space if space >= 0 else end
    return (
        ("… " if start > 0 else "")
        + source[start:end].strip()
        + (" …" if end < len(source) else "")
    )


def search_documents(
    query: str,
    documents: Iterable[tuple[str, DocumentText]],
    limit: int = MAX_RESULTS,
) -> list[dict[str, object]]:
    """Find the best page of each document that has every query word.

    Returns at most `limit` entries, best first, each with the document
    `id`, the 1-based `page`, how many `pages` matched, and a `snippet`.
    Documents that match equally well keep the order they were given in.
    """
    words = query_words(query)
    if not words:
        return []
    phrase = " ".join(query.casefold().split())
    found = []
    for document_id, text in documents:
        best_score = 0
        best_page = 0
        matching = 0
        for number, folded in enumerate(text.folded, 1):
            if not all(word in folded for word in words):
                continue
            matching += 1
            score = sum(
                min(folded.count(word), MAX_COUNTED_REPEATS) for word in words
            )
            if len(words) > 1 and phrase in folded:
                score += PHRASE_BONUS
            if score > best_score:
                best_score, best_page = score, number
        if matching:
            found.append((best_score, matching, document_id, best_page, text))
    found.sort(key=lambda hit: (-hit[0], -hit[1]))
    return [
        {
            "id": document_id,
            "page": page,
            "pages": matching,
            "snippet": _snippet(
                text.pages[page - 1], text.folded[page - 1], phrase, words
            ),
        }
        for _, matching, document_id, page, text in found[:limit]
    ]


def load_texts(path: Path) -> dict[str, DocumentText]:
    """Read page texts by document id; a missing file means none yet.

    The file only helps searching, so one that cannot be read is treated
    as empty rather than stopping the portal.
    """
    try:
        payload = json.loads(path.read_text("utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(payload, dict):
        return {}
    texts = {}
    for document_id, pages in payload.items():
        cleaned = clean_pages(pages)
        if isinstance(document_id, str) and cleaned:
            texts[document_id] = DocumentText.from_pages(cleaned)
    return texts


def dump_texts(texts: dict[str, DocumentText]) -> bytes:
    """Serialize page texts the way load_texts reads them."""
    return (
        json.dumps(
            {
                document_id: list(text.pages)
                for document_id, text in texts.items()
            },
            ensure_ascii=False,
            separators=(",", ":"),
        )
        + "\n"
    ).encode("utf-8")
