"""
accounts.py
User accounts (SQLite), login / register / logout, and per-user saved reports.
No extra packages needed: sqlite3 is built in and password hashing comes with Flask (werkzeug).
"""
import json
import os
import re
import secrets
import sqlite3
import time
from contextlib import closing
from datetime import datetime, timedelta
from functools import wraps

from flask import flash, g, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
DB_PATH = os.environ.get("DATABASE_PATH", os.path.join(BASE_DIR, "app_data.db"))
SECRET_FILE = os.path.join(BASE_DIR, ".secret_key")

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
GENDERS = {"", "Male", "Female", "Other"}
MIN_PASSWORD_LENGTH = 8

MAX_FAILED_LOGINS = 5
LOCK_SECONDS = 300
_failed_logins = {}
_DUMMY_HASH = generate_password_hash("not-a-real-password")

SCHEMA = """
CREATE TABLE IF NOT EXISTS users (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    name TEXT NOT NULL,
    email TEXT NOT NULL UNIQUE,
    password_hash TEXT NOT NULL,
    age INTEGER,
    gender TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS reports (
    id TEXT PRIMARY KEY,
    user_id INTEGER NOT NULL REFERENCES users (id) ON DELETE CASCADE,
    file_hash TEXT,
    created_at TEXT NOT NULL,
    data TEXT NOT NULL,
    UNIQUE (user_id, file_hash)
);

CREATE INDEX IF NOT EXISTS idx_reports_user ON reports (user_id, created_at);
"""


# ============================================================
# SECRET KEY & DATABASE
# ============================================================

def get_secret_key():
    """Use FLASK_SECRET_KEY if set, otherwise create a random key once and keep it in .secret_key."""
    key = os.environ.get("FLASK_SECRET_KEY")

    if key:
        return key

    try:
        if os.path.exists(SECRET_FILE):
            with open(SECRET_FILE, "r", encoding="utf-8") as handle:
                saved = handle.read().strip()
            if saved:
                return saved

        key = secrets.token_hex(32)
        with open(SECRET_FILE, "w", encoding="utf-8") as handle:
            handle.write(key)
        return key

    except OSError:
        return secrets.token_hex(32)  # logins reset whenever the server restarts


def get_db():
    if "db" not in g:
        g.db = sqlite3.connect(DB_PATH)
        g.db.row_factory = sqlite3.Row
        g.db.execute("PRAGMA foreign_keys = ON")
    return g.db


def close_db(error=None):
    db = g.pop("db", None)
    if db is not None:
        db.close()


def init_db():
    with closing(sqlite3.connect(DB_PATH)) as db:
        db.executescript(SCHEMA)
        db.commit()


# ============================================================
# CURRENT USER & LOGIN GUARD
# ============================================================

def current_user():
    user_id = session.get("user_id")

    if not user_id:
        return None

    if "current_user" not in g:
        row = get_db().execute(
            "SELECT id, name, email, age, gender FROM users WHERE id = ?",
            (user_id,)
        ).fetchone()
        g.current_user = dict(row) if row else None

        if g.current_user is None:
            session.clear()

    return g.current_user


def login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        if current_user() is None:
            flash("Please log in to continue.", "info")
            target = request.full_path.rstrip("?") if request.method == "GET" else url_for("upload")
            return redirect(url_for("login", next=target))
        return view(*args, **kwargs)

    return wrapped


def _safe_next(target):
    if target and target.startswith("/") and not target.startswith("//") and "\\" not in target:
        return target
    return url_for("upload")


# ============================================================
# SAVED REPORTS (always scoped to the logged-in user)
# ============================================================

def save_user_report(entry):
    """
    Save one analysed report for the logged-in user and return the id to use.
    If the same file was uploaded before, the old entry is updated with the new analysis.
    """
    user = current_user()
    db = get_db()
    report_id = entry["report_id"]
    file_hash = entry.get("file_hash")
    data = json.dumps(entry, ensure_ascii=False)

    if file_hash:
        existing = db.execute(
            "SELECT id FROM reports WHERE user_id = ? AND file_hash = ?",
            (user["id"], file_hash)
        ).fetchone()

        if existing:
            db.execute(
                "UPDATE reports SET data = ? WHERE id = ? AND user_id = ?",
                (data, existing["id"], user["id"])
            )
            db.commit()
            return existing["id"]

    db.execute(
        "INSERT INTO reports (id, user_id, file_hash, created_at, data) VALUES (?, ?, ?, ?, ?)",
        (report_id, user["id"], file_hash, datetime.now().isoformat(timespec="seconds"), data)
    )
    db.commit()
    return report_id

def save_user_report_for_user(entry, user_id):
    """Save an analysed report for a specific user ID."""
    with closing(sqlite3.connect(DB_PATH)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys = ON")

        report_id = entry["report_id"]
        file_hash = entry.get("file_hash")
        data = json.dumps(entry, ensure_ascii=False)

        if file_hash:
            existing = db.execute(
                "SELECT id FROM reports WHERE user_id = ? AND file_hash = ?",
                (user_id, file_hash)
            ).fetchone()

            if existing:
                db.execute(
                    "UPDATE reports SET data = ? WHERE id = ? AND user_id = ?",
                    (data, existing["id"], user_id)
                )
                db.commit()
                return existing["id"]

        db.execute(
            "INSERT INTO reports (id, user_id, file_hash, created_at, data) VALUES (?, ?, ?, ?, ?)",
            (
                report_id,
                user_id,
                file_hash,
                datetime.now().isoformat(timespec="seconds"),
                data
            )
        )
        db.commit()

    return report_id

def _entry_from_row(row):
    entry = json.loads(row["data"])
    entry["report_id"] = row["id"]
    entry["created_at"] = row["created_at"]
    return entry


def load_user_report(report_id):
    user = current_user()

    if not user or not report_id:
        return None

    row = get_db().execute(
        "SELECT id, created_at, data FROM reports WHERE id = ? AND user_id = ?",
        (report_id, user["id"])
    ).fetchone()

    return _entry_from_row(row) if row else None


def list_user_reports():
    """All reports of the logged-in user, oldest first."""
    user = current_user()

    if not user:
        return []

    rows = get_db().execute(
        "SELECT id, created_at, data FROM reports WHERE user_id = ? ORDER BY created_at, rowid",
        (user["id"],)
    ).fetchall()

    return [_entry_from_row(row) for row in rows]


def delete_user_report(report_id):
    user = current_user()

    if not user:
        return False

    cursor = get_db().execute(
        "DELETE FROM reports WHERE id = ? AND user_id = ?",
        (report_id, user["id"])
    )
    get_db().commit()
    return cursor.rowcount > 0


# ============================================================
# ROUTES
# ============================================================

def _is_locked(key):
    fails, since = _failed_logins.get(key, (0, 0))

    if fails >= MAX_FAILED_LOGINS and time.time() - since < LOCK_SECONDS:
        return True

    if fails >= MAX_FAILED_LOGINS:
        _failed_logins.pop(key, None)

    return False


def _record_failure(key):
    fails, _ = _failed_logins.get(key, (0, 0))
    _failed_logins[key] = (fails + 1, time.time())


def init_accounts(app):
    app.config.update(
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE") == "1",
        PERMANENT_SESSION_LIFETIME=timedelta(days=30),
    )

    init_db()
    app.teardown_appcontext(close_db)

    @app.context_processor
    def inject_user():
        return {"current_user": current_user()}

    @app.route("/register", methods=["GET", "POST"])
    def register():
        if current_user():
            return redirect(url_for("upload"))

        form = {"name": "", "email": "", "age": "", "gender": ""}

        if request.method == "POST":
            form = {key: request.form.get(key, "").strip() for key in form}
            form["email"] = form["email"].lower()
            password = request.form.get("password", "")
            confirm = request.form.get("confirm", "")
            errors = []

            if not form["name"]:
                errors.append("Please enter your name.")
            if not EMAIL_RE.match(form["email"]):
                errors.append("Please enter a valid email address.")
            if len(password) < MIN_PASSWORD_LENGTH:
                errors.append(f"Password must be at least {MIN_PASSWORD_LENGTH} characters.")
            if password != confirm:
                errors.append("Passwords do not match.")
            if form["gender"] not in GENDERS:
                errors.append("Please choose a valid gender option.")

            age = None
            if form["age"]:
                if form["age"].isdigit() and 1 <= int(form["age"]) <= 120:
                    age = int(form["age"])
                else:
                    errors.append("Age must be a number between 1 and 120.")

            if errors:
                for message in errors:
                    flash(message, "error")
            else:
                db = get_db()
                try:
                    cursor = db.execute(
                        "INSERT INTO users (name, email, password_hash, age, gender, created_at) "
                        "VALUES (?, ?, ?, ?, ?, ?)",
                        (
                            form["name"],
                            form["email"],
                            generate_password_hash(password),
                            age,
                            form["gender"] or None,
                            datetime.now().isoformat(timespec="seconds"),
                        )
                    )
                    db.commit()
                except sqlite3.IntegrityError:
                    flash("An account with this email already exists. Please log in.", "error")
                else:
                    session.clear()
                    session["user_id"] = cursor.lastrowid
                    flash("Account created. Welcome!", "success")
                    return redirect(url_for("upload"))

        return render_template("register.html", form=form)

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if current_user():
            return redirect(url_for("upload"))

        next_url = request.values.get("next", "")

        if request.method == "POST":
            email = request.form.get("email", "").strip().lower()
            password = request.form.get("password", "")
            key = f"{request.remote_addr}|{email}"

            if _is_locked(key):
                flash("Too many failed attempts. Please try again in a few minutes.", "error")
                return render_template("login.html", next_url=next_url, email=email)

            row = get_db().execute(
                "SELECT id, password_hash FROM users WHERE email = ?", (email,)
            ).fetchone()

            if row is None:
                check_password_hash(_DUMMY_HASH, password)  # keeps timing similar
                valid = False
            else:
                valid = check_password_hash(row["password_hash"], password)

            if valid:
                _failed_logins.pop(key, None)
                session.clear()
                session["user_id"] = row["id"]
                session.permanent = request.form.get("remember") == "on"
                return redirect(_safe_next(next_url))

            _record_failure(key)
            flash("Incorrect email or password.", "error")
            return render_template("login.html", next_url=next_url, email=email)

        return render_template("login.html", next_url=next_url, email="")

    @app.route("/logout", methods=["POST"])
    def logout():
        session.clear()
        flash("You have been logged out.", "info")
        return redirect(url_for("home"))

    @app.route("/history")
    @login_required
    def history():
        rows = []

        for entry in reversed(list_user_reports()):
            parameters = entry.get("parameters") or {}
            flagged = sum(
                1 for item in parameters.values()
                if item.get("status") not in ("Normal", "Optimal", "Not Available")
            )
            rows.append({
                "id": entry["report_id"],
                "report_name": entry.get("report_name", "Uploaded Report"),
                "report_type": entry.get("report_type", "Laboratory Report"),
                "report_date": entry.get("report_date_display") or entry.get("report_date", "Not Available"),
                "analysis_date": entry.get("analysis_date", ""),
                "test_result": entry.get("test_result", ""),
                "parameter_count": len(parameters),
                "flagged_count": flagged,
            })

        return render_template("history.html", rows=rows)

    @app.route("/history/open/<report_id>")
    @login_required
    def open_report(report_id):
        if load_user_report(report_id):
            session["analysis_id"] = report_id
            return redirect(url_for("analysis"))

        flash("That report was not found.", "error")
        return redirect(url_for("history"))

    @app.route("/history/delete/<report_id>", methods=["POST"])
    @login_required
    def delete_report(report_id):
        if delete_user_report(report_id):
            if session.get("analysis_id") == report_id:
                session.pop("analysis_id", None)
            flash("Report deleted.", "success")
        else:
            flash("That report was not found.", "error")

        return redirect(url_for("history"))