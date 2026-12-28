"""Attempt limiting, sessions, the audit log, and teacher accounts."""

import json
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import teachers
from security import AttemptLimiter, AuditLog, SessionStore
from teachers import DuplicateTeacherError, TeacherAccountStore


class TemporaryDirectoryTestCase(unittest.TestCase):
    def setUp(self):
        self.directory = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.directory)


class AttemptLimiterTests(unittest.TestCase):
    def test_blocks_after_the_limit_and_reports_the_wait(self):
        limiter = AttemptLimiter(max_attempts=3, window_seconds=60)
        keys = (("ip", "203.0.113.5"),)
        self.assertEqual([limiter.begin(keys) for _ in range(3)], [0, 0, 0])
        self.assertTrue(0 < limiter.begin(keys) <= 60)

    def test_forgiven_attempts_do_not_count(self):
        limiter = AttemptLimiter(max_attempts=2, window_seconds=60)
        keys = (("user", "asha"),)
        for _ in range(5):
            self.assertEqual(limiter.begin(keys), 0)
            limiter.forgive(keys)

    def test_one_blocked_key_blocks_the_attempt(self):
        limiter = AttemptLimiter(max_attempts=1, window_seconds=60)
        limiter.begin((("user", "asha"),))
        self.assertTrue(limiter.begin((("ip", "198.51.100.1"), ("user", "asha"))))
        # The refused attempt must not be charged to the innocent key.
        self.assertEqual(limiter.begin((("ip", "198.51.100.1"),)), 0)

    def test_attempts_expire_after_the_window(self):
        limiter = AttemptLimiter(max_attempts=1, window_seconds=60)
        keys = (("ip", "203.0.113.5"),)
        with mock.patch("security.time.time", return_value=1000.0):
            limiter.begin(keys)
        with mock.patch("security.time.time", return_value=1061.0):
            self.assertEqual(limiter.begin(keys), 0)


class SessionStoreTests(TemporaryDirectoryTestCase):
    def test_sessions_survive_a_restart_without_storing_tokens(self):
        path = self.directory / "sessions.json"
        token = SessionStore(path, 3600).create("asha", "teacher")
        self.assertNotIn(token, path.read_text("utf-8"))
        session = SessionStore(path, 3600).get(token)
        self.assertEqual((session.username, session.role), ("asha", "teacher"))

    def test_revoking_a_user_ends_all_of_their_sessions(self):
        store = SessionStore(self.directory / "sessions.json", 3600)
        first = store.create("asha", "teacher")
        second = store.create("asha", "teacher")
        other = store.create("ravi", "teacher")
        store.revoke_user("asha", "teacher")
        self.assertIsNone(store.get(first))
        self.assertIsNone(store.get(second))
        self.assertIsNotNone(store.get(other))

    def test_expired_and_unknown_tokens_are_rejected(self):
        store = SessionStore(self.directory / "sessions.json", -1)
        self.assertIsNone(store.get(store.create("asha", "teacher")))
        self.assertIsNone(store.get("not-a-token"))

    def test_damaged_file_only_signs_everyone_out(self):
        path = self.directory / "sessions.json"
        path.write_text("{not json", "utf-8")
        store = SessionStore(path, 3600)
        self.assertIsNotNone(store.get(store.create("asha", "teacher")))


class AuditLogTests(TemporaryDirectoryTestCase):
    def test_entries_are_appended_as_json_lines(self):
        log = AuditLog(self.directory / "audit.log")
        log.record(action="sign-in", user="asha")
        log.record(action="document-deleted", user="asha", title="Notes")
        entries = [
            json.loads(line)
            for line in (self.directory / "audit.log").read_text("utf-8").splitlines()
        ]
        self.assertEqual(
            [entry["action"] for entry in entries],
            ["sign-in", "document-deleted"],
        )
        self.assertTrue(all(entry["time"] for entry in entries))


class TeacherAccountStoreTests(TemporaryDirectoryTestCase):
    def setUp(self):
        super().setUp()
        # The real work factor makes every hash take a noticeable moment.
        patcher = mock.patch.object(teachers, "PASSWORD_HASH_ITERATIONS", 100_000)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.path = self.directory / "teachers.json"
        self.store = TeacherAccountStore(self.path, reserved_usernames=("admin",))

    def register(self, username="asha", password="correct horse"):
        return self.store.register(
            name="Asha Rao",
            username=username,
            password=password,
            confirm_password=password,
        )

    def test_register_and_verify(self):
        self.register()
        self.assertTrue(self.store.verify("Asha", "correct horse"))
        self.assertFalse(self.store.verify("asha", "wrong password"))
        self.assertFalse(self.store.verify("nobody", "correct horse"))
        self.assertNotIn("correct horse", self.path.read_text("utf-8"))

    def test_rejects_duplicates_reserved_names_and_weak_passwords(self):
        self.register()
        with self.assertRaises(DuplicateTeacherError):
            self.register()
        with self.assertRaises(DuplicateTeacherError):
            self.register(username="admin")
        with self.assertRaises(ValueError):
            self.register(username="ravi", password="short")

    def test_change_password_requires_the_current_one(self):
        self.register()
        with self.assertRaises(ValueError):
            self.store.change_password(
                "asha",
                current_password="wrong password",
                new_password="another secret",
                confirm_password="another secret",
            )
        self.store.change_password(
            "asha",
            current_password="correct horse",
            new_password="another secret",
            confirm_password="another secret",
        )
        self.assertFalse(self.store.verify("asha", "correct horse"))
        reloaded = TeacherAccountStore(self.path)
        self.assertTrue(reloaded.verify("asha", "another secret"))

    def test_delete_removes_the_account(self):
        self.register()
        self.store.delete("asha")
        self.assertFalse(self.store.verify("asha", "correct horse"))
        self.assertEqual(self.store.public_records(), [])
        with self.assertRaises(ValueError):
            self.store.delete("asha")

    def test_older_hashes_are_upgraded_at_sign_in(self):
        self.register()
        with mock.patch.object(teachers, "PASSWORD_HASH_ITERATIONS", 120_000):
            self.assertTrue(self.store.verify("asha", "correct horse"))
        record = json.loads(self.path.read_text("utf-8"))["teachers"][0]
        self.assertEqual(record["iterations"], 120_000)
        self.assertTrue(TeacherAccountStore(self.path).verify("asha", "correct horse"))

    def test_public_records_hold_no_password_material(self):
        self.register()
        self.assertEqual(
            set(self.store.public_records()[0]),
            {"id", "name", "username", "createdAt"},
        )


if __name__ == "__main__":
    unittest.main()
