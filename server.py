"""Serve the portal frontend, catalog API, and local PDF uploads."""

from __future__ import annotations

import argparse
import errno
import hmac
import json
import os
import re
import shutil
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from email.parser import BytesFeedParser
from email.policy import default as email_policy
from functools import partial
from http.cookies import CookieError, SimpleCookie
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any
from urllib.parse import quote, parse_qs, urlsplit

from object_store import S3Config, S3ObjectStore, sync_at_startup
from search import MAX_QUERY_LENGTH, MIN_QUERY_LENGTH, clean_pages, clean_query
from security import AttemptLimiter, AuditLog, Session, SessionStore
from teachers import DuplicateTeacherError, TeacherAccountStore

from repository import (
    MAX_COVER_BYTES,
    MAX_FOLDER_NAME_LENGTH,
    MAX_SUBJECT_CODE_LENGTH,
    MAX_SUBJECT_DESCRIPTION_LENGTH,
    MAX_SUBJECT_ICON_LENGTH,
    MAX_SUBJECT_NAME_LENGTH,
    MAX_UPLOAD_BYTES,
    PortalRepository,
)

PROJECT_ROOT = Path(__file__).resolve().parent
STATIC_ROOT = PROJECT_ROOT / "public"
# The seed is tracked in Git and never written to; the working catalog is
# copied from it on first start and holds every change made afterwards.
# CS_PORTAL_SEED_FILE starts a new installation from another library, for
# example one with your own subjects and without the starter documents.
SEED_DATA_FILE = Path(os.environ.get(
    "CS_PORTAL_SEED_FILE",
    str(PROJECT_ROOT / "data" / "demo.json"),
))
# Page texts of the starter documents, so they can be searched like uploads.
STARTER_TEXT_FILE = PROJECT_ROOT / "data" / "starter-text.json"
DATA_FILE = Path(os.environ.get(
    "CS_PORTAL_DATA_FILE",
    str(PROJECT_ROOT / "data" / "catalog.json"),
))
TEACHER_ACCOUNTS_FILE = Path(os.environ.get(
    "CS_PORTAL_TEACHER_ACCOUNTS_FILE",
    str(PROJECT_ROOT / "data" / "teachers.json"),
))
UPLOAD_ROOT = Path(os.environ.get(
    "CS_PORTAL_UPLOAD_ROOT",
    str(PROJECT_ROOT / "storage" / "documents"),
))
# An upload may carry the text of its pages, for searching.
MAX_TEXT_BYTES = 1024 * 1024
MAX_REQUEST_BYTES = (
    MAX_UPLOAD_BYTES + MAX_COVER_BYTES + MAX_TEXT_BYTES + 256 * 1024
)
MAX_JSON_REQUEST_BYTES = 16 * 1024
REQUIRE_CONFIGURED_CREDENTIALS = (
    os.environ.get("CS_PORTAL_REQUIRE_CONFIGURED_CREDENTIALS", "")
    .strip()
    .lower() == "true"
)
configured_teacher_username = os.environ.get(
    "CS_PORTAL_TEACHER_USERNAME"
)
configured_teacher_password = os.environ.get(
    "CS_PORTAL_TEACHER_PASSWORD"
)
if REQUIRE_CONFIGURED_CREDENTIALS and not (
    configured_teacher_username and configured_teacher_password
):
    raise RuntimeError(
        "Set CS_PORTAL_TEACHER_USERNAME and "
        "CS_PORTAL_TEACHER_PASSWORD before starting the hosted service."
    )
TEACHER_USERNAME = configured_teacher_username or "teacher123"
TEACHER_PASSWORD = configured_teacher_password or "admin@321"
COOKIE_SECURE = (
    os.environ.get("CS_PORTAL_COOKIE_SECURE", "").strip().lower()
    == "true"
)
ALLOWED_PUBLIC_ORIGINS = tuple(
    origin.strip().rstrip("/")
    for origin in os.environ.get("CS_PORTAL_ALLOWED_ORIGINS", "").split(",")
    if origin.strip()
)
TEACHER_INVITE_CODE = os.environ.get(
    "CS_PORTAL_TEACHER_INVITE_CODE", ""
).strip()
MIN_INVITE_CODE_LENGTH = 12
if TEACHER_INVITE_CODE and len(TEACHER_INVITE_CODE) < MIN_INVITE_CODE_LENGTH:
    raise RuntimeError(
        "CS_PORTAL_TEACHER_INVITE_CODE must be at least "
        f"{MIN_INVITE_CODE_LENGTH} characters."
    )
# Only enable behind a proxy that sets X-Forwarded-For (Vercel, Render).
TRUST_PROXY_HEADERS = (
    os.environ.get("CS_PORTAL_TRUST_PROXY_HEADERS", "").strip().lower()
    == "true"
)
SESSIONS_FILE = Path(os.environ.get(
    "CS_PORTAL_SESSIONS_FILE",
    str(PROJECT_ROOT / "data" / "sessions.json"),
))
AUDIT_LOG_FILE = Path(os.environ.get(
    "CS_PORTAL_AUDIT_LOG_FILE",
    str(PROJECT_ROOT / "data" / "audit.log"),
))
LOOPBACK_HOSTS = {"127.0.0.1", "localhost", "::1"}
# A connection that sends nothing for this long is dropped.
SOCKET_IDLE_TIMEOUT_SECONDS = 30
MAX_CONNECTIONS = 64
# A request body must arrive at least this fast, after a short grace period.
BODY_GRACE_SECONDS = 30
MIN_BODY_BYTES_PER_SECOND = 32 * 1024
BODY_CHUNK_BYTES = 256 * 1024
# Each upload is held in memory while it is checked, so only a few run at once.
MAX_CONCURRENT_UPLOADS = 2
UPLOAD_SLOT_WAIT_SECONDS = 20
CONTENT_SECURITY_POLICY = "; ".join((
    "default-src 'self'",
    "script-src 'self'",
    "style-src 'self' 'unsafe-inline'",
    "font-src 'self'",
    "img-src 'self' data:",
    "connect-src 'self'",
    "object-src 'none'",
    "base-uri 'self'",
    "form-action 'self'",
    "frame-ancestors 'none'",
))
SESSION_COOKIE_NAME = "cs_core_teacher_session"
SESSION_DURATION_SECONDS = 8 * 60 * 60
COOKIE_SAMESITE = (
    "Secure; SameSite=Strict" if COOKIE_SECURE else "SameSite=Strict"
)
# What the start-up line says happened to each file kept in the bucket.
BUCKET_SYNC_NOTES = {
    "restored": "restored from the bucket",
    "uploaded": "copied to the bucket",
    "absent": "not in the bucket yet",
}
LOGIN_LIMITER = AttemptLimiter(max_attempts=10, window_seconds=15 * 60)
# Searching reads every stored page, so one address gets two a second.
# Shared by everyone behind one address, such as a whole computer lab.
SEARCH_LIMITER = AttemptLimiter(max_attempts=300, window_seconds=60)
REGISTRATION_LIMITER = AttemptLimiter(
    max_attempts=5, window_seconds=15 * 60
)


_UPLOAD_SLOTS = threading.BoundedSemaphore(MAX_CONCURRENT_UPLOADS)


class UploadTooLargeError(ValueError):
    """Raised when an incoming upload exceeds configured limits."""


class UploadBusyError(Exception):
    """Raised when too many uploads are already being processed."""


class RangeNotSatisfiableError(ValueError):
    """Raised when a requested byte range starts past the end of a file."""


@contextmanager
def upload_slot() -> Iterator[None]:
    """Hold one of the limited upload slots for the duration of a request."""
    if not _UPLOAD_SLOTS.acquire(timeout=UPLOAD_SLOT_WAIT_SECONDS):
        raise UploadBusyError
    try:
        yield
    finally:
        _UPLOAD_SLOTS.release()


def parse_byte_range(header: str, size: int) -> tuple[int, int] | None:
    """Return the inclusive byte span a single-range header asks for.

    Headers this server does not honour (multiple ranges, other units,
    malformed values) return None so the whole file is sent instead.
    """
    match = re.fullmatch(r"bytes=(\d*)-(\d*)", header.strip())
    if match is None:
        return None
    first, last = match.groups()
    if not first:
        if not last:
            return None
        suffix_length = int(last)
        if suffix_length == 0 or size == 0:
            raise RangeNotSatisfiableError
        return max(0, size - suffix_length), size - 1
    start = int(first)
    if start >= size:
        raise RangeNotSatisfiableError
    if not last:
        return start, size - 1
    end = int(last)
    if end < start:
        return None
    return start, min(end, size - 1)


class BoundedThreadingHTTPServer(ThreadingHTTPServer):
    """Serve each connection on a thread, up to a fixed number at once."""

    daemon_threads = True

    def __init__(self, *args: Any, **kwargs: Any) -> None:
        self._connection_slots = threading.BoundedSemaphore(MAX_CONNECTIONS)
        super().__init__(*args, **kwargs)

    def process_request(self, request: Any, client_address: Any) -> None:
        if not self._connection_slots.acquire(blocking=False):
            self.shutdown_request(request)
            return
        try:
            super().process_request(request, client_address)
        except BaseException:
            self._connection_slots.release()
            raise

    def process_request_thread(
        self, request: Any, client_address: Any
    ) -> None:
        try:
            super().process_request_thread(request, client_address)
        finally:
            self._connection_slots.release()


@dataclass(frozen=True)
class UploadForm:
    """What an upload request carried.

    Everything after the PDF comes from the uploader's browser and only
    decorates the listing or feeds the search; it is passed on as received
    for the repository to check.
    """

    fields: dict[str, str]
    file_name: str
    content: bytes
    page_count: int = 0
    cover: bytes | None = None
    text_pages: tuple[str, ...] = ()


class PortalRequestHandler(SimpleHTTPRequestHandler):
    """Serve the web app and its local catalog and upload endpoints."""

    timeout = SOCKET_IDLE_TIMEOUT_SECONDS
    _serving_document = False

    def __init__(
        self,
        *args: Any,
        repository: PortalRepository,
        teacher_accounts: TeacherAccountStore,
        sessions: SessionStore,
        audit_log: AuditLog,
        **kwargs: Any,
    ) -> None:
        self.repository = repository
        self.teacher_accounts = teacher_accounts
        self.sessions = sessions
        self.audit_log = audit_log
        super().__init__(*args, directory=str(STATIC_ROOT), **kwargs)

    def do_GET(self) -> None:
        request = urlsplit(self.path)
        if request.path == "/api/session":
            self._send_json(
                200,
                self._session_payload(self._session()),
            )
            return
        if request.path == "/api/teachers":
            if self._require_admin():
                self._send_json(
                    200,
                    {"teachers": self.teacher_accounts.public_records()},
                )
            return
        if request.path.startswith("/api/"):
            self._handle_api(request.path, parse_qs(request.query))
            return

        admin_pages = {"/admin", "/admin/", "/admin/index.html"}
        login_pages = {"/login", "/login/", "/login/index.html"}
        if request.path in admin_pages and not self._is_authenticated():
            self._redirect("/login/")
            return
        if request.path in login_pages and self._is_authenticated():
            self._redirect("/admin/")
            return
        if request.path.lower().endswith(".pdf"):
            # The starter documents: like uploads, a PDF viewer must not
            # inherit the page content policy.
            self._serving_document = True
        super().do_GET()

    def do_POST(self) -> None:
        request = urlsplit(self.path)
        if request.path == "/api/session":
            if not self._allow_local_mutation():
                return
            self._handle_login()
            return

        if request.path == "/api/teachers":
            if not self._allow_local_mutation():
                return
            self._handle_teacher_registration()
            return

        if request.path not in {
            "/api/materials",
            "/api/upload",
            "/api/folders",
            "/api/subjects",
        }:
            self._send_json(404, {"error": "Unknown API endpoint"})
            return
        if not self._require_authenticated():
            return
        if not self._allow_local_mutation():
            return
        if request.path == "/api/subjects":
            self._handle_create_subject()
        elif request.path == "/api/folders":
            self._handle_create_folder()
        elif request.path == "/api/upload":
            self._handle_upload(file_field_name="pdf")
        else:
            self._handle_upload()

    def do_PUT(self) -> None:
        request = urlsplit(self.path)
        parts = request.path.strip("/").split("/")
        json_routes = {
            "/api/subjects": self._handle_update_subject,
            "/api/folders": self._handle_rename_folder,
            "/api/account/password": self._handle_change_password,
        }
        if request.path in json_routes:
            if not self._require_authenticated():
                return
            if not self._allow_local_mutation():
                return
            json_routes[request.path]()
            return
        if len(parts) == 3 and parts[:2] == ["api", "materials"]:
            if not self._require_authenticated():
                return
            if not self._allow_local_mutation():
                return
            self._handle_update_material(parts[2])
            return
        if (
            len(parts) == 4
            and parts[:2] == ["api", "materials"]
            and parts[3] == "replace-pdf"
        ):
            if not self._require_authenticated():
                return
            if not self._allow_local_mutation():
                return
            self._handle_replace_pdf(parts[2])
            return
        self._send_json(404, {"error": "Unknown API endpoint"})

    def do_DELETE(self) -> None:
        request = urlsplit(self.path)
        parts = request.path.strip("/").split("/")
        if request.path == "/api/session":
            if not self._allow_local_mutation():
                return
            self._handle_logout()
            return
        if request.path == "/api/folders":
            if not self._require_authenticated():
                return
            if not self._allow_local_mutation():
                return
            self._handle_delete_folder()
            return
        if request.path == "/api/subjects":
            if not self._require_authenticated():
                return
            if not self._allow_local_mutation():
                return
            self._handle_delete_subject()
            return
        if request.path == "/api/teachers":
            if not self._require_admin():
                return
            if not self._allow_local_mutation():
                return
            self._handle_delete_teacher()
            return
        if len(parts) == 3 and parts[:2] == ["api", "materials"]:
            if not self._require_authenticated():
                return
            if not self._allow_local_mutation():
                return
            self._handle_delete_material(parts[2])
            return
        self._send_json(404, {"error": "Unknown API endpoint"})

    def _redirect(self, location: str) -> None:
        self.send_response(303)
        self.send_header("Location", location)
        self.send_header("Cache-Control", "no-store")
        self.end_headers()

    def _session_token(self) -> str | None:
        cookie = SimpleCookie()
        try:
            cookie.load(self.headers.get("Cookie", ""))
        except CookieError:
            return None
        morsel = cookie.get(SESSION_COOKIE_NAME)
        return morsel.value if morsel else None

    def _session(self) -> Session | None:
        token = self._session_token()
        return self.sessions.get(token) if token else None

    def _is_authenticated(self) -> bool:
        return self._session() is not None

    @staticmethod
    def _session_payload(session: Session | None) -> dict[str, object]:
        return {
            "authenticated": session is not None,
            "username": session.username if session else None,
            "role": session.role if session else None,
            "registrationEnabled": bool(TEACHER_INVITE_CODE),
        }

    @staticmethod
    def _session_cookie(token: str, max_age: int) -> dict[str, str]:
        return {
            "Set-Cookie": (
                f"{SESSION_COOKIE_NAME}={token}; Path=/; HttpOnly; "
                f"{COOKIE_SAMESITE}; Max-Age={max_age}"
            )
        }

    def _require_admin(self) -> bool:
        session = self._session()
        if session is None:
            self._send_json(
                401,
                {"error": "Teacher sign-in is required to manage content."},
            )
            return False
        if session.role != "admin":
            self._send_json(
                403,
                {"error": "Only the portal administrator can do this."},
            )
            return False
        return True

    def _audit(
        self,
        action: str,
        actor: Session | None = None,
        **details: object,
    ) -> None:
        actor = actor or self._session()
        self.audit_log.record(
            action=action,
            user=actor.username if actor else None,
            role=actor.role if actor else None,
            ip=self._client_ip(),
            **details,
        )

    def _require_authenticated(self) -> bool:
        if self._is_authenticated():
            return True
        self._send_json(
            401,
            {"error": "Teacher sign-in is required to manage content."},
        )
        return False

    def _client_ip(self) -> str:
        if TRUST_PROXY_HEADERS:
            forwarded = self.headers.get("X-Forwarded-For", "")
            first = forwarded.split(",")[0].strip()
            if first:
                return first[:64]
        return str(self.client_address[0])

    def _send_too_many_attempts(self, wait_seconds: int) -> None:
        minutes = max(1, -(-wait_seconds // 60))
        self._send_json(
            429,
            {
                "error": (
                    "Too many attempts. Try again in "
                    f"{minutes} minute{'s' if minutes != 1 else ''}."
                )
            },
            headers={"Retry-After": str(wait_seconds)},
        )

    def _handle_login(self) -> None:
        try:
            payload = self._read_json_body()
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
            return

        username = payload.get("username")
        password = payload.get("password")
        if not isinstance(username, str) or not isinstance(password, str):
            self._send_json(
                400,
                {"error": "Enter a username and password."},
            )
            return

        attempt_keys = (
            ("ip", self._client_ip()),
            ("user", username.strip().lower()[:64]),
        )
        wait_seconds = LOGIN_LIMITER.begin(attempt_keys)
        if wait_seconds:
            self._send_too_many_attempts(wait_seconds)
            return

        username_matches = hmac.compare_digest(
            username.encode("utf-8"),
            TEACHER_USERNAME.encode("utf-8"),
        )
        password_matches = hmac.compare_digest(
            password.encode("utf-8"),
            TEACHER_PASSWORD.encode("utf-8"),
        )
        is_admin = username_matches and password_matches
        if not is_admin and not self.teacher_accounts.verify(
            username, password
        ):
            self._send_json(401, {"error": "Username or password is incorrect."})
            return

        LOGIN_LIMITER.forgive(attempt_keys)
        session_user = TEACHER_USERNAME if is_admin else username.strip().lower()
        role = "admin" if is_admin else "teacher"
        token = self.sessions.create(session_user, role)
        self._audit("sign-in", self.sessions.get(token))
        self._send_json(
            200,
            {"authenticated": True},
            headers=self._session_cookie(token, SESSION_DURATION_SECONDS),
        )

    def _handle_teacher_registration(self) -> None:
        if not TEACHER_INVITE_CODE:
            self._send_json(
                403,
                {
                    "error": (
                        "Teacher registration is turned off. Ask the "
                        "portal administrator for access."
                    )
                },
            )
            return
        attempt_keys = (("ip", self._client_ip()),)
        try:
            payload = self._read_json_body()
            invite_code = payload.get("inviteCode")
            if not isinstance(invite_code, str):
                raise ValueError("Enter the teacher invite code.")
            wait_seconds = REGISTRATION_LIMITER.begin(attempt_keys)
            if wait_seconds:
                self._send_too_many_attempts(wait_seconds)
                return
            if not hmac.compare_digest(
                invite_code.strip().encode("utf-8"),
                TEACHER_INVITE_CODE.encode("utf-8"),
            ):
                self._send_json(
                    403,
                    {"error": "The teacher invite code is incorrect."},
                )
                return
            REGISTRATION_LIMITER.forgive(attempt_keys)
            name = payload.get("name")
            username = payload.get("username")
            password = payload.get("password")
            confirm_password = payload.get("confirmPassword")
            if not all(isinstance(value, str) for value in (
                name, username, password, confirm_password
            )):
                raise ValueError("Complete every teacher account field.")
            account = self.teacher_accounts.register(
                name=name,
                username=username,
                password=password,
                confirm_password=confirm_password,
            )
        except DuplicateTeacherError as error:
            self._send_json(409, {"error": str(error)})
            return
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
            return
        except OSError as error:
            self.log_error("Could not save teacher account: %s", error)
            self._send_json(
                500,
                {"error": "The teacher account could not be saved."},
            )
            return

        token = self.sessions.create(account.username, "teacher")
        self._audit("teacher-registered", self.sessions.get(token))
        self._send_json(
            201,
            {
                "authenticated": True,
                "teacher": {
                    "id": account.id,
                    "name": account.name,
                    "username": account.username,
                },
            },
            headers=self._session_cookie(token, SESSION_DURATION_SECONDS),
        )

    def _handle_change_password(self) -> None:
        session = self._session()
        if session is None:
            return
        if session.role != "teacher":
            self._send_json(
                400,
                {
                    "error": (
                        "The administrator password is set on the server "
                        "with CS_PORTAL_TEACHER_PASSWORD."
                    )
                },
            )
            return
        attempt_keys = (("password", session.username),)
        try:
            payload = self._read_json_body()
            current_password = payload.get("currentPassword")
            new_password = payload.get("newPassword")
            confirm_password = payload.get("confirmPassword")
            if not all(isinstance(value, str) for value in (
                current_password, new_password, confirm_password
            )):
                raise ValueError("Complete every password field.")
            wait_seconds = LOGIN_LIMITER.begin(attempt_keys)
            if wait_seconds:
                self._send_too_many_attempts(wait_seconds)
                return
            self.teacher_accounts.change_password(
                session.username,
                current_password=current_password,
                new_password=new_password,
                confirm_password=confirm_password,
            )
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
            return
        except OSError as error:
            self.log_error("Could not save new password: %s", error)
            self._send_json(
                500,
                {"error": "The new password could not be saved."},
            )
            return

        LOGIN_LIMITER.forgive(attempt_keys)
        # Sign out every other device, then keep this one signed in.
        self.sessions.revoke_user(session.username, "teacher")
        token = self.sessions.create(session.username, "teacher")
        self._audit("password-changed", session)
        self._send_json(
            200,
            {"authenticated": True},
            headers=self._session_cookie(token, SESSION_DURATION_SECONDS),
        )

    def _handle_delete_teacher(self) -> None:
        try:
            payload = self._read_json_body()
            username = payload.get("username")
            if not isinstance(username, str):
                raise ValueError("Choose a teacher account to remove.")
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
            return
        try:
            account = self.teacher_accounts.delete(username)
        except ValueError as error:
            self._send_json(404, {"error": str(error)})
            return
        except OSError as error:
            self.log_error("Could not remove teacher account: %s", error)
            self._send_json(
                500,
                {"error": "The teacher account could not be removed."},
            )
            return

        self.sessions.revoke_user(account.username, "teacher")
        self._audit("teacher-removed", teacher=account.username)
        self._send_json(200, {"username": account.username})

    def _handle_logout(self) -> None:
        token = self._session_token()
        if token:
            self.sessions.revoke(token)
        self._send_json(
            200,
            {"authenticated": False},
            headers=self._session_cookie("", 0),
        )

    def _allow_local_mutation(self) -> bool:
        origin = self.headers.get("Origin")
        if origin and not self._is_same_origin(origin):
            self._send_json(
                403,
                {"error": "Cross-origin changes are not allowed."},
            )
            return False
        return True

    def _is_same_origin(self, origin: str) -> bool:
        origin_url = urlsplit(origin)
        normalized_origin = origin.rstrip("/")
        if normalized_origin in ALLOWED_PUBLIC_ORIGINS:
            return origin_url.scheme == "https"
        request_host = urlsplit(
            "//" + self.headers.get("Host", "")
        ).hostname
        allowed_hosts = {"127.0.0.1", "localhost", "::1"}
        return (
            origin_url.scheme == "http"
            and origin_url.hostname in allowed_hosts
            and origin_url.hostname == request_host
        )

    def _handle_api(
        self, path: str, query: dict[str, list[str]]
    ) -> None:
        catalog = self.repository.catalog
        if path == "/api/health":
            self._send_json(
                200,
                {
                    "status": "ok",
                    "mode": "local",
                    "storage": self.repository.storage,
                    "subjects": len(catalog.subjects),
                    "materials": len(catalog.materials),
                    "maxUploadBytes": MAX_UPLOAD_BYTES,
                    "maxFolderNameLength": MAX_FOLDER_NAME_LENGTH,
                    "maxSubjectNameLength": MAX_SUBJECT_NAME_LENGTH,
                    "maxSubjectCodeLength": MAX_SUBJECT_CODE_LENGTH,
                    "maxSubjectDescriptionLength": (
                        MAX_SUBJECT_DESCRIPTION_LENGTH
                    ),
                    "maxSubjectIconLength": MAX_SUBJECT_ICON_LENGTH,
                },
            )
            return

        if path == "/api/catalog":
            self._send_json(200, catalog.public_payload())
            return

        if path == "/api/hierarchy":
            self._send_json(200, catalog.hierarchy_payload())
            return

        if path == "/api/materials":
            subject_name = query.get("subject", [None])[0]
            try:
                materials = catalog.materials_payload(subject_name)
            except KeyError:
                self._send_json(
                    404,
                    {"error": f"Unknown subject: {subject_name}"},
                )
                return
            self._send_json(200, materials)
            return

        if path.startswith("/api/files/"):
            self._serve_uploaded_file(path.removeprefix("/api/files/"))
            return

        if path.startswith("/api/covers/"):
            self._serve_cover(path.removeprefix("/api/covers/"))
            return

        if path == "/api/search":
            self._handle_search(query.get("q", [""])[0])
            return

        self._send_json(404, {"error": "Unknown API endpoint"})

    def _handle_search(self, query: str) -> None:
        cleaned = clean_query(query)
        if not cleaned:
            self._send_json(
                400,
                {
                    "error": (
                        f"Search for {MIN_QUERY_LENGTH} to "
                        f"{MAX_QUERY_LENGTH} characters."
                    )
                },
            )
            return
        wait_seconds = SEARCH_LIMITER.begin((("search", self._client_ip()),))
        if wait_seconds:
            self._send_json(
                429,
                {"error": "Too many searches. Try again in a moment."},
                headers={"Retry-After": str(wait_seconds)},
            )
            return
        self._send_json(
            200,
            {"query": cleaned, "results": self.repository.search(cleaned)},
        )

    def _serve_cover(self, name: str) -> None:
        material_id, _, version = name.partition("/")
        try:
            stored = self.repository.cover_file(material_id, version)
        except OSError as error:
            # Only the bucket has the picture and it did not answer. The
            # page draws a cover of its own instead.
            self.log_error("Could not restore a cover picture: %s", error)
            stored = None
        if stored is None:
            self._send_json(404, {"error": "Cover not found"})
            return
        file_path, content_type = stored
        try:
            content = file_path.read_bytes()
        except OSError as error:
            self.log_error("Could not read a cover picture: %s", error)
            self._send_json(404, {"error": "Cover not found"})
            return
        self.send_response(200)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(content)))
        # The address changes whenever the picture does.
        self.send_header(
            "Cache-Control", "public, max-age=31536000, immutable"
        )
        try:
            self.end_headers()
            self.wfile.write(content)
        except (ConnectionError, TimeoutError):
            self.close_connection = True

    def _handle_create_subject(self) -> None:
        try:
            payload = self._read_json_body()
            name = payload.get("name")
            code = payload.get("code")
            description = payload.get("description", "")
            icon = payload.get("icon")
            first_folder = payload.get("firstFolder", "")
            if not all(isinstance(value, str) for value in (
                name, code, description, icon, first_folder
            )):
                raise ValueError(
                    "Subject name, code, description, icon, and first folder "
                    "must be text."
                )
            subject = self.repository.add_subject(
                name=name,
                code=code,
                description=description,
                icon=icon,
                first_folder=first_folder,
            )
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
            return
        except OSError as error:
            self.log_error("Could not persist new subject: %s", error)
            self._send_json(
                500,
                {"error": "The server could not save this subject."},
            )
            return

        self._audit("subject-created", subject=subject.name)
        self._send_json(201, {"subject": subject.to_json()})

    def _handle_update_subject(self) -> None:
        try:
            payload = self._read_json_body()
            current_name = payload.get("subject")
            name = payload.get("name")
            code = payload.get("code")
            description = payload.get("description", "")
            icon = payload.get("icon")
            if not all(isinstance(value, str) for value in (
                current_name, name, code, description, icon
            )):
                raise ValueError(
                    "Subject, name, code, description, and icon must be text."
                )
            subject = self.repository.update_subject(
                current_name,
                name=name,
                code=code,
                description=description,
                icon=icon,
            )
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
            return
        except OSError as error:
            self.log_error("Could not update subject: %s", error)
            self._send_json(
                500,
                {"error": "The server could not save this subject."},
            )
            return

        self._audit(
            "subject-updated",
            subject=subject.name,
            previousName=current_name,
        )
        self._send_json(
            200,
            {"subject": subject.to_json(), "previousName": current_name},
        )

    def _handle_delete_subject(self) -> None:
        try:
            payload = self._read_json_body()
            subject = payload.get("subject")
            if not isinstance(subject, str):
                raise ValueError("Choose a subject to delete.")
            deleted_documents = self.repository.delete_subject(subject)
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
            return
        except OSError as error:
            self.log_error("Could not delete subject: %s", error)
            self._send_json(
                500,
                {"error": "The subject could not be deleted."},
            )
            return

        self._audit(
            "subject-deleted",
            subject=subject,
            deletedDocuments=deleted_documents,
        )
        self._send_json(
            200,
            {
                "subject": subject,
                "deletedDocuments": deleted_documents,
                "message": (
                    f"Deleted {subject} and "
                    f"{deleted_documents} document(s)."
                ),
            },
        )

    def _handle_rename_folder(self) -> None:
        try:
            payload = self._read_json_body()
            subject = payload.get("subject")
            folder_name = payload.get("folder")
            new_name = payload.get("newName")
            if not all(isinstance(value, str) for value in (
                subject, folder_name, new_name
            )):
                raise ValueError(
                    "Choose a subject and folder, and enter the new name."
                )
            saved_name = self.repository.rename_folder(
                subject,
                folder_name,
                new_name,
            )
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
            return
        except OSError as error:
            self.log_error("Could not rename folder: %s", error)
            self._send_json(
                500,
                {"error": "The server could not rename this folder."},
            )
            return

        self._audit(
            "folder-renamed",
            subject=subject,
            folder=saved_name,
            previousName=folder_name,
        )
        self._send_json(
            200,
            {
                "subject": subject,
                "folder": saved_name,
                "previousFolder": folder_name,
            },
        )

    def _handle_create_folder(self) -> None:
        try:
            payload = self._read_json_body()
            subject = payload.get("subject")
            folder_name = payload.get("folder", payload.get("name"))
            if not isinstance(subject, str) or not isinstance(
                folder_name, str
            ):
                raise ValueError("Choose a subject and enter a folder name.")
            saved_name = self.repository.add_folder(subject, folder_name)
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
            return
        except OSError as error:
            self.log_error("Could not persist new folder: %s", error)
            self._send_json(
                500,
                {"error": "The server could not save this folder."},
            )
            return

        self._audit("folder-created", subject=subject, folder=saved_name)
        self._send_json(
            201,
            {"subject": subject, "folder": saved_name},
        )

    def _handle_delete_folder(self) -> None:
        try:
            payload = self._read_json_body()
            subject = payload.get("subject")
            folder_name = payload.get("folder")
            if not isinstance(subject, str) or not isinstance(
                folder_name, str
            ):
                raise ValueError("Choose a subject and folder to delete.")
            deleted_documents = self.repository.delete_folder(
                subject,
                folder_name,
            )
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
            return
        except OSError as error:
            self.log_error("Could not delete folder: %s", error)
            self._send_json(500, {"error": "The folder could not be deleted."})
            return

        self._audit(
            "folder-deleted",
            subject=subject,
            folder=folder_name,
            deletedDocuments=deleted_documents,
        )
        self._send_json(
            200,
            {
                "subject": subject,
                "folder": folder_name,
                "deletedDocuments": deleted_documents,
                "message": (
                    f"Deleted {folder_name} and "
                    f"{deleted_documents} document(s)."
                ),
            },
        )

    def _handle_update_material(self, material_id: str) -> None:
        try:
            payload = self._read_json_body()
            title = payload.get("title")
            folder = payload.get("folder")
            description = payload.get("description", "")
            subject = payload.get("subject")
            if not all(isinstance(value, str) for value in (
                title, folder, description
            )) or not (subject is None or isinstance(subject, str)):
                raise ValueError(
                    "Title, subject, folder, and description must be text."
                )
            material = self.repository.update_material(
                material_id,
                title=title,
                folder=folder,
                description=description,
                subject=subject,
            )
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
            return
        except OSError as error:
            self.log_error("Could not update document: %s", error)
            self._send_json(
                500,
                {"error": "The document details could not be saved."},
            )
            return

        self._audit(
            "document-updated",
            document=material.id,
            title=material.title,
        )
        self._send_json(200, {"material": material.to_json()})

    def _handle_delete_material(self, material_id: str) -> None:
        try:
            material = self.repository.delete_material(material_id)
        except ValueError as error:
            self._send_json(404, {"error": str(error)})
            return
        except OSError as error:
            self.log_error("Could not delete document: %s", error)
            self._send_json(
                500,
                {"error": "The document could not be deleted."},
            )
            return

        self._audit(
            "document-deleted",
            document=material.id,
            title=material.title,
        )
        self._send_json(200, {"material": material.to_json()})

    def _handle_replace_pdf(self, material_id: str) -> None:
        try:
            with upload_slot():
                form = self._read_upload_form(
                    required_fields=(),
                    file_field_name="pdf",
                )
                material = self.repository.replace_pdf(
                    material_id,
                    file_name=form.file_name,
                    content=form.content,
                    page_count=form.page_count,
                    cover=form.cover,
                    text_pages=form.text_pages,
                )
        except UploadBusyError:
            self._send_upload_busy()
            return
        except UploadTooLargeError as error:
            self._send_json(413, {"error": str(error)})
            return
        except ValueError as error:
            self._send_json(400, {"error": str(error)})
            return
        except OSError as error:
            self.log_error("Could not replace uploaded PDF: %s", error)
            self._send_json(500, {"error": "The PDF could not be replaced."})
            return

        self._audit(
            "document-file-replaced",
            document=material.id,
            title=material.title,
        )
        self._send_json(200, {"material": material.to_json()})

    def _send_upload_busy(self) -> None:
        self._send_json(
            503,
            {
                "error": (
                    "Other uploads are still being processed. "
                    "Try again in a moment."
                )
            },
            headers={"Retry-After": "10"},
        )

    def _iter_body(self, content_length: int) -> Iterator[bytes]:
        """Yield the request body, giving up on stalled or slow senders."""
        deadline = (
            time.monotonic()
            + BODY_GRACE_SECONDS
            + content_length / MIN_BODY_BYTES_PER_SECOND
        )
        remaining = content_length
        try:
            while remaining > 0:
                if time.monotonic() > deadline:
                    raise ValueError("The request took too long to arrive.")
                chunk = self.rfile.read1(min(remaining, BODY_CHUNK_BYTES))
                if not chunk:
                    return
                remaining -= len(chunk)
                yield chunk
        except (TimeoutError, ConnectionError) as error:
            raise ValueError(
                "The connection was interrupted before the request finished."
            ) from error

    def _read_json_body(self) -> dict[str, object]:
        content_type = self.headers.get("Content-Type", "")
        if not content_type.lower().startswith("application/json"):
            raise ValueError("Send request details as JSON.")
        try:
            content_length = int(self.headers.get("Content-Length", ""))
        except ValueError as error:
            raise ValueError(
                "The JSON request has no valid content length."
            ) from error
        if content_length <= 0 or content_length > MAX_JSON_REQUEST_BYTES:
            raise ValueError(
                "The JSON request must be under "
                f"{MAX_JSON_REQUEST_BYTES // 1024} KiB."
            )

        body = b"".join(self._iter_body(content_length))
        if len(body) != content_length:
            raise ValueError("The JSON request was incomplete.")
        try:
            payload = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(
                "The JSON request contains invalid JSON."
            ) from error
        if not isinstance(payload, dict):
            raise ValueError("The JSON request must be an object.")
        return payload

    def _handle_upload(self, *, file_field_name: str = "file") -> None:
        try:
            with upload_slot():
                form = self._read_upload_form(
                    file_field_name=file_field_name,
                )
                material = self.repository.add_pdf(
                    title=form.fields["title"],
                    subject=form.fields["subject"],
                    folder=form.fields["folder"],
                    description=form.fields.get("description", ""),
                    file_name=form.file_name,
                    content=form.content,
                    page_count=form.page_count,
                    cover=form.cover,
                    text_pages=form.text_pages,
                )
        except UploadBusyError:
            self._send_upload_busy()
            return
        except UploadTooLargeError as error:
            self._send_json(413, {"error": str(error)})
            return
        except (KeyError, ValueError) as error:
            self._send_json(400, {"error": str(error)})
            return
        except OSError as error:
            self.log_error("Could not persist uploaded PDF: %s", error)
            self._send_json(
                500,
                {"error": "The server could not save this document."},
            )
            return

        self._audit(
            "document-uploaded",
            document=material.id,
            title=material.title,
            subject=material.subject,
            folder=material.folder,
        )
        self._send_json(201, {"material": material.to_json()})

    def _read_upload_form(
        self,
        *,
        required_fields: tuple[str, ...] = ("title", "subject", "folder"),
        file_field_name: str = "file",
    ) -> UploadForm:
        content_type = self.headers.get("Content-Type", "")
        if not content_type.lower().startswith("multipart/form-data;"):
            raise ValueError("Send the document as a multipart PDF upload.")

        try:
            content_length = int(self.headers.get("Content-Length", ""))
        except ValueError as error:
            raise ValueError(
                "The upload request has no valid content length."
            ) from error

        if content_length <= 0:
            raise ValueError("Choose a PDF to upload.")
        if content_length > MAX_REQUEST_BYTES:
            raise UploadTooLargeError(
                "The upload request is larger than the allowed PDF size."
            )

        # Feed the parser as data arrives so the raw body is never held
        # in memory alongside the parsed form.
        parser = BytesFeedParser(policy=email_policy)
        parser.feed(
            (
                f"Content-Type: {content_type}\r\n"
                "MIME-Version: 1.0\r\n\r\n"
            ).encode("ascii")
        )
        received = 0
        for chunk in self._iter_body(content_length):
            received += len(chunk)
            parser.feed(chunk)
        if received != content_length:
            raise ValueError(
                "The upload request ended before the file was complete."
            )
        message = parser.close()
        if not message.is_multipart():
            raise ValueError("The upload form is malformed.")

        fields: dict[str, str] = {}
        file_name: str | None = None
        file_content: bytes | None = None
        extras: dict[str, bytes] = {}
        for part in message.iter_parts():
            name = part.get_param("name", header="content-disposition")
            if not isinstance(name, str):
                continue
            payload = part.get_payload(decode=True) or b""
            if name == file_field_name:
                if file_content is not None:
                    raise ValueError("Upload one PDF at a time.")
                file_name = part.get_filename()
                file_content = payload
                continue
            if name in {"pageCount", "cover", "text"}:
                # Made by the uploader's browser from the PDF. Only the
                # first of each is looked at.
                extras.setdefault(name, payload)
                continue
            if name not in {"title", "subject", "folder", "description"}:
                continue
            if name in fields:
                raise ValueError(f"Duplicate upload field: {name}")
            try:
                fields[name] = payload.decode("utf-8")
            except UnicodeDecodeError as error:
                raise ValueError(
                    f"The {name} field must use UTF-8 text."
                ) from error

        if file_name is None or file_content is None:
            raise ValueError("Choose a PDF file to upload.")
        if len(file_content) > MAX_UPLOAD_BYTES:
            limit_mib = MAX_UPLOAD_BYTES // (1024 * 1024)
            raise UploadTooLargeError(
                f"The PDF exceeds the {limit_mib} MiB upload limit."
            )
        for required in required_fields:
            if not fields.get(required, "").strip():
                raise ValueError(f"Complete the {required} field.")

        return UploadForm(
            fields=fields,
            file_name=file_name,
            content=file_content,
            page_count=self._parse_page_count(extras.get("pageCount", b"")),
            cover=extras.get("cover"),
            text_pages=self._parse_text_pages(extras.get("text", b"")),
        )

    @staticmethod
    def _parse_page_count(payload: bytes) -> int:
        text = payload.strip()
        # Bytes only count ASCII digits; the length keeps int() cheap.
        return int(text) if len(text) <= 9 and text.isdigit() else 0

    @staticmethod
    def _parse_text_pages(payload: bytes) -> tuple[str, ...]:
        """Read the JSON list of page texts; () when it is not usable."""
        if not payload or len(payload) > MAX_TEXT_BYTES:
            return ()
        try:
            return clean_pages(json.loads(payload.decode("utf-8")))
        except (UnicodeDecodeError, ValueError, RecursionError):
            return ()

    def _serve_uploaded_file(self, material_id: str) -> None:
        try:
            stored = self.repository.uploaded_file(material_id)
        except OSError as error:
            # The PDF is not on this disk and the bucket that keeps it
            # could not be reached just now.
            self.log_error("Could not restore uploaded PDF: %s", error)
            self._send_json(
                503,
                {
                    "error": (
                        "The document could not be loaded. "
                        "Try again in a moment."
                    )
                },
                headers={"Retry-After": "10"},
            )
            return
        if stored is None:
            self._send_json(404, {"error": "Document not found"})
            return

        material, file_path = stored
        try:
            file_obj = file_path.open("rb")
        except OSError as error:
            self.log_error("Could not open uploaded PDF: %s", error)
            self._send_json(404, {"error": "Document not found"})
            return

        encoded_name = quote(material.file_name, safe="")
        with file_obj:
            file_stat = os.fstat(file_obj.fileno())
            size = file_stat.st_size
            etag = f'"{file_stat.st_mtime_ns:x}-{size:x}"'
            # The PDF viewer must not inherit the page content policy.
            self._serving_document = True

            if self.headers.get("If-None-Match") == etag:
                self.send_response(304)
                self.send_header("ETag", etag)
                self.send_header("Cache-Control", "no-cache")
                self.end_headers()
                return

            start, end, status = 0, size - 1, 200
            range_header = self.headers.get("Range")
            if range_header and self.headers.get("If-Range", etag) == etag:
                try:
                    span = parse_byte_range(range_header, size)
                except RangeNotSatisfiableError:
                    self.send_response(416)
                    self.send_header("Content-Range", f"bytes */{size}")
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                if span is not None:
                    start, end = span
                    status = 206

            self.send_response(status)
            self.send_header("Content-Type", "application/pdf")
            self.send_header("Content-Length", str(end - start + 1))
            if status == 206:
                self.send_header(
                    "Content-Range", f"bytes {start}-{end}/{size}"
                )
            self.send_header("Accept-Ranges", "bytes")
            self.send_header(
                "Content-Disposition",
                f"inline; filename*=UTF-8''{encoded_name}",
            )
            # Browsers keep a copy but re-check it, so a replaced PDF is
            # picked up at once and an unchanged one is not downloaded again.
            self.send_header("ETag", etag)
            self.send_header("Cache-Control", "no-cache")
            self.end_headers()

            file_obj.seek(start)
            remaining = end - start + 1
            try:
                while remaining > 0:
                    chunk = file_obj.read(min(64 * 1024, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
            except (ConnectionError, TimeoutError):
                # The reader closed the tab or stalled; nothing to report.
                self.close_connection = True

    def end_headers(self) -> None:
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("X-Frame-Options", "DENY")
        self.send_header(
            "Referrer-Policy", "strict-origin-when-cross-origin"
        )
        if not self._serving_document:
            self.send_header(
                "Content-Security-Policy", CONTENT_SECURITY_POLICY
            )
        if COOKIE_SECURE:
            self.send_header(
                "Strict-Transport-Security", "max-age=31536000"
            )
        super().end_headers()

    def _send_json(
        self,
        status: int,
        payload: object,
        *,
        headers: dict[str, str] | None = None,
    ) -> None:
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        for name, value in (headers or {}).items():
            self.send_header(name, value)
        try:
            self.end_headers()
            self.wfile.write(body)
        except (ConnectionError, TimeoutError):
            # The client already went away; there is no one to answer.
            self.close_connection = True


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Run the CS Core Portal local demo."
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        help="Interface to bind (default: localhost only).",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("PORT", "13000")),
        help=(
            "First port to try; if it is occupied, the server checks the "
            "next 100 ports (default: 13000)."
        ),
    )
    return parser.parse_args()


def connect_storage() -> tuple[S3ObjectStore | None, str]:
    """Set up the optional S3 bucket and line the local files up with it.

    Returns the store, or None when uploads stay on the local disk, and
    the sentence that tells the operator which of the two is in use.
    """
    try:
        config = S3Config.from_env(os.environ)
    except RuntimeError as error:
        raise SystemExit(str(error)) from error
    if config is None:
        return None, "Uploads are stored locally."
    store = S3ObjectStore(config)
    try:
        # A start that cannot read the bucket must stop here. Carrying on
        # with an empty disk would serve the seed catalog and then save it
        # over the real library.
        store.check()
        synced = sync_at_startup(
            store,
            catalog_path=DATA_FILE,
            teachers_path=TEACHER_ACCOUNTS_FILE,
            upload_dir=UPLOAD_ROOT,
        )
    except OSError as error:
        raise SystemExit(
            f"Cannot start with S3 storage: {error}"
        ) from error
    return store, (
        f"Uploads are stored in {store.description}; the local disk is "
        f"only a cache (catalog {BUCKET_SYNC_NOTES[synced['catalog']]}, "
        f"teacher accounts {BUCKET_SYNC_NOTES[synced['teachers']]})."
    )


def main() -> None:
    args = parse_args()
    if args.host not in LOOPBACK_HOSTS and not (
        configured_teacher_username and configured_teacher_password
    ):
        raise SystemExit(
            "Refusing to serve on a non-local interface with the built-in "
            "demo credentials. Set CS_PORTAL_TEACHER_USERNAME and "
            "CS_PORTAL_TEACHER_PASSWORD first."
        )
    if DATA_FILE.resolve() == SEED_DATA_FILE.resolve():
        raise SystemExit(
            "CS_PORTAL_DATA_FILE must not point at the seed catalog "
            f"({SEED_DATA_FILE}); choose another path."
        )
    if not SEED_DATA_FILE.is_file():
        raise SystemExit(
            f"The seed catalog {SEED_DATA_FILE} does not exist. Check "
            "CS_PORTAL_SEED_FILE, or unset it to use the built-in library."
        )
    store, storage_note = connect_storage()
    if not DATA_FILE.exists():
        DATA_FILE.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(SEED_DATA_FILE, DATA_FILE)
    if REQUIRE_CONFIGURED_CREDENTIALS and not ALLOWED_PUBLIC_ORIGINS:
        print(
            "WARNING: CS_PORTAL_ALLOWED_ORIGINS is not set, so sign-in and "
            "every content change from the website will be refused. Set it "
            "to the website's HTTPS origin.",
            flush=True,
        )
    repository = PortalRepository(
        DATA_FILE,
        UPLOAD_ROOT,
        store,
        starter_text_path=STARTER_TEXT_FILE,
    )
    teacher_accounts = TeacherAccountStore(
        TEACHER_ACCOUNTS_FILE,
        reserved_usernames=(TEACHER_USERNAME,),
        store=store,
    )
    handler = partial(
        PortalRequestHandler,
        repository=repository,
        teacher_accounts=teacher_accounts,
        sessions=SessionStore(SESSIONS_FILE, SESSION_DURATION_SECONDS),
        audit_log=AuditLog(AUDIT_LOG_FILE),
    )
    server = None
    for port in range(args.port, args.port + 101):
        try:
            server = BoundedThreadingHTTPServer((args.host, port), handler)
            break
        except OSError as error:
            if error.errno != errno.EADDRINUSE:
                raise
    if server is None:
        raise OSError(
            f"No available port from {args.port} to {args.port + 100}."
        )

    actual_port = server.server_address[1]
    print(f"CS Core Portal: http://{args.host}:{actual_port}", flush=True)
    print(f"{storage_note} Press Ctrl+C to stop.", flush=True)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping CS Core Portal.")
    finally:
        server.server_close()


if __name__ == "__main__":
    main()
