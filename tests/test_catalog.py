"""Catalog rules and the repository that persists them."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from catalog import Catalog
from repository import PortalRepository
from tests.support import PROJECT_ROOT, SEED, write_empty_library

PDF = b"%PDF-1.4\n" + b"x" * 4096 + b"\nstartxref\n0\n%%EOF\n"


class SeedCatalogTests(unittest.TestCase):
    def test_seed_catalog_is_valid(self):
        catalog = Catalog.load(SEED)
        self.assertTrue(catalog.subjects)

    def test_bundled_copy_matches_seed(self):
        # The website falls back to public/catalog.json when the API is
        # down, so it must describe the same library as the seed.
        bundled = json.loads(
            (PROJECT_ROOT / "public" / "catalog.json").read_text("utf-8")
        )
        self.assertEqual(bundled, json.loads(SEED.read_text("utf-8")))


class RepositoryTests(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.directory)
        self.catalog_path = self.directory / "catalog.json"
        write_empty_library(self.catalog_path)
        self.uploads = self.directory / "uploads"
        self.repository = PortalRepository(self.catalog_path, self.uploads)

    def add_pdf(self, subject="Python", folder="Unit 1: Getting Started", content=PDF):
        return self.repository.add_pdf(
            title="Notes",
            subject=subject,
            folder=folder,
            description="",
            file_name="notes.pdf",
            content=content,
        )

    def test_upload_is_stored_and_survives_reload(self):
        material = self.add_pdf()
        self.assertEqual(
            (self.uploads / f"{material.id}.pdf").read_bytes(), PDF
        )
        reloaded = PortalRepository(self.catalog_path, self.uploads)
        self.assertEqual(reloaded.catalog.materials, (material,))

    def test_rejects_files_that_are_not_complete_pdfs(self):
        for content in (b"", b"plain text", PDF[:1000]):
            with self.subTest(content=content[:12]):
                with self.assertRaises(ValueError):
                    self.add_pdf(content=content)
        self.assertEqual(self.repository.catalog.materials, ())

    def test_rejects_upload_to_unknown_folder(self):
        with self.assertRaises(ValueError):
            self.add_pdf(folder="No such folder")
        self.assertFalse(self.uploads.exists() and any(self.uploads.iterdir()))

    def test_folder_rename_moves_its_documents(self):
        material = self.add_pdf()
        self.repository.rename_folder("Python", "Unit 1: Getting Started", "Basics")
        catalog = self.repository.catalog
        self.assertEqual(catalog.materials[0].folder, "Basics")
        self.assertEqual(catalog.materials[0].id, material.id)
        with self.assertRaises(ValueError):
            self.repository.rename_folder("Python", "Basics", "unit 2: decisions & loops")

    def test_subject_rename_moves_its_documents(self):
        self.add_pdf()
        self.repository.update_subject(
            "Python", name="Python 3", code="PY-101", description="", icon="py"
        )
        self.assertEqual(
            self.repository.catalog.materials[0].subject, "Python 3"
        )
        with self.assertRaises(ValueError):
            self.repository.update_subject(
                "Python 3", name="c++", code="PY-101", description="", icon="py"
            )

    def test_document_can_move_to_another_subject(self):
        material = self.add_pdf()
        moved = self.repository.update_material(
            material.id,
            title="Notes",
            subject="C++",
            folder="Unit 3: Pointers, Memory & Structures",
            description="",
        )
        self.assertEqual((moved.subject, moved.folder), ("C++", "Unit 3: Pointers, Memory & Structures"))
        with self.assertRaises(ValueError):
            self.repository.update_material(
                material.id,
                title="Notes",
                subject="Python",
                folder="Unit 3: Pointers, Memory & Structures",
                description="",
            )

    def test_deleting_a_subject_removes_documents_and_files(self):
        material = self.add_pdf()
        self.assertEqual(self.repository.delete_subject("Python"), 1)
        self.assertFalse((self.uploads / f"{material.id}.pdf").exists())
        self.assertEqual(self.repository.catalog.materials, ())

    def test_last_subject_cannot_be_deleted(self):
        names = [subject.name for subject in self.repository.catalog.subjects]
        for name in names[:-1]:
            self.repository.delete_subject(name)
        with self.assertRaises(ValueError):
            self.repository.delete_subject(names[-1])

    def test_replacing_a_pdf_keeps_the_document_identity(self):
        material = self.add_pdf()
        replacement = PDF.replace(b"x", b"y")
        updated = self.repository.replace_pdf(
            material.id, file_name="new.pdf", content=replacement
        )
        self.assertEqual(updated.id, material.id)
        self.assertEqual(
            (self.uploads / f"{material.id}.pdf").read_bytes(), replacement
        )


if __name__ == "__main__":
    unittest.main()
