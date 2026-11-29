import io
import os
import sqlite3
import tempfile
import unittest

from tests.test_helpers import create_test_app

VALID_PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n"
    b"\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01\x08\x02\x00\x00\x00\x90wS\xde"
    b"\x00\x00\x00\x0cIDATx\x9cc\xf8\xcf\xc0\x00\x00\x03\x01\x01\x00\xc9\xfe\x92\xef"
    b"\x00\x00\x00\x00IEND\xaeB`\x82"
)


class CitizenComplaintTestCase(unittest.TestCase):
    """Verify Citizen Dashboard, complaint creation, validation, image upload, and My Complaints."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "test_civic_connect.db")
        self.upload_dir = os.path.join(self.temp_dir.name, "uploads")
        self.app = create_test_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "UPLOAD_FOLDER": self.upload_dir,
                "SECRET_KEY": "test-secret-key",
            }
        )
        self.client = self.app.test_client()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _register_citizen(self, client, name: str, email: str) -> dict:
        res = client.post(
            "/api/auth/register",
            json={"full_name": name, "email": email, "password": "Password123"},
        )
        self.assertEqual(res.status_code, 201)
        return res.get_json()["user"]

    def test_citizen_dashboard_shows_real_zero_state_without_fake_data(self) -> None:
        citizen = self._register_citizen(self.client, "Riya Verma", "riya@example.com")
        page = self.client.get("/citizen")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)

        self.assertIn("Riya Verma", html)
        self.assertIn(citizen["user_uid"], html)
        self.assertIn("Total Complaints", html)
        self.assertIn("Pending", html)
        self.assertIn("In Progress", html)
        self.assertIn("Resolved", html)
        self.assertIn("Create Complaint", html)
        self.assertIn("Use My Current Location", html)
        self.assertIn("complaint-map", html)
        self.assertIn("You have not submitted any complaints yet.", html)

    def test_submit_complaint_with_valid_image_saves_sqlite_and_history(self) -> None:
        self._register_citizen(self.client, "Aarav Patel", "aarav@example.com")

        res = self.client.post(
            "/api/citizen/complaints",
            data={
                "title": "Streetlight out near Main Gate",
                "category": "Electricity",
                "location": "Sector 4, Main Gate Road",
                "latitude": "28.613912",
                "longitude": "77.209021",
                "description": "Three consecutive streetlights have been completely off for 4 nights.",
                "image": (io.BytesIO(VALID_PNG_BYTES), "streetlight.png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(res.status_code, 201)
        payload = res.get_json()
        complaint = payload["complaint"]

        self.assertTrue(complaint["complaint_code"].startswith("CC-"))
        self.assertEqual(complaint["status"], "Pending Review")
        self.assertEqual(complaint["category"], "Electricity")
        self.assertAlmostEqual(complaint["latitude"], 28.613912, places=5)
        self.assertAlmostEqual(complaint["longitude"], 77.209021, places=5)
        self.assertIsNotNone(complaint["photo_path"])
        self.assertTrue(
            os.path.exists(os.path.join(self.upload_dir, complaint["photo_path"]))
        )
        self.assertEqual(
            payload["summary"],
            {"total": 1, "pending": 1, "in_progress": 0, "resolved": 0},
        )

        # Owner can fetch uploaded photo; another citizen cannot
        img_res = self.client.get(complaint["photo_url"])
        self.assertEqual(img_res.status_code, 200)
        self.assertEqual(img_res.headers.get("X-Content-Type-Options"), "nosniff")
        self.assertEqual(img_res.headers.get("Cache-Control"), "private, no-store")
        img_res.close()

        other_client = self.app.test_client()
        self._register_citizen(other_client, "Other User", "other@example.com")
        forbidden_img = other_client.get(complaint["photo_url"])
        self.assertEqual(forbidden_img.status_code, 403)

        # Verify SQLite persistence including latitude, longitude, and status history
        conn = sqlite3.connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT title, status, category, latitude, longitude FROM complaints WHERE complaint_code = ?",
                (complaint["complaint_code"],),
            ).fetchone()
            self.assertEqual(row[:3], ("Streetlight out near Main Gate", "Pending Review", "Electricity"))
            self.assertAlmostEqual(row[3], 28.613912, places=5)
            self.assertAlmostEqual(row[4], 77.209021, places=5)

            history_row = conn.execute(
                "SELECT old_status, new_status FROM complaint_status_history WHERE complaint_id = ?",
                (complaint["id"],),
            ).fetchone()
            self.assertEqual(history_row, (None, "Pending Review"))
        finally:
            conn.close()

    def test_complaint_input_location_and_image_validation(self) -> None:
        self._register_citizen(self.client, "Test Citizen", "valid@example.com")

        malformed = self.client.post(
            "/api/citizen/complaints",
            json={"title": 42, "description": ["bad type"]},
        )
        self.assertEqual(malformed.status_code, 400)
        self.assertIn("error", malformed.get_json())

        # Missing map coordinates
        missing_coords = self.client.post(
            "/api/citizen/complaints",
            data={
                "title": "Blocked drain",
                "category": "Sanitation",
                "location": "Ward 2",
                "description": "Water is overflowing onto the road since morning.",
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(missing_coords.status_code, 400)

        # Out-of-range coordinates
        bad_coords = self.client.post(
            "/api/citizen/complaints",
            data={
                "title": "Blocked drain",
                "category": "Sanitation",
                "location": "Ward 2",
                "latitude": "120.5",
                "longitude": "77.2",
                "description": "Water is overflowing onto the road since morning.",
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(bad_coords.status_code, 400)

        # Invalid category
        bad_cat = self.client.post(
            "/api/citizen/complaints",
            data={
                "title": "Blocked drain",
                "category": "InvalidCategory",
                "location": "Ward 2",
                "latitude": "28.61",
                "longitude": "77.20",
                "description": "Water is overflowing onto the road since morning.",
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(bad_cat.status_code, 400)

        # Short description
        bad_desc = self.client.post(
            "/api/citizen/complaints",
            data={
                "title": "Pothole",
                "category": "Other",
                "location": "Ward 2",
                "latitude": "28.61",
                "longitude": "77.20",
                "description": "Too small",
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(bad_desc.status_code, 400)

        # Disallowed file extension
        bad_ext = self.client.post(
            "/api/citizen/complaints",
            data={
                "title": "Garbage overflow",
                "category": "Sanitation",
                "location": "Market Lane",
                "latitude": "28.61",
                "longitude": "77.20",
                "description": "Bins have not been cleared for three days in Market Lane.",
                "image": (io.BytesIO(b"not an image"), "notes.txt"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(bad_ext.status_code, 400)

        # Fake PNG content with .png extension
        fake_png = self.client.post(
            "/api/citizen/complaints",
            data={
                "title": "Garbage overflow",
                "category": "Sanitation",
                "location": "Market Lane",
                "latitude": "28.61",
                "longitude": "77.20",
                "description": "Bins have not been cleared for three days in Market Lane.",
                "image": (io.BytesIO(b"MZ_FAKE_EXECUTABLE_CONTENT"), "fake.png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(fake_png.status_code, 400)

    def test_my_complaints_shows_only_own_complaints_coordinates_and_filters(self) -> None:
        self._register_citizen(self.client, "Citizen One", "c1@example.com")
        self.client.post(
            "/api/citizen/complaints",
            data={
                "title": "Leaking water main",
                "category": "Water",
                "location": "Oak Street",
                "latitude": "12.971599",
                "longitude": "77.594563",
                "description": "Clean drinking water is leaking continuously near Oak Street.",
            },
            content_type="multipart/form-data",
        )
        self.client.post(
            "/api/citizen/complaints",
            data={
                "title": "Bus shelter roof broken",
                "category": "Public Transport",
                "location": "Central Avenue",
                "latitude": "12.975000",
                "longitude": "77.600000",
                "description": "The roof panel at Central Avenue bus stop is hanging loose.",
            },
            content_type="multipart/form-data",
        )

        # Second citizen submits their own complaint
        client2 = self.app.test_client()
        self._register_citizen(client2, "Citizen Two", "c2@example.com")
        client2.post(
            "/api/citizen/complaints",
            data={
                "title": "Citizen Two Issue",
                "category": "Sanitation",
                "location": "North Park",
                "latitude": "13.000000",
                "longitude": "77.610000",
                "description": "Park trash bins are overflowing onto the footpath.",
            },
            content_type="multipart/form-data",
        )

        # Citizen One only sees their 2 complaints on API & My Complaints page
        list_res = self.client.get("/api/citizen/complaints")
        self.assertEqual(list_res.status_code, 200)
        titles = [c["title"] for c in list_res.get_json()["complaints"]]
        self.assertEqual(len(titles), 2)
        self.assertNotIn("Citizen Two Issue", titles)

        filtered = self.client.get("/api/citizen/complaints?category=Water")
        self.assertEqual(filtered.status_code, 200)
        filtered_items = filtered.get_json()["complaints"]
        self.assertEqual(len(filtered_items), 1)
        self.assertEqual(filtered_items[0]["title"], "Leaking water main")

        page = self.client.get("/citizen/complaints")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("Leaking water main", html)
        self.assertIn("12.97160", html)
        self.assertIn("View on Map", html)
        self.assertIn("https://www.openstreetmap.org/?mlat=12.971599&mlon=77.594563#map=17/12.971599/77.594563", html)
        self.assertIn("Bus shelter roof broken", html)
        self.assertNotIn("Citizen Two Issue", html)

    def test_ensure_location_columns_adds_missing_lat_lng_safely(self) -> None:
        from db import init_db

        legacy_db = os.path.join(self.temp_dir.name, "legacy.db")
        conn = sqlite3.connect(legacy_db)
        conn.executescript(
            """
            CREATE TABLE departments (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                name TEXT NOT NULL UNIQUE,
                description TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE users (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                user_uid TEXT NOT NULL UNIQUE,
                full_name TEXT NOT NULL,
                email TEXT NOT NULL UNIQUE,
                password_hash TEXT NOT NULL,
                role TEXT NOT NULL,
                department_id INTEGER,
                created_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            CREATE TABLE complaints (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                complaint_code TEXT NOT NULL UNIQUE,
                citizen_id INTEGER NOT NULL,
                title TEXT NOT NULL,
                category TEXT NOT NULL,
                description TEXT NOT NULL,
                photo_path TEXT,
                location_text TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'Pending Review',
                department_id INTEGER,
                resolution_note TEXT,
                created_at TEXT NOT NULL DEFAULT (datetime('now')),
                updated_at TEXT NOT NULL DEFAULT (datetime('now'))
            );
            """
        )
        conn.commit()
        conn.close()

        init_db(legacy_db)
        conn = sqlite3.connect(legacy_db)
        try:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(complaints)").fetchall()}
            self.assertIn("latitude", cols)
            self.assertIn("longitude", cols)
        finally:
            conn.close()

    def test_legacy_upgrade_preserves_assignment_and_status_history(self) -> None:
        from db import init_db

        legacy_db = os.path.join(self.temp_dir.name, "legacy_workflow.db")
        conn = sqlite3.connect(legacy_db)
        conn.executescript(
            """
            CREATE TABLE departments (id INTEGER PRIMARY KEY, name TEXT, description TEXT);
            INSERT INTO departments VALUES (1, 'Water', 'Water department');
            CREATE TABLE users (
                id INTEGER PRIMARY KEY, user_uid TEXT, full_name TEXT, email TEXT,
                password_hash TEXT, role TEXT, department_id INTEGER, created_at TEXT
            );
            INSERT INTO users VALUES
                (1, 'CIT-OLD', 'Legacy Citizen', 'legacy@example.com', 'hash', 'citizen', NULL, '2026-01-01'),
                (2, 'ADM-OLD', 'Legacy Admin', 'admin.old@example.com', 'hash', 'admin', NULL, '2026-01-01');
            CREATE TABLE complaints (
                id INTEGER PRIMARY KEY, complaint_code TEXT, citizen_id INTEGER,
                category TEXT, description TEXT, photo_path TEXT, location_text TEXT,
                status TEXT, department_id INTEGER, resolution_note TEXT,
                created_at TEXT, updated_at TEXT
            );
            INSERT INTO complaints VALUES
                (1, 'CC-OLD-123', 1, 'Water', 'Old report details', NULL, 'Old Road', 'Assigned', 1, NULL,
                 '2026-01-01', '2026-01-02');
            CREATE TABLE assignments (
                id INTEGER PRIMARY KEY, complaint_id INTEGER, department_id INTEGER,
                assigned_by INTEGER, notes TEXT, assigned_at TEXT
            );
            INSERT INTO assignments VALUES (7, 1, 1, 2, 'Existing dispatch note', '2026-01-02');
            CREATE TABLE complaint_status_history (
                id INTEGER PRIMARY KEY, complaint_id INTEGER, old_status TEXT,
                new_status TEXT, changed_by INTEGER, note TEXT, changed_at TEXT
            );
            INSERT INTO complaint_status_history VALUES
                (11, 1, NULL, 'Pending Review', 1, 'Original report', '2026-01-01'),
                (12, 1, 'Pending Review', 'Assigned', 2, 'Assigned to Water', '2026-01-02');
            """
        )
        conn.commit()
        conn.close()

        init_db(legacy_db)

        conn = sqlite3.connect(legacy_db)
        try:
            complaint = conn.execute(
                "SELECT complaint_code, status, department_id FROM complaints WHERE id = 1"
            ).fetchone()
            self.assertEqual(complaint, ("CC-OLD-123", "Assigned", 1))
            history = conn.execute(
                "SELECT id, old_status, new_status, note FROM complaint_status_history WHERE complaint_id = 1 ORDER BY id"
            ).fetchall()
            self.assertEqual(
                history,
                [
                    (11, None, "Pending Review", "Original report"),
                    (12, "Pending Review", "Assigned", "Assigned to Water"),
                ],
            )
            assignment = conn.execute(
                "SELECT id, complaint_id, notes FROM assignments WHERE complaint_id = 1"
            ).fetchone()
            self.assertEqual(assignment, (7, 1, "Existing dispatch note"))
        finally:
            conn.close()

    def test_non_citizen_cannot_access_citizen_complaint_api(self) -> None:
        # Unauthenticated
        self.assertEqual(
            self.client.post("/api/citizen/complaints", data={}).status_code, 401
        )

        # Admin rejected
        self.client.post(
            "/api/auth/admin/login",
            json={"email": "admin@civicconnect.local", "password": "TestAdminPass123"},
        )
        self.assertEqual(
            self.client.post("/api/citizen/complaints", data={}).status_code, 403
        )


if __name__ == "__main__":
    unittest.main()
