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


class AdminDashboardAndAssignmentTestCase(unittest.TestCase):
    """Verify Admin dashboard, complaint inspection, department assignment, and role protection."""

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
        self.staff_client = self.app.test_client()

        # Register citizen and submit two complaints
        self.citizen_client.post(
            "/api/auth/register",
            json={
                "full_name": "Kiran Rao",
                "email": "kiran@example.com",
                "password": "Password123",
            },
        )
        res1 = self.citizen_client.post(
            "/api/citizen/complaints",
            data={
                "title": "Water pipe burst on Elm Street",
                "category": "Water",
                "location": "Elm Street, Block C",
                "latitude": "28.535516",
                "longitude": "77.391026",
                "description": "Continuous pipe leak flooding the sidewalk near Block C.",
                "image": (io.BytesIO(VALID_PNG_BYTES), "leak.png"),
            },
            content_type="multipart/form-data",
        )
        self.complaint1 = res1.get_json()["complaint"]

        res2 = self.citizen_client.post(
            "/api/citizen/complaints",
            data={
                "title": "Overflowing bins near Bus Terminal",
                "category": "Sanitation",
                "location": "Central Bus Terminal",
                "latitude": "28.540000",
                "longitude": "77.395000",
                "description": "Garbage bins have not been collected for two days.",
            },
            content_type="multipart/form-data",
        )
        self.complaint2 = res2.get_json()["complaint"]

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def _login_admin(self) -> None:
        res = self.admin_client.post(
            "/api/auth/admin/login",
            json={"email": "admin@civicconnect.local", "password": "TestAdminPass123"},
        )
        self.assertEqual(res.status_code, 200)

    def test_admin_can_view_all_complaints_and_assign_department(self) -> None:
        self._login_admin()

        # Admin dashboard page loads summary cards & citizen complaints
        page = self.admin_client.get("/admin")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("Total Complaints", html)
        self.assertIn("Pending Review", html)
        self.assertIn("In Progress", html)
        self.assertIn("Resolved", html)
        self.assertIn('id="admin-status-chart"', html)
        self.assertIn("chart.js", html)
        self.assertIn('id="chart-pending">2</strong>', html)
        self.assertIn('id="staff-create-form"', html)
        self.assertIn('name="email"', html)
        self.assertIn('name="department_id"', html)
        self.assertIn(self.complaint1["complaint_code"], html)
        self.assertIn(self.complaint2["complaint_code"], html)

        # Admin can inspect complaint detail and view uploaded image
        detail_res = self.admin_client.get(
            f"/api/admin/complaints/{self.complaint1['id']}"
        )
        self.assertEqual(detail_res.status_code, 200)
        detail = detail_res.get_json()["complaint"]
        self.assertEqual(detail["title"], "Water pipe burst on Elm Street")
        self.assertEqual(detail["citizen_name"], "Kiran Rao")
        self.assertAlmostEqual(detail["latitude"], 28.535516, places=5)
        self.assertAlmostEqual(detail["longitude"], 77.391026, places=5)
        self.assertEqual(detail["photo_url"], self.complaint1["photo_url"])

        img_res = self.admin_client.get(detail["photo_url"])
        self.assertEqual(img_res.status_code, 200)
        img_res.close()

        # Fetch Water department ID from SQLite departments endpoint
        dept_res = self.admin_client.get("/api/departments")
        depts = {d["name"]: d["id"] for d in dept_res.get_json()["departments"]}
        self.assertEqual(
            set(depts.keys()),
            {"Public Transport", "Sanitation", "Electricity", "Water", "Other"},
        )

        # Assign complaint1 to Water department
        assign_res = self.admin_client.post(
            f"/api/admin/complaints/{self.complaint1['id']}/assign",
            json={
                "department_id": depts["Water"],
                "notes": "Dispatch emergency repair crew.",
            },
        )
        self.assertEqual(assign_res.status_code, 200)
        assign_data = assign_res.get_json()
        self.assertEqual(assign_data["complaint"]["status"], "Assigned")
        self.assertEqual(assign_data["complaint"]["department_name"], "Water")
        self.assertEqual(
            assign_data["summary"],
            {
                "total": 2,
                "pending_review": 1,
                "assigned": 1,
                "in_progress": 0,
                "resolved": 0,
            },
        )

        # Verify SQLite assignments, complaints, and complaint_status_history
        conn = sqlite3.connect(self.db_path)
        try:
            comp_row = conn.execute(
                "SELECT status, department_id FROM complaints WHERE id = ?",
                (self.complaint1["id"],),
            ).fetchone()
            self.assertEqual(comp_row, ("Assigned", depts["Water"]))

            assign_row = conn.execute(
                "SELECT department_id, notes FROM assignments WHERE complaint_id = ?",
                (self.complaint1["id"],),
            ).fetchone()
            self.assertEqual(
                assign_row, (depts["Water"], "Dispatch emergency repair crew.")
            )

            hist_rows = conn.execute(
                "SELECT old_status, new_status FROM complaint_status_history WHERE complaint_id = ? ORDER BY id ASC",
                (self.complaint1["id"],),
            ).fetchall()
            self.assertEqual(
                hist_rows,
                [(None, "Pending Review"), ("Pending Review", "Assigned")],
            )
        finally:
            conn.close()

        # Verify search and category filtering
        search_res = self.admin_client.get(
            f"/api/admin/complaints?q={self.complaint2['complaint_code']}"
        )
        self.assertEqual(search_res.status_code, 200)
        self.assertEqual(len(search_res.get_json()["complaints"]), 1)
        self.assertEqual(
            search_res.get_json()["complaints"][0]["id"], self.complaint2["id"]
        )

        cat_res = self.admin_client.get("/api/admin/complaints?category=Water")
        self.assertEqual(cat_res.status_code, 200)
        self.assertEqual(len(cat_res.get_json()["complaints"]), 1)

    def test_invalid_department_and_non_admin_access_blocked(self) -> None:
        self._login_admin()
        bad_dept = self.admin_client.post(
            f"/api/admin/complaints/{self.complaint1['id']}/assign",
            json={"department_id": 99999},
        )
        self.assertEqual(bad_dept.status_code, 404)

        # Citizen cannot access admin page or admin APIs
        self.assertEqual(self.citizen_client.get("/admin").status_code, 302)
        self.assertEqual(
            self.citizen_client.get("/api/admin/complaints").status_code, 403
        )
        self.assertEqual(
            self.citizen_client.post(
                f"/api/admin/complaints/{self.complaint1['id']}/assign",
                json={"department_id": 1},
            ).status_code,
            403,
        )

        # Department staff cannot access admin page or admin APIs
        self.staff_client.post(
            "/api/auth/staff/login",
            json={"email": "staff.water@civicconnect.local", "password": "TestStaffPass123"},
        )
        self.assertEqual(self.staff_client.get("/admin").status_code, 302)
        self.assertEqual(
            self.staff_client.get("/api/admin/complaints").status_code, 403
        )
        self.assertEqual(
            self.staff_client.post(
                f"/api/admin/complaints/{self.complaint1['id']}/assign",
                json={"department_id": 1},
            ).status_code,
            403,
        )

    def test_admin_created_staff_receives_assigned_complaint_and_resolves_it(self) -> None:
        self._login_admin()
        departments = {
            item["name"]: item["id"]
            for item in self.admin_client.get("/api/departments").get_json()["departments"]
        }
        created = self.admin_client.post(
            "/api/admin/staff",
            json={
                "full_name": "New Water Officer",
                "email": "new.water@example.org",
                "password": "StrongWaterPass123",
                "department_id": departments["Water"],
            },
        )
        self.assertEqual(created.status_code, 201)

        assigned = self.admin_client.post(
            f"/api/admin/complaints/{self.complaint1['id']}/assign",
            json={"department_id": departments["Water"]},
        )
        self.assertEqual(assigned.status_code, 200)

        staff_login = self.staff_client.post(
            "/api/auth/staff/login",
            json={"email": "new.water@example.org", "password": "StrongWaterPass123"},
        )
        self.assertEqual(staff_login.status_code, 200)
        self.assertEqual(staff_login.get_json()["redirect_url"], "/staff")
        staff_list = self.staff_client.get("/api/staff/complaints").get_json()["complaints"]
        self.assertEqual([item["id"] for item in staff_list], [self.complaint1["id"]])

        started = self.staff_client.post(f"/api/staff/complaints/{self.complaint1['id']}/start")
        self.assertEqual(started.status_code, 200)
        resolved = self.staff_client.post(
            f"/api/staff/complaints/{self.complaint1['id']}/resolve",
            json={"resolution_note": "Repaired the leaking valve assembly."},
        )
        self.assertEqual(resolved.status_code, 200)

        citizen_complaints = self.citizen_client.get("/api/citizen/complaints").get_json()["complaints"]
        citizen_view = next(item for item in citizen_complaints if item["id"] == self.complaint1["id"])
        self.assertEqual(citizen_view["status"], "Resolved")
        self.assertEqual(citizen_view["department_name"], "Water")


if __name__ == "__main__":
    unittest.main()
