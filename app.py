import os
import re
import secrets
from functools import wraps
from typing import Optional

import click
from flask import (
    Flask,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    send_from_directory,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash
from werkzeug.utils import secure_filename

from db import (
    ALLOWED_CATEGORIES,
    assign_complaint_to_department,
    close_db,
    create_approved_admin,
    create_department_staff,
    create_pending_role_account,
    generate_unique_complaint_code,
    generate_unique_user_id,
    get_admin_complaint_summary,
    get_all_complaints,
    get_citizen_complaint_detail,
    get_citizen_complaint_summary,
    get_citizen_complaints,
    get_complaint_detail,
    get_db,
    get_department_complaints,
    get_staff_complaint_detail,
    get_staff_complaint_summary,
    get_user_by_email,
    get_user_by_id,
    init_db,
    list_admin_users,
    resolve_complaint,
    serialize_complaint,
    serialize_user,
    start_complaint_work,
    update_user_approval,
)

ROLE_LOGIN_ENDPOINT = {
    "citizen": "citizen_login_page",
    "admin": "admin_login_page",
    "staff": "staff_login_page",
}

ROLE_DASHBOARD_ENDPOINT = {
    "citizen": "citizen_dashboard",
    "admin": "admin_dashboard",
    "staff": "staff_dashboard",
}

ROLE_DISPLAY_NAME = {
    "citizen": "Citizen",
    "admin": "Administrator",
    "staff": "Department Staff",
}

ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB
EMAIL_PATTERN = re.compile(r"^[^\s@]+@[^\s@]+\.[^\s@]+$")


def _text_value(value) -> str:
    """Return trimmed user text, treating JSON values of other types as invalid."""
    return value.strip() if isinstance(value, str) else ""


def _request_data():
    """Read object-shaped JSON or normal form fields without accepting JSON arrays."""
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else request.form


def _is_valid_image_header(header: bytes, ext: str) -> bool:
    """Verify uploaded file magic bytes match an allowed image format."""
    if ext == ".png":
        return header.startswith(b"\x89PNG\r\n\x1a\n")
    if ext in {".jpg", ".jpeg"}:
        return header.startswith(b"\xff\xd8\xff")
    if ext == ".webp":
        return len(header) >= 12 and header[:4] == b"RIFF" and header[8:12] == b"WEBP"
    return False


def _save_validated_image(file_storage, complaint_code: str, upload_folder: str) -> str:
    """Validate and save an uploaded image file, returning its stored filename."""
    cleaned_name = secure_filename(file_storage.filename or "")
    ext = os.path.splitext(cleaned_name)[1].lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        raise ValueError("Unsupported image format. Allowed formats: PNG, JPG, JPEG, WEBP.")

    stream = file_storage.stream
    stream.seek(0, os.SEEK_END)
    size = stream.tell()
    stream.seek(0)

    if size <= 0:
        raise ValueError("Uploaded image file is empty.")
    if size > MAX_IMAGE_BYTES:
        raise ValueError("Image file exceeds the 5 MB size limit.")

    header = stream.read(16)
    stream.seek(0)
    if not _is_valid_image_header(header, ext):
        raise ValueError("Uploaded file content is not a valid PNG, JPEG, or WEBP image.")

    os.makedirs(upload_folder, exist_ok=True)
    stored_filename = f"{complaint_code}_{secrets.token_hex(4)}{ext}"
    file_storage.save(os.path.join(upload_folder, stored_filename))
    return stored_filename


def create_app(test_config: Optional[dict] = None) -> Flask:
    """Create and configure the Civic Connect Flask application."""
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY") or secrets.token_urlsafe(32),
        DATABASE=os.path.join(app.instance_path, "civic_connect.db"),
        UPLOAD_FOLDER=os.path.join(app.root_path, "uploads"),
        MAX_CONTENT_LENGTH=MAX_IMAGE_BYTES + 1024 * 64,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )

    if test_config is not None:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)
    os.makedirs(app.config["UPLOAD_FOLDER"], exist_ok=True)
    init_db(app.config["DATABASE"])
    app.teardown_appcontext(close_db)

    @app.errorhandler(413)
    def handle_request_too_large(_error):
        return jsonify({"error": "Uploaded file is too large. Maximum allowed size is 5 MB."}), 413

    @app.before_request
    def load_logged_in_user() -> None:
        """Load the authenticated user from SQLite into `g.user` for each request."""
        user_id = session.get("user_id")
        if user_id is None:
            g.user = None
            return

        user = get_user_by_id(get_db(), user_id)
        if user is None or user["approval_status"] != "approved":
            session.clear()
            g.user = None
        else:
            g.user = serialize_user(user)

    @app.context_processor
    def inject_user() -> dict:
        """Make `current_user` available to all Jinja templates."""
        return {"current_user": getattr(g, "user", None)}

    def require_role(required_role: str, is_api: bool = False):
        """Enforce authenticated session and matching role on a route."""

        def decorator(view):
            @wraps(view)
            def wrapped(*args, **kwargs):
                user = getattr(g, "user", None)
                if user is None:
                    if is_api:
                        return jsonify({"error": "Authentication required."}), 401
                    return redirect(url_for(ROLE_LOGIN_ENDPOINT[required_role]))

                if user["role"] != required_role:
                    if is_api:
                        return jsonify({"error": "Forbidden for your account role."}), 403
                    return redirect(url_for(ROLE_DASHBOARD_ENDPOINT[user["role"]]))

                return view(*args, **kwargs)

            return wrapped

        return decorator

    def _start_user_session(user_dict: dict) -> None:
        """Store minimal authenticated user identity in Flask's signed session cookie."""
        session.clear()
        session["user_id"] = user_dict["id"]
        session["user_uid"] = user_dict["user_uid"]
        session["role"] = user_dict["role"]

    def _authenticate_portal(expected_role: str):
        """Authenticate an existing account and enforce the portal's expected role."""
        payload = _request_data()
        email = _text_value(payload.get("email")).lower()
        password = payload.get("password")
        if not isinstance(password, str):
            password = ""

        def login_error(message: str, status: int):
            if request.is_json:
                return jsonify({"error": message}), status
            return redirect(url_for(ROLE_LOGIN_ENDPOINT[expected_role], error=message))

        if not email or not password or len(email) > 254 or len(password) > 1024:
            return login_error("Email and password are required.", 400)

        user = get_user_by_email(get_db(), email)
        if user is None or not check_password_hash(user["password_hash"], password):
            return login_error("Invalid email or password.", 401)

        if user["role"] != expected_role:
            actual_label = ROLE_DISPLAY_NAME.get(user["role"], user["role"])
            expected_label = ROLE_DISPLAY_NAME.get(expected_role, expected_role)
            return login_error(
                f"This email is registered as {actual_label}, not {expected_label}. Please use the {actual_label} Portal to sign in.",
                403,
            )

        approval_status = user["approval_status"] if "approval_status" in user.keys() else "approved"
        if approval_status == "pending":
            return login_error(
                f"Your {ROLE_DISPLAY_NAME[expected_role]} account is pending administrator approval. Please wait until an administrator approves your request.",
                403,
            )
        if approval_status == "rejected":
            return login_error(
                "Your registration request was declined by an administrator.",
                403,
            )

        user_dict = serialize_user(user)
        _start_user_session(user_dict)
        redirect_url = url_for(ROLE_DASHBOARD_ENDPOINT[expected_role])
        if not request.is_json:
            return redirect(redirect_url)
        return (
            jsonify(
                {
                    "message": "Login successful.",
                    "user": user_dict,
                    "redirect_url": redirect_url,
                }
            ),
            200,
        )

    # ------------------------------------------------------------------
    # Public & Portal Pages
    # ------------------------------------------------------------------
    @app.route("/")
    def index():
        dashboard_url = (
            url_for(ROLE_DASHBOARD_ENDPOINT[g.user["role"]])
            if g.user is not None
            else None
        )
        return render_template("welcome.html", dashboard_url=dashboard_url)

    @app.route("/portals")
    def portals_page():
        return render_template("portals.html")

    @app.route("/login")
    @app.route("/citizen/login")
    def citizen_login_page():
        if g.user is not None and g.user["role"] == "citizen":
            return redirect(url_for("citizen_dashboard"))
        err_param = request.args.get("error")
        login_error = (
            "Invalid email or password. Please check your credentials."
            if err_param == "invalid"
            else err_param
        )
        return render_template(
            "portal_login.html",
            portal_title="Citizen Login",
            portal_subtitle="Sign in with your Citizen account to submit and track civic complaints.",
            login_endpoint=url_for("api_citizen_login"),
            register_url=url_for("citizen_register_page"),
            register_label="Create a Citizen account",
            portal_role="citizen",
            login_error=login_error,
            active_role=getattr(g, "user", None)["role"] if g.user else None,
        )

    @app.route("/register")
    @app.route("/citizen/register")
    def citizen_register_page():
        if g.user is not None and g.user["role"] == "citizen":
            return redirect(url_for("citizen_dashboard"))
        return render_template("register.html")

    @app.route("/admin/login")
    def admin_login_page():
        if g.user is not None and g.user["role"] == "admin":
            return redirect(url_for("admin_dashboard"))
        err_param = request.args.get("error")
        login_error = (
            "Invalid email or password. Please check your credentials."
            if err_param == "invalid"
            else err_param
        )
        return render_template(
            "portal_login.html",
            portal_title="Administrator Login",
            portal_subtitle="Authorized access for Civic Connect Administrators.",
            login_endpoint=url_for("api_admin_login"),
            register_url=url_for("admin_register_page"),
            register_label="Request Administrator account",
            portal_role="admin",
            login_error=login_error,
            active_role=getattr(g, "user", None)["role"] if g.user else None,
        )

    @app.route("/admin/register")
    def admin_register_page():
        if g.user is not None and g.user["role"] == "admin":
            return redirect(url_for("admin_dashboard"))
        has_admin = (
            get_db().execute("SELECT 1 FROM users WHERE role = 'admin' AND approval_status = 'approved' LIMIT 1").fetchone()
            is not None
        )
        return render_template("admin_register.html", has_admin=has_admin)

    @app.route("/staff/login")
    def staff_login_page():
        if g.user is not None and g.user["role"] == "staff":
            return redirect(url_for("staff_dashboard"))
        err_param = request.args.get("error")
        login_error = (
            "Invalid email or password. Please check your credentials."
            if err_param == "invalid"
            else err_param
        )
        return render_template(
            "portal_login.html",
            portal_title="Department Staff Login",
            portal_subtitle="Sign in with your approved department credentials.",
            login_endpoint=url_for("api_staff_login"),
            register_url=url_for("staff_register_page"),
            register_label="Register as Department Staff",
            portal_role="staff",
            login_error=login_error,
            active_role=getattr(g, "user", None)["role"] if g.user else None,
        )

    @app.route("/staff/register")
    def staff_register_page():
        if g.user is not None and g.user["role"] == "staff":
            return redirect(url_for("staff_dashboard"))
        departments = [
            dict(row)
            for row in get_db()
            .execute("SELECT id, name FROM departments ORDER BY id ASC")
            .fetchall()
        ]
        return render_template("staff_register.html", departments=departments)

    @app.route("/logout")
    def logout_page():
        session.clear()
        return redirect(url_for("index"))

    # ------------------------------------------------------------------
    # Role-Protected Dashboard Pages
    # ------------------------------------------------------------------
    @app.route("/citizen")
    @require_role("citizen")
    def citizen_dashboard():
        conn = get_db()
        summary = get_citizen_complaint_summary(conn, g.user["id"])
        recent_complaints = get_citizen_complaints(conn, g.user["id"])[:5]
        return render_template(
            "citizen.html",
            summary=summary,
            recent_complaints=recent_complaints,
            categories=ALLOWED_CATEGORIES,
        )

    @app.route("/citizen/complaints")
    @require_role("citizen")
    def citizen_my_complaints():
        conn = get_db()
        summary = get_citizen_complaint_summary(conn, g.user["id"])
        complaints = get_citizen_complaints(conn, g.user["id"])
        return render_template(
            "my_complaints.html",
            summary=summary,
            complaints=complaints,
            categories=ALLOWED_CATEGORIES,
        )

    @app.route("/admin")
    @require_role("admin")
    def admin_dashboard():
        conn = get_db()
        summary = get_admin_complaint_summary(conn)
        complaints = get_all_complaints(conn)
        departments = [
            dict(row)
            for row in conn.execute(
                "SELECT id, name, description FROM departments ORDER BY id ASC"
            ).fetchall()
        ]
        user_directory = list_admin_users(conn)
        return render_template(
            "admin.html",
            summary=summary,
            complaints=complaints,
            departments=departments,
            categories=ALLOWED_CATEGORIES,
            user_directory=user_directory,
        )

    @app.route("/api/admin/users", methods=["GET"])
    @require_role("admin", is_api=True)
    def api_admin_list_users():
        return jsonify(list_admin_users(get_db())), 200

    @app.route("/api/admin/users/<int:user_id>/approve", methods=["POST"])
    @require_role("admin", is_api=True)
    def api_admin_approve_user(user_id: int):
        conn = get_db()
        try:
            updated = update_user_approval(conn, user_id, "approved", g.user["id"])
        except LookupError as exc:
            return jsonify({"error": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return (
            jsonify(
                {
                    "message": f"Approved {ROLE_DISPLAY_NAME[updated['role']]} account for {updated['full_name']}.",
                    "user": updated,
                    **list_admin_users(conn),
                }
            ),
            200,
        )

    @app.route("/api/admin/users/<int:user_id>/reject", methods=["POST"])
    @require_role("admin", is_api=True)
    def api_admin_reject_user(user_id: int):
        conn = get_db()
        try:
            updated = update_user_approval(conn, user_id, "rejected", g.user["id"])
        except LookupError as exc:
            return jsonify({"error": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400
        return (
            jsonify(
                {
                    "message": f"Declined registration request for {updated['full_name']}.",
                    "user": updated,
                    **list_admin_users(conn),
                }
            ),
            200,
        )

    @app.route("/api/admin/admins", methods=["POST"])
    @require_role("admin", is_api=True)
    def api_admin_create_admin():
        payload = _request_data()
        full_name = _text_value(payload.get("full_name"))
        email = _text_value(payload.get("email")).lower()
        password = payload.get("password")

        if not isinstance(password, str):
            password = ""
        if len(full_name) < 2 or len(full_name) > 100:
            return jsonify({"error": "Full name must be between 2 and 100 characters."}), 400
        if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
            return jsonify({"error": "Please provide a valid email address."}), 400
        if len(password) < 8 or len(password) > 128:
            return jsonify({"error": "Administrator password must be between 8 and 128 characters."}), 400

        conn = get_db()
        try:
            admin_user = create_approved_admin(conn, full_name, email, password)
        except FileExistsError as exc:
            return jsonify({"error": str(exc)}), 409

        return (
            jsonify(
                {
                    "message": f"Administrator account created for {admin_user['email']}.",
                    "user": admin_user,
                    **list_admin_users(conn),
                }
            ),
            201,
        )

    @app.route("/api/admin/staff", methods=["POST"])
    @require_role("admin", is_api=True)
    def api_admin_create_staff():
        payload = _request_data()
        full_name = _text_value(payload.get("full_name"))
        email = _text_value(payload.get("email")).lower()
        password = payload.get("password")
        raw_department_id = payload.get("department_id")

        if not isinstance(password, str):
            password = ""
        if len(full_name) < 2 or len(full_name) > 100:
            return jsonify({"error": "Full name must be between 2 and 100 characters."}), 400
        if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
            return jsonify({"error": "Please provide a valid email address."}), 400
        if len(password) < 8 or len(password) > 128:
            return jsonify({"error": "Staff password must be between 8 and 128 characters."}), 400
        try:
            department_id = int(raw_department_id)
        except (TypeError, ValueError):
            return jsonify({"error": "Please select a valid department."}), 400

        try:
            staff_user = create_department_staff(
                get_db(), full_name, email, password, department_id
            )
        except LookupError as exc:
            return jsonify({"error": str(exc)}), 404
        except FileExistsError as exc:
            return jsonify({"error": str(exc)}), 409

        return (
            jsonify({"message": f"Staff account created for {staff_user['department_name']}.", "user": staff_user}),
            201,
        )

    @app.route("/staff")
    @require_role("staff")
    def staff_dashboard():
        conn = get_db()
        dept_id = g.user.get("department_id")
        if dept_id is None:
            summary = {"total_assigned": 0, "pending": 0, "in_progress": 0, "resolved": 0}
            complaints = []
        else:
            summary = get_staff_complaint_summary(conn, dept_id)
            complaints = get_department_complaints(conn, dept_id)
        return render_template(
            "staff.html",
            summary=summary,
            complaints=complaints,
        )

    @app.route("/uploads/<path:filename>")
    def uploaded_file(filename: str):
        if g.user is None:
            return jsonify({"error": "Authentication required."}), 401

        safe_name = os.path.basename(filename)
        if g.user["role"] == "citizen":
            owner = get_db().execute(
                "SELECT 1 FROM complaints WHERE photo_path = ? AND citizen_id = ?",
                (safe_name, g.user["id"]),
            ).fetchone()
            if owner is None:
                return jsonify({"error": "Forbidden."}), 403
        elif g.user["role"] == "staff":
            owner = get_db().execute(
                "SELECT 1 FROM complaints WHERE photo_path = ? AND department_id = ?",
                (safe_name, g.user.get("department_id")),
            ).fetchone()
            if owner is None:
                return jsonify({"error": "Forbidden."}), 403

        response = send_from_directory(app.config["UPLOAD_FOLDER"], safe_name)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["Cache-Control"] = "private, no-store"
        return response

    # ------------------------------------------------------------------
    # Citizen Complaint API Routes
    # ------------------------------------------------------------------
    @app.route("/api/citizen/complaints", methods=["GET"])
    @require_role("citizen", is_api=True)
    def api_list_citizen_complaints():
        status_filter = (request.args.get("status") or "").strip() or None
        category_filter = (request.args.get("category") or "").strip() or None

        conn = get_db()
        complaints = get_citizen_complaints(
            conn,
            g.user["id"],
            status_filter=status_filter,
            category_filter=category_filter,
        )
        summary = get_citizen_complaint_summary(conn, g.user["id"])
        return jsonify({"complaints": complaints, "summary": summary}), 200

    @app.route("/api/citizen/complaints", methods=["POST"])
    @require_role("citizen", is_api=True)
    def api_create_citizen_complaint():
        data = _request_data()
        title = _text_value(data.get("title"))
        description = _text_value(data.get("description"))
        category = _text_value(data.get("category"))
        location_text = _text_value(data.get("location") or data.get("location_text"))
        raw_lat = data.get("latitude")
        raw_lng = data.get("longitude")

        if len(title) < 3 or len(title) > 150:
            return jsonify({"error": "Complaint title must be between 3 and 150 characters."}), 400
        if len(description) < 10 or len(description) > 2000:
            return jsonify({"error": "Description must be between 10 and 2000 characters."}), 400
        if category not in ALLOWED_CATEGORIES:
            return jsonify({"error": "Please select a valid complaint category."}), 400
        if len(location_text) < 3 or len(location_text) > 200:
            return jsonify({"error": "Location must be between 3 and 200 characters."}), 400

        try:
            if raw_lat in (None, "") or raw_lng in (None, ""):
                raise ValueError("Missing coordinates")
            latitude = round(float(raw_lat), 6)
            longitude = round(float(raw_lng), 6)
            if not (-90.0 <= latitude <= 90.0 and -180.0 <= longitude <= 180.0):
                raise ValueError("Coordinates out of range")
        except (TypeError, ValueError):
            return (
                jsonify(
                    {
                        "error": "Please select a location on the map before submitting your complaint."
                    }
                ),
                400,
            )

        conn = get_db()
        complaint_code = generate_unique_complaint_code(conn)

        photo_filename = None
        image_file = request.files.get("image")
        if image_file and image_file.filename:
            try:
                photo_filename = _save_validated_image(
                    image_file,
                    complaint_code,
                    app.config["UPLOAD_FOLDER"],
                )
            except ValueError as exc:
                return jsonify({"error": str(exc)}), 400

        cursor = conn.execute(
            """
            INSERT INTO complaints (
                complaint_code, citizen_id, title, category, description,
                photo_path, location_text, latitude, longitude, status
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 'Pending Review')
            """,
            (
                complaint_code,
                g.user["id"],
                title,
                category,
                description,
                photo_filename,
                location_text,
                latitude,
                longitude,
            ),
        )
        complaint_id = cursor.lastrowid

        conn.execute(
            """
            INSERT INTO complaint_status_history (complaint_id, old_status, new_status, changed_by, note)
            VALUES (?, NULL, 'Pending Review', ?, 'Complaint submitted by citizen')
            """,
            (complaint_id, g.user["id"]),
        )
        conn.commit()

        created_row = conn.execute(
            """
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
            WHERE c.id = ?
            """,
            (complaint_id,),
        ).fetchone()

        return (
            jsonify(
                {
                    "message": "Complaint submitted successfully.",
                    "complaint": serialize_complaint(created_row),
                    "summary": get_citizen_complaint_summary(conn, g.user["id"]),
                }
            ),
            201,
        )

    @app.route("/api/citizen/complaints/<int:complaint_id>", methods=["GET"])
    @require_role("citizen", is_api=True)
    def api_citizen_complaint_detail(complaint_id: int):
        try:
            detail = get_citizen_complaint_detail(get_db(), complaint_id, g.user["id"])
        except LookupError as exc:
            return jsonify({"error": str(exc)}), 404
        except PermissionError as exc:
            return jsonify({"error": str(exc)}), 403
        return jsonify({"complaint": detail}), 200

    # ------------------------------------------------------------------
    # Administrator Complaint Review & Assignment API Routes
    # ------------------------------------------------------------------
    @app.route("/api/admin/complaints", methods=["GET"])
    @require_role("admin", is_api=True)
    def api_admin_list_complaints():
        status_filter = (request.args.get("status") or "").strip() or None
        category_filter = (request.args.get("category") or "").strip() or None
        search_query = (request.args.get("q") or "").strip() or None

        conn = get_db()
        complaints = get_all_complaints(
            conn,
            status_filter=status_filter,
            category_filter=category_filter,
            search_query=search_query,
        )
        summary = get_admin_complaint_summary(conn)
        return jsonify({"complaints": complaints, "summary": summary}), 200

    @app.route("/api/admin/complaints/<int:complaint_id>", methods=["GET"])
    @require_role("admin", is_api=True)
    def api_admin_complaint_detail(complaint_id: int):
        detail = get_complaint_detail(get_db(), complaint_id)
        if detail is None:
            return jsonify({"error": "Complaint not found."}), 404
        return jsonify({"complaint": detail}), 200

    @app.route("/api/admin/complaints/<int:complaint_id>/assign", methods=["POST"])
    @require_role("admin", is_api=True)
    def api_admin_assign_complaint(complaint_id: int):
        payload = _request_data()
        raw_dept_id = payload.get("department_id")
        notes = payload.get("notes")

        if notes is not None and not isinstance(notes, str):
            return jsonify({"error": "Assignment notes must be text."}), 400
        notes = _text_value(notes)
        if len(notes) > 300:
            return jsonify({"error": "Assignment notes must be 300 characters or fewer."}), 400

        try:
            department_id = int(raw_dept_id)
        except (TypeError, ValueError):
            return jsonify({"error": "Please select a valid department."}), 400

        conn = get_db()
        try:
            updated_complaint = assign_complaint_to_department(
                conn,
                complaint_id=complaint_id,
                department_id=department_id,
                admin_user_id=g.user["id"],
                notes=notes,
            )
        except LookupError as exc:
            return jsonify({"error": str(exc)}), 404
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        return (
            jsonify(
                {
                    "message": (
                        f"Complaint {updated_complaint['complaint_code']} assigned to "
                        f"{updated_complaint['department_name']}."
                    ),
                    "complaint": updated_complaint,
                    "summary": get_admin_complaint_summary(conn),
                }
            ),
            200,
        )

    # ------------------------------------------------------------------
    # Department Staff Complaint Processing API Routes
    # ------------------------------------------------------------------
    @app.route("/api/staff/complaints", methods=["GET"])
    @require_role("staff", is_api=True)
    def api_staff_list_complaints():
        dept_id = g.user.get("department_id")
        if dept_id is None:
            return jsonify({"error": "Staff account is not linked to a department."}), 403

        status_filter = (request.args.get("status") or "").strip() or None
        search_query = (request.args.get("q") or "").strip() or None

        conn = get_db()
        complaints = get_department_complaints(
            conn,
            dept_id,
            status_filter=status_filter,
            search_query=search_query,
        )
        summary = get_staff_complaint_summary(conn, dept_id)
        return jsonify({"complaints": complaints, "summary": summary}), 200

    @app.route("/api/staff/complaints/<int:complaint_id>", methods=["GET"])
    @require_role("staff", is_api=True)
    def api_staff_complaint_detail(complaint_id: int):
        try:
            detail = get_staff_complaint_detail(
                get_db(), complaint_id, g.user.get("department_id")
            )
        except LookupError as exc:
            return jsonify({"error": str(exc)}), 404
        except PermissionError as exc:
            return jsonify({"error": str(exc)}), 403

        return jsonify({"complaint": detail}), 200

    @app.route("/api/staff/complaints/<int:complaint_id>/start", methods=["POST"])
    @require_role("staff", is_api=True)
    def api_staff_start_work(complaint_id: int):
        conn = get_db()
        try:
            updated = start_complaint_work(conn, complaint_id, g.user)
        except LookupError as exc:
            return jsonify({"error": str(exc)}), 404
        except PermissionError as exc:
            return jsonify({"error": str(exc)}), 403
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        return (
            jsonify(
                {
                    "message": f"Complaint {updated['complaint_code']} is now In Progress.",
                    "complaint": updated,
                    "summary": get_staff_complaint_summary(
                        conn, g.user["department_id"]
                    ),
                }
            ),
            200,
        )

    @app.route("/api/staff/complaints/<int:complaint_id>/resolve", methods=["POST"])
    @require_role("staff", is_api=True)
    def api_staff_resolve_complaint(complaint_id: int):
        payload = _request_data()
        resolution_note = payload.get("resolution_note") or ""
        if not isinstance(resolution_note, str):
            return jsonify({"error": "Resolution note must be text."}), 400

        conn = get_db()
        try:
            updated = resolve_complaint(conn, complaint_id, g.user, resolution_note)
        except LookupError as exc:
            return jsonify({"error": str(exc)}), 404
        except PermissionError as exc:
            return jsonify({"error": str(exc)}), 403
        except ValueError as exc:
            return jsonify({"error": str(exc)}), 400

        return (
            jsonify(
                {
                    "message": f"Complaint {updated['complaint_code']} has been resolved.",
                    "complaint": updated,
                    "summary": get_staff_complaint_summary(
                        conn, g.user["department_id"]
                    ),
                }
            ),
            200,
        )

    # ------------------------------------------------------------------
    # Authentication & Database API Routes
    # ------------------------------------------------------------------
    @app.route("/api/auth/register", methods=["POST"])
    def api_register_citizen():
        payload = _request_data()
        requested_role = _text_value(payload.get("role") or "citizen").lower()

        if requested_role != "citizen":
            return (
                jsonify(
                    {
                        "error": "Self-registration is restricted to citizens. Administrators and staff cannot self-register."
                    }
                ),
                403,
            )

        full_name = _text_value(payload.get("full_name"))
        email = _text_value(payload.get("email")).lower()
        password = payload.get("password")
        if not isinstance(password, str):
            password = ""

        if not full_name or not email or not password:
            return jsonify({"error": "Full name, email, and password are required."}), 400

        if len(full_name) < 2 or len(full_name) > 100:
            return jsonify({"error": "Full name must be between 2 and 100 characters."}), 400

        if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
            return jsonify({"error": "Please provide a valid email address."}), 400

        if len(password) < 6 or len(password) > 128:
            return jsonify({"error": "Password must be between 6 and 128 characters long."}), 400

        conn = get_db()
        if get_user_by_email(conn, email) is not None:
            return jsonify({"error": "An account with this email already exists."}), 409

        user_uid = generate_unique_user_id(conn, "citizen")
        password_hash = generate_password_hash(password)

        cursor = conn.execute(
            """
            INSERT INTO users (user_uid, full_name, email, password_hash, role, department_id)
            VALUES (?, ?, ?, ?, 'citizen', NULL)
            """,
            (user_uid, full_name, email, password_hash),
        )
        conn.commit()

        user_row = get_user_by_id(conn, cursor.lastrowid)
        user_dict = serialize_user(user_row)
        _start_user_session(user_dict)

        return (
            jsonify(
                {
                    "message": "Citizen registration successful.",
                    "user": user_dict,
                    "redirect_url": url_for("citizen_dashboard"),
                }
            ),
            201,
        )

    @app.route("/api/auth/admin/register", methods=["POST"])
    def api_register_admin_request():
        payload = _request_data()
        full_name = _text_value(payload.get("full_name"))
        email = _text_value(payload.get("email")).lower()
        password = payload.get("password")
        if not isinstance(password, str):
            password = ""

        if not full_name or not email or not password:
            return jsonify({"error": "Full name, email, and password are required."}), 400
        if len(full_name) < 2 or len(full_name) > 100:
            return jsonify({"error": "Full name must be between 2 and 100 characters."}), 400
        if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
            return jsonify({"error": "Please provide a valid email address."}), 400
        if len(password) < 8 or len(password) > 128:
            return jsonify({"error": "Password must be between 8 and 128 characters long."}), 400

        conn = get_db()
        try:
            pending_user = create_pending_role_account(
                conn, full_name, email, password, role="admin"
            )
        except FileExistsError as exc:
            return jsonify({"error": str(exc)}), 409

        return (
            jsonify(
                {
                    "pending": True,
                    "message": (
                        "Administrator registration submitted and is pending approval. "
                        "An existing administrator must approve your account before you can sign in."
                    ),
                    "user": pending_user,
                }
            ),
            202,
        )

    @app.route("/api/auth/staff/register", methods=["POST"])
    def api_register_staff_request():
        payload = _request_data()
        full_name = _text_value(payload.get("full_name"))
        email = _text_value(payload.get("email")).lower()
        password = payload.get("password")
        raw_department_id = payload.get("department_id")
        if not isinstance(password, str):
            password = ""

        if not full_name or not email or not password:
            return jsonify({"error": "Full name, email, password, and department are required."}), 400
        if len(full_name) < 2 or len(full_name) > 100:
            return jsonify({"error": "Full name must be between 2 and 100 characters."}), 400
        if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
            return jsonify({"error": "Please provide a valid email address."}), 400
        if len(password) < 8 or len(password) > 128:
            return jsonify({"error": "Password must be between 8 and 128 characters long."}), 400

        try:
            department_id = int(raw_department_id)
        except (TypeError, ValueError):
            return jsonify({"error": "Please select a valid department."}), 400

        conn = get_db()
        try:
            pending_user = create_pending_role_account(
                conn,
                full_name,
                email,
                password,
                role="staff",
                department_id=department_id,
            )
        except FileExistsError as exc:
            return jsonify({"error": str(exc)}), 409
        except LookupError as exc:
            return jsonify({"error": str(exc)}), 404

        return (
            jsonify(
                {
                    "pending": True,
                    "message": (
                        f"Department Staff registration for {pending_user['department_name']} submitted "
                        "and is pending administrator approval. Once approved, you can sign in with your registered email and password."
                    ),
                    "user": pending_user,
                }
            ),
            202,
        )

    @app.route("/api/auth/login", methods=["POST"])
    def api_citizen_login():
        return _authenticate_portal("citizen")

    @app.route("/api/auth/admin/login", methods=["POST"])
    def api_admin_login():
        return _authenticate_portal("admin")

    @app.route("/api/auth/staff/login", methods=["POST"])
    def api_staff_login():
        return _authenticate_portal("staff")

    @app.route("/api/auth/logout", methods=["POST"])
    def api_logout():
        session.clear()
        return jsonify({"message": "Logged out successfully."}), 200

    @app.route("/api/auth/me", methods=["GET"])
    def api_me():
        if g.user is None:
            return jsonify({"error": "Not authenticated."}), 401
        return jsonify({"user": g.user}), 200

    @app.route("/api/departments", methods=["GET"])
    def api_departments():
        rows = get_db().execute(
            "SELECT id, name, description FROM departments ORDER BY id ASC"
        ).fetchall()
        return jsonify({"departments": [dict(row) for row in rows]}), 200

    @app.cli.command("create-admin")
    def create_admin_command():
        """Create the first administrator using the local terminal (one time)."""
        conn = get_db()
        admin = conn.execute("SELECT id FROM users WHERE role = 'admin' LIMIT 1").fetchone()
        if admin is not None:
            raise click.ClickException(
                "An administrator already exists. Sign in and create staff accounts from the Admin Dashboard."
            )

        full_name = click.prompt("Administrator name").strip()
        email = click.prompt("Administrator email").strip().lower()
        if len(full_name) < 2 or len(full_name) > 100:
            raise click.ClickException("Name must be between 2 and 100 characters.")
        if len(email) > 254 or not EMAIL_PATTERN.fullmatch(email):
            raise click.ClickException("Enter a valid email address.")
        if get_user_by_email(conn, email) is not None:
            raise click.ClickException("That email is already registered to another account.")

        password = click.prompt(
            "Administrator password", hide_input=True, confirmation_prompt=True
        )
        if len(password) < 10 or len(password) > 128:
            raise click.ClickException("Password must be between 10 and 128 characters.")

        cursor = conn.execute(
            """
            INSERT INTO users (user_uid, full_name, email, password_hash, role, department_id)
            VALUES (?, ?, ?, ?, 'admin', NULL)
            """,
            (
                generate_unique_user_id(conn, "admin"),
                full_name,
                email,
                generate_password_hash(password),
            ),
        )
        conn.commit()
        click.echo(f"Administrator account created: {email} (user ID {cursor.lastrowid}).")

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, port=5000)
