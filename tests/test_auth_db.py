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
        self.assertEqual(admin_response.status_code, 302)
        self.assertEqual(admin_response.location, "/admin")
        self.assertEqual(client.get("/api/auth/me").get_json()["user"]["role"], "admin")

        client.post("/api/auth/logout")
        staff_response = client.post(
            "/api/auth/staff/login",
            json={"email": "WATER.TEAM@SAMPLE.GOV", "password": "NewWaterPass123"},
        )
        self.assertEqual(staff_response.status_code, 200)
        self.assertEqual(staff_response.get_json()["user"]["department_name"], "Water")

    def test_configured_admin_can_be_added_without_replacing_existing_users(self) -> None:
        before = sqlite3.connect(self.db_path)
        try:
            before_count = before.execute("SELECT COUNT(*) FROM users").fetchone()[0]
        finally:
            before.close()

        configured_app = create_test_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "UPLOAD_FOLDER": os.path.join(self.temp_dir.name, "uploads"),
                "SECRET_KEY": "additional-admin-test",
            },
            env_overrides={
                "CIVIC_ADMIN_EMAIL": "another.admin@example.org",
                "CIVIC_ADMIN_PASSWORD": "AnotherAdminPass123",
            },
        )
        client = configured_app.test_client()
        login = client.post(
            "/api/auth/admin/login",
            json={"email": "another.admin@example.org", "password": "AnotherAdminPass123"},
        )
        self.assertEqual(login.status_code, 200)
        self.assertEqual(client.get("/admin").status_code, 200)

        after = sqlite3.connect(self.db_path)
        try:
            after_count = after.execute("SELECT COUNT(*) FROM users").fetchone()[0]
            self.assertEqual(after_count, before_count + 1)
        finally:
            after.close()

    def test_all_role_logins_redirect_correctly_and_reject_wrong_credentials(self) -> None:
        anonymous = self.app.test_client()
        welcome_html = anonymous.get("/").get_data(as_text=True)
        self.assertIn("Civic Connect", welcome_html)
        self.assertIn("Connecting Citizens. Improving Communities.", welcome_html)
        self.assertIn("Get Started", welcome_html)
        self.assertIn("/portals", welcome_html)

        portals_html = anonymous.get("/portals").get_data(as_text=True)
        self.assertIn("Citizen Portal", portals_html)
        self.assertIn("Administrator Portal", portals_html)
        self.assertIn("Department Staff Portal", portals_html)

        for path, endpoint in (
            ("/login", "/api/auth/login"),
            ("/admin/login", "/api/auth/admin/login"),
            ("/staff/login", "/api/auth/staff/login"),
        ):
            page = anonymous.get(path)
            self.assertEqual(page.status_code, 200)
            page_html = page.get_data(as_text=True)
            self.assertIn('name="email"', page_html)
            self.assertIn('name="password"', page_html)
            self.assertIn(f'action="{endpoint}" method="post"', page_html)
            self.assertIn(f'data-endpoint="{endpoint}"', page_html)

        citizen = self.app.test_client()
        citizen.post(
            "/api/auth/register",
            json={"full_name": "Role Test Citizen", "email": "role.citizen@example.org", "password": "CitizenPass123"},
        )
        citizen.post("/api/auth/logout")
        citizen_login = citizen.post(
            "/api/auth/login",
            json={"email": "role.citizen@example.org", "password": "CitizenPass123"},
        )
        self.assertEqual(citizen_login.status_code, 200)
        self.assertEqual(citizen_login.get_json()["redirect_url"], "/citizen")
        self.assertEqual(citizen.get("/citizen").status_code, 200)
        self.assertEqual(citizen.get("/admin").status_code, 302)
        self.assertEqual(citizen.get("/admin").location, "/citizen")
        # A logged-in citizen can still open the separate admin portal to switch accounts.
        admin_portal = citizen.get("/admin/login")
        self.assertEqual(admin_portal.status_code, 200)
        self.assertIn("Administrator Login", admin_portal.get_data(as_text=True))
        self.assertIn("Sign out", admin_portal.get_data(as_text=True))
        self.assertEqual(
            citizen.post(
                "/api/auth/admin/login",
                json={"email": "role.citizen@example.org", "password": "CitizenPass123"},
            ).status_code,
            403,
        )

        # Failed form-post admin/staff login must redirect back to its own login page, never /citizen
        bad_admin_form = anonymous.post(
            "/api/auth/admin/login",
            data={"email": "admin@civicconnect.local", "password": "wrong-password"},
        )
        self.assertEqual(bad_admin_form.status_code, 302)
        self.assertIn("/admin/login", bad_admin_form.location)

        bad_staff_form = anonymous.post(
            "/api/auth/staff/login",
            data={"email": "staff.water@civicconnect.local", "password": "wrong-password"},
        )
        self.assertEqual(bad_staff_form.status_code, 302)
        self.assertIn("/staff/login", bad_staff_form.location)

        admin = self.app.test_client()
        admin_login = admin.post(
            "/api/auth/admin/login",
            json={"email": "admin@civicconnect.local", "password": "TestAdminPass123"},
        )
        self.assertEqual(admin_login.status_code, 200)
        self.assertEqual(admin_login.get_json()["redirect_url"], "/admin")
        self.assertEqual(admin.get("/admin").status_code, 200)
        self.assertEqual(
            admin.post(
                "/api/auth/admin/login",
                json={"email": "admin@civicconnect.local", "password": "wrong-password"},
            ).status_code,
            401,
        )

        staff = self.app.test_client()
        staff_login = staff.post(
            "/api/auth/staff/login",
            json={"email": "staff.water@civicconnect.local", "password": "TestStaffPass123"},
        )
        self.assertEqual(staff_login.status_code, 200)
        self.assertEqual(staff_login.get_json()["redirect_url"], "/staff")
        self.assertEqual(staff.get("/staff").status_code, 200)
        self.assertEqual(staff.get("/admin").status_code, 302)
        self.assertEqual(staff.get("/admin").location, "/staff")
        self.assertEqual(
            staff.post(
                "/api/auth/admin/login",
                json={"email": "staff.water@civicconnect.local", "password": "TestStaffPass123"},
            ).status_code,
            403,
        )
        self.assertEqual(
            staff.post(
                "/api/auth/staff/login",
                json={"email": "missing@example.org", "password": "some-password"},
            ).status_code,
            401,
        )

    def test_first_admin_cli_bootstrap_is_local_and_one_time(self) -> None:
        clean_db = os.path.join(self.temp_dir.name, "first_admin.db")
        clean_app = create_test_app(
            {"TESTING": True, "DATABASE": clean_db, "SECRET_KEY": "bootstrap-test"},
            provision_test_accounts=False,
        )
        runner = clean_app.test_cli_runner()
        result = runner.invoke(
            args=["create-admin"],
            input="First Administrator\nfirst.admin@example.org\nSafeBootstrapPass123\nSafeBootstrapPass123\n",
        )
        self.assertEqual(result.exit_code, 0, result.output)
        self.assertIn("Administrator account created", result.output)

        client = clean_app.test_client()
        login = client.post(
            "/api/auth/admin/login",
            json={"email": "first.admin@example.org", "password": "SafeBootstrapPass123"},
        )
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.get_json()["redirect_url"], "/admin")

        second_result = runner.invoke(args=["create-admin"], input="")
        self.assertNotEqual(second_result.exit_code, 0)
        self.assertIn("administrator already exists", second_result.output.lower())

    def test_admin_can_create_staff_accounts_without_exposing_password_hash(self) -> None:
        admin = self.app.test_client()
        self.assertEqual(
            admin.post(
                "/api/auth/admin/login",
                json={"email": "admin@civicconnect.local", "password": "TestAdminPass123"},
            ).status_code,
            200,
        )
        departments = admin.get("/api/departments").get_json()["departments"]
        water_id = next(item["id"] for item in departments if item["name"] == "Water")
        payload = {
            "full_name": "New Water Officer",
            "email": "new.water.officer@example.org",
            "password": "NewWaterOfficer123",
            "department_id": water_id,
        }
        created = admin.post("/api/admin/staff", json=payload)
        self.assertEqual(created.status_code, 201)
        staff_data = created.get_json()["user"]
        self.assertEqual(staff_data["role"], "staff")
        self.assertEqual(staff_data["department_name"], "Water")
        self.assertNotIn("password_hash", staff_data)

        staff = self.app.test_client()
        login = staff.post(
            "/api/auth/staff/login",
            json={"email": payload["email"], "password": payload["password"]},
        )
        self.assertEqual(login.status_code, 200)
        self.assertEqual(login.get_json()["redirect_url"], "/staff")
        self.assertEqual(staff.get("/staff").status_code, 200)
        self.assertEqual(
            staff.post("/api/admin/staff", json=payload).status_code,
            403,
        )

        duplicate = admin.post("/api/admin/staff", json=payload)
        self.assertEqual(duplicate.status_code, 409)

        citizen = self.app.test_client()
        citizen.post(
            "/api/auth/register",
            json={"full_name": "Blocked Citizen", "email": "blocked@example.org", "password": "CitizenPass123"},
        )
        self.assertEqual(citizen.post("/api/admin/staff", json=payload).status_code, 403)

    def test_one_email_one_role_and_pending_admin_staff_approval_flow(self) -> None:
        # 1. Registration pages render cleanly
        anon = self.app.test_client()
        self.assertEqual(anon.get("/admin/register").status_code, 200)
        staff_reg_page = anon.get("/staff/register")
        self.assertEqual(staff_reg_page.status_code, 200)
        self.assertIn("Water", staff_reg_page.get_data(as_text=True))

        # 2. One-email, one-account, one-role policy across all portals
        c_res = anon.post(
            "/api/auth/register",
            json={"full_name": "Unique Email Citizen", "email": "unique@example.org", "password": "CitizenPass123"},
        )
        self.assertEqual(c_res.status_code, 201)
        anon.post("/api/auth/logout")

        departments = anon.get("/api/departments").get_json()["departments"]
        water_id = next(d["id"] for d in departments if d["name"] == "Water")

        self.assertEqual(
            anon.post(
                "/api/auth/admin/register",
                json={"full_name": "Dup Admin", "email": " UNIQUE@example.org ", "password": "AdminPass123"},
            ).status_code,
            409,
        )
        self.assertEqual(
            anon.post(
                "/api/auth/staff/register",
                json={
                    "full_name": "Dup Staff",
                    "email": "unique@example.org",
                    "password": "StaffPass123",
                    "department_id": water_id,
                },
            ).status_code,
            409,
        )

        # 3. Pending Admin registration cannot sign in until approved
        pending_admin = anon.post(
            "/api/auth/admin/register",
            json={"full_name": "Pending Admin", "email": "pending.admin@example.org", "password": "PendingAdmin123"},
        )
        self.assertEqual(pending_admin.status_code, 202)
        self.assertTrue(pending_admin.get_json()["pending"])
        self.assertEqual(anon.get("/api/auth/me").status_code, 401)
        self.assertEqual(
            anon.post(
                "/api/auth/admin/login",
                json={"email": "pending.admin@example.org", "password": "PendingAdmin123"},
            ).status_code,
            403,
        )

        # 4. Pending Staff registration cannot sign in until approved
        pending_staff = anon.post(
            "/api/auth/staff/register",
            json={
                "full_name": "Pending Water Staff",
                "email": "pending.staff@example.org",
                "password": "PendingStaff123",
                "department_id": water_id,
            },
        )
        self.assertEqual(pending_staff.status_code, 202)
        self.assertTrue(pending_staff.get_json()["pending"])
        self.assertEqual(
            anon.post(
                "/api/auth/staff/login",
                json={"email": "pending.staff@example.org", "password": "PendingStaff123"},
            ).status_code,
            403,
        )

        # 5. Existing approved Admin approves both accounts from Admin Dashboard
        admin_client = self.app.test_client()
        self.assertEqual(
            admin_client.post(
                "/api/auth/admin/login",
                json={"email": "admin@civicconnect.local", "password": "TestAdminPass123"},
            ).status_code,
            200,
        )
        pending_admin_id = pending_admin.get_json()["user"]["id"]
        pending_staff_id = pending_staff.get_json()["user"]["id"]

        self.assertEqual(
            admin_client.post(f"/api/admin/users/{pending_admin_id}/approve").status_code,
            200,
        )
        self.assertEqual(
            admin_client.post(f"/api/admin/users/{pending_staff_id}/approve").status_code,
            200,
        )

        # Also test direct admin creation via /api/admin/admins
        direct_admin = admin_client.post(
            "/api/admin/admins",
            json={"full_name": "Co Admin", "email": "co.admin@example.org", "password": "CoAdminPass123"},
        )
        self.assertEqual(direct_admin.status_code, 201)

        # 6. Approved Admin & Staff can now log in and reach only their own dashboards
        new_admin_client = self.app.test_client()
        self.assertEqual(
            new_admin_client.post(
                "/api/auth/admin/login",
                json={"email": "pending.admin@example.org", "password": "PendingAdmin123"},
            ).status_code,
            200,
        )
        self.assertEqual(new_admin_client.get("/admin").status_code, 200)

        new_staff_client = self.app.test_client()
        staff_login = new_staff_client.post(
            "/api/auth/staff/login",
            json={"email": "pending.staff@example.org", "password": "PendingStaff123"},
        )
        self.assertEqual(staff_login.status_code, 200)
        self.assertEqual(staff_login.get_json()["redirect_url"], "/staff")
        self.assertEqual(new_staff_client.get("/staff").status_code, 200)
        self.assertEqual(new_staff_client.get("/admin").status_code, 302)
        self.assertEqual(new_staff_client.get("/admin").location, "/staff")


if __name__ == "__main__":
    unittest.main()
