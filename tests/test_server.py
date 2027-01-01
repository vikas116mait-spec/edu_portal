"""End-to-end checks against a real server process on temporary data."""

import http.client
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

from tests.support import EMPTY_SEED, PROJECT_ROOT

PDF = b"%PDF-1.4\n" + bytes(range(256)) * 40 + b"\nstartxref\n0\n%%EOF\n"
ADMIN = {"username": "teacher123", "password": "admin@321"}
INVITE_CODE = "classroom-secret-42"
PORTAL_VARIABLES = (
    "CS_PORTAL_", "PORT",
)


class PortalServer:
    """Run server.py on a free port with every data path in a temp folder.

    The library starts with the seed's subjects and no documents, unless
    `starter_documents` asks for the seed exactly as it ships.
    """

    def __init__(self, *, starter_documents=False, **extra_environment):
        self.directory = Path(tempfile.mkdtemp())
        environment = {
            name: value for name, value in os.environ.items()
            if not name.startswith(PORTAL_VARIABLES[0]) and name != "PORT"
        }
        if not starter_documents:
            environment["CS_PORTAL_SEED_FILE"] = str(EMPTY_SEED)
        environment.update(
            CS_PORTAL_DATA_FILE=str(self.directory / "catalog.json"),
            CS_PORTAL_TEACHER_ACCOUNTS_FILE=str(self.directory / "teachers.json"),
            CS_PORTAL_UPLOAD_ROOT=str(self.directory / "uploads"),
            CS_PORTAL_SESSIONS_FILE=str(self.directory / "sessions.json"),
            CS_PORTAL_AUDIT_LOG_FILE=str(self.directory / "audit.log"),
            **extra_environment,
        )
        self.process = subprocess.Popen(
            [sys.executable, "server.py", "--port", "0"],
            cwd=PROJECT_ROOT,
            env=environment,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            text=True,
        )
        # The first line printed is "CS Core Portal: http://host:port".
        first_line = self.process.stdout.readline()
        if "http://" not in first_line:
            self.stop()
            raise RuntimeError(f"Server did not start: {first_line!r}")
        self.port = int(first_line.rsplit(":", 1)[1])

    def stop(self):
        self.process.terminate()
        try:
            self.process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.process.kill()
            self.process.wait()
        self.process.stdout.close()
        shutil.rmtree(self.directory, ignore_errors=True)

    def request(self, method, path, *, body=None, cookie=None, headers=None,
                raw=None, content_type=None):
        """Return (status, parsed JSON or None, response, raw bytes)."""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=30)
        request_headers = dict(headers or {})
        if cookie:
            request_headers["Cookie"] = cookie
        data = None
        if body is not None:
            data = json.dumps(body).encode("utf-8")
            request_headers["Content-Type"] = "application/json"
        if raw is not None:
            data = raw
            request_headers["Content-Type"] = content_type
        try:
            connection.request(method, path, body=data, headers=request_headers)
            response = connection.getresponse()
            payload = response.read()
        finally:
            connection.close()
        try:
            parsed = json.loads(payload)
        except ValueError:
            parsed = None
        return response.status, parsed, response, payload

    def sign_in(self, credentials=ADMIN):
        status, _, response, _ = self.request("POST", "/api/session", body=credentials)
        if status != 200:
            raise AssertionError(f"Sign-in failed with {status}")
        return response.getheader("Set-Cookie").split(";")[0]


def upload_form(fields, content, file_name="notes.pdf", extra_files=None):
    """Build a multipart upload; `extra_files` maps part names to bytes."""
    boundary = uuid.uuid4().hex
    parts = [
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"\r\n\r\n'
        f"{value}\r\n".encode("utf-8")
        for name, value in fields.items()
    ]
    parts.extend(
        f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
        f'filename="{name}"\r\nContent-Type: application/octet-stream\r\n\r\n'.encode("utf-8")
        + data + b"\r\n"
        for name, data in (extra_files or {}).items()
    )
    parts.append(
        f'--{boundary}\r\nContent-Disposition: form-data; name="pdf"; '
        f'filename="{file_name}"\r\nContent-Type: application/pdf\r\n\r\n'.encode("utf-8")
        + content
        + f"\r\n--{boundary}--\r\n".encode("utf-8")
    )
    return b"".join(parts), f"multipart/form-data; boundary={boundary}"


class ServerTestCase(unittest.TestCase):
    environment = {}

    @classmethod
    def setUpClass(cls):
        cls.server = PortalServer(**cls.environment)
        cls.addClassCleanup(cls.server.stop)

    def upload(self, cookie, subject="Python", folder="Unit 1: Getting Started",
               content=PDF, title="Notes"):
        raw, content_type = upload_form(
            {"title": title, "subject": subject, "folder": folder}, content
        )
        return self.server.request(
            "POST", "/api/upload", raw=raw, content_type=content_type, cookie=cookie
        )


class PublicAccessTests(ServerTestCase):
    def test_pages_send_security_headers(self):
        _, _, response, _ = self.server.request("GET", "/")
        self.assertIn("default-src 'self'", response.getheader("Content-Security-Policy"))
        self.assertEqual(response.getheader("X-Content-Type-Options"), "nosniff")
        self.assertEqual(response.getheader("X-Frame-Options"), "DENY")

    def test_catalog_is_public(self):
        status, catalog, _, _ = self.server.request("GET", "/api/catalog")
        self.assertEqual(status, 200)
        self.assertTrue(catalog["subjects"])

    def test_anonymous_visitors_cannot_change_content(self):
        attempts = (
            ("POST", "/api/subjects"),
            ("PUT", "/api/subjects"),
            ("DELETE", "/api/subjects"),
            ("POST", "/api/folders"),
            ("PUT", "/api/folders"),
            ("DELETE", "/api/folders"),
            ("POST", "/api/upload"),
            ("PUT", f"/api/materials/{uuid.uuid4()}"),
            ("DELETE", f"/api/materials/{uuid.uuid4()}"),
            ("PUT", "/api/account/password"),
            ("GET", "/api/teachers"),
            ("DELETE", "/api/teachers"),
        )
        for method, path in attempts:
            with self.subTest(method=method, path=path):
                status, _, _, _ = self.server.request(method, path, body={})
                self.assertEqual(status, 401)

    def test_admin_page_redirects_signed_out_visitors(self):
        status, _, response, _ = self.server.request("GET", "/admin/")
        self.assertEqual((status, response.getheader("Location")), (303, "/login/"))

    def test_registration_is_off_without_an_invite_code(self):
        _, session, _, _ = self.server.request("GET", "/api/session")
        self.assertFalse(session["registrationEnabled"])
        status, _, _, _ = self.server.request("POST", "/api/teachers", body={
            "name": "Asha", "username": "asha", "password": "password123",
            "confirmPassword": "password123", "inviteCode": INVITE_CODE,
        })
        self.assertEqual(status, 403)

    def test_cross_origin_changes_are_refused(self):
        status, _, _, _ = self.server.request(
            "POST", "/api/session", body=ADMIN,
            headers={"Origin": "https://evil.example"},
        )
        self.assertEqual(status, 403)

    def test_files_outside_the_public_folder_are_not_served(self):
        for path in ("/../server.py", "/%2e%2e/server.py", "/..%2fdata/demo.json"):
            with self.subTest(path=path):
                status, _, _, _ = self.server.request("GET", path)
                self.assertEqual(status, 404)


class ContentManagementTests(ServerTestCase):
    def setUp(self):
        self.cookie = self.server.sign_in()

    def test_session_reports_the_signed_in_administrator(self):
        _, session, _, _ = self.server.request("GET", "/api/session", cookie=self.cookie)
        self.assertEqual(
            (session["authenticated"], session["username"], session["role"]),
            (True, "teacher123", "admin"),
        )

    def test_document_lifecycle(self):
        request = self.server.request
        status, _, _, _ = request("POST", "/api/subjects", cookie=self.cookie, body={
            "name": "Graphics", "code": "CG-1", "description": "", "icon": "*",
            "firstFolder": "Unit 1",
        })
        self.assertEqual(status, 201)
        status, uploaded, _, _ = self.upload(self.cookie, "Graphics", "Unit 1")
        self.assertEqual(status, 201)
        document_id = uploaded["material"]["id"]

        status, _, _, _ = request("PUT", "/api/folders", cookie=self.cookie, body={
            "subject": "Graphics", "folder": "Unit 1", "newName": "Unit One",
        })
        self.assertEqual(status, 200)
        status, _, _, _ = request("PUT", "/api/subjects", cookie=self.cookie, body={
            "subject": "Graphics", "name": "Computer Graphics", "code": "CG-401",
            "description": "", "icon": "#",
        })
        self.assertEqual(status, 200)
        _, catalog, _, _ = request("GET", "/api/catalog")
        document = next(m for m in catalog["materials"] if m["id"] == document_id)
        self.assertEqual(
            (document["subject"], document["folder"]),
            ("Computer Graphics", "Unit One"),
        )

        status, moved, _, _ = request(
            "PUT", f"/api/materials/{document_id}", cookie=self.cookie, body={
                "title": "Notes", "subject": "C++", "folder": "Unit 3: Pointers, Memory & Structures",
                "description": "",
            })
        self.assertEqual((status, moved["material"]["subject"]), (200, "C++"))

        status, deleted, _, _ = request(
            "DELETE", "/api/subjects", cookie=self.cookie, body={"subject": "C++"}
        )
        self.assertEqual((status, deleted["deletedDocuments"]), (200, 1))
        status, _, _, _ = request("GET", f"/api/files/{document_id}")
        self.assertEqual(status, 404)

        actions = [
            json.loads(line)["action"]
            for line in (self.server.directory / "audit.log").read_text("utf-8").splitlines()
        ]
        for expected in ("sign-in", "document-uploaded", "subject-deleted"):
            self.assertIn(expected, actions)

    def test_incomplete_pdf_is_rejected(self):
        status, result, _, _ = self.upload(self.cookie, content=PDF[:2000])
        self.assertEqual(status, 400)
        self.assertIn("incomplete", result["error"])

    def test_pdf_supports_ranges_and_revalidation(self):
        _, uploaded, _, _ = self.upload(self.cookie, "Python", "Unit 2: Decisions & Loops")
        path = f"/api/files/{uploaded['material']['id']}"
        request = self.server.request

        status, _, response, data = request("GET", path)
        self.assertEqual((status, data), (200, PDF))
        self.assertEqual(response.getheader("Accept-Ranges"), "bytes")
        self.assertIsNone(response.getheader("Content-Security-Policy"))
        etag = response.getheader("ETag")

        status, _, response, data = request("GET", path, headers={"Range": "bytes=10-19"})
        self.assertEqual((status, data), (206, PDF[10:20]))
        self.assertEqual(
            response.getheader("Content-Range"), f"bytes 10-19/{len(PDF)}"
        )
        status, _, _, data = request("GET", path, headers={"Range": "bytes=-5"})
        self.assertEqual((status, data), (206, PDF[-5:]))
        status, _, _, _ = request("GET", path, headers={"Range": "bytes=99999999-"})
        self.assertEqual(status, 416)
        status, _, _, data = request("GET", path, headers={"If-None-Match": etag})
        self.assertEqual((status, data), (304, b""))

    def test_sign_out_ends_the_session(self):
        cookie = self.server.sign_in()
        self.server.request("DELETE", "/api/session", cookie=cookie)
        _, session, _, _ = self.server.request("GET", "/api/session", cookie=cookie)
        self.assertFalse(session["authenticated"])


class TeacherAccountTests(ServerTestCase):
    environment = {"CS_PORTAL_TEACHER_INVITE_CODE": INVITE_CODE}

    def register(self, username, invite_code=INVITE_CODE):
        return self.server.request("POST", "/api/teachers", body={
            "name": "Test Teacher", "username": username,
            "password": "password123", "confirmPassword": "password123",
            "inviteCode": invite_code,
        })

    def test_registration_needs_the_invite_code(self):
        status, _, _, _ = self.register("mallory", invite_code="wrong-invite-code")
        self.assertEqual(status, 403)
        status, _, _, _ = self.register("asha")
        self.assertEqual(status, 201)

    def test_teachers_manage_content_but_not_accounts(self):
        _, _, response, _ = self.register("ravi")
        cookie = response.getheader("Set-Cookie").split(";")[0]
        status, _, _, _ = self.server.request(
            "POST", "/api/folders", cookie=cookie,
            body={"subject": "Python", "folder": "Ravi's unit"},
        )
        self.assertEqual(status, 201)
        status, _, _, _ = self.server.request("GET", "/api/teachers", cookie=cookie)
        self.assertEqual(status, 403)
        status, _, _, _ = self.server.request(
            "DELETE", "/api/teachers", cookie=cookie, body={"username": "ravi"}
        )
        self.assertEqual(status, 403)

    def test_password_change_signs_out_other_devices(self):
        _, _, response, _ = self.register("meera")
        first = response.getheader("Set-Cookie").split(";")[0]
        second = self.server.sign_in({"username": "meera", "password": "password123"})
        status, _, response, _ = self.server.request(
            "PUT", "/api/account/password", cookie=first, body={
                "currentPassword": "password123", "newPassword": "new-password-1",
                "confirmPassword": "new-password-1",
            })
        self.assertEqual(status, 200)
        renewed = response.getheader("Set-Cookie").split(";")[0]
        session = lambda cookie: self.server.request(
            "GET", "/api/session", cookie=cookie
        )[1]["authenticated"]
        self.assertEqual((session(second), session(renewed)), (False, True))
        status, _, _, _ = self.server.request(
            "POST", "/api/session",
            body={"username": "meera", "password": "password123"},
        )
        self.assertEqual(status, 401)

    def test_administrator_can_remove_a_teacher(self):
        _, _, response, _ = self.register("kiran")
        teacher = response.getheader("Set-Cookie").split(";")[0]
        admin = self.server.sign_in()
        _, listing, _, _ = self.server.request("GET", "/api/teachers", cookie=admin)
        self.assertIn("kiran", [item["username"] for item in listing["teachers"]])
        self.assertNotIn("passwordHash", json.dumps(listing))
        status, _, _, _ = self.server.request(
            "DELETE", "/api/teachers", cookie=admin, body={"username": "kiran"}
        )
        self.assertEqual(status, 200)
        _, session, _, _ = self.server.request("GET", "/api/session", cookie=teacher)
        self.assertFalse(session["authenticated"])


class SignInLimitTests(ServerTestCase):
    def test_repeated_wrong_passwords_are_blocked(self):
        statuses = [
            self.server.request(
                "POST", "/api/session",
                body={"username": "teacher123", "password": f"wrong-{attempt}"},
            )[0]
            for attempt in range(11)
        ]
        self.assertEqual(statuses, [401] * 10 + [429])
        status, _, response, _ = self.server.request("POST", "/api/session", body=ADMIN)
        self.assertEqual(status, 429)
        self.assertTrue(int(response.getheader("Retry-After")) > 0)


class StartupTests(unittest.TestCase):
    def run_server(self, *arguments, **extra_environment):
        environment = {
            name: value for name, value in os.environ.items()
            if not name.startswith("CS_PORTAL_")
        }
        environment.update(extra_environment)
        return subprocess.run(
            [sys.executable, "server.py", *arguments],
            cwd=PROJECT_ROOT, env=environment, capture_output=True,
            text=True, timeout=20,
        )

    def test_refuses_public_interface_with_demo_credentials(self):
        result = self.run_server("--host", "0.0.0.0", "--port", "0")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("CS_PORTAL_TEACHER_PASSWORD", result.stderr)

    def test_refuses_a_short_invite_code(self):
        result = self.run_server(CS_PORTAL_TEACHER_INVITE_CODE="short")
        self.assertNotEqual(result.returncode, 0)

    def test_refuses_to_write_to_the_seed_catalog(self):
        result = self.run_server(
            CS_PORTAL_DATA_FILE=str(PROJECT_ROOT / "data" / "demo.json")
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("seed catalog", result.stderr)

    def test_refuses_a_seed_file_that_does_not_exist(self):
        directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, directory)
        result = self.run_server(
            CS_PORTAL_SEED_FILE=str(directory / "missing.json"),
            CS_PORTAL_DATA_FILE=str(directory / "catalog.json"),
        )
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(len(result.stderr.splitlines()), 1)
        self.assertIn("CS_PORTAL_SEED_FILE", result.stderr)
        self.assertEqual(os.listdir(directory), [])


if __name__ == "__main__":
    unittest.main()
