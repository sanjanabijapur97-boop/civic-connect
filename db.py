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

DEFAULT_STAFF_ACCOUNTS = [
    ("Transport Operations Officer", "staff.transport@civicconnect.local", "Staff@123", "Public Transport"),
    ("Sanitation Field Officer", "staff.sanitation@civicconnect.local", "Staff@123", "Sanitation"),
    ("Electricity Grid Officer", "staff.electricity@civicconnect.local", "Staff@123", "Electricity"),
    ("Water Works Officer", "staff.water@civicconnect.local", "Staff@123", "Water"),
    ("General Civic Officer", "staff.other@civicconnect.local", "Staff@123", "Other"),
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


def serialize_user(row: sqlite3.Row) -> dict:
    """Convert a SQLite user row to a safe dictionary without password_hash."""
    return {
        "id": row["id"],
        "user_uid": row["user_uid"],
        "full_name": row["full_name"],
        "email": row["email"],
        "role": row["role"],
        "department_id": row["department_id"],
        "department_name": row["department_name"],
        "created_at": row["created_at"],
    }


def serialize_complaint(row: sqlite3.Row) -> dict:
    """Convert a SQLite complaint row to a JSON-ready dictionary."""
    photo_path = row["photo_path"]
    return {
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
        "department_name": row["department_name"] if "department_name" in row.keys() else None,
        "resolution_note": row["resolution_note"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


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
    """Fetch all complaints belonging to `citizen_id`, optionally filtered."""
    query = """
        SELECT c.*, d.name AS department_name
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

    query += " ORDER BY c.created_at DESC, c.id DESC"
    rows = conn.execute(query, params).fetchall()
    return [serialize_complaint(row) for row in rows]


def _migrate_complaints_schema_if_needed(conn: sqlite3.Connection) -> None:
    """Upgrade an older Phase-1 complaints schema in-place while preserving users."""
    table_sql_row = conn.execute(
        "SELECT sql FROM sqlite_master WHERE type='table' AND name='complaints'"
    ).fetchone()
    if table_sql_row is None:
        return

    table_sql = table_sql_row["sql"] or ""
    cols = {
        row["name"]
        for row in conn.execute("PRAGMA table_info(complaints)").fetchall()
    }
    if "title" in cols and "Pending Review" in table_sql:
        return

    conn.execute("PRAGMA foreign_keys = OFF;")
    existing = conn.execute("SELECT * FROM complaints").fetchall()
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
    conn.execute("PRAGMA foreign_keys = ON;")


def _seed_defaults(conn: sqlite3.Connection) -> None:
    """Seed core departments, demo administrator, and demo department staff idempotently."""
    for name, description in DEFAULT_DEPARTMENTS:
        conn.execute(
            "INSERT OR IGNORE INTO departments (name, description) VALUES (?, ?)",
            (name, description),
        )

    admin_email = os.environ.get("CIVIC_ADMIN_EMAIL", "admin@civicconnect.local").strip().lower()
    admin_password = os.environ.get("CIVIC_ADMIN_PASSWORD", "Admin@123")
    if get_user_by_email(conn, admin_email) is None:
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

    dept_rows = conn.execute("SELECT id, name FROM departments").fetchall()
    dept_map = {row["name"]: row["id"] for row in dept_rows}

    for full_name, email, password, dept_name in DEFAULT_STAFF_ACCOUNTS:
        normalized_email = email.strip().lower()
        if get_user_by_email(conn, normalized_email) is None:
            conn.execute(
                """
                INSERT INTO users (user_uid, full_name, email, password_hash, role, department_id)
                VALUES (?, ?, ?, ?, 'staff', ?)
                """,
                (
                    generate_unique_user_id(conn, "staff"),
                    full_name,
                    normalized_email,
                    generate_password_hash(password),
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
        _migrate_complaints_schema_if_needed(conn)
        _seed_defaults(conn)
        conn.commit()
    finally:
        conn.close()
