"""Sign-in attempt limiting, persistent sessions, and the audit log."""

from __future__ import annotations

import hashlib
import json
import math
import os
import secrets
import tempfile
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path


class AttemptLimiter:
    """Limit attempts per key (such as an IP address or username).

    Every attempt is recorded up front so parallel requests cannot slip
    past the limit; a successful attempt is forgiven afterwards.
    """

    def __init__(
        self,
        *,
        max_attempts: int = 10,
        window_seconds: int = 15 * 60,
        max_keys: int = 20_000,
    ) -> None:
        self._max_attempts = max_attempts
        self._window_seconds = window_seconds
        self._max_keys = max_keys
        self._attempts: dict[tuple[str, str], list[float]] = {}
        self._lock = threading.Lock()

    def begin(self, keys: tuple[tuple[str, str], ...]) -> int:
        """Record an attempt, or return the seconds to wait if blocked."""
        now = time.time()
        cutoff = now - self._window_seconds
        with self._lock:
            wait = 0.0
            for key in keys:
                recent = [
                    stamp for stamp in self._attempts.get(key, ())
                    if stamp > cutoff
                ]
                if recent:
                    self._attempts[key] = recent
                else:
                    self._attempts.pop(key, None)
                if len(recent) >= self._max_attempts:
                    wait = max(
                        wait, recent[0] + self._window_seconds - now
                    )
            if wait > 0:
                return max(1, math.ceil(wait))
            for key in keys:
                self._attempts.setdefault(key, []).append(now)
            self._trim(cutoff)
        return 0

    def forgive(self, keys: tuple[tuple[str, str], ...]) -> None:
        """Remove the attempt recorded by begin() after a success."""
        with self._lock:
            for key in keys:
                recent = self._attempts.get(key)
                if not recent:
                    continue
                recent.pop()
                if not recent:
                    del self._attempts[key]

    def _trim(self, cutoff: float) -> None:
        if len(self._attempts) <= self._max_keys:
            return
        for key in [
            key for key, stamps in self._attempts.items()
            if stamps[-1] <= cutoff
        ]:
            del self._attempts[key]
        while len(self._attempts) > self._max_keys:
            del self._attempts[next(iter(self._attempts))]


@dataclass(frozen=True)
class Session:
    """Who a signed-in session belongs to."""

    username: str
    role: str
    expires_at: float


class SessionStore:
    """Teacher sessions that survive a restart when the disk does.

    Only a SHA-256 digest of each token is kept, so a leaked session
    file cannot be replayed as a cookie.
    """

    def __init__(self, file_path: Path, duration_seconds: int) -> None:
        self._file_path = file_path
        self._duration_seconds = duration_seconds
        self._lock = threading.Lock()
        self._sessions = self._load()

    def create(self, username: str, role: str) -> str:
        """Start a session for a user and return its cookie token."""
        token = secrets.token_urlsafe(32)
        now = time.time()
        with self._lock:
            self._sessions = {
                digest: session
                for digest, session in self._sessions.items()
                if session.expires_at > now
            }
            self._sessions[self._digest(token)] = Session(
                username=username,
                role=role,
                expires_at=now + self._duration_seconds,
            )
            self._persist()
        return token

    def get(self, token: str) -> Session | None:
        """Return the unexpired session a cookie token names, if any."""
        digest = self._digest(token)
        with self._lock:
            session = self._sessions.get(digest)
            if session is None:
                return None
            if session.expires_at <= time.time():
                del self._sessions[digest]
                self._persist()
                return None
        return session

    def revoke(self, token: str) -> None:
        """End a session."""
        with self._lock:
            if self._sessions.pop(self._digest(token), None) is not None:
                self._persist()

    def revoke_user(self, username: str, role: str) -> None:
        """End every session that belongs to one user."""
        with self._lock:
            remaining = {
                digest: session
                for digest, session in self._sessions.items()
                if not (
                    session.username == username and session.role == role
                )
            }
            if len(remaining) != len(self._sessions):
                self._sessions = remaining
                self._persist()

    @staticmethod
    def _digest(token: str) -> str:
        return hashlib.sha256(token.encode("utf-8")).hexdigest()

    def _load(self) -> dict[str, Session]:
        # A missing or damaged session file only signs teachers out.
        try:
            payload = json.loads(self._file_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        if not isinstance(payload, dict):
            return {}
        now = time.time()
        sessions: dict[str, Session] = {}
        for digest, record in payload.items():
            if not isinstance(record, dict):
                continue
            username = record.get("username")
            role = record.get("role")
            expires_at = record.get("expiresAt")
            if (
                isinstance(username, str)
                and role in {"admin", "teacher"}
                and isinstance(expires_at, (int, float))
                and not isinstance(expires_at, bool)
                and expires_at > now
            ):
                sessions[digest] = Session(username, role, float(expires_at))
        return sessions

    def _persist(self) -> None:
        # Sessions stay valid in memory if the disk cannot be written.
        try:
            self._file_path.parent.mkdir(parents=True, exist_ok=True)
            descriptor, temporary_name = tempfile.mkstemp(
                prefix=".sessions-",
                suffix=".tmp",
                dir=self._file_path.parent,
                text=True,
            )
        except OSError:
            return
        temporary_path = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8") as output:
                json.dump(
                    {
                        digest: {
                            "username": session.username,
                            "role": session.role,
                            "expiresAt": session.expires_at,
                        }
                        for digest, session in self._sessions.items()
                    },
                    output,
                )
                output.flush()
                os.fsync(output.fileno())
            os.chmod(temporary_path, 0o600)
            os.replace(temporary_path, self._file_path)
        except OSError:
            pass
        finally:
            temporary_path.unlink(missing_ok=True)


class AuditLog:
    """Append-only record of who changed what, one JSON object per line."""

    def __init__(self, file_path: Path) -> None:
        self._file_path = file_path
        self._lock = threading.Lock()

    def record(self, **entry: object) -> None:
        """Append an entry; a full or read-only disk never blocks a change."""
        line = json.dumps(
            {
                "time": datetime.now(timezone.utc).isoformat(
                    timespec="seconds"
                ),
                **entry,
            },
            ensure_ascii=False,
        ) + "\n"
        with self._lock:
            try:
                self._file_path.parent.mkdir(parents=True, exist_ok=True)
                descriptor = os.open(
                    self._file_path,
                    os.O_WRONLY | os.O_APPEND | os.O_CREAT,
                    0o600,
                )
                with os.fdopen(descriptor, "wb") as output:
                    output.write(line.encode("utf-8"))
            except OSError:
                pass
