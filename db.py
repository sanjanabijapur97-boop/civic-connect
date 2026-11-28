import os
import secrets
import sqlite3
from pathlib import Path
from typing import Optional

from flask import current_app, g
from werkzeug.security import generate_password_hash

SCHEMA_PATH = Path(__file__).resolve().parent / "schema.sql"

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
        _seed_defaults(conn)
        conn.commit()
    finally:
        conn.close()
