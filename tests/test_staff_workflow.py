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


class DepartmentStaffWorkflowTestCase(unittest.TestCase):
    """Verify department isolation, Start Work, Resolve with note, and history timestamps."""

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
        self.citizen_client = self.app.test_client()
        self.admin_client = self.app.test_client()
        self.water_staff = self.app.test_client()
        self.sanitation_staff = self.app.test_client()

        # Citizen registers and submits two complaints
        self.citizen_client.post(
            "/api/auth/register",
            json={
                "full_name": "Neha Joshi",
                "email": "neha@example.com",
                "password": "Password123",
            },
        )
        c1 = self.citizen_client.post(
            "/api/citizen/complaints",
            data={
                "title": "Main water valve leaking",
                "category": "Water",
                "location": "Lakeview Road, Ward 5",
                "latitude": "19.076090",
                "longitude": "72.877426",
                "description": "High-pressure water leak near Lakeview Road junction.",
                "image": (io.BytesIO(VALID_PNG_BYTES), "valve.png"),
            },
            content_type="multipart/form-data",
        )
        self.water_complaint = c1.get_json()["complaint"]

        c2 = self.citizen_client.post(
            "/api/citizen/complaints",
            data={
                "title": "Blocked storm drain",
                "category": "Sanitation",
                "location": "Market Square",
                "latitude": "19.080000",
                "longitude": "72.880000",
                "description": "Drain is clogged with plastic waste causing waterlogging.",
            },
            content_type="multipart/form-data",
        )
        self.sanitation_complaint = c2.get_json()["complaint"]

        c3 = self.citizen_client.post(
            "/api/citizen/complaints",
            data={
                "title": "Unassigned streetlamp complaint",
                "category": "Electricity",
                "location": "Hilltop Lane",
                "latitude": "19.090000",
                "longitude": "72.890000",
                "description": "Streetlamp near Hilltop Lane curve has been flickering.",
            },
            content_type="multipart/form-data",
        )
        self.unassigned_complaint = c3.get_json()["complaint"]

        # Admin assigns c1 to Water and c2 to Sanitation; c3 remains Pending Review
        self.admin_client.post(
            "/api/auth/admin/login",
            json={"email": "admin@civicconnect.local", "password": "TestAdminPass123"},
        )
        depts = {
            d["name"]: d["id"]
            for d in self.admin_client.get("/api/departments").get_json()["departments"]
        }
        self.admin_client.post(
            f"/api/admin/complaints/{self.water_complaint['id']}/assign",
            json={"department_id": depts["Water"]},
        )
        self.admin_client.post(
            f"/api/admin/complaints/{self.sanitation_complaint['id']}/assign",
            json={"department_id": depts["Sanitation"]},
        )

        # Log in Water Staff and Sanitation Staff
        self.water_staff.post(
            "/api/auth/staff/login",
            json={"email": "staff.water@civicconnect.local", "password": "TestStaffPass123"},
        )
        self.sanitation_staff.post(
            "/api/auth/staff/login",
            json={
                "email": "staff.sanitation@civicconnect.local",
                "password": "TestStaffPass123",
            },
        )

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_staff_sees_only_own_department_and_cannot_touch_others(self) -> None:
        page = self.water_staff.get("/staff")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("Total Assigned", html)
        self.assertIn(self.water_complaint["complaint_code"], html)
        self.assertNotIn(self.sanitation_complaint["complaint_code"], html)
        self.assertNotIn(self.unassigned_complaint["complaint_code"], html)

        # API list returns only Water complaint
        list_res = self.water_staff.get("/api/staff/complaints")
        self.assertEqual(list_res.status_code, 200)
        data = list_res.get_json()
        self.assertEqual(len(data["complaints"]), 1)
        self.assertEqual(data["complaints"][0]["id"], self.water_complaint["id"])
        self.assertEqual(
            data["summary"],
            {"total_assigned": 1, "pending": 1, "in_progress": 0, "resolved": 0},
        )

        # Sanitation staff cannot view Water complaint details, image, start, or resolve
        self.assertEqual(
            self.sanitation_staff.get(
                f"/api/staff/complaints/{self.water_complaint['id']}"
            ).status_code,
            403,
        )
        self.assertEqual(
            self.sanitation_staff.get(self.water_complaint["photo_url"]).status_code,
            403,
        )
        self.assertEqual(
            self.sanitation_staff.post(
                f"/api/staff/complaints/{self.water_complaint['id']}/start"
            ).status_code,
            403,
        )
        self.assertEqual(
            self.sanitation_staff.post(
                f"/api/staff/complaints/{self.water_complaint['id']}/resolve",
                json={"resolution_note": "Trying unauthorized update"},
            ).status_code,
            403,
        )

        # Water staff also cannot touch unassigned Pending Review complaint
        self.assertEqual(
            self.water_staff.post(
                f"/api/staff/complaints/{self.unassigned_complaint['id']}/start"
            ).status_code,
            403,
        )

        # Citizen and Admin cannot call staff endpoints
        self.assertEqual(
            self.citizen_client.get("/api/staff/complaints").status_code, 403
        )
        self.assertEqual(
            self.admin_client.get("/api/staff/complaints").status_code, 403
        )

    def test_staff_start_work_and_resolve_with_note_updates_sqlite_and_citizen_view(
        self,
    ) -> None:
        # Water staff can view complaint detail, coordinates, and uploaded photo
        detail_res = self.water_staff.get(
            f"/api/staff/complaints/{self.water_complaint['id']}"
        )
        self.assertEqual(detail_res.status_code, 200)
        detail = detail_res.get_json()["complaint"]
        self.assertAlmostEqual(detail["latitude"], 19.076090, places=5)
        self.assertAlmostEqual(detail["longitude"], 72.877426, places=5)
        img_res = self.water_staff.get(self.water_complaint["photo_url"])
        self.assertEqual(img_res.status_code, 200)
        img_res.close()

        # Start Work -> In Progress
        start_res = self.water_staff.post(
            f"/api/staff/complaints/{self.water_complaint['id']}/start"
        )
        self.assertEqual(start_res.status_code, 200)
        start_data = start_res.get_json()
        self.assertEqual(start_data["complaint"]["status"], "In Progress")
        self.assertEqual(
            start_data["summary"],
            {"total_assigned": 1, "pending": 0, "in_progress": 1, "resolved": 0},
        )

        # Starting again should fail cleanly with 400
        start_again = self.water_staff.post(
            f"/api/staff/complaints/{self.water_complaint['id']}/start"
        )
        self.assertEqual(start_again.status_code, 400)

        # Resolving with too short note should fail with 400
        bad_resolve = self.water_staff.post(
            f"/api/staff/complaints/{self.water_complaint['id']}/resolve",
            json={"resolution_note": "ok"},
        )
        self.assertEqual(bad_resolve.status_code, 400)

        # Resolve Complaint with valid resolution note
        note = "Replaced damaged main valve gasket and restored water pressure."
        resolve_res = self.water_staff.post(
            f"/api/staff/complaints/{self.water_complaint['id']}/resolve",
            json={"resolution_note": note},
        )
        self.assertEqual(resolve_res.status_code, 200)
        resolve_data = resolve_res.get_json()
        self.assertEqual(resolve_data["complaint"]["status"], "Resolved")
        self.assertEqual(resolve_data["complaint"]["resolution_note"], note)
        self.assertEqual(
            resolve_data["summary"],
            {"total_assigned": 1, "pending": 0, "in_progress": 0, "resolved": 1},
        )

        # Verify SQLite status, resolution_note, and timestamped status history
        conn = sqlite3.connect(self.db_path)
        try:
            comp_row = conn.execute(
                "SELECT status, resolution_note FROM complaints WHERE id = ?",
                (self.water_complaint["id"],),
            ).fetchone()
            self.assertEqual(comp_row, ("Resolved", note))

            history_rows = conn.execute(
                """
                SELECT old_status, new_status, changed_at
                FROM complaint_status_history
                WHERE complaint_id = ?
                ORDER BY id ASC
                """,
                (self.water_complaint["id"],),
            ).fetchall()
            self.assertEqual(
                [(r[0], r[1]) for r in history_rows],
                [
                    (None, "Pending Review"),
                    ("Pending Review", "Assigned"),
                    ("Assigned", "In Progress"),
                    ("In Progress", "Resolved"),
                ],
            )
            self.assertTrue(all(bool(r[2]) for r in history_rows))
        finally:
            conn.close()

        # Verify Citizen sees updated Resolved status and resolution note
        citizen_list = self.citizen_client.get("/api/citizen/complaints").get_json()
        water_item = next(
            c
            for c in citizen_list["complaints"]
            if c["id"] == self.water_complaint["id"]
        )
        self.assertEqual(water_item["status"], "Resolved")
        self.assertEqual(water_item["resolution_note"], note)


if __name__ == "__main__":
    unittest.main()
