import os
import secrets
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

from flask import current_app, g
from werkzeug.security import generate_password_hash

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

ALLOWED_CATEGORIES = (
    "Public Transport",
    "Sanitation",
    "Electricity",
    "Water",
    "Other",
)

DEFAULT_DEPARTMENTS = [
    ("Public Transport", "Buses, transit stops, traffic signals, and commuting infrastructure."),
    ("Sanitation", "Waste collection, street cleaning, drainage, and public hygiene."),
    ("Electricity", "Streetlights, power outages, exposed wiring, and electrical poles."),
    ("Water", "Water supply interruptions, pipe leaks, and water quality issues."),
    ("Other", "General civic issues not covered by specialized departments."),
]

ROLE_UID_PREFIX = {
    "citizen": "CIT",
    "admin": "ADM",
    "staff": "STF",
}

DEPARTMENT_STAFF_PROFILES = [
    ("Transport Operations Officer", "Public Transport"),
    ("Sanitation Field Officer", "Sanitation"),
    ("Electricity Grid Officer", "Electricity"),
    ("Water Works Officer", "Water"),
    ("General Civic Officer", "Other"),
]


def connect_sqlite(db_path: str) -> sqlite3.Connection:
    """Create a SQLite connection with Row factory and foreign keys enabled."""
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON;")
    return conn


def get_db() -> sqlite3.Connection:
    """Return the per-request SQLite connection stored on Flask's `g`."""
    if "db" not in g:
        g.db = connect_sqlite(current_app.config["DATABASE"])
    return g.db


def close_db(_error: Optional[BaseException] = None) -> None:
    """Close the per-request SQLite connection if it was opened."""
    db = g.pop("db", None)
    if db is not None:
        db.close()


def generate_unique_user_id(conn: sqlite3.Connection, role: str) -> str:
    """Generate a collision-checked unique public user ID prefixed by role."""
    prefix = ROLE_UID_PREFIX.get(role, "USR")
    while True:
        candidate = f"{prefix}-{secrets.token_hex(4).upper()}"
        exists = conn.execute(
            "SELECT 1 FROM users WHERE user_uid = ?",
            (candidate,),
        ).fetchone()
        if exists is None:
            return candidate


def generate_unique_complaint_code(conn: sqlite3.Connection) -> str:
    """Generate a collision-checked unique complaint tracking ID (e.g. CC-2026-A1B2C3)."""
    year = datetime.now(timezone.utc).year
    while True:
        candidate = f"CC-{year}-{secrets.token_hex(3).upper()}"
        exists = conn.execute(
            "SELECT 1 FROM complaints WHERE complaint_code = ?",
            (candidate,),
        ).fetchone()
        if exists is None:
            return candidate


def get_user_by_email(conn: sqlite3.Connection, email: str) -> Optional[sqlite3.Row]:
    """Fetch a user row (including department name) by normalized email."""
    return conn.execute(
        """
        SELECT u.*, d.name AS department_name
        FROM users u
        LEFT JOIN departments d ON d.id = u.department_id
        WHERE u.email = ?
        """,
        (email.strip().lower(),),
    ).fetchone()


def get_user_by_id(conn: sqlite3.Connection, user_id: int) -> Optional[sqlite3.Row]:
    """Fetch a user row (including department name) by primary key id."""
    return conn.execute(
        """
        SELECT u.*, d.name AS department_name
        FROM users u
        LEFT JOIN departments d ON d.id = u.department_id
        WHERE u.id = ?
        """,
        (user_id,),
    ).fetchone()


def create_department_staff(
    conn: sqlite3.Connection,
    full_name: str,
    email: str,
    password: str,
    department_id: int,
) -> dict:
    """Create an approved staff login bound to one department and return its safe record."""
    normalized_email = email.strip().lower()
    department = conn.execute(
        "SELECT id FROM departments WHERE id = ?", (department_id,)
    ).fetchone()
    if department is None:
        raise LookupError("Selected department does not exist.")
    if get_user_by_email(conn, normalized_email) is not None:
        raise FileExistsError("An account with this email already exists.")

    cursor = conn.execute(
        """
        INSERT INTO users (user_uid, full_name, email, password_hash, role, department_id, approval_status)
        VALUES (?, ?, ?, ?, 'staff', ?, 'approved')
        """,
        (
            generate_unique_user_id(conn, "staff"),
            full_name.strip(),
            normalized_email,
            generate_password_hash(password),
            department_id,
        ),
    )
    conn.commit()
    return serialize_user(get_user_by_id(conn, cursor.lastrowid))


def create_approved_admin(
    conn: sqlite3.Connection,
    full_name: str,
    email: str,
    password: str,
) -> dict:
    """Create an approved administrator account on behalf of an existing admin."""
    normalized_email = email.strip().lower()
    if get_user_by_email(conn, normalized_email) is not None:
        raise FileExistsError("An account with this email already exists.")

    cursor = conn.execute(
        """
        INSERT INTO users (user_uid, full_name, email, password_hash, role, department_id, approval_status)
        VALUES (?, ?, ?, ?, 'admin', NULL, 'approved')
        """,
        (
            generate_unique_user_id(conn, "admin"),
            full_name.strip(),
            normalized_email,
            generate_password_hash(password),
        ),
    )
    conn.commit()
    return serialize_user(get_user_by_id(conn, cursor.lastrowid))


def create_pending_role_account(
    conn: sqlite3.Connection,
    full_name: str,
    email: str,
    password: str,
    role: str,
    department_id: Optional[int] = None,
) -> dict:
    """Create a pending Admin or Department Staff registration awaiting admin approval."""
    if role not in ("admin", "staff"):
        raise ValueError("Pending registration is only for admin or staff roles.")

    normalized_email = email.strip().lower()
    if get_user_by_email(conn, normalized_email) is not None:
        raise FileExistsError("An account with this email already exists.")

    resolved_dept_id = None
    if role == "staff":
        if department_id is None:
            raise ValueError("Please select a department.")
        dept = conn.execute(
            "SELECT id FROM departments WHERE id = ?", (department_id,)
        ).fetchone()
        if dept is None:
            raise LookupError("Selected department does not exist.")
        resolved_dept_id = dept["id"]

    cursor = conn.execute(
        """
        INSERT INTO users (user_uid, full_name, email, password_hash, role, department_id, approval_status)
        VALUES (?, ?, ?, ?, ?, ?, 'pending')
        """,
        (
            generate_unique_user_id(conn, role),
            full_name.strip(),
            normalized_email,
            generate_password_hash(password),
            role,
            resolved_dept_id,
        ),
    )
    conn.commit()
    return serialize_user(get_user_by_id(conn, cursor.lastrowid))


def list_admin_users(conn: sqlite3.Connection) -> dict:
    """Return pending admin/staff requests and authorized admin/staff accounts."""
    rows = conn.execute(
        """
        SELECT u.*, d.name AS department_name
        FROM users u
        LEFT JOIN departments d ON d.id = u.department_id
        WHERE u.role IN ('admin', 'staff')
        ORDER BY
            CASE u.approval_status WHEN 'pending' THEN 0 WHEN 'approved' THEN 1 ELSE 2 END,
            u.created_at DESC,
            u.id DESC
        """
    ).fetchall()
    serialized = [serialize_user(row) for row in rows]
    return {
        "pending_requests": [u for u in serialized if u["approval_status"] == "pending"],
        "authorized_accounts": [u for u in serialized if u["approval_status"] == "approved"],
    }


def update_user_approval(
    conn: sqlite3.Connection,
    user_id: int,
    new_status: str,
    acting_admin_id: int,
) -> dict:
    """Approve or reject a pending admin or staff account."""
    if new_status not in ("approved", "rejected"):
        raise ValueError("Invalid approval status.")

    target = get_user_by_id(conn, user_id)
    if target is None:
        raise LookupError("User account not found.")
    if target["role"] not in ("admin", "staff"):
        raise ValueError("Only administrator or department staff accounts require approval.")
    if target["id"] == acting_admin_id and new_status == "rejected":
        raise ValueError("You cannot reject your own active administrator account.")

    conn.execute(
        "UPDATE users SET approval_status = ? WHERE id = ?",
        (new_status, user_id),
    )
    conn.commit()
    return serialize_user(get_user_by_id(conn, user_id))


def serialize_user(row: sqlite3.Row) -> dict:
    """Convert a SQLite user row to a safe dictionary without password_hash."""
    keys = row.keys()
    return {
        "id": row["id"],
        "user_uid": row["user_uid"],
        "full_name": row["full_name"],
        "email": row["email"],
        "role": row["role"],
        "department_id": row["department_id"],
        "department_name": row["department_name"],
        "approval_status": row["approval_status"] if "approval_status" in keys else "approved",
        "created_at": row["created_at"],
    }


def serialize_complaint(row: sqlite3.Row) -> dict:
    """Convert a SQLite complaint row to a JSON-ready dictionary."""
    keys = row.keys()
    photo_path = row["photo_path"]
    payload = {
        "id": row["id"],
        "complaint_code": row["complaint_code"],
        "citizen_id": row["citizen_id"],
        "title": row["title"],
        "category": row["category"],
        "description": row["description"],
        "photo_path": photo_path,
        "photo_url": f"/uploads/{photo_path}" if photo_path else None,
        "location_text": row["location_text"],
        "latitude": row["latitude"],
        "longitude": row["longitude"],
        "status": row["status"],
        "department_id": row["department_id"],
        "department_name": row["department_name"] if "department_name" in keys else None,
        "resolution_note": row["resolution_note"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if "citizen_name" in keys:
        payload["citizen_name"] = row["citizen_name"]
    if "citizen_email" in keys:
        payload["citizen_email"] = row["citizen_email"]
    if "citizen_uid" in keys:
        payload["citizen_uid"] = row["citizen_uid"]
    if "latest_update_note" in keys:
        payload["latest_update_note"] = row["latest_update_note"]
    if "latest_update_at" in keys:
        payload["latest_update_at"] = row["latest_update_at"]
    return payload


def get_citizen_complaint_summary(conn: sqlite3.Connection, citizen_id: int) -> dict:
    """Return complaint counts by bucket for a specific citizen from SQLite."""
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS total,
            COALESCE(SUM(CASE WHEN status IN ('Pending Review', 'Assigned') THEN 1 ELSE 0 END), 0) AS pending,
            COALESCE(SUM(CASE WHEN status = 'In Progress' THEN 1 ELSE 0 END), 0) AS in_progress,
            COALESCE(SUM(CASE WHEN status = 'Resolved' THEN 1 ELSE 0 END), 0) AS resolved
        FROM complaints
        WHERE citizen_id = ?
        """,
        (citizen_id,),
    ).fetchone()
    return {
        "total": row["total"],
        "pending": row["pending"],
        "in_progress": row["in_progress"],
        "resolved": row["resolved"],
    }


def get_citizen_complaints(
    conn: sqlite3.Connection,
    citizen_id: int,
    status_filter: Optional[str] = None,
    category_filter: Optional[str] = None,
) -> list[dict]:
    """Fetch all complaints belonging to `citizen_id`, including latest status update."""
    query = """
        SELECT
            c.*,
            d.name AS department_name,
            (
                SELECT h.note
                FROM complaint_status_history h
                WHERE h.complaint_id = c.id
                ORDER BY h.id DESC
                LIMIT 1
            ) AS latest_update_note,
            (
                SELECT h.changed_at
                FROM complaint_status_history h
                WHERE h.complaint_id = c.id
                ORDER BY h.id DESC
                LIMIT 1
            ) AS latest_update_at
        FROM complaints c
        LEFT JOIN departments d ON d.id = c.department_id
        WHERE c.citizen_id = ?
    """
    params: list = [citizen_id]

    if status_filter:
        query += " AND c.status = ?"
        params.append(status_filter)

    if category_filter:
        query += " AND c.category = ?"
        params.append(category_filter)

    query += " ORDER BY c.updated_at DESC, c.id DESC"
    rows = conn.execute(query, params).fetchall()
    return [serialize_complaint(row) for row in rows]


def get_citizen_complaint_detail(
    conn: sqlite3.Connection,
    complaint_id: int,
    citizen_id: int,
) -> dict:
    """Return full complaint detail and status history if owned by `citizen_id`."""
    row = conn.execute(
        "SELECT id, citizen_id FROM complaints WHERE id = ?",
        (complaint_id,),
    ).fetchone()
    if row is None:
        raise LookupError("Complaint not found.")
    if row["citizen_id"] != citizen_id:
        raise PermissionError("Forbidden: you can only view your own complaints.")
    return get_complaint_detail(conn, complaint_id)


def get_admin_complaint_summary(conn: sqlite3.Connection) -> dict:
    """Return platform-wide complaint summary counts for the Administrator dashboard."""
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS total,
            COALESCE(SUM(CASE WHEN status = 'Pending Review' THEN 1 ELSE 0 END), 0) AS pending_review,
            COALESCE(SUM(CASE WHEN status = 'Assigned' THEN 1 ELSE 0 END), 0) AS assigned,
            COALESCE(SUM(CASE WHEN status = 'In Progress' THEN 1 ELSE 0 END), 0) AS in_progress,
            COALESCE(SUM(CASE WHEN status = 'Resolved' THEN 1 ELSE 0 END), 0) AS resolved
        FROM complaints
        """
    ).fetchone()
    return {
        "total": row["total"],
        "pending_review": row["pending_review"],
        "assigned": row["assigned"],
        "in_progress": row["in_progress"],
        "resolved": row["resolved"],
    }


def get_all_complaints(
    conn: sqlite3.Connection,
    status_filter: Optional[str] = None,
    category_filter: Optional[str] = None,
    search_query: Optional[str] = None,
) -> list[dict]:
    """Fetch all citizen complaints with citizen and department metadata for admins."""
    query = """
        SELECT
            c.*,
            d.name AS department_name,
            u.full_name AS citizen_name,
            u.email AS citizen_email,
            u.user_uid AS citizen_uid
        FROM complaints c
        JOIN users u ON u.id = c.citizen_id
        LEFT JOIN departments d ON d.id = c.department_id
        WHERE 1 = 1
    """
    params: list = []

    if status_filter:
        query += " AND c.status = ?"
        params.append(status_filter)

    if category_filter:
        query += " AND c.category = ?"
        params.append(category_filter)

    if search_query:
        like_term = f"%{search_query.strip()}%"
        query += """
            AND (
                c.complaint_code LIKE ?
                OR c.title LIKE ?
                OR c.location_text LIKE ?
                OR u.full_name LIKE ?
            )
        """
        params.extend([like_term, like_term, like_term, like_term])

    query += " ORDER BY c.created_at DESC, c.id DESC"
    rows = conn.execute(query, params).fetchall()
    return [serialize_complaint(row) for row in rows]


def get_complaint_detail(conn: sqlite3.Connection, complaint_id: int) -> Optional[dict]:
    """Fetch a single complaint along with its assignment log and status history."""
    row = conn.execute(
        """
        SELECT
            c.*,
            d.name AS department_name,
            u.full_name AS citizen_name,
            u.email AS citizen_email,
            u.user_uid AS citizen_uid
        FROM complaints c
        JOIN users u ON u.id = c.citizen_id
        LEFT JOIN departments d ON d.id = c.department_id
        WHERE c.id = ?
        """,
        (complaint_id,),
    ).fetchone()
    if row is None:
        return None

    detail = serialize_complaint(row)
    history_rows = conn.execute(
        """
        SELECT h.id, h.old_status, h.new_status, h.note, h.changed_at, u.full_name AS changed_by_name, u.role AS changed_by_role
        FROM complaint_status_history h
        JOIN users u ON u.id = h.changed_by
        WHERE h.complaint_id = ?
        ORDER BY h.changed_at ASC, h.id ASC
        """,
        (complaint_id,),
    ).fetchall()
    detail["status_history"] = [dict(h) for h in history_rows]

    assignment_rows = conn.execute(
        """
        SELECT a.id, a.notes, a.assigned_at, d.name AS department_name, u.full_name AS assigned_by_name
        FROM assignments a
        JOIN departments d ON d.id = a.department_id
        JOIN users u ON u.id = a.assigned_by
        WHERE a.complaint_id = ?
        ORDER BY a.assigned_at DESC, a.id DESC
        """,
        (complaint_id,),
    ).fetchall()
    detail["assignments"] = [dict(a) for a in assignment_rows]
    return detail


def assign_complaint_to_department(
    conn: sqlite3.Connection,
    complaint_id: int,
    department_id: int,
    admin_user_id: int,
    notes: Optional[str] = None,
) -> dict:
    """Assign a complaint to a department, save assignment record, and update status."""
    complaint = conn.execute(
        "SELECT id, status FROM complaints WHERE id = ?",
        (complaint_id,),
    ).fetchone()
    if complaint is None:
        raise LookupError("Complaint not found.")

    if complaint["status"] == "Resolved":
        raise ValueError("Resolved complaints cannot be reassigned.")

    department = conn.execute(
        "SELECT id, name FROM departments WHERE id = ?",
        (department_id,),
    ).fetchone()
    if department is None:
        raise LookupError("Selected department does not exist.")

    old_status = complaint["status"]
    new_status = "Assigned" if old_status in ("Pending Review", "Assigned") else old_status
    cleaned_notes = (notes or "").strip() or None

    conn.execute(
        """
        INSERT INTO assignments (complaint_id, department_id, assigned_by, notes)
        VALUES (?, ?, ?, ?)
        """,
        (complaint_id, department_id, admin_user_id, cleaned_notes),
    )

    conn.execute(
        """
        UPDATE complaints
        SET department_id = ?, status = ?, updated_at = datetime('now')
        WHERE id = ?
        """,
        (department_id, new_status, complaint_id),
    )

    history_note = f"Assigned to {department['name']} department"
    if cleaned_notes:
        history_note = f"{history_note}: {cleaned_notes}"

    conn.execute(
        """
        INSERT INTO complaint_status_history (complaint_id, old_status, new_status, changed_by, note)
        VALUES (?, ?, ?, ?, ?)
        """,
        (complaint_id, old_status, new_status, admin_user_id, history_note),
    )
    conn.commit()
    return get_complaint_detail(conn, complaint_id)


def get_staff_complaint_summary(conn: sqlite3.Connection, department_id: int) -> dict:
    """Return assigned complaint summary counts for a specific department."""
    row = conn.execute(
        """
        SELECT
            COUNT(*) AS total_assigned,
            COALESCE(SUM(CASE WHEN status = 'Assigned' THEN 1 ELSE 0 END), 0) AS pending,
            COALESCE(SUM(CASE WHEN status = 'In Progress' THEN 1 ELSE 0 END), 0) AS in_progress,
            COALESCE(SUM(CASE WHEN status = 'Resolved' THEN 1 ELSE 0 END), 0) AS resolved
        FROM complaints
        WHERE department_id = ?
        """,
        (department_id,),
    ).fetchone()
    return {
        "total_assigned": row["total_assigned"],
        "pending": row["pending"],
        "in_progress": row["in_progress"],
        "resolved": row["resolved"],
    }


def get_department_complaints(
    conn: sqlite3.Connection,
    department_id: int,
    status_filter: Optional[str] = None,
    search_query: Optional[str] = None,
) -> list[dict]:
    """Fetch complaints assigned strictly to `department_id`."""
    query = """
        SELECT
            c.*,
            d.name AS department_name,
            u.full_name AS citizen_name,
            u.email AS citizen_email,
            u.user_uid AS citizen_uid
        FROM complaints c
        JOIN users u ON u.id = c.citizen_id
        LEFT JOIN departments d ON d.id = c.department_id
        WHERE c.department_id = ?
    """
    params: list = [department_id]

    if status_filter:
        query += " AND c.status = ?"
        params.append(status_filter)

    if search_query:
        like_term = f"%{search_query.strip()}%"
        query += """
            AND (
                c.complaint_code LIKE ?
                OR c.title LIKE ?
                OR c.location_text LIKE ?
                OR u.full_name LIKE ?
            )
        """
        params.extend([like_term, like_term, like_term, like_term])

    query += " ORDER BY c.updated_at DESC, c.id DESC"
    rows = conn.execute(query, params).fetchall()
    return [serialize_complaint(row) for row in rows]


def _get_owned_department_complaint(
    conn: sqlite3.Connection,
    complaint_id: int,
    department_id: Optional[int],
) -> sqlite3.Row:
    """Fetch complaint and verify it is assigned to the staff member's department."""
    complaint = conn.execute(
        "SELECT id, status, department_id FROM complaints WHERE id = ?",
        (complaint_id,),
    ).fetchone()
    if complaint is None:
        raise LookupError("Complaint not found.")
    if department_id is None or complaint["department_id"] != department_id:
        raise PermissionError(
            "Forbidden: this complaint is not assigned to your department."
        )
    return complaint


def get_staff_complaint_detail(
    conn: sqlite3.Connection,
    complaint_id: int,
    department_id: Optional[int],
) -> dict:
    """Return full complaint detail only if assigned to `department_id`."""
    _get_owned_department_complaint(conn, complaint_id, department_id)
    return get_complaint_detail(conn, complaint_id)


def start_complaint_work(
    conn: sqlite3.Connection,
    complaint_id: int,
    staff_user: dict,
) -> dict:
    """Transition an Assigned department complaint to In Progress and log history."""
    complaint = _get_owned_department_complaint(
        conn, complaint_id, staff_user.get("department_id")
    )
    if complaint["status"] != "Assigned":
        raise ValueError(
            f"Only Assigned complaints can be started (current status: {complaint['status']})."
        )

    conn.execute(
        """
        UPDATE complaints
        SET status = 'In Progress', updated_at = datetime('now')
        WHERE id = ?
        """,
        (complaint_id,),
    )
    conn.execute(
        """
        UPDATE assignments
        SET assigned_staff_id = COALESCE(assigned_staff_id, ?)
        WHERE id = (
            SELECT id FROM assignments
            WHERE complaint_id = ? AND department_id = ?
            ORDER BY id DESC LIMIT 1
        )
        """,
        (staff_user["id"], complaint_id, staff_user["department_id"]),
    )
    conn.execute(
        """
        INSERT INTO complaint_status_history (complaint_id, old_status, new_status, changed_by, note)
        VALUES (?, 'Assigned', 'In Progress', ?, ?)
        """,
        (
            complaint_id,
            staff_user["id"],
            f"Work started by {staff_user['full_name']}",
        ),
    )
    conn.commit()
    return get_complaint_detail(conn, complaint_id)


def resolve_complaint(
    conn: sqlite3.Connection,
    complaint_id: int,
    staff_user: dict,
    resolution_note: str,
) -> dict:
    """Resolve an Assigned or In Progress department complaint with a resolution note."""
    complaint = _get_owned_department_complaint(
        conn, complaint_id, staff_user.get("department_id")
    )
    if complaint["status"] not in ("Assigned", "In Progress"):
        raise ValueError(
            f"Complaint cannot be resolved from status '{complaint['status']}'."
        )

    cleaned_note = (resolution_note or "").strip()
    if len(cleaned_note) < 5 or len(cleaned_note) > 1000:
        raise ValueError("Resolution note must be between 5 and 1000 characters.")

    old_status = complaint["status"]
    conn.execute(
        """
        UPDATE complaints
        SET status = 'Resolved', resolution_note = ?, updated_at = datetime('now')
        WHERE id = ?
        """,
        (cleaned_note, complaint_id),
    )
    conn.execute(
        """
        UPDATE assignments
        SET assigned_staff_id = COALESCE(assigned_staff_id, ?)
        WHERE id = (
            SELECT id FROM assignments
            WHERE complaint_id = ? AND department_id = ?
            ORDER BY id DESC LIMIT 1
        )
        """,
        (staff_user["id"], complaint_id, staff_user["department_id"]),
    )
    conn.execute(
        """
        INSERT INTO complaint_status_history (complaint_id, old_status, new_status, changed_by, note)
        VALUES (?, ?, 'Resolved', ?, ?)
        """,
        (complaint_id, old_status, staff_user["id"], f"Resolved: {cleaned_note}"),
    )
    conn.commit()
    return get_complaint_detail(conn, complaint_id)


def _ensure_user_approval_column(conn: sqlite3.Connection) -> None:
    """Safely add approval_status to existing users table without altering existing accounts."""
    cols = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(users)").fetchall()
    }
    if "approval_status" not in cols:
        conn.execute(
            "ALTER TABLE users ADD COLUMN approval_status TEXT NOT NULL DEFAULT 'approved' "
            "CHECK (approval_status IN ('approved', 'pending', 'rejected'));"
        )


def _ensure_location_columns(conn: sqlite3.Connection) -> None:
    """Safely add latitude and longitude columns to complaints if missing."""
    cols = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(complaints)").fetchall()
    }
    if "latitude" not in cols:
        conn.execute("ALTER TABLE complaints ADD COLUMN latitude REAL;")
    if "longitude" not in cols:
        conn.execute("ALTER TABLE complaints ADD COLUMN longitude REAL;")


def _migrate_complaints_schema_if_needed(conn: sqlite3.Connection) -> None:
    """Upgrade an older complaints schema while preserving related workflow data."""
    table_sql_row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='complaints'"
    ).fetchone()
    if table_sql_row is None:
        return

    _ensure_location_columns(conn)

    table_sql = table_sql_row["sql"] or ""
    cols = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(complaints)").fetchall()
    }
    if "title" in cols and "Pending Review" in table_sql:
        return

    # Keep child records before rebuilding complaints. In particular, status history
    # is the citizen-facing audit trail and must survive an upgrade.
    conn.execute("PRAGMA foreign_keys = OFF;")
    existing = conn.execute("SELECT * FROM complaints").fetchall()
    related_rows = {}
    for table in ("assignments", "complaint_status_history"):
        table_exists = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
        ).fetchone()
        related_rows[table] = (
            conn.execute(f"SELECT * FROM {table}").fetchall() if table_exists else []
        )
    conn.execute("DROP TABLE IF EXISTS complaint_status_history;")
    conn.execute("DROP TABLE IF EXISTS assignments;")
    conn.execute("DROP TABLE IF EXISTS complaints;")
    conn.executescript(SCHEMA_PATH.read_text(encoding="utf-8"))

    for row in existing:
        row_dict = dict(row)
        status = row_dict.get("status", "Pending Review")
        if status == "Submitted":
            status = "Pending Review"
        title = row_dict.get("title") or (row_dict.get("description", "Civic Complaint")[:60])
        conn.execute(
            """
            INSERT INTO complaints (
                id, complaint_code, citizen_id, title, category, description,
                photo_path, location_text, latitude, longitude, status,
                department_id, resolution_note, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                row_dict["id"],
                row_dict["complaint_code"],
                row_dict["citizen_id"],
                title,
                row_dict["category"],
                row_dict["description"],
                row_dict.get("photo_path"),
                row_dict["location_text"],
                row_dict.get("latitude"),
                row_dict.get("longitude"),
                status,
                row_dict.get("department_id"),
                row_dict.get("resolution_note"),
                row_dict["created_at"],
                row_dict["updated_at"],
            ),
        )

    # Restore the columns understood by the current schema. This also handles
    # older versions that stored a smaller set of fields in these tables.
    for table in ("assignments", "complaint_status_history"):
        target_columns = {
            row["name"]
            for row in conn.execute(f"PRAGMA table_info({table})").fetchall()
        }
        for row in related_rows[table]:
            values = {key: value for key, value in dict(row).items() if key in target_columns}
            if not values:
                continue
            columns = list(values)
            placeholders = ", ".join("?" for _ in columns)
            column_sql = ", ".join(f'"{column}"' for column in columns)
            conn.execute(
                f"INSERT INTO {table} ({column_sql}) VALUES ({placeholders})",
                [values[column] for column in columns],
            )
    conn.execute("PRAGMA foreign_keys = ON;")


def _seed_defaults(conn: sqlite3.Connection) -> None:
    """Seed departments and only explicitly configured role accounts."""
    for name, description in DEFAULT_DEPARTMENTS:
        conn.execute(
            "INSERT OR IGNORE INTO departments (name, description) VALUES (?, ?)",
            (name, description),
        )

    admin_email_value = os.environ.get("CIVIC_ADMIN_EMAIL", "").strip()
    admin_password = os.environ.get("CIVIC_ADMIN_PASSWORD", "")
    if bool(admin_email_value) != bool(admin_password):
        raise ValueError("Set both CIVIC_ADMIN_EMAIL and CIVIC_ADMIN_PASSWORD to provision an administrator.")
    if admin_password:
        admin_email = admin_email_value.lower()
        existing_admin = get_user_by_email(conn, admin_email)
        if existing_admin is None:
            conn.execute(
                """
                INSERT INTO users (user_uid, full_name, email, password_hash, role, department_id)
                VALUES (?, ?, ?, ?, 'admin', NULL)
                """,
                (
                    generate_unique_user_id(conn, "admin"),
                    "Civic Administrator",
                    admin_email,
                    generate_password_hash(admin_password),
                ),
            )
        elif existing_admin["role"] != "admin":
            raise ValueError(
                f"Configured administrator email {admin_email} belongs to another role."
            )
        else:
            conn.execute(
                "UPDATE users SET password_hash = ?, approval_status = 'approved' WHERE id = ?",
                (generate_password_hash(admin_password), existing_admin["id"]),
            )

    citizen_email_value = os.environ.get("CIVIC_CITIZEN_EMAIL", "").strip()
    citizen_password = os.environ.get("CIVIC_CITIZEN_PASSWORD", "")
    if bool(citizen_email_value) != bool(citizen_password):
        raise ValueError("Set both optional CIVIC_CITIZEN_EMAIL and CIVIC_CITIZEN_PASSWORD values.")
    if citizen_password:
        citizen_email = citizen_email_value.lower()
        existing_citizen = get_user_by_email(conn, citizen_email)
        if existing_citizen is None:
            conn.execute(
                """
                INSERT INTO users (user_uid, full_name, email, password_hash, role, department_id)
                VALUES (?, ?, ?, ?, 'citizen', NULL)
                """,
                (
                    generate_unique_user_id(conn, "citizen"),
                    "Sample Citizen",
                    citizen_email,
                    generate_password_hash(citizen_password),
                ),
            )
        elif existing_citizen["role"] == "citizen":
            conn.execute(
                "UPDATE users SET password_hash = ? WHERE id = ?",
                (generate_password_hash(citizen_password), existing_citizen["id"]),
            )

    dept_rows = conn.execute("SELECT id, name FROM departments").fetchall()
    dept_map = {row["name"]: row["id"] for row in dept_rows}

    for full_name, dept_name in DEPARTMENT_STAFF_PROFILES:
        department_key = dept_name.upper().replace(" ", "_")
        email_key = f"CIVIC_STAFF_{department_key}_EMAIL"
        password_key = f"CIVIC_STAFF_{department_key}_PASSWORD"
        email_value = os.environ.get(email_key, "").strip()
        configured_password = os.environ.get(password_key, "")
        if bool(email_value) != bool(configured_password):
            raise ValueError(f"Set both {email_key} and {password_key} to provision this staff account.")
        if not email_value:
            continue
        configured_email = email_value.lower()

        existing = get_user_by_email(conn, configured_email)
        if existing is not None:
            if existing["role"] != "staff" or existing["department_id"] != dept_map.get(dept_name):
                raise ValueError(
                    f"Configured staff email {configured_email} is already used by another account."
                )
            conn.execute(
                "UPDATE users SET password_hash = ?, approval_status = 'approved' WHERE id = ?",
                (generate_password_hash(configured_password), existing["id"]),
            )
            continue

        conn.execute(
            """
            INSERT INTO users (user_uid, full_name, email, password_hash, role, department_id)
            VALUES (?, ?, ?, ?, 'staff', ?)
            """,
            (
                generate_unique_user_id(conn, "staff"),
                full_name,
                configured_email,
                generate_password_hash(configured_password),
                dept_map.get(dept_name),
            ),
        )


def init_db(db_path: str) -> None:
    """Initialize SQLite schema and seed default departments and role accounts."""
    Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = connect_sqlite(db_path)
    try:
        schema_sql = SCHEMA_PATH.read_text(encoding="utf-8")
        conn.executescript(schema_sql)
        _ensure_user_approval_column(conn)
        _migrate_complaints_schema_if_needed(conn)
        _seed_defaults(conn)
        conn.commit()
    finally:
        conn.close()
