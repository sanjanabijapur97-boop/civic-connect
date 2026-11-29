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


class EndToEndWorkflowTestCase(unittest.TestCase):
    """Test the complete connected Civic Connect workflow across all three roles."""

    def setUp(self) -> None:
        self.temp_dir = tempfile.TemporaryDirectory()
        self.db_path = os.path.join(self.temp_dir.name, "e2e_civic_connect.db")
        self.upload_dir = os.path.join(self.temp_dir.name, "uploads")
        self.app = create_test_app(
            {
                "TESTING": True,
                "DATABASE": self.db_path,
                "UPLOAD_FOLDER": self.upload_dir,
                "SECRET_KEY": "e2e-test-secret",
            }
        )
        self.citizen = self.app.test_client()
        self.admin = self.app.test_client()
        self.staff = self.app.test_client()

    def tearDown(self) -> None:
        self.temp_dir.cleanup()

    def test_complete_complaint_lifecycle_using_sample_accounts(self) -> None:
        # 1. Sample Citizen logs in -> zero complaints initially (no hardcoded data)
        c_login = self.citizen.post(
            "/api/auth/login",
            json={"email": "citizen@civicconnect.local", "password": "TestCitizenPass123"},
        )
        self.assertEqual(c_login.status_code, 200)

        initial_dashboard = self.citizen.get("/citizen")
        self.assertEqual(initial_dashboard.status_code, 200)
        self.assertIn(
            "You have not submitted any complaints yet.",
            initial_dashboard.get_data(as_text=True),
        )

        # 2. Citizen submits complaint with photo and map coordinates
        submit_res = self.citizen.post(
            "/api/citizen/complaints",
            data={
                "title": "Transformer sparking near Park Avenue",
                "category": "Electricity",
                "location": "Park Avenue, Ward 7",
                "latitude": "28.628901",
                "longitude": "77.215678",
                "description": "Electric pole transformer has been sparking continuously since evening.",
                "image": (io.BytesIO(VALID_PNG_BYTES), "transformer.png"),
            },
            content_type="multipart/form-data",
        )
        self.assertEqual(submit_res.status_code, 201)
        complaint = submit_res.get_json()["complaint"]
        complaint_id = complaint["id"]
        complaint_code = complaint["complaint_code"]
        self.assertEqual(complaint["status"], "Pending Review")
        self.assertEqual(
            submit_res.get_json()["summary"],
            {"total": 1, "pending": 1, "in_progress": 0, "resolved": 0},
        )

        # 3. Sample Administrator logs in, reviews, and assigns to Electricity
        a_login = self.admin.post(
            "/api/auth/admin/login",
            json={"email": "admin@civicconnect.local", "password": "TestAdminPass123"},
        )
        self.assertEqual(a_login.status_code, 200)

        admin_list = self.admin.get("/api/admin/complaints").get_json()
        self.assertEqual(admin_list["summary"]["total"], 1)
        self.assertEqual(admin_list["summary"]["pending_review"], 1)

        depts = {
            d["name"]: d["id"]
            for d in self.admin.get("/api/departments").get_json()["departments"]
        }
        assign_res = self.admin.post(
            f"/api/admin/complaints/{complaint_id}/assign",
            json={
                "department_id": depts["Electricity"],
                "notes": "Urgent electrical safety inspection required.",
            },
        )
        self.assertEqual(assign_res.status_code, 200)
        self.assertEqual(assign_res.get_json()["complaint"]["status"], "Assigned")

        # Citizen immediately sees Assigned status and Electricity department
        c_after_assign = self.citizen.get("/api/citizen/complaints").get_json()
        self.assertEqual(c_after_assign["complaints"][0]["status"], "Assigned")
        self.assertEqual(c_after_assign["complaints"][0]["department_name"], "Electricity")

        # 4. Sample Electricity Department Staff logs in, sees complaint, starts work, resolves it
        s_login = self.staff.post(
            "/api/auth/staff/login",
            json={
                "email": "staff.electricity@civicconnect.local",
                "password": "TestStaffPass123",
            },
        )
        self.assertEqual(s_login.status_code, 200)

        staff_list = self.staff.get("/api/staff/complaints").get_json()
        self.assertEqual(len(staff_list["complaints"]), 1)
        self.assertEqual(staff_list["complaints"][0]["complaint_code"], complaint_code)
        self.assertEqual(
            staff_list["summary"],
            {"total_assigned": 1, "pending": 1, "in_progress": 0, "resolved": 0},
        )

        # Staff starts work -> In Progress
        start_res = self.staff.post(f"/api/staff/complaints/{complaint_id}/start")
        self.assertEqual(start_res.status_code, 200)
        self.assertEqual(start_res.get_json()["complaint"]["status"], "In Progress")

        # Citizen sees In Progress on dashboard summary & HTML
        c_progress_html = self.citizen.get("/citizen").get_data(as_text=True)
        self.assertIn("In Progress", c_progress_html)
        self.assertIn("Electricity", c_progress_html)
        self.assertIn(complaint_code, c_progress_html)

        # Staff resolves complaint with resolution note
        res_note = "Replaced faulty fuse link and insulated transformer jumper cable."
        resolve_res = self.staff.post(
            f"/api/staff/complaints/{complaint_id}/resolve",
            json={"resolution_note": res_note},
        )
        self.assertEqual(resolve_res.status_code, 200)
        self.assertEqual(
            resolve_res.get_json()["summary"],
            {"total_assigned": 1, "pending": 0, "in_progress": 0, "resolved": 1},
        )

        # 5. Citizen sees latest Resolved status, department, latest update, summary cards, and full history
        c_final_list = self.citizen.get("/api/citizen/complaints").get_json()
        self.assertEqual(
            c_final_list["summary"],
            {"total": 1, "pending": 0, "in_progress": 0, "resolved": 1},
        )
        final_item = c_final_list["complaints"][0]
        self.assertEqual(final_item["complaint_code"], complaint_code)
        self.assertEqual(final_item["department_name"], "Electricity")
        self.assertEqual(final_item["status"], "Resolved")
        self.assertIn(res_note, final_item["latest_update_note"])

        detail_res = self.citizen.get(f"/api/citizen/complaints/{complaint_id}")
        self.assertEqual(detail_res.status_code, 200)
        history = detail_res.get_json()["complaint"]["status_history"]
        self.assertEqual(
            [h["new_status"] for h in history],
            ["Pending Review", "Assigned", "In Progress", "Resolved"],
        )

        # Another citizen cannot read this complaint's status history
        other_citizen = self.app.test_client()
        other_citizen.post(
            "/api/auth/register",
            json={
                "full_name": "Other Citizen",
                "email": "other.e2e@example.com",
                "password": "Password123",
            },
        )
        self.assertEqual(
            other_citizen.get(f"/api/citizen/complaints/{complaint_id}").status_code,
            403,
        )

        # Verify shared SQLite database reflects final state across Admin dashboard too
        admin_final = self.admin.get("/api/admin/complaints").get_json()
        self.assertEqual(
            admin_final["summary"],
            {
                "total": 1,
                "pending_review": 0,
                "assigned": 0,
                "in_progress": 0,
                "resolved": 1,
            },
        )

        conn = sqlite3.connect(self.db_path)
        try:
            row = conn.execute(
                "SELECT status, resolution_note FROM complaints WHERE id = ?",
                (complaint_id,),
            ).fetchone()
            self.assertEqual(row, ("Resolved", res_note))
        finally:
            conn.close()


if __name__ == "__main__":
    unittest.main()
