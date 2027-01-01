"""Cover pictures, page counts and page texts that travel with a PDF."""

import json
import os
import shutil
import tempfile
import unittest
import uuid
from pathlib import Path
from unittest import mock

import repository as repository_module
from object_store import (
    CATALOG_KEY,
    TEXT_INDEX_KEY,
    cover_key,
    document_key,
    sync_at_startup,
)
from repository import MAX_COVER_BYTES, PortalRepository
from tests import test_server
from tests.fake_s3 import FakeS3
from tests.support import PROJECT_ROOT, SEED, write_empty_library

PDF = test_server.PDF
OTHER_PDF = b"%PDF-1.4\n" + b"y" * 4096 + b"\nstartxref\n0\n%%EOF\n"
# Only the first bytes are looked at, so these stand in for real pictures.
WEBP = b"RIFF" + (28).to_bytes(4, "little") + b"WEBPVP8 " + b"\x01" * 20
JPEG = b"\xff\xd8\xff\xe0" + b"\x02" * 40
PAGES = (
    "Process scheduling and the convoy effect.",
    "",
    "Round robin gives each process a time slice.",
)
STARTER_TEXT = PROJECT_ROOT / "data" / "starter-text.json"
PUBLIC = PROJECT_ROOT / "public"


def starter_documents(catalog):
    """The documents of a catalog whose files ship with the site."""
    return [
        item for item in catalog["materials"]
        if item["pdfUrl"].startswith("/starter/")
    ]


def cover_version(cover_url):
    """Split /api/covers/<id>/<version> into its two parts."""
    return tuple(cover_url.removeprefix("/api/covers/").split("/"))


class ExtrasTestCase(unittest.TestCase):
    store = None

    def setUp(self):
        self.directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.directory)
        self.catalog_path = self.directory / "catalog.json"
        write_empty_library(self.catalog_path)
        self.uploads = self.directory / "uploads"
        self.repository = self.open_repository()

    def open_repository(self):
        return PortalRepository(self.catalog_path, self.uploads, self.store)

    def add(self, folder="Unit 1: Getting Started", content=PDF, **extras):
        return self.repository.add_pdf(
            title="Notes",
            subject="Python",
            folder=folder,
            description="",
            file_name="notes.pdf",
            content=content,
            **extras,
        )

    def replace(self, material, content=OTHER_PDF, **extras):
        return self.repository.replace_pdf(
            material.id, file_name="new.pdf", content=content, **extras
        )

    def found(self, query, repository=None):
        return [
            (hit["id"], hit["page"])
            for hit in (repository or self.repository).search(query)
        ]

    def stored_files(self):
        return sorted(os.listdir(self.uploads)) if self.uploads.exists() else []


class CoverTests(ExtrasTestCase):
    def test_upload_keeps_the_page_count_and_the_cover(self):
        material = self.add(page_count=12, cover=WEBP)
        self.assertEqual(material.page_count, 12)
        self.assertRegex(
            material.cover_url, rf"^/api/covers/{material.id}/[0-9a-f]{{12}}$"
        )
        path, content_type = self.repository.cover_file(*cover_version(material.cover_url))
        self.assertEqual((path.read_bytes(), content_type), (WEBP, "image/webp"))
        self.assertEqual(self.repository.catalog.materials, (material,))
        self.assertEqual(material.to_json()["pageCount"], 12)
        self.assertEqual(material.to_json()["coverUrl"], material.cover_url)

    def test_jpeg_covers_are_accepted_too(self):
        material = self.add(cover=JPEG)
        _, content_type = self.repository.cover_file(*cover_version(material.cover_url))
        self.assertEqual(content_type, "image/jpeg")

    def test_cover_and_page_count_survive_a_reload(self):
        material = self.add(page_count=3, cover=WEBP)
        reloaded = self.open_repository()
        self.assertEqual(reloaded.catalog.materials, (material,))
        self.assertIsNotNone(reloaded.cover_file(*cover_version(material.cover_url)))

    def test_upload_without_extras_has_none(self):
        material = self.add()
        self.assertEqual((material.page_count, material.cover_url), (0, ""))
        self.assertNotIn("pageCount", material.to_json())
        self.assertNotIn("coverUrl", material.to_json())
        self.assertEqual(self.stored_files(), [f"{material.id}.pdf"])

    def test_cover_that_is_not_a_picture_is_left_out(self):
        for cover in (b"", b"<html><script>alert(1)</script></html>", PDF,
                      b"RIFF\x00\x00\x00\x00WAVEfmt ", b"\x89PNG\r\n\x1a\n" + b"\x00" * 20):
            with self.subTest(cover=cover[:12]):
                material = self.add(cover=cover)
                self.assertEqual(material.cover_url, "")
        self.assertFalse([name for name in self.stored_files() if name.endswith(".cover")])

    def test_cover_that_is_too_large_is_left_out(self):
        allowed = WEBP + b"\x00" * (MAX_COVER_BYTES - len(WEBP))
        self.assertTrue(self.add(cover=allowed).cover_url)
        self.assertEqual(self.add(cover=allowed + b"\x00").cover_url, "")

    def test_page_count_that_makes_no_sense_is_unknown(self):
        for page_count in (-1, 0, True, 100_001, "7", 2.5, None):
            with self.subTest(page_count=page_count):
                self.assertEqual(self.add(page_count=page_count).page_count, 0)
        self.assertEqual(self.add(page_count=100_000).page_count, 100_000)

    def test_only_the_cover_a_document_shows_now_is_served(self):
        material = self.add(cover=WEBP)
        material_id, version = cover_version(material.cover_url)
        for wrong in (
            (material_id, "0" * 12),
            (material_id, version.upper()),
            (material_id, version + "0"),
            (material_id, "../" + version),
            (str(uuid.uuid4()), version),
            ("not-a-document", version),
            ("", ""),
        ):
            with self.subTest(wrong=wrong):
                self.assertIsNone(self.repository.cover_file(*wrong))

    def test_replacing_the_file_replaces_cover_and_page_count(self):
        material = self.add(page_count=12, cover=WEBP)
        replaced = self.replace(material, page_count=5, cover=JPEG)
        self.assertEqual(replaced.page_count, 5)
        self.assertNotEqual(replaced.cover_url, material.cover_url)
        self.assertIsNone(self.repository.cover_file(*cover_version(material.cover_url)))
        path, content_type = self.repository.cover_file(*cover_version(replaced.cover_url))
        self.assertEqual((path.read_bytes(), content_type), (JPEG, "image/jpeg"))
        # The picture of the file that was replaced is not kept.
        self.assertEqual(self.stored_files(), sorted([f"{material.id}.pdf", path.name]))

    def test_replacing_without_extras_clears_them(self):
        material = self.add(page_count=12, cover=WEBP)
        replaced = self.replace(material)
        self.assertEqual((replaced.page_count, replaced.cover_url), (0, ""))
        self.assertEqual(self.stored_files(), [f"{material.id}.pdf"])
        self.assertEqual(self.open_repository().catalog.materials, (replaced,))

    def test_replacing_with_the_same_picture_keeps_it(self):
        material = self.add(cover=WEBP)
        replaced = self.replace(material, cover=WEBP)
        self.assertEqual(replaced.cover_url, material.cover_url)
        self.assertIsNotNone(self.repository.cover_file(*cover_version(replaced.cover_url)))

    def test_deleting_removes_the_cover(self):
        first = self.add(cover=WEBP)
        self.add(folder="Unit 2: Decisions & Loops", cover=JPEG)
        self.repository.delete_material(first.id)
        self.assertIsNone(self.repository.cover_file(*cover_version(first.cover_url)))
        self.assertEqual(len(self.stored_files()), 2)
        self.repository.delete_folder("Python", "Unit 2: Decisions & Loops")
        self.assertEqual(self.stored_files(), [])
        third = self.add(cover=WEBP)
        self.repository.delete_subject("Python")
        self.assertIsNone(self.repository.cover_file(*cover_version(third.cover_url)))
        self.assertEqual(self.stored_files(), [])

    def test_cover_that_cannot_be_saved_does_not_stop_the_upload(self):
        write = PortalRepository._atomic_write

        def refuse_covers(destination, content):
            if destination.name.endswith(".cover"):
                raise OSError("disk full")
            write(destination, content)

        with mock.patch.object(PortalRepository, "_atomic_write", staticmethod(refuse_covers)):
            with self.assertLogs(repository_module.LOGGER, "WARNING"):
                material = self.add(page_count=4, cover=WEBP)
        self.assertEqual((material.page_count, material.cover_url), (4, ""))
        self.assertEqual(self.repository.catalog.materials, (material,))
        self.assertEqual(self.stored_files(), [f"{material.id}.pdf"])

    def test_upload_that_fails_leaves_no_cover_behind(self):
        with mock.patch.object(
            PortalRepository, "_persist_catalog", side_effect=OSError("disk full")
        ):
            with self.assertRaises(OSError):
                self.add(cover=WEBP, text_pages=PAGES)
        self.assertEqual(self.repository.catalog.materials, ())
        self.assertEqual(self.stored_files(), [])
        self.assertEqual(self.found("convoy"), [])

    def test_failed_replace_keeps_the_old_cover(self):
        material = self.add(page_count=12, cover=WEBP)
        with mock.patch.object(
            PortalRepository, "_persist_catalog", side_effect=OSError("disk full")
        ):
            with self.assertRaises(OSError):
                self.replace(material, cover=JPEG)
        self.assertEqual(self.repository.catalog.materials, (material,))
        path, _ = self.repository.cover_file(*cover_version(material.cover_url))
        self.assertEqual(path.read_bytes(), WEBP)
        self.assertEqual(self.stored_files(), sorted([f"{material.id}.pdf", path.name]))
        self.assertEqual((self.uploads / f"{material.id}.pdf").read_bytes(), PDF)


class PageTextTests(ExtrasTestCase):
    def test_search_finds_the_page_of_an_upload(self):
        material = self.add(text_pages=PAGES)
        self.assertEqual(self.found("convoy effect"), [(material.id, 1)])
        self.assertEqual(self.found("round robin"), [(material.id, 3)])
        self.assertEqual(self.found("no such words"), [])

    def test_texts_survive_a_reload(self):
        material = self.add(text_pages=PAGES)
        self.assertEqual(self.found("time slice", self.open_repository()), [(material.id, 3)])

    def test_newer_documents_come_first_when_equally_good(self):
        older = self.add(text_pages=("binary trees",))
        newer = self.add(text_pages=("binary trees",))
        self.assertEqual(self.found("binary"), [(newer.id, 1), (older.id, 1)])

    def test_replacing_the_file_replaces_its_text(self):
        material = self.add(text_pages=PAGES)
        self.replace(material, text_pages=("Normal forms and keys.",))
        self.assertEqual(self.found("convoy"), [])
        self.assertEqual(self.found("normal forms"), [(material.id, 1)])
        self.replace(material)
        self.assertEqual(self.found("normal forms"), [])

    def test_deleted_documents_are_forgotten_at_once(self):
        kept = self.add(text_pages=("binary trees",))
        material = self.add(text_pages=PAGES)
        self.repository.delete_material(material.id)
        self.assertEqual(self.found("convoy"), [])
        stored = json.loads((self.uploads / TEXT_INDEX_KEY).read_text("utf-8"))
        self.assertEqual(stored, {kept.id: ["binary trees"]})
        self.repository.delete_subject("Python")
        self.assertEqual(json.loads((self.uploads / TEXT_INDEX_KEY).read_text("utf-8")), {})

    def test_library_of_texts_has_a_ceiling(self):
        with mock.patch.object(repository_module, "MAX_INDEX_CHARACTERS", 30):
            first = self.add(text_pages=("binary trees", "", "heaps"))
            with self.assertLogs(repository_module.LOGGER, "WARNING"):
                second = self.add(text_pages=("binary search trees",))
            # The document is listed all the same; only its words are not.
            self.assertEqual(self.repository.catalog.materials, (first, second))
            self.assertEqual(self.found("binary"), [(first.id, 1)])
            # Room that a deleted document gives back can be used again.
            self.repository.delete_material(first.id)
            self.replace(second, text_pages=("binary search trees",))
            self.assertEqual(self.found("binary"), [(second.id, 1)])
            # A document's own old text does not count against its new one.
            self.replace(second, text_pages=("binary search trees and more",))
            self.assertEqual(self.found("more"), [(second.id, 1)])

    def test_unusable_text_is_left_out(self):
        self.add(text_pages=("", "  "))
        self.add(text_pages=())
        self.assertFalse((self.uploads / TEXT_INDEX_KEY).exists())

    def test_text_that_cannot_be_saved_does_not_stop_the_upload(self):
        write = PortalRepository._atomic_write

        def refuse_texts(destination, content):
            if destination.name == TEXT_INDEX_KEY:
                raise OSError("disk full")
            write(destination, content)

        with mock.patch.object(PortalRepository, "_atomic_write", staticmethod(refuse_texts)):
            with self.assertLogs(repository_module.LOGGER, "WARNING"):
                material = self.add(text_pages=PAGES)
        self.assertEqual(self.repository.catalog.materials, (material,))
        self.assertEqual(self.found("convoy"), [])
        # What is searched always matches what was saved.
        self.assertEqual(self.found("convoy", self.open_repository()), [])


class StarterDocumentTests(unittest.TestCase):
    """The notes listed in the seed; they may be taken out of it."""

    def setUp(self):
        self.seed = json.loads(SEED.read_text("utf-8"))
        self.starters = starter_documents(self.seed)
        self.directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.directory)
        shutil.copyfile(SEED, self.directory / "catalog.json")
        self.repository = PortalRepository(
            self.directory / "catalog.json",
            self.directory / "uploads",
            starter_text_path=STARTER_TEXT,
        )

    def scheduling_notes(self):
        for material in self.repository.catalog.materials:
            if material.title == "CPU scheduling algorithms":
                return material
        self.skipTest("the seed no longer lists these notes")

    def test_every_starter_document_ships_with_its_files(self):
        for material in self.starters:
            with self.subTest(title=material["title"]):
                pdf = PUBLIC / material["pdfUrl"].lstrip("/")
                content = pdf.read_bytes()
                self.assertEqual(len(content), material["fileSize"])
                self.assertEqual(pdf.name, material["fileName"])
                self.assertTrue(content.startswith(b"%PDF-"))
                self.assertIn(b"%%EOF", content[-2048:])
                cover = (PUBLIC / material["coverUrl"].lstrip("/")).read_bytes()
                self.assertEqual(repository_module.cover_content_type(cover), "image/webp")
                self.assertRegex(material["description"], r"^(Starter|Course) notes\. ")

    def test_starter_texts_cover_every_page(self):
        texts = json.loads(STARTER_TEXT.read_text("utf-8"))
        for material in self.starters:
            with self.subTest(title=material["title"]):
                pages = texts[material["id"]]
                self.assertEqual(len(pages), material["pageCount"])
                self.assertTrue(all(page.strip() for page in pages))

    def test_starter_documents_can_be_searched(self):
        starter = self.scheduling_notes()
        # Course chapters may mention the same words.
        hits = {hit["id"]: hit for hit in self.repository.search("convoy effect")}
        self.assertIn(starter.id, hits)
        hit = hits[starter.id]
        self.assertEqual(hit["page"], 1)
        self.assertIn("convoy effect", hit["snippet"])

    def test_a_replaced_starter_document_is_searched_by_its_new_text(self):
        starter = self.scheduling_notes()
        replaced = self.repository.replace_pdf(
            starter.id, file_name="mine.pdf", content=PDF, page_count=1,
            text_pages=("My own zebra notes on paging.",),
        )
        self.assertEqual(replaced.pdf_url, f"/api/files/{starter.id}")
        # The starter picture and page count belonged to the old file.
        self.assertEqual((replaced.page_count, replaced.cover_url), (1, ""))
        self.assertNotIn(
            starter.id, [hit["id"] for hit in self.repository.search("convoy effect")]
        )
        self.assertEqual(
            [hit["id"] for hit in self.repository.search("zebra paging")], [starter.id]
        )

    def test_other_libraries_ignore_the_starter_texts(self):
        self.scheduling_notes()
        write_empty_library(self.directory / "other.json")
        repository = PortalRepository(
            self.directory / "other.json", self.directory / "uploads",
            starter_text_path=STARTER_TEXT,
        )
        self.assertEqual(repository.search("convoy effect"), [])


class ExtrasWithBucketTests(ExtrasTestCase):
    def setUp(self):
        self.fake = FakeS3()
        self.addCleanup(self.fake.close)
        self.store = self.fake.store()
        super().setUp()

    def restart(self):
        """Start again the way server.py does, on a disk that kept nothing."""
        directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, directory)
        sync_at_startup(
            self.store,
            catalog_path=directory / "catalog.json",
            teachers_path=directory / "teachers.json",
            upload_dir=directory / "uploads",
        )
        return PortalRepository(
            directory / "catalog.json", directory / "uploads", self.store
        )

    def test_cover_and_texts_go_to_the_bucket(self):
        material = self.add(page_count=3, cover=WEBP, text_pages=PAGES)
        key = cover_key(*cover_version(material.cover_url))
        self.assertEqual(self.fake.objects[key], WEBP)
        self.assertEqual(
            json.loads(self.fake.objects[TEXT_INDEX_KEY]), {material.id: list(PAGES)}
        )
        # The catalog goes up after the files it names.
        self.assertEqual(self.fake.calls("PUT"), [
            ("PUT", document_key(material.id)),
            ("PUT", key),
            ("PUT", CATALOG_KEY),
            ("PUT", TEXT_INDEX_KEY),
        ])

    def test_restart_on_an_empty_disk_brings_cover_and_search_back(self):
        material = self.add(page_count=3, cover=WEBP, text_pages=PAGES)
        restarted = self.restart()
        self.assertEqual(restarted.catalog.materials, (material,))
        self.assertEqual(self.found("convoy effect", restarted), [(material.id, 1)])
        path, content_type = restarted.cover_file(*cover_version(material.cover_url))
        self.assertEqual((path.read_bytes(), content_type), (WEBP, "image/webp"))
        # It is cached again: showing it once more asks the bucket nothing.
        gets = len(self.fake.calls("GET"))
        restarted.cover_file(*cover_version(material.cover_url))
        self.assertEqual(len(self.fake.calls("GET")), gets)

    def test_replacing_and_deleting_tidy_the_bucket(self):
        material = self.add(cover=WEBP, text_pages=PAGES)
        old_key = cover_key(*cover_version(material.cover_url))
        replaced = self.replace(material, cover=JPEG, text_pages=("New text.",))
        new_key = cover_key(*cover_version(replaced.cover_url))
        self.assertNotIn(old_key, self.fake.objects)
        self.assertEqual(self.fake.objects[new_key], JPEG)
        self.assertEqual(
            json.loads(self.fake.objects[TEXT_INDEX_KEY]), {material.id: ["New text."]}
        )
        self.repository.delete_material(material.id)
        self.assertEqual(sorted(self.fake.objects), sorted([CATALOG_KEY, TEXT_INDEX_KEY]))
        self.assertEqual(json.loads(self.fake.objects[TEXT_INDEX_KEY]), {})

    def test_bucket_refusing_the_cover_does_not_stop_the_upload(self):
        self.fake.fail("PUT", "covers/*", times=2)
        with self.assertLogs(repository_module.LOGGER, "WARNING"):
            material = self.add(page_count=3, cover=WEBP, text_pages=PAGES)
        self.assertEqual((material.page_count, material.cover_url), (3, ""))
        self.assertEqual(self.fake.objects[document_key(material.id)], PDF)
        self.assertFalse([key for key in self.fake.objects if key.startswith("covers/")])
        self.assertEqual(self.stored_files(), sorted([f"{material.id}.pdf", TEXT_INDEX_KEY]))

    def test_bucket_refusing_the_texts_does_not_stop_the_upload(self):
        self.fake.fail("PUT", TEXT_INDEX_KEY, times=2)
        with self.assertLogs(repository_module.LOGGER, "WARNING"):
            material = self.add(text_pages=PAGES)
        self.assertEqual(self.repository.catalog.materials, (material,))
        self.assertEqual(self.found("convoy"), [])
        self.assertNotIn(TEXT_INDEX_KEY, self.fake.objects)
        self.assertEqual(self.found("convoy", self.restart()), [])

    def test_cover_only_in_a_bucket_that_is_down_is_an_error(self):
        material = self.add(cover=WEBP)
        path, _ = self.repository.cover_file(*cover_version(material.cover_url))
        path.unlink()
        self.fake.fail("GET", "covers/*", times=2)
        with self.assertRaises(OSError):
            self.repository.cover_file(*cover_version(material.cover_url))
        found, _ = self.repository.cover_file(*cover_version(material.cover_url))
        self.assertEqual(found.read_bytes(), WEBP)

    def test_picture_no_document_shows_is_not_fetched(self):
        # Left in the bucket by a delete that could not finish, say.
        stray = (str(uuid.uuid4()), "0123456789ab")
        self.fake.objects[cover_key(*stray)] = WEBP
        self.assertIsNone(self.repository.cover_file(*stray))
        self.assertEqual(self.fake.calls("GET"), [])

    def test_cover_missing_from_the_bucket_is_simply_not_there(self):
        material = self.add(cover=WEBP)
        path, _ = self.repository.cover_file(*cover_version(material.cover_url))
        path.unlink()
        del self.fake.objects[cover_key(*cover_version(material.cover_url))]
        self.assertIsNone(self.repository.cover_file(*cover_version(material.cover_url)))

    def test_first_start_copies_covers_and_texts_to_the_bucket(self):
        local = PortalRepository(self.catalog_path, self.uploads)
        material = local.add_pdf(
            title="Notes", subject="Python", folder="Unit 1: Getting Started", description="",
            file_name="notes.pdf", content=PDF, cover=WEBP, text_pages=PAGES,
        )
        (self.uploads / "stray.cover").write_bytes(b"not one of ours")
        outcome = sync_at_startup(
            self.store,
            catalog_path=self.catalog_path,
            teachers_path=self.directory / "teachers.json",
            upload_dir=self.uploads,
        )
        self.assertEqual(outcome["catalog"], "uploaded")
        self.assertEqual(sorted(self.fake.objects), sorted([
            CATALOG_KEY,
            TEXT_INDEX_KEY,
            document_key(material.id),
            cover_key(*cover_version(material.cover_url)),
        ]))
        # The catalog goes last: once it is there, everything it names is.
        self.assertEqual(self.fake.calls("PUT")[-1], ("PUT", CATALOG_KEY))
        restarted = self.restart()
        self.assertEqual(self.found("convoy effect", restarted), [(material.id, 1)])
        self.assertIsNotNone(restarted.cover_file(*cover_version(material.cover_url)))

    def test_texts_left_from_an_older_library_are_not_kept(self):
        self.repository.add_folder("Python", "Chapter 9")
        directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, directory)
        uploads = directory / "uploads"
        uploads.mkdir()
        (uploads / TEXT_INDEX_KEY).write_text(json.dumps({"old": ["left over text"]}))
        sync_at_startup(
            self.store,
            catalog_path=directory / "catalog.json",
            teachers_path=directory / "teachers.json",
            upload_dir=uploads,
        )
        self.assertFalse((uploads / TEXT_INDEX_KEY).exists())


class ExtrasThroughTheServerTests(test_server.ServerTestCase):
    def setUp(self):
        self.cookie = self.server.sign_in()

    def send(self, extra_files, *, path="/api/upload", method="POST", title="Notes"):
        raw, content_type = test_server.upload_form(
            {"title": title, "subject": "Python", "folder": "Unit 1: Getting Started"}, PDF,
            extra_files=extra_files,
        )
        return self.server.request(
            method, path, raw=raw, content_type=content_type, cookie=self.cookie
        )

    def search(self, query):
        status, answer, _, _ = self.server.request("GET", f"/api/search?q={query}")
        self.assertEqual(status, 200)
        return [(hit["id"], hit["page"]) for hit in answer["results"]]

    def remove(self, material_id):
        status, _, _, _ = self.server.request(
            "DELETE", f"/api/materials/{material_id}", cookie=self.cookie
        )
        self.assertEqual(status, 200)

    def test_upload_with_cover_page_count_and_text(self):
        status, uploaded, _, _ = self.send({
            "pageCount": b"3",
            "cover": WEBP,
            "text": json.dumps(["Deadlock needs four conditions.", "", "Banker's algorithm."]).encode(),
        })
        self.assertEqual(status, 201)
        material = uploaded["material"]
        self.addCleanup(lambda: self.server.request(
            "DELETE", f"/api/materials/{material['id']}", cookie=self.cookie))
        self.assertEqual(material["pageCount"], 3)
        _, catalog, _, _ = self.server.request("GET", "/api/catalog")
        self.assertIn(material, catalog["materials"])

        status, _, response, data = self.server.request("GET", material["coverUrl"])
        self.assertEqual((status, data), (200, WEBP))
        self.assertEqual(response.getheader("Content-Type"), "image/webp")
        self.assertEqual(response.getheader("X-Content-Type-Options"), "nosniff")
        self.assertIn("immutable", response.getheader("Cache-Control"))

        status, answer, _, _ = self.server.request("GET", "/api/search?q=banker%27s+algorithm")
        self.assertEqual(status, 200)
        self.assertEqual(answer["query"], "banker's algorithm")
        self.assertEqual(answer["results"], [{
            "id": material["id"], "page": 3, "pages": 1, "snippet": "Banker's algorithm.",
        }])
        self.assertEqual(self.search("deadlock"), [(material["id"], 1)])

        # Replacing the file replaces what describes it.
        status, replaced, _, _ = self.send(
            {"pageCount": b"1", "cover": JPEG, "text": json.dumps(["Paging."]).encode()},
            path=f"/api/materials/{material['id']}/replace-pdf", method="PUT",
        )
        self.assertEqual(status, 200)
        self.assertEqual(replaced["material"]["pageCount"], 1)
        self.assertNotEqual(replaced["material"]["coverUrl"], material["coverUrl"])
        status, _, response, data = self.server.request("GET", replaced["material"]["coverUrl"])
        self.assertEqual((status, data, response.getheader("Content-Type")), (200, JPEG, "image/jpeg"))
        self.assertEqual(self.server.request("GET", material["coverUrl"])[0], 404)
        self.assertEqual(self.search("deadlock"), [])
        self.assertEqual(self.search("paging"), [(material["id"], 1)])

        self.remove(material["id"])
        self.assertEqual(self.search("paging"), [])
        self.assertEqual(self.server.request("GET", replaced["material"]["coverUrl"])[0], 404)

    def test_extras_that_cannot_be_used_are_ignored(self):
        cases = (
            {"pageCount": b"lots", "cover": b"<script>alert(1)</script>", "text": b"not json"},
            {"pageCount": b"9" * 40, "cover": b"", "text": b'{"pages": "text"}'},
            # More digits than Python agrees to turn into a number.
            {"pageCount": b"9" * 5000, "text": b"\xff\xfe"},
            {"pageCount": b"-4", "text": b"[" * 100_000},
            # Text beyond the size an upload may carry is not read at all.
            {"pageCount": "٣".encode(), "text": json.dumps(["zebra " * 200_000]).encode()},
        )
        for extra_files in cases:
            with self.subTest(extra_files=sorted(extra_files)):
                status, uploaded, _, _ = self.send(extra_files, title="Zebra crossing")
                self.assertEqual(status, 201)
                material = uploaded["material"]
                self.assertNotIn("pageCount", material)
                self.assertNotIn("coverUrl", material)
                self.assertEqual(self.search("zebra"), [])
                self.remove(material["id"])

    def test_covers_that_do_not_exist_are_not_found(self):
        for path in (
            "/api/covers/",
            "/api/covers/nothing",
            f"/api/covers/{uuid.uuid4()}/{'0' * 12}",
            f"/api/covers/{uuid.uuid4()}/../../catalog.json",
        ):
            with self.subTest(path=path):
                self.assertEqual(self.server.request("GET", path)[0], 404)

    def test_search_refuses_queries_it_cannot_run(self):
        for query in ("", "a", "%20%20", "x" * 81):
            with self.subTest(query=query):
                status, answer, _, _ = self.server.request("GET", f"/api/search?q={query}")
                self.assertEqual(status, 400)
                self.assertIn("2 to 80 characters", answer["error"])
        self.assertEqual(self.server.request("GET", "/api/search")[0], 400)

    def test_search_is_open_to_students(self):
        status, answer, _, _ = self.server.request("GET", "/api/search?q=nothing+here")
        self.assertEqual((status, answer), (200, {"query": "nothing here", "results": []}))


class SearchLimitTests(test_server.ServerTestCase):
    def test_one_address_cannot_search_without_end(self):
        statuses = [
            self.server.request("GET", "/api/search?q=tree")[0] for _ in range(301)
        ]
        self.assertEqual(statuses[:300], [200] * 300)
        self.assertEqual(statuses[300], 429)
        _, answer, response, _ = self.server.request("GET", "/api/search?q=tree")
        self.assertIn("Too many searches", answer["error"])
        self.assertTrue(response.getheader("Retry-After").isdigit())
        # The rest of the site is not held up.
        self.assertEqual(self.server.request("GET", "/api/catalog")[0], 200)


class StarterLibraryServerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = test_server.PortalServer(starter_documents=True)
        cls.addClassCleanup(cls.server.stop)

    def starters(self):
        _, catalog, _, _ = self.server.request("GET", "/api/catalog")
        found = starter_documents(catalog)
        if not found:
            self.skipTest("the seed lists no starter notes")
        return found

    def test_new_library_lists_what_the_seed_lists(self):
        _, catalog, _, _ = self.server.request("GET", "/api/catalog")
        self.assertEqual(catalog, json.loads(SEED.read_text("utf-8")))

    def test_starter_files_are_served(self):
        material = self.starters()[0]
        status, _, response, data = self.server.request("GET", material["pdfUrl"])
        self.assertEqual((status, len(data)), (200, material["fileSize"]))
        self.assertEqual(response.getheader("Content-Type"), "application/pdf")
        self.assertEqual(response.getheader("X-Content-Type-Options"), "nosniff")
        # A PDF viewer must not inherit the page content policy.
        self.assertIsNone(response.getheader("Content-Security-Policy"))
        status, _, response, data = self.server.request("GET", material["coverUrl"])
        self.assertEqual((status, response.getheader("Content-Type")), (200, "image/webp"))
        # Pages keep the policy.
        _, _, response, _ = self.server.request("GET", "/")
        self.assertIn("default-src 'self'", response.getheader("Content-Security-Policy"))

    def test_starter_documents_are_searchable(self):
        titles = {item["id"]: item["title"] for item in self.starters()}
        if "CPU scheduling algorithms" not in titles.values():
            self.skipTest("the seed no longer lists these notes")
        _, answer, _, _ = self.server.request("GET", "/api/search?q=convoy+effect")
        self.assertIn(
            ("CPU scheduling algorithms", 1),
            [(titles[hit["id"]], hit["page"]) for hit in answer["results"]],
        )


if __name__ == "__main__":
    unittest.main()
