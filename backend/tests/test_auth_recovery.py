"""Tests for the guarded bootstrap-admin password recovery path."""

import tempfile
from types import SimpleNamespace
import unittest
from pathlib import Path
from unittest.mock import patch

import auth
import database.db as database
from api.auth_routes import LoginIn, login


class BootstrapAdminRecoveryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.db_path = Path(self.temp.name) / "auth.sqlite3"
        self.db_patch = patch.object(database, "DB", self.db_path)
        self.db_patch.start()
        self.settings_patch = patch.object(auth, "settings", SimpleNamespace(
            bootstrap_admin_username="primary.admin",
            bootstrap_admin_password="configured-bootstrap-secret",
            jwt_secret="test-secret-that-is-at-least-32-characters",
            jwt_expiry_minutes=720,
        ))
        self.settings_patch.start()
        auth.init_auth_db()

    def tearDown(self):
        self.settings_patch.stop()
        self.db_patch.stop()
        self.temp.cleanup()

    def add_user(self, username="primary.admin", role="admin", status="Active"):
        with database.con() as db:
            cur = db.execute(
                "INSERT INTO users(username,password_hash,role,status,created_at) VALUES(?,?,?,?,?)",
                (username, auth.password_hash("old-db-password"), role, status, "2026-01-01"),
            )
            db.commit()
            return cur.lastrowid

    def test_bootstrap_secret_recovers_stale_hash_and_rotates_it(self):
        user_id = self.add_user("Primary.Admin")
        result = login(LoginIn(username="primary.admin", password="configured-bootstrap-secret"))
        self.assertEqual(result["user"]["id"], user_id)
        with database.con() as db:
            stored = db.execute("SELECT password_hash FROM users WHERE id=?", (user_id,)).fetchone()[0]
        self.assertTrue(auth.verify_password("configured-bootstrap-secret", stored))
        self.assertFalse(auth.verify_password("old-db-password", stored))

    def test_recovery_secret_does_not_work_for_other_users(self):
        self.add_user("another.admin")
        with self.assertRaises(Exception):
            login(LoginIn(username="another.admin", password="configured-bootstrap-secret"))

    def test_recovery_secret_does_not_activate_inactive_bootstrap(self):
        self.add_user(status="Rejected")
        with self.assertRaises(Exception):
            login(LoginIn(username="primary.admin", password="configured-bootstrap-secret"))


if __name__ == "__main__":
    unittest.main()
