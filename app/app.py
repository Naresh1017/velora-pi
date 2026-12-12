import os
import sys
import sqlite3
import secrets
import getpass

from pathlib import Path
from functools import wraps

from flask import (
    Flask, render_template, request, redirect,
    url_for, session, flash, abort
)

from werkzeug.security import (
    generate_password_hash,
    check_password_hash
)

from database import DATABASE, create_tables


# ==========================================
# VELORA CONFIGURATION
# ==========================================

BASE_DIR = Path(__file__).resolve().parent.parent

app = Flask(
    __name__,
    template_folder=str(BASE_DIR / "templates"),
    static_folder=str(BASE_DIR / "static")
)

# Persistent secret key
INSTANCE_DIR = BASE_DIR / "instance"
INSTANCE_DIR.mkdir(exist_ok=True)

SECRET_FILE = INSTANCE_DIR / "secret_key"

if not SECRET_FILE.exists():
    SECRET_FILE.write_text(secrets.token_hex(32))
    SECRET_FILE.chmod(0o600)

app.secret_key = os.environ.get(
    "VELORA_SECRET_KEY"
) or SECRET_FILE.read_text().strip()

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    MAX_CONTENT_LENGTH=10 * 1024 * 1024
)


# ==========================================
# DATABASE CONNECTION
# ==========================================

def get_db():
    connection = sqlite3.connect(str(DATABASE))
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


# ==========================================
# AUTHENTICATION DECORATORS
# ==========================================

def login_required(function):

    @wraps(function)
    def wrapper(*args, **kwargs):

        if not session.get("user_id"):
            return redirect(url_for("login"))

        return function(*args, **kwargs)

    return wrapper


def admin_required(function):

    @wraps(function)
    def wrapper(*args, **kwargs):

        if session.get("role") != "super_admin":
            abort(403)

        connection = get_db()

        admin = connection.execute(
            """
            SELECT id FROM users
            WHERE id = ?
            AND role = 'super_admin'
            AND is_active = 1
            """,
            (session.get("user_id"),)
        ).fetchone()

        connection.close()

        if not admin:
            session.clear()
            return redirect(url_for("admin_login"))

        return function(*args, **kwargs)

    return wrapper


# ==========================================
# HOME PAGE
# ==========================================

@app.route("/")
def index():
    return render_template("index.html")


# ==========================================
# PEOPLE REGISTRATION
# ==========================================

@app.route("/register", methods=["GET", "POST"])
def register():

    if request.method == "POST":

        full_name = request.form.get("full_name", "").strip()
        username = request.form.get("username", "").strip()
        email = request.form.get("email", "").strip()
        mobile = request.form.get("mobile", "").strip()
        dob = request.form.get("date_of_birth", "").strip()
        password = request.form.get("password", "")

        if not all([full_name, username, email, mobile, password]):
            flash("Please complete all required fields.", "error")
            return redirect(url_for("register"))

        if len(password) < 8:
            flash("Password must contain at least 8 characters.", "error")
            return redirect(url_for("register"))

        connection = get_db()

        try:

            connection.execute(
                """
                INSERT INTO users
                (
                    full_name, username, email, mobile,
                    date_of_birth, password_hash,
                    role, approval_status, is_active
                )
                VALUES (?, ?, ?, ?, ?, ?, 'person', 'pending', 1)
                """,
                (
                    full_name,
                    username,
                    email,
                    mobile,
                    dob,
                    generate_password_hash(password)
                )
            )

            connection.commit()

            flash(
                "Registration successful! Wait for Super Admin approval.",
                "success"
            )

        except sqlite3.IntegrityError:

            flash(
                "Username, email or mobile number already exists.",
                "error"
            )

        finally:
            connection.close()

        return redirect(url_for("login"))

    return render_template("register.html")


# ==========================================
# PEOPLE LOGIN
# ==========================================

@app.route("/login", methods=["GET", "POST"])
def login():

    if request.method == "POST":

        identity = request.form.get("identity", "").strip()
        password = request.form.get("password", "")

        connection = get_db()

        user = connection.execute(
            """
            SELECT * FROM users
            WHERE (username = ? OR email = ?)
            AND role = 'person'
            """,
            (identity, identity)
        ).fetchone()

        connection.close()

        if not user or not check_password_hash(
            user["password_hash"], password
        ):

            flash("Invalid username or password.", "error")
            return redirect(url_for("login"))

        if user["approval_status"] == "pending":
            flash("Your account is awaiting Super Admin approval.", "error")
            return redirect(url_for("login"))

        if user["approval_status"] == "rejected":
            flash("Your registration was not approved.", "error")
            return redirect(url_for("login"))

        if not user["is_active"]:
            flash("Your account is inactive.", "error")
            return redirect(url_for("login"))

        session.clear()
        session["user_id"] = user["id"]
        session["role"] = "person"

        return redirect(url_for("dashboard"))

    return render_template("login.html")


# ==========================================
# SUPER ADMIN LOGIN
# ==========================================

@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():

    if request.method == "POST":

        username = request.form.get("username", "").strip()
        password = request.form.get("password", "")

        connection = get_db()

        admin = connection.execute(
            """
            SELECT * FROM users
            WHERE username = ?
            AND role = 'super_admin'
            AND is_active = 1
            """,
            (username,)
        ).fetchone()

        connection.close()

        if not admin or not check_password_hash(
            admin["password_hash"], password
        ):

            flash("Invalid administrator credentials.", "error")
            return redirect(url_for("admin_login"))

        session.clear()
        session["user_id"] = admin["id"]
        session["role"] = "super_admin"

        return redirect(url_for("admin_dashboard"))

    return render_template("admin_login.html")


# ==========================================
# PEOPLE DASHBOARD
# ==========================================

@app.route("/dashboard")
@login_required
def dashboard():

    if session.get("role") != "person":
        return redirect(url_for("admin_dashboard"))

    connection = get_db()

    user = connection.execute(
        """
        SELECT * FROM users
        WHERE id = ?
        AND role = 'person'
        AND approval_status = 'approved'
        AND is_active = 1
        """,
        (session["user_id"],)
    ).fetchone()

    if not user:
        connection.close()
        session.clear()
        return redirect(url_for("login"))

    applications = connection.execute(
        """
        SELECT * FROM applications
        WHERE user_id = ?
        ORDER BY id DESC
        """,
        (user["id"],)
    ).fetchall()

    requests = connection.execute(
        """
        SELECT * FROM requests
        WHERE user_id = ?
        ORDER BY id DESC
        """,
        (user["id"],)
    ).fetchall()

    announcements = connection.execute(
        """
        SELECT * FROM announcements
        WHERE is_published = 1
        ORDER BY id DESC
        LIMIT 10
        """
    ).fetchall()

    connection.close()

    return render_template(
        "dashboard.html",
        user=user,
        applications=applications,
        requests=requests,
        announcements=announcements
    )


# ==========================================
# SUPER ADMIN DASHBOARD
# ==========================================

@app.route("/admin")
@login_required
@admin_required
def admin_dashboard():

    connection = get_db()

    stats = {}

    stats["total_users"] = connection.execute(
        "SELECT COUNT(*) FROM users WHERE role='person'"
    ).fetchone()[0]

    stats["pending_users"] = connection.execute(
        """
        SELECT COUNT(*) FROM users
        WHERE role='person' AND approval_status='pending'
        """
    ).fetchone()[0]

    stats["approved_users"] = connection.execute(
        """
        SELECT COUNT(*) FROM users
        WHERE role='person' AND approval_status='approved'
        """
    ).fetchone()[0]

    stats["total_applications"] = connection.execute(
        "SELECT COUNT(*) FROM applications"
    ).fetchone()[0]

    stats["total_requests"] = connection.execute(
        "SELECT COUNT(*) FROM requests"
    ).fetchone()[0]

    pending_users = connection.execute(
        """
        SELECT * FROM users
        WHERE role='person'
        AND approval_status='pending'
        ORDER BY id DESC
        """
    ).fetchall()

    user = connection.execute(
        "SELECT * FROM users WHERE id=?",
        (session["user_id"],)
    ).fetchone()

    connection.close()

    return render_template(
        "admin_dashboard.html",
        user=user,
        stats=stats,
        pending_users=pending_users
    )


# ==========================================
# APPROVE / REJECT REGISTRATIONS
# ==========================================

@app.route(
    "/admin/user/<int:user_id>/<action>",
    methods=["POST"]
)
@login_required
@admin_required
def manage_user(user_id, action):

    if action not in ["approve", "reject"]:
        abort(400)

    status = "approved" if action == "approve" else "rejected"

    connection = get_db()

    user = connection.execute(
        """
        SELECT id FROM users
        WHERE id=?
        AND role='person'
        AND approval_status='pending'
        """,
        (user_id,)
    ).fetchone()

    if not user:
        connection.close()
        flash("Registration not found or already processed.", "error")
        return redirect(url_for("admin_dashboard"))

    connection.execute(
        """
        UPDATE users
        SET approval_status=?,
            approved_at=CURRENT_TIMESTAMP,
            approved_by=?
        WHERE id=?
        """,
        (status, session["user_id"], user_id)
    )

    connection.commit()
    connection.close()

    flash(
        "Registration " + status + " successfully.",
        "success"
    )

    return redirect(url_for("admin_dashboard"))


# ==========================================
# LOGOUT
# ==========================================

@app.route("/logout")
def logout():

    session.clear()

    return redirect(url_for("index"))


# ==========================================
# HEALTH CHECK
# ==========================================

@app.route("/health")
def health():

    return {
        "application": "VELORA",
        "status": "running"
    }


# ==========================================
# CREATE SUPER ADMIN
# ==========================================

def create_super_admin():

    connection = get_db()

    existing = connection.execute(
        """
        SELECT id FROM users
        WHERE role='super_admin'
        """
    ).fetchone()

    if existing:

        connection.close()

        print("A VELORA Super Admin already exists.")
        return

    print("\n--- VELORA SUPER ADMIN SETUP ---")

    full_name = input("Full name: ").strip()
    username = input("Username: ").strip()
    email = input("Email: ").strip()
    mobile = input("Mobile number: ").strip()

    password = getpass.getpass(
        "Create password (minimum 12 characters): "
    )

    if len(password) < 12:
        print("Password must contain at least 12 characters.")
        connection.close()
        return

    try:

        connection.execute(
            """
            INSERT INTO users
            (
                full_name, username, email, mobile,
                password_hash, role,
                approval_status, is_active
            )
            VALUES (?, ?, ?, ?, ?, 'super_admin', 'approved', 1)
            """,
            (
                full_name,
                username,
                email,
                mobile,
                generate_password_hash(password)
            )
        )

        connection.commit()

        print("\nVELORA Super Admin created successfully!")

    except sqlite3.IntegrityError:

        print("Username, email or mobile number already exists.")

    finally:
        connection.close()


# ==========================================
# APPLICATION START
# ==========================================

create_tables()

if __name__ == "__main__":

    if len(sys.argv) > 1 and sys.argv[1] == "create-admin":

        create_super_admin()

    else:

        app.run(
            host="0.0.0.0",
            port=8000,
            debug=False
        )
