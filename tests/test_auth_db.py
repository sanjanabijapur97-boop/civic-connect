import os
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from db import init_db
from tests.test_helpers import create_test_app


class DatabaseAndAuthTestCase(unittest.TestCase):
    """Verify SQLite schema, password hashing, unique IDs, sessions, and role portals."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_civic_connect.db")
        self.app = create_test_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "SECRET_KEY": "test-secret-key",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_all_required_tables_and_departments_exist(self) -> None:
        conn = sqlite3.connect(self.db_path)
        try:
            tables = {
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type='table'"
                ).fetchall()
            }
            expected_tables = {
                "users",
                "complaints",
                "departments",
                "assignments",
                "complaint_status_history",
            }
            self.assertTrue(expected_tables.issubset(tables))

            departments = {
                row[0]
                for row in conn.execute("SELECT name FROM departments").fetchall()
            }
            self.assertEqual(
                departments,
                {"Public Transport", "Sanitation", "Electricity", "Water", "Other"},
            )
        finally:
            conn.close()

    def test_clean_start_without_credentials_creates_schema_but_no_fake_users(self) -> None:
        clean_db = os.path.join(self.temp_dir.name, "clean_start.db")
        with patch.dict(os.environ, {}, clear=True):
            clean_app = create_test_app(
                {
                    "TESTING": True,
                    "DATABASE": clean_db,
                    "SECRET_KEY": "startup-smoke-test",
                },
                env_overrides={},
                provision_test_accounts=False,
            )

        conn = sqlite3.connect(clean_db)
        try:
            role_count = conn.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            self.assertEqual(role_count, 0)
        finally:
            conn.close()
        self.assertEqual(clean_app.test_client().get("/").status_code, 200)

    def test_citizen_registration_hashes_password_generates_unique_uid_and_sets_session(
        self,
    ) -> None:
        res1 = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Aarav Sharma",
                "email": "Aarav@Example.com",
                "password": "Password123",
            },
        )
        self.assertEqual(res1.status_code, 201)
        data1 = res1.get_json()
        user1 = data1["user"]
        self.assertEqual(user1["email"], "aarav@example.com")
        self.assertEqual(user1["role"], "citizen")
        self.assertTrue(user1["user_uid"].startswith("CIT-"))
        self.assertNotIn("password_hash", user1)

        # Verify session is active immediately after registration
        me_res = self.client.get("/api/auth/me")
        self.assertEqual(me_res.status_code, 200)
        self.assertEqual(me_res.get_json()["user"]["user_uid"], user1["user_uid"])

        # Register a second citizen using a fresh client and verify distinct UID
        client2 = self.app.test_client()
        res2 = client2.post(
            "/api/auth/register",
            json={
                "full_name": "Meera Nair",
                "email": "meera@example.com",
                "password": "Password123",
            },
        )
        self.assertEqual(res2.status_code, 201)
        user2 = res2.get_json()["user"]
        self.assertNotEqual(user1["user_uid"], user2["user_uid"])

        # Verify password is stored hashed, not plaintext, in SQLite
        conn = sqlite3.connect(self.db_path)
        try:
            stored_hash = conn.execute(
                "SELECT password_hash FROM users WHERE email = ?",
                ("aarav@example.com",),
            ).fetchone()[0]
            self.assertNotEqual(stored_hash, "Password123")
            self.assertTrue(
                stored_hash.startswith("scrypt:") or stored_hash.startswith("pbkdf2:")
            )
        finally:
            conn.close()

    def test_cannot_self_register_as_admin_or_staff_or_duplicate_email(self) -> None:
        for role in ("admin", "staff"):
            res = self.client.post(
                "/api/auth/register",
                json={
                    "full_name": "Malicious User",
                    "email": f"{role}.attempt@example.com",
                    "password": "Password123",
                    "role": role,
                },
            )
            self.assertEqual(res.status_code, 403)

        # Duplicate email check
        first = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Citizen One",
                "email": "dup@example.com",
                "password": "Password123",
            },
        )
        self.assertEqual(first.status_code, 201)

        dup = self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Citizen Two",
                "email": "dup@example.com",
                "password": "Password123",
            },
        )
        self.assertEqual(dup.status_code, 409)

    def test_registration_validates_field_bounds_and_malformed_json(self) -> None:
        invalid_payloads = [
            {"full_name": "A", "email": "a@example.com", "password": "Password123"},
            {"full_name": "Valid Citizen", "email": "not-an-email", "password": "Password123"},
            {"full_name": "Valid Citizen", "email": "a@example.com", "password": "x" * 129},
            {"full_name": ["unexpected"], "email": "a@example.com", "password": "Password123"},
        ]
        for payload in invalid_payloads:
            response = self.client.post("/api/auth/register", json=payload)
            self.assertEqual(response.status_code, 400)
            self.assertIn("error", response.get_json())

        self.assertEqual(
            self.client.post("/api/auth/register", json=["unexpected"]).status_code,
            400,
        )

    def test_citizen_login_and_logout_flow(self) -> None:
        self.client.post(
            "/api/auth/register",
            json={
                "full_name": "Citizen Test",
                "email": "citizen@example.com",
                "password": "Password123",
            },
        )
        self.client.post("/api/auth/logout")

        # Confirm session cleared
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.client.get("/citizen").status_code, 302)

        # Wrong password rejected
        bad = self.client.post(
            "/api/auth/login",
            json={"email": "citizen@example.com", "password": "WrongPassword"},
        )
        self.assertEqual(bad.status_code, 401)

        # Valid login works
        ok = self.client.post(
            "/api/auth/login",
            json={"email": "citizen@example.com", "password": "Password123"},
        )
        self.assertEqual(ok.status_code, 200)
        self.assertEqual(self.client.get("/citizen").status_code, 200)
        # Citizen cannot access admin or staff portals
        self.assertEqual(self.client.get("/admin").status_code, 302)
        self.assertEqual(self.client.get("/staff").status_code, 302)

        # Logout clears session
        out = self.client.post("/api/auth/logout")
        self.assertEqual(out.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_separate_admin_and_staff_login_portals(self) -> None:
        # Admin cannot log in via citizen or staff portal
        self.assertEqual(
            self.client.post(
                "/api/auth/login",
                json={"email": "admin@civicconnect.local", "password": "TestAdminPass123"},
            ).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(
                "/api/auth/staff/login",
                json={"email": "admin@civicconnect.local", "password": "TestAdminPass123"},
            ).status_code,
            403,
        )

        # Admin succeeds on admin login portal
        admin_res = self.client.post(
            "/api/auth/admin/login",
            json={"email": "admin@civicconnect.local", "password": "TestAdminPass123"},
        )
        self.assertEqual(admin_res.status_code, 200)
        self.assertEqual(admin_res.get_json()["user"]["role"], "admin")
        self.assertEqual(self.client.get("/admin").status_code, 200)
        self.client.post("/api/auth/logout")

        # Staff cannot log in via admin or citizen portal
        self.assertEqual(
            self.client.post(
                "/api/auth/admin/login",
                json={
                    "email": "staff.water@civicconnect.local",
                    "password": "TestStaffPass123",
                },
            ).status_code,
            403,
        )

        # Staff succeeds on staff login portal
        staff_res = self.client.post(
            "/api/auth/staff/login",
            json={
                "email": "staff.water@civicconnect.local",
                "password": "TestStaffPass123",
            },
        )
        self.assertEqual(staff_res.status_code, 200)
        staff_user = staff_res.get_json()["user"]
        self.assertEqual(staff_user["role"], "staff")
        self.assertEqual(staff_user["department_name"], "Water")
        self.assertEqual(self.client.get("/staff").status_code, 200)

    def test_configured_admin_and_department_emails_can_sign_in(self) -> None:
        configured_db = os.path.join(self.temp_dir.name, "configured_accounts.db")
        account_env = {
            "CIVIC_ADMIN_EMAIL": "administrator@sample.gov",
            "CIVIC_ADMIN_PASSWORD": "NewAdminPass123",
            "CIVIC_STAFF_WATER_EMAIL": "water.team@sample.gov",
            "CIVIC_STAFF_WATER_PASSWORD": "NewWaterPass123",
        }
        configured_app = create_test_app(
            {
                "TESTING": True,
                "DATABASE": configured_db,
                "SECRET_KEY": "configured-login-test",
            },
            env_overrides=account_env,
        )

        client = configured_app.test_client()
        admin_response = client.post(
            "/api/auth/admin/login",
            data={"email": " Administrator@Sample.gov ", "password": "NewAdminPass123"},
        )
        self.assertEqual(admin_response.status_code, 200)
        self.assertEqual(admin_response.get_json()["user"]["role"], "admin")

        client.post("/api/auth/logout")
        staff_response = client.post(
            "/api/auth/staff/login",
            json={"email": "WATER.TEAM@SAMPLE.GOV", "password": "NewWaterPass123"},
        )
        self.assertEqual(staff_response.status_code, 200)
        self.assertEqual(staff_response.get_json()["user"]["department_name"], "Water")


if __name__ == "__main__":
    unittest.main()
