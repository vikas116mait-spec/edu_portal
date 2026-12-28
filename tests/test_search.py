"""Searching the text inside documents."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

import search
from search import (
    DocumentText,
    clean_pages,
    clean_query,
    dump_texts,
    load_texts,
    query_words,
    search_documents,
)


def document(*pages):
    return DocumentText.from_pages(pages)


class CleanPagesTests(unittest.TestCase):
    def test_tidies_spacing_and_unprintable_characters(self):
        self.assertEqual(
            clean_pages(["  Binary\n\tsearch \x00 trees\u200b ", "Page two"]),
            ("Binary search trees", "Page two"),
        )

    def test_keeps_page_positions(self):
        # Page 2 has no text (a picture, say); page 3 must stay page 3.
        self.assertEqual(clean_pages(["one", "", "three", " ", ""]), ("one", "", "three"))

    def test_rejects_anything_that_is_not_a_list_of_text(self):
        for pages in (None, "text", {"1": "text"}, ["text", 7], [["nested"]], 12):
            with self.subTest(pages=pages):
                self.assertEqual(clean_pages(pages), ())

    def test_nothing_but_empty_pages_is_no_text(self):
        self.assertEqual(clean_pages(["", "   ", "\n"]), ())

    def test_caps_what_one_document_may_store(self):
        long_page = "word " * 5000
        pages = clean_pages([long_page] * 100)
        self.assertTrue(all(len(page) <= search.MAX_PAGE_CHARACTERS for page in pages))
        self.assertLessEqual(sum(map(len, pages)), search.MAX_DOCUMENT_CHARACTERS)
        self.assertLess(len(pages), 100)
        self.assertEqual(len(clean_pages(["x"] * 5000)), search.MAX_TEXT_PAGES)


class QueryTests(unittest.TestCase):
    def test_query_is_tidied_and_bounded(self):
        self.assertEqual(clean_query("  convoy \n effect "), "convoy effect")
        self.assertEqual(clean_query("a"), "")
        self.assertEqual(clean_query("   "), "")
        self.assertEqual(clean_query("x" * 81), "")
        self.assertEqual(clean_query("x" * 80), "x" * 80)

    def test_words_are_distinct_and_long_enough(self):
        self.assertEqual(query_words("The a TREE the tree"), ("tree", "the"))
        self.assertEqual(query_words("a b c"), ())
        self.assertEqual(len(query_words("one two three four five six seven eight")), 6)


class SearchDocumentsTests(unittest.TestCase):
    def setUp(self):
        self.documents = [
            ("os", document(
                "CPU scheduling. First come first served makes later jobs "
                "wait: the convoy effect.",
                "Round robin gives every process a time slice.",
            )),
            ("net", document(
                "The OSI model has seven layers.",
                "TCP opens a connection with a three-way handshake. A time "
                "out makes it send again.",
            )),
        ]

    def find(self, query, documents=None, **options):
        return search_documents(query, documents or self.documents, **options)

    def test_finds_the_page_and_shows_the_words_around_the_match(self):
        self.assertEqual(self.find("handshake"), [{
            "id": "net",
            "page": 2,
            "pages": 1,
            "snippet": "TCP opens a connection with a three-way handshake. A "
                       "time out makes it send again.",
        }])

    def test_ignores_case(self):
        self.assertEqual([hit["id"] for hit in self.find("CONVOY Effect")], ["os"])
        self.assertEqual([hit["id"] for hit in self.find("osi MODEL")], ["net"])

    def test_every_word_must_be_on_the_same_page(self):
        # "scheduling" is on page 1 and "robin" on page 2 of the same document.
        self.assertEqual(self.find("scheduling robin"), [])
        self.assertEqual([hit["page"] for hit in self.find("round robin")], [2])

    def test_counts_matching_pages_and_picks_the_best(self):
        text = document("tree", "tree tree tree", "no match here", "a tree")
        self.assertEqual(self.find("tree", [("d", text)]), [
            {"id": "d", "page": 2, "pages": 3, "snippet": "tree tree tree"},
        ])

    def test_a_page_with_the_exact_phrase_wins(self):
        documents = [
            # More of both words, but never one after the other.
            ("apart", document("binary digits, search engines, binary files, search, binary")),
            ("phrase", document("a binary search tree")),
        ]
        self.assertEqual(
            [hit["id"] for hit in self.find("binary search", documents)],
            ["phrase", "apart"],
        )

    def test_equal_matches_keep_the_given_order(self):
        documents = [(name, document("same words")) for name in ("b", "a", "c")]
        self.assertEqual([hit["id"] for hit in self.find("same", documents)], ["b", "a", "c"])

    def test_limits_the_number_of_documents(self):
        documents = [(str(number), document("tree")) for number in range(30)]
        self.assertEqual(len(self.find("tree", documents)), search.MAX_RESULTS)
        self.assertEqual(len(self.find("tree", documents, limit=3)), 3)

    def test_long_pages_are_cut_around_the_match(self):
        page = "start " + "filler " * 60 + "the needle is here " + "filler " * 60 + "end"
        (hit,) = self.find("needle", [("d", document(page))])
        snippet = hit["snippet"]
        self.assertIn("the needle is here", snippet)
        self.assertTrue(snippet.startswith("… ") and snippet.endswith(" …"))
        self.assertLess(len(snippet), 2 * search.SNIPPET_RADIUS + 40)
        # It is cut at spaces, never in the middle of a word.
        self.assertEqual(set(snippet.strip("… ").split()), {"filler", "the", "needle", "is", "here"})

    def test_words_apart_show_the_longest_one(self):
        page = "pointers " + "filler " * 40 + "a unique_ptr owns its object " + "filler " * 40
        (hit,) = self.find("pointers unique_ptr", [("d", document(page))])
        self.assertIn("unique_ptr owns", hit["snippet"])

    def test_nothing_to_look_for_finds_nothing(self):
        for query in ("", "a", "   ", "zzzz"):
            with self.subTest(query=query):
                self.assertEqual(self.find(query), [])

    def test_letters_that_change_length_when_folded_do_not_break_it(self):
        # "İ" becomes two characters when case is ignored, so positions in
        # the searched copy no longer fit the original text.
        (hit,) = self.find("bazaar", [("d", document("İİİİ " * 30 + "the grand bazaar"))])
        self.assertIn("bazaar", hit["snippet"])


class TextFileTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.directory)
        self.path = self.directory / "search-index.json"

    def test_round_trip(self):
        texts = {"one": document("first page", "", "third"), "two": document("naïve café")}
        self.path.write_bytes(dump_texts(texts))
        self.assertEqual(load_texts(self.path), texts)
        self.assertEqual(json.loads(self.path.read_text("utf-8"))["two"], ["naïve café"])

    def test_missing_or_damaged_file_means_no_texts(self):
        self.assertEqual(load_texts(self.path), {})
        for content in (b"", b"not json", b"[1, 2]", b'"text"', b"\xff\xfe"):
            with self.subTest(content=content):
                self.path.write_bytes(content)
                self.assertEqual(load_texts(self.path), {})

    def test_unusable_entries_are_skipped(self):
        self.path.write_text(json.dumps({"good": ["text"], "bad": "text", "empty": [""]}))
        self.assertEqual(load_texts(self.path), {"good": document("text")})


if __name__ == "__main__":
    unittest.main()
