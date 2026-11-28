import os
from functools import wraps
from typing import Optional

from flask import (
    Flask,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    session,
    url_for,
)
from werkzeug.security import check_password_hash, generate_password_hash

from db import (
    close_db,
    generate_unique_user_id,
    get_db,
    get_user_by_email,
    get_user_by_id,
    init_db,
    serialize_user,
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


def create_app(test_config: Optional[dict] = None) -> Flask:
    """Create and configure the Civic Connect Flask application."""
    app = Flask(__name__, instance_relative_config=True)
    app.config.from_mapping(
        SECRET_KEY=os.environ.get("SECRET_KEY", "civic-connect-dev-secret-change-in-prod"),
        DATABASE=os.path.join(app.instance_path, "civic_connect.db"),
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
    )

    if test_config is not None:
        app.config.update(test_config)

    os.makedirs(app.instance_path, exist_ok=True)
    init_db(app.config["DATABASE"])
    app.teardown_appcontext(close_db)

    @app.before_request
    def load_logged_in_user() -> None:
        """Load the authenticated user from SQLite into `g.user` for each request."""
        user_id = session.get("user_id")
        if user_id is None:
            g.user = None
            return

        user = get_user_by_id(get_db(), user_id)
        if user is None:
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
        payload = request.get_json(silent=True) or request.form
        email = (payload.get("email") or "").strip().lower()
        password = payload.get("password") or ""

        if not email or not password:
            return jsonify({"error": "Email and password are required."}), 400

        user = get_user_by_email(get_db(), email)
        if user is None or not check_password_hash(user["password_hash"], password):
            return jsonify({"error": "Invalid email or password."}), 401

        if user["role"] != expected_role:
            return (
                jsonify(
                    {
                        "error": f"This login portal is for {expected_role} accounts only."
                    }
                ),
                403,
            )

        user_dict = serialize_user(user)
        _start_user_session(user_dict)
        return (
            jsonify(
                {
                    "message": "Login successful.",
                    "user": user_dict,
                    "redirect_url": url_for(ROLE_DASHBOARD_ENDPOINT[expected_role]),
                }
            ),
            200,
        )

    # ------------------------------------------------------------------
    # Public & Portal Pages
    # ------------------------------------------------------------------
    @app.route("/")
    def index():
        if g.user is not None:
            return redirect(url_for(ROLE_DASHBOARD_ENDPOINT[g.user["role"]]))
        return render_template("index.html")

    @app.route("/login")
    def citizen_login_page():
        if g.user is not None:
            return redirect(url_for(ROLE_DASHBOARD_ENDPOINT[g.user["role"]]))
        return render_template(
            "portal_login.html",
            portal_title="Citizen Login",
            portal_subtitle="Sign in with your Citizen account to submit and track complaints.",
            login_endpoint=url_for("api_citizen_login"),
            portal_role="citizen",
        )

    @app.route("/register")
    def citizen_register_page():
        if g.user is not None:
            return redirect(url_for(ROLE_DASHBOARD_ENDPOINT[g.user["role"]]))
        return render_template("register.html")

    @app.route("/admin/login")
    def admin_login_page():
        if g.user is not None:
            return redirect(url_for(ROLE_DASHBOARD_ENDPOINT[g.user["role"]]))
        return render_template(
            "portal_login.html",
            portal_title="Administrator Login",
            portal_subtitle="Restricted access for Civic Connect Administrators.",
            login_endpoint=url_for("api_admin_login"),
            portal_role="admin",
        )

    @app.route("/staff/login")
    def staff_login_page():
        if g.user is not None:
            return redirect(url_for(ROLE_DASHBOARD_ENDPOINT[g.user["role"]]))
        return render_template(
            "portal_login.html",
            portal_title="Department Staff Login",
            portal_subtitle="Sign in with your assigned department credentials.",
            login_endpoint=url_for("api_staff_login"),
            portal_role="staff",
        )

    @app.route("/logout")
    def logout_page():
        session.clear()
        return redirect(url_for("index"))

    # ------------------------------------------------------------------
    # Role-Protected Dashboard Pages (Shell for Next Stage)
    # ------------------------------------------------------------------
    @app.route("/citizen")
    @require_role("citizen")
    def citizen_dashboard():
        return render_template("dashboard.html", dashboard_title="Citizen Dashboard")

    @app.route("/admin")
    @require_role("admin")
    def admin_dashboard():
        return render_template("dashboard.html", dashboard_title="Administrator Dashboard")

    @app.route("/staff")
    @require_role("staff")
    def staff_dashboard():
        return render_template("dashboard.html", dashboard_title="Department Staff Dashboard")

    # ------------------------------------------------------------------
    # Authentication & Database API Routes
    # ------------------------------------------------------------------
    @app.route("/api/auth/register", methods=["POST"])
    def api_register_citizen():
        payload = request.get_json(silent=True) or request.form
        requested_role = (payload.get("role") or "citizen").strip().lower()

        if requested_role != "citizen":
            return (
                jsonify(
                    {
                        "error": "Self-registration is restricted to citizens. Administrators and staff cannot self-register."
                    }
                ),
                403,
            )

        full_name = (payload.get("full_name") or "").strip()
        email = (payload.get("email") or "").strip().lower()
        password = payload.get("password") or ""

        if not full_name or not email or not password:
            return jsonify({"error": "Full name, email, and password are required."}), 400

        if "@" not in email or "." not in email.split("@")[-1]:
            return jsonify({"error": "Please provide a valid email address."}), 400

        if len(password) < 6:
            return jsonify({"error": "Password must be at least 6 characters long."}), 400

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

    return app


app = create_app()

if __name__ == "__main__":
    app.run(debug=True, port=5000)
