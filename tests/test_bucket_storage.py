"""The catalog, the PDFs and teacher accounts when a bucket keeps them."""

import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import unittest
import uuid
from pathlib import Path
from unittest import mock

import teachers
from object_store import CATALOG_KEY, TEACHERS_KEY, document_key, sync_at_startup
from repository import PortalRepository
from teachers import TeacherAccountStore
from tests import test_server
from tests.fake_s3 import FakeS3
from tests.support import write_empty_library

PDF = test_server.PDF
OTHER_PDF = b"%PDF-1.4\n" + b"y" * 4096 + b"\nstartxref\n0\n%%EOF\n"


class BucketTestCase(unittest.TestCase):
    def setUp(self):
        self.fake = FakeS3()
        self.addCleanup(self.fake.close)
        self.store = self.fake.store()
        self.directory = self.new_directory()

    def new_directory(self):
        directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, directory)
        return directory


class RepositoryWithBucketTests(BucketTestCase):
    def setUp(self):
        super().setUp()
        self.catalog_path = self.directory / "catalog.json"
        write_empty_library(self.catalog_path)
        self.uploads = self.directory / "uploads"
        self.repository = PortalRepository(self.catalog_path, self.uploads, self.store)

    def add_pdf(self, folder="Unit 1: Getting Started", content=PDF):
        return self.repository.add_pdf(
            title="Notes",
            subject="Python",
            folder=folder,
            description="",
            file_name="notes.pdf",
            content=content,
        )

    def lose_local_copy(self, material):
        (self.uploads / f"{material.id}.pdf").unlink()

    def bucket_materials(self):
        return json.loads(self.fake.objects[CATALOG_KEY])["materials"]

    def restart(self):
        """Start again the way server.py does, on a disk that kept nothing."""
        directory = self.new_directory()
        outcome = sync_at_startup(
            self.store,
            catalog_path=directory / "catalog.json",
            teachers_path=directory / "teachers.json",
            upload_dir=directory / "uploads",
        )
        repository = PortalRepository(
            directory / "catalog.json", directory / "uploads", self.store
        )
        return outcome, repository

    def test_reports_where_uploads_are_kept(self):
        self.assertEqual(self.repository.storage, "s3")
        local = PortalRepository(self.catalog_path, self.uploads)
        self.assertEqual(local.storage, "local")

    def test_upload_goes_to_the_bucket(self):
        material = self.add_pdf()
        key = document_key(material.id)
        self.assertEqual(self.fake.objects[key], PDF)
        self.assertEqual(self.fake.content_types[key], "application/pdf")
        self.assertEqual([item["id"] for item in self.bucket_materials()], [material.id])
        # The PDF goes up before the catalog that lists it, so the bucket
        # never names a document it does not hold.
        self.assertEqual(self.fake.calls("PUT"), [("PUT", key), ("PUT", CATALOG_KEY)])
        # The local disk holds the same thing: it is the cache.
        self.assertEqual(self.catalog_path.read_bytes(), self.fake.objects[CATALOG_KEY])
        self.assertEqual((self.uploads / f"{material.id}.pdf").read_bytes(), PDF)

    def test_deleting_a_document_removes_its_object(self):
        material = self.add_pdf()
        self.repository.delete_material(material.id)
        self.assertEqual(list(self.fake.objects), [CATALOG_KEY])
        self.assertEqual(self.bucket_materials(), [])

    def test_deleting_a_subject_removes_every_object_in_it(self):
        self.add_pdf()
        self.add_pdf(folder="Unit 2: Decisions & Loops")
        self.assertEqual(self.repository.delete_subject("Python"), 2)
        self.assertEqual(list(self.fake.objects), [CATALOG_KEY])

    def test_catalog_changes_reach_the_bucket(self):
        self.repository.add_folder("Python", "Chapter 9")
        self.assertEqual(self.fake.objects[CATALOG_KEY], self.catalog_path.read_bytes())
        self.assertIn("Chapter 9", self.fake.objects[CATALOG_KEY].decode("utf-8"))

    def test_file_lost_from_the_disk_is_fetched_back(self):
        material = self.add_pdf()
        self.lose_local_copy(material)
        found, path = self.repository.uploaded_file(material.id)
        self.assertEqual((found, path.read_bytes()), (material, PDF))
        # It is cached again: opening it once more asks the bucket nothing.
        self.repository.uploaded_file(material.id)
        self.assertEqual(self.fake.calls("GET"), [("GET", document_key(material.id))])
        self.assertEqual(os.listdir(self.uploads), [f"{material.id}.pdf"])

    def test_restart_on_an_empty_disk_brings_everything_back(self):
        material = self.add_pdf()
        self.repository.add_folder("Python", "Chapter 9")
        outcome, restarted = self.restart()
        self.assertEqual(outcome["catalog"], "restored")
        self.assertEqual(restarted.catalog, self.repository.catalog)
        found, path = restarted.uploaded_file(material.id)
        self.assertEqual((found, path.read_bytes()), (material, PDF))

    def test_refused_upload_changes_nothing(self):
        on_disk = self.catalog_path.read_bytes()
        self.fake.fail("PUT", "documents/*", times=2)
        with self.assertRaises(OSError):
            self.add_pdf()
        self.assertEqual(self.repository.catalog.materials, ())
        self.assertEqual(self.catalog_path.read_bytes(), on_disk)
        self.assertFalse(self.uploads.exists())
        self.assertEqual(self.fake.objects, {})

    def test_upload_is_taken_back_when_the_catalog_cannot_be_saved(self):
        on_disk = self.catalog_path.read_bytes()
        self.fake.fail("PUT", CATALOG_KEY, times=2)
        with self.assertRaises(OSError):
            self.add_pdf()
        self.assertEqual(self.repository.catalog.materials, ())
        self.assertEqual(self.catalog_path.read_bytes(), on_disk)
        self.assertEqual(os.listdir(self.uploads), [])
        self.assertEqual(self.fake.objects, {})
        self.assertEqual(len(self.fake.calls("DELETE")), 1)

    def test_refused_catalog_change_is_not_applied(self):
        before = self.repository.catalog
        on_disk = self.catalog_path.read_bytes()
        self.fake.fail("PUT", CATALOG_KEY, times=2)
        with self.assertRaises(OSError):
            self.repository.add_folder("Python", "Chapter 9")
        self.assertIs(self.repository.catalog, before)
        self.assertEqual(self.catalog_path.read_bytes(), on_disk)

    def test_full_disk_does_not_leave_the_bucket_ahead(self):
        self.repository.add_folder("Python", "Chapter 8")
        in_bucket = dict(self.fake.objects)
        with mock.patch.object(
            PortalRepository, "_atomic_write", side_effect=OSError("disk full")
        ):
            with self.assertRaises(OSError):
                self.repository.add_folder("Python", "Chapter 9")
            with self.assertRaises(OSError):
                self.add_pdf()
        # What the bucket accepted first was put back or taken out again.
        self.assertEqual(self.fake.objects, in_bucket)
        self.assertEqual(self.repository.catalog.materials, ())

    def test_replacing_a_pdf_replaces_the_object(self):
        material = self.add_pdf()
        self.repository.replace_pdf(material.id, file_name="new.pdf", content=OTHER_PDF)
        self.assertEqual(self.fake.objects[document_key(material.id)], OTHER_PDF)
        self.assertEqual(self.bucket_materials()[0]["fileName"], "new.pdf")
        _, restarted = self.restart()
        _, path = restarted.uploaded_file(material.id)
        self.assertEqual(path.read_bytes(), OTHER_PDF)

    def test_failed_replace_keeps_the_old_pdf_even_after_a_restart(self):
        material = self.add_pdf()
        # After a restart the only copy of the old PDF is in the bucket.
        self.lose_local_copy(material)
        self.fake.fail("PUT", CATALOG_KEY, times=2)
        with self.assertRaises(OSError):
            self.repository.replace_pdf(
                material.id, file_name="new.pdf", content=OTHER_PDF
            )
        self.assertEqual(self.fake.objects[document_key(material.id)], PDF)
        self.assertEqual(self.repository.catalog.materials, (material,))
        _, path = self.repository.uploaded_file(material.id)
        self.assertEqual(path.read_bytes(), PDF)

    def test_simultaneous_requests_for_a_lost_file_all_get_it(self):
        material = self.add_pdf()
        self.lose_local_copy(material)
        readers = 6
        start = threading.Barrier(readers)
        fetched = threading.Barrier(readers)
        download = self.store.download
        results = []

        def download_then_wait(key, destination):
            found = download(key, destination)
            # Hold every request until each has fetched a copy of its own,
            # so that they really do race to put the file in place.
            fetched.wait(timeout=10)
            return found

        def open_document():
            try:
                start.wait(timeout=10)
                _, path = self.repository.uploaded_file(material.id)
                results.append(path.read_bytes())
            except Exception as error:
                results.append(error)

        with mock.patch.object(self.store, "download", download_then_wait):
            threads = [threading.Thread(target=open_document) for _ in range(readers)]
            for thread in threads:
                thread.start()
            for thread in threads:
                thread.join(timeout=30)
        self.assertEqual(results, [PDF] * readers)
        self.assertEqual(len(self.fake.calls("GET")), readers)
        self.assertEqual(os.listdir(self.uploads), [f"{material.id}.pdf"])

    def test_failed_request_does_not_spoil_another_requests_download(self):
        material = self.add_pdf()
        self.lose_local_copy(material)
        download = self.store.download
        first_has_its_copy = threading.Event()
        second_has_failed = threading.Event()
        results = []

        def download_then_wait(key, destination):
            found = download(key, destination)
            first_has_its_copy.set()
            second_has_failed.wait(timeout=10)
            return found

        def open_document():
            try:
                _, path = self.repository.uploaded_file(material.id)
                results.append(path.read_bytes())
            except Exception as error:
                results.append(error)

        first = threading.Thread(target=open_document)
        with mock.patch.object(self.store, "download", download_then_wait):
            first.start()
            self.assertTrue(first_has_its_copy.wait(timeout=10))
            # A second request arrives now and finds the bucket unreachable.
            with mock.patch.object(
                self.store, "download", side_effect=OSError("bucket down")
            ):
                with self.assertRaises(OSError):
                    self.repository.uploaded_file(material.id)
            second_has_failed.set()
            first.join(timeout=30)
        self.assertEqual(results, [PDF])
        self.assertEqual(os.listdir(self.uploads), [f"{material.id}.pdf"])

    def test_restore_does_not_bring_back_a_deleted_document(self):
        material = self.add_pdf()
        self.lose_local_copy(material)
        download = self.store.download

        def download_then_delete(key, destination):
            found = download(key, destination)
            # The document is deleted while its PDF is on the way down.
            self.repository.delete_material(material.id)
            return found

        with mock.patch.object(self.store, "download", download_then_delete):
            self.assertIsNone(self.repository.uploaded_file(material.id))
        self.assertEqual(os.listdir(self.uploads), [])

    def test_restore_does_not_overwrite_a_newer_pdf(self):
        material = self.add_pdf()
        self.lose_local_copy(material)
        download = self.store.download

        def download_then_replace(key, destination):
            found = download(key, destination)
            # The PDF is replaced while the old one is on the way down.
            self.repository.replace_pdf(
                material.id, file_name="new.pdf", content=OTHER_PDF
            )
            return found

        with mock.patch.object(self.store, "download", download_then_replace):
            _, path = self.repository.uploaded_file(material.id)
        self.assertEqual(path.read_bytes(), OTHER_PDF)
        self.assertEqual(os.listdir(self.uploads), [f"{material.id}.pdf"])

    def test_document_missing_from_the_bucket_is_not_found(self):
        material = self.add_pdf()
        self.lose_local_copy(material)
        del self.fake.objects[document_key(material.id)]
        with self.assertLogs("repository", "WARNING") as logs:
            self.assertIsNone(self.repository.uploaded_file(material.id))
        self.assertIn(material.id, logs.output[0])
        self.assertEqual(os.listdir(self.uploads), [])

    def test_lost_file_cannot_be_served_while_the_bucket_is_down(self):
        material = self.add_pdf()
        self.lose_local_copy(material)
        self.fake.fail("GET", "documents/*", times=2)
        with self.assertRaises(OSError):
            self.repository.uploaded_file(material.id)
        self.assertEqual(os.listdir(self.uploads), [])
        # As soon as the bucket answers again, so does the document.
        _, path = self.repository.uploaded_file(material.id)
        self.assertEqual(path.read_bytes(), PDF)

    def test_only_documents_in_the_catalog_are_looked_up(self):
        self.assertIsNone(self.repository.uploaded_file(str(uuid.uuid4())))
        self.assertIsNone(self.repository.uploaded_file("../catalog"))
        self.assertEqual(self.fake.requests, [])

    def test_delete_succeeds_when_the_object_cannot_be_removed(self):
        material = self.add_pdf()
        self.fake.fail("DELETE", "documents/*", times=2)
        with self.assertLogs("repository", "WARNING") as logs:
            self.repository.delete_material(material.id)
        self.assertEqual(self.repository.catalog.materials, ())
        self.assertEqual(self.bucket_materials(), [])
        self.assertFalse((self.uploads / f"{material.id}.pdf").exists())
        self.assertIn(document_key(material.id), logs.output[0])
        self.assertNotIn(self.fake.secret_access_key, "".join(logs.output))


class TeacherAccountsWithBucketTests(BucketTestCase):
    def setUp(self):
        super().setUp()
        # The real work factor makes every hash take a noticeable moment.
        patcher = mock.patch.object(teachers, "PASSWORD_HASH_ITERATIONS", 100_000)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = self.directory / "teachers.json"
        self.accounts = TeacherAccountStore(self.path, store=self.store)

    def register(self, username="asha", password="correct horse"):
        return self.accounts.register(
            name="Asha Rao",
            username=username,
            password=password,
            confirm_password=password,
        )

    def restart(self):
        """Start again the way server.py does, on a disk that kept nothing."""
        directory = self.new_directory()
        outcome = sync_at_startup(
            self.store,
            catalog_path=directory / "catalog.json",
            teachers_path=directory / "teachers.json",
            upload_dir=directory / "uploads",
        )
        accounts = TeacherAccountStore(directory / "teachers.json", store=self.store)
        return outcome, accounts, directory / "teachers.json"

    def test_accounts_survive_a_restart_on_an_empty_disk(self):
        self.register()
        self.assertEqual(self.fake.objects[TEACHERS_KEY], self.path.read_bytes())
        self.assertEqual(self.fake.content_types[TEACHERS_KEY], "application/json")
        self.assertNotIn(b"correct horse", self.fake.objects[TEACHERS_KEY])

        outcome, restarted, restored_path = self.restart()
        self.assertEqual(outcome["teachers"], "restored")
        self.assertTrue(restarted.verify("asha", "correct horse"))
        self.assertFalse(restarted.verify("asha", "wrong password"))
        # The file holds password hashes, so it comes back private.
        self.assertEqual(stat.S_IMODE(restored_path.stat().st_mode), 0o600)

    def test_password_change_and_removal_reach_the_bucket(self):
        self.register()
        self.accounts.change_password(
            "asha",
            current_password="correct horse",
            new_password="another secret",
            confirm_password="another secret",
        )
        _, restarted, _ = self.restart()
        self.assertTrue(restarted.verify("asha", "another secret"))
        self.assertFalse(restarted.verify("asha", "correct horse"))

        self.accounts.delete("asha")
        self.assertEqual(json.loads(self.fake.objects[TEACHERS_KEY]), {"teachers": []})

    def test_refused_save_changes_nothing(self):
        self.fake.fail("PUT", TEACHERS_KEY, times=2)
        with self.assertRaises(OSError):
            self.register()
        self.assertEqual(self.accounts.public_records(), [])
        self.assertFalse(self.path.exists())
        self.assertEqual(self.fake.objects, {})

    def test_full_disk_does_not_leave_the_bucket_ahead(self):
        self.register()
        in_bucket = dict(self.fake.objects)
        with mock.patch.object(
            TeacherAccountStore, "_write_file", side_effect=OSError("disk full")
        ):
            with self.assertRaises(OSError):
                self.register(username="ravi")
        self.assertEqual(self.fake.objects, in_bucket)
        self.assertEqual(
            [record["username"] for record in self.accounts.public_records()],
            ["asha"],
        )


class StartupSyncTests(BucketTestCase):
    def setUp(self):
        super().setUp()
        self.catalog_path = self.directory / "catalog.json"
        self.teachers_path = self.directory / "teachers.json"
        self.uploads = self.directory / "uploads"

    def sync(self):
        return sync_at_startup(
            self.store,
            catalog_path=self.catalog_path,
            teachers_path=self.teachers_path,
            upload_dir=self.uploads,
        )

    def test_bucket_wins_over_local_files(self):
        self.fake.objects[CATALOG_KEY] = b'{"from": "bucket"}'
        self.fake.objects[TEACHERS_KEY] = b'{"teachers": []}'
        self.catalog_path.write_bytes(b'{"from": "disk"}')
        self.teachers_path.write_bytes(b"left over")
        self.assertEqual(self.sync(), {"catalog": "restored", "teachers": "restored"})
        self.assertEqual(self.catalog_path.read_bytes(), b'{"from": "bucket"}')
        self.assertEqual(self.teachers_path.read_bytes(), b'{"teachers": []}')
        self.assertEqual(self.fake.calls("PUT"), [])

    def test_first_start_copies_local_data_to_the_bucket(self):
        document_id = str(uuid.uuid4())
        self.uploads.mkdir()
        (self.uploads / f"{document_id}.pdf").write_bytes(PDF)
        (self.uploads / "stray.pdf").write_bytes(b"not a document of ours")
        (self.uploads / f".{document_id}.pdf.0a1b.tmp").write_bytes(b"half written")
        self.catalog_path.write_bytes(b'{"from": "disk"}')
        self.teachers_path.write_bytes(b'{"teachers": []}')

        self.assertEqual(self.sync(), {"catalog": "uploaded", "teachers": "uploaded"})
        self.assertEqual(self.fake.objects, {
            document_key(document_id): PDF,
            CATALOG_KEY: b'{"from": "disk"}',
            TEACHERS_KEY: b'{"teachers": []}',
        })
        # PDFs first: a catalog in the bucket means its documents are too.
        self.assertEqual(self.fake.calls("PUT"), [
            ("PUT", document_key(document_id)),
            ("PUT", CATALOG_KEY),
            ("PUT", TEACHERS_KEY),
        ])
        # From then on the bucket is the source and nothing is copied again.
        self.assertEqual(self.sync(), {"catalog": "restored", "teachers": "restored"})
        self.assertEqual(len(self.fake.calls("PUT")), 3)

    def test_nothing_anywhere_is_left_as_it_is(self):
        self.assertEqual(self.sync(), {"catalog": "absent", "teachers": "absent"})
        self.assertEqual(self.fake.objects, {})
        self.assertEqual(os.listdir(self.directory), [])

    def test_interrupted_first_copy_is_done_again(self):
        document_id = str(uuid.uuid4())
        self.uploads.mkdir()
        (self.uploads / f"{document_id}.pdf").write_bytes(PDF)
        self.catalog_path.write_bytes(b'{"from": "disk"}')
        self.fake.fail("PUT", "documents/*", times=2)
        with self.assertRaises(OSError):
            self.sync()
        # No catalog went up, so the next start does not trust the bucket.
        self.assertEqual(self.fake.objects, {})
        self.assertEqual(self.sync()["catalog"], "uploaded")
        self.assertEqual(self.fake.objects[document_key(document_id)], PDF)

    def test_bucket_that_cannot_be_read_stops_the_start(self):
        self.fake.objects[CATALOG_KEY] = b'{"from": "bucket"}'
        self.catalog_path.write_bytes(b'{"from": "disk"}')
        self.fake.fail("GET", CATALOG_KEY, times=2)
        with self.assertRaises(OSError):
            self.sync()
        # The local copy must not be sent up over a catalog that could
        # not be read just now.
        self.assertEqual(self.fake.objects[CATALOG_KEY], b'{"from": "bucket"}')
        self.assertEqual(self.fake.calls("PUT"), [])
        self.assertEqual(self.catalog_path.read_bytes(), b'{"from": "disk"}')


class ServerWithBucketTests(unittest.TestCase):
    def setUp(self):
        self.fake = FakeS3()
        self.addCleanup(self.fake.close)

    def start(self, **extra_environment):
        server = test_server.PortalServer(
            **self.fake.environment(**extra_environment)
        )
        self.addCleanup(server.stop)
        return server

    def upload(self, server):
        raw, content_type = test_server.upload_form(
            {"title": "Notes", "subject": "Python", "folder": "Unit 1: Getting Started"}, PDF
        )
        status, uploaded, _, _ = server.request(
            "POST", "/api/upload", raw=raw, content_type=content_type,
            cookie=server.sign_in(),
        )
        self.assertEqual(status, 201)
        return uploaded["material"]["id"]

    def run_server(self, **extra_environment):
        """Run a server that is expected to refuse to start."""
        directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, directory)
        environment = {
            name: value for name, value in os.environ.items()
            if not name.startswith("CS_PORTAL_")
        }
        environment.update(
            CS_PORTAL_DATA_FILE=str(directory / "catalog.json"),
            CS_PORTAL_TEACHER_ACCOUNTS_FILE=str(directory / "teachers.json"),
            CS_PORTAL_UPLOAD_ROOT=str(directory / "uploads"),
            CS_PORTAL_SESSIONS_FILE=str(directory / "sessions.json"),
            CS_PORTAL_AUDIT_LOG_FILE=str(directory / "audit.log"),
            **extra_environment,
        )
        result = subprocess.run(
            [sys.executable, "server.py", "--port", "0"],
            cwd=test_server.PROJECT_ROOT, env=environment, capture_output=True,
            text=True, timeout=30,
        )
        return result, directory

    def test_health_and_start_up_line_name_the_bucket(self):
        server = self.start()
        _, health, _, _ = server.request("GET", "/api/health")
        self.assertEqual((health["status"], health["mode"], health["storage"]),
                         ("ok", "local", "s3"))
        line = server.process.stdout.readline()
        self.assertIn('Uploads are stored in S3 bucket "portal-test"', line)
        self.assertNotIn(self.fake.secret_access_key, line)

    def test_uploads_survive_a_restart_on_an_empty_disk(self):
        first = self.start()
        document_id = self.upload(first)
        self.assertEqual(self.fake.objects[document_key(document_id)], PDF)
        # Stopping also removes every file the server kept, the way a free
        # host wipes its disk.
        first.stop()
        self.assertFalse(first.directory.exists())

        second = self.start()
        _, catalog, _, _ = second.request("GET", "/api/catalog")
        self.assertEqual([item["id"] for item in catalog["materials"]], [document_id])
        path = f"/api/files/{document_id}"
        status, _, response, data = second.request(
            "GET", path, headers={"Range": "bytes=10-19"}
        )
        self.assertEqual((status, data), (206, PDF[10:20]))
        self.assertEqual(response.getheader("Content-Range"), f"bytes 10-19/{len(PDF)}")
        status, _, _, data = second.request("GET", path)
        self.assertEqual((status, data), (200, PDF))

        status, _, _, _ = second.request(
            "DELETE", f"/api/materials/{document_id}", cookie=second.sign_in()
        )
        self.assertEqual(status, 200)
        self.assertNotIn(document_key(document_id), self.fake.objects)
        status, _, _, _ = second.request("GET", path)
        self.assertEqual(status, 404)

    def test_teacher_accounts_survive_a_restart(self):
        account = {"username": "asha", "password": "password123"}
        first = self.start(CS_PORTAL_TEACHER_INVITE_CODE=test_server.INVITE_CODE)
        status, _, _, _ = first.request("POST", "/api/teachers", body={
            **account, "name": "Asha Rao", "confirmPassword": "password123",
            "inviteCode": test_server.INVITE_CODE,
        })
        self.assertEqual(status, 201)
        first.stop()

        second = self.start()
        cookie = second.sign_in(account)
        _, session, _, _ = second.request("GET", "/api/session", cookie=cookie)
        self.assertEqual((session["username"], session["role"]), ("asha", "teacher"))

    def test_lost_file_answers_503_while_the_bucket_is_down(self):
        server = self.start()
        document_id = self.upload(server)
        (server.directory / "uploads" / f"{document_id}.pdf").unlink()
        self.fake.fail("GET", "documents/*", times=2)
        path = f"/api/files/{document_id}"
        status, answer, response, _ = server.request("GET", path)
        self.assertEqual((status, response.getheader("Retry-After")), (503, "10"))
        self.assertNotIn(self.fake.secret_access_key, json.dumps(answer))
        status, _, _, data = server.request("GET", path)
        self.assertEqual((status, data), (200, PDF))

    def test_refused_upload_is_reported_and_leaves_no_document(self):
        server = self.start()
        self.fake.fail("PUT", "documents/*", times=2)
        raw, content_type = test_server.upload_form(
            {"title": "Notes", "subject": "Python", "folder": "Unit 1: Getting Started"}, PDF
        )
        status, answer, _, _ = server.request(
            "POST", "/api/upload", raw=raw, content_type=content_type,
            cookie=server.sign_in(),
        )
        self.assertEqual(status, 500)
        self.assertNotIn(self.fake.bucket, json.dumps(answer))
        _, catalog, _, _ = server.request("GET", "/api/catalog")
        self.assertEqual(catalog["materials"], [])
        self.assertEqual(self.fake.objects, {})

    def test_bucket_that_cannot_be_used_stops_the_start(self):
        cases = (
            ({"CS_PORTAL_S3_SECRET_ACCESS_KEY": "not-the-right-secret"},
             "secret access key"),
            ({"CS_PORTAL_S3_BUCKET": "another-bucket"}, "CS_PORTAL_S3_BUCKET"),
        )
        for overrides, hint in cases:
            with self.subTest(**overrides):
                result, directory = self.run_server(
                    **self.fake.environment(**overrides)
                )
                self.assertNotEqual(result.returncode, 0)
                self.assertEqual(result.stdout, "")
                # One line that says what to fix, and never the secret.
                self.assertEqual(len(result.stderr.splitlines()), 1)
                self.assertIn("Cannot start with S3 storage", result.stderr)
                self.assertIn(hint, result.stderr)
                self.assertNotIn(self.fake.secret_access_key, result.stderr)
                self.assertNotIn("not-the-right-secret", result.stderr)
                # Nothing was seeded: the next start begins from the bucket.
                self.assertEqual(os.listdir(directory), [])

    def test_partial_configuration_stops_the_start(self):
        result, directory = self.run_server(
            CS_PORTAL_S3_BUCKET="portal",
            CS_PORTAL_S3_SECRET_ACCESS_KEY="very-secret-value",
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertIn("CS_PORTAL_S3_ENDPOINT", result.stderr)
        self.assertIn("CS_PORTAL_S3_ACCESS_KEY_ID", result.stderr)
        self.assertNotIn("very-secret-value", result.stderr)
        self.assertEqual(os.listdir(directory), [])


class ServerWithoutBucketTests(unittest.TestCase):
    def test_nothing_changes_while_the_variables_are_unset(self):
        server = test_server.PortalServer()
        self.addCleanup(server.stop)
        _, health, _, _ = server.request("GET", "/api/health")
        self.assertEqual((health["mode"], health["storage"]), ("local", "local"))
        self.assertEqual(
            server.process.stdout.readline(),
            "Uploads are stored locally. Press Ctrl+C to stop.\n",
        )


if __name__ == "__main__":
    unittest.main()
