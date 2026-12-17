"""Demo ?ng d?ng ??ng nh?p v?i x?c th?c hai y?u t? TOTP."""
import os
import secrets
import sqlite3
import hashlib
from pathlib import Path

import pyotp
import qrcode
from flask import Flask, flash, redirect, render_template, request, session, url_for
from werkzeug.security import check_password_hash, generate_password_hash

app = Flask(__name__)
BASE_DIR = Path(__file__).resolve().parent
INSTANCE_DIR = BASE_DIR / "instance"
INSTANCE_DIR.mkdir(exist_ok=True)
SECRET_KEY_FILE = INSTANCE_DIR / "secret_key"
TRUSTED_DEVICE_COOKIE_PREFIX = "trusted_device_"
TRUSTED_DEVICE_DAYS = 30


def load_secret_key():
    """Keep Flask sessions valid across restarts when no env key is configured."""
    configured_key = os.environ.get("SECRET_KEY")
    if configured_key:
        return configured_key
    try:
        return SECRET_KEY_FILE.read_text(encoding="utf-8")
    except FileNotFoundError:
        key = secrets.token_hex(32)
        try:
            with SECRET_KEY_FILE.open("x", encoding="utf-8") as key_file:
                key_file.write(key)
            return key
        except FileExistsError:
            return SECRET_KEY_FILE.read_text(encoding="utf-8")


app.secret_key = load_secret_key()
app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",
    SESSION_COOKIE_SECURE=os.environ.get("SESSION_COOKIE_SECURE", "").lower() in {"1", "true", "yes"},
)
DATABASE = Path(os.environ.get("DATABASE_PATH", str(BASE_DIR / "users.db")))


def get_db():
    conn = sqlite3.connect(DATABASE)
    conn.row_factory = sqlite3.Row
    return conn


def init_db():
    DATABASE.parent.mkdir(parents=True, exist_ok=True)
    with get_db() as conn:
        conn.execute("CREATE TABLE IF NOT EXISTS users (id INTEGER PRIMARY KEY AUTOINCREMENT, email TEXT UNIQUE NOT NULL, password_hash TEXT NOT NULL, totp_secret TEXT, two_factor_enabled INTEGER NOT NULL DEFAULT 0, is_active INTEGER DEFAULT 1)")
        conn.execute("CREATE TABLE IF NOT EXISTS sessions (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, session_token TEXT UNIQUE NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP, FOREIGN KEY (user_id) REFERENCES users(id))")
        columns = {row[1] for row in conn.execute("PRAGMA table_info(users)")}
        if "two_factor_enabled" not in columns:
            conn.execute("ALTER TABLE users ADD COLUMN two_factor_enabled INTEGER NOT NULL DEFAULT 0")
            conn.execute("UPDATE users SET two_factor_enabled = 1 WHERE totp_secret IS NOT NULL AND totp_secret != ''")
            old_secrets = [row[0] for row in conn.execute("SELECT totp_secret FROM users WHERE two_factor_enabled = 1 AND totp_secret IS NOT NULL")]
            conn.execute("UPDATE users SET totp_secret = NULL WHERE two_factor_enabled = 1")
            for secret in old_secrets:
                delete_qr_code(secret)
        conn.execute("UPDATE users SET two_factor_enabled = 1 WHERE totp_secret IS NOT NULL AND totp_secret != ''")
        conn.execute("CREATE TABLE IF NOT EXISTS trusted_devices (id INTEGER PRIMARY KEY AUTOINCREMENT, user_id INTEGER NOT NULL, token_hash TEXT UNIQUE NOT NULL, created_at TEXT DEFAULT CURRENT_TIMESTAMP, expires_at TEXT NOT NULL, FOREIGN KEY (user_id) REFERENCES users(id))")


def get_user_by_email(email):
    with get_db() as conn:
        return conn.execute("SELECT * FROM users WHERE email = ?", (email,)).fetchone()


def get_user_by_id(user_id):
    with get_db() as conn:
        return conn.execute("SELECT * FROM users WHERE id = ?", (user_id,)).fetchone()


def verify_totp(secret, token):
    return pyotp.TOTP(secret).verify(token, valid_window=1)


def password_matches(password_hash, password):
    try:
        return check_password_hash(password_hash, password)
    except (TypeError, ValueError):
        return False


def make_qr_code(secret, email):
    uri = pyotp.TOTP(secret).provisioning_uri(email, issuer_name="2FA Demo")
    # Avoid serving one account's QR image to another account during setup.
    filename = hashlib.sha256(secret.encode("utf-8")).hexdigest() + ".png"
    path = BASE_DIR / "static" / "qr" / filename
    path.parent.mkdir(exist_ok=True)
    qrcode.make(uri).save(path)
    return url_for("static", filename=f"qr/{filename}")


def delete_qr_code(secret):
    filename = hashlib.sha256(secret.encode("utf-8")).hexdigest() + ".png"
    path = BASE_DIR / "static" / "qr" / filename
    path.unlink(missing_ok=True)


def trusted_device_is_valid(user_id, token):
    if not token:
        return False
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with get_db() as conn:
        conn.execute("DELETE FROM trusted_devices WHERE expires_at <= CURRENT_TIMESTAMP")
        row = conn.execute(
            "SELECT 1 FROM trusted_devices WHERE user_id = ? AND token_hash = ? AND expires_at > CURRENT_TIMESTAMP",
            (user_id, token_hash),
        ).fetchone()
    return row is not None


def trusted_device_cookie_name(user_id):
    return f"{TRUSTED_DEVICE_COOKIE_PREFIX}{user_id}"


def create_trusted_device(user_id):
    token = secrets.token_urlsafe(32)
    token_hash = hashlib.sha256(token.encode("utf-8")).hexdigest()
    with get_db() as conn:
        conn.execute("DELETE FROM trusted_devices WHERE expires_at <= CURRENT_TIMESTAMP")
        conn.execute(
            "INSERT INTO trusted_devices (user_id, token_hash, expires_at) VALUES (?, ?, datetime(CURRENT_TIMESTAMP, ?))",
            (user_id, token_hash, f"+{TRUSTED_DEVICE_DAYS} days"),
        )
    return token


def remember_trusted_device(response, user_id):
    token = create_trusted_device(user_id)
    response.set_cookie(
        trusted_device_cookie_name(user_id),
        token,
        max_age=TRUSTED_DEVICE_DAYS * 24 * 60 * 60,
        httponly=True,
        secure=request.is_secure,
        samesite="Lax",
        path="/",
    )
    return response


@app.route("/", methods=["GET", "POST"])
def login():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        user = get_user_by_email(email)
        if user and password_matches(user["password_hash"], password):
            session.clear()
            if user["two_factor_enabled"] and not user["totp_secret"]:
                session["user_id"] = user["id"]
                session["email"] = user["email"]
                flash("Tai khoan can thiet lap lai TOTP de xac minh thiet bi.", "error")
                return redirect(url_for("setup_2fa"))
            if user["totp_secret"] and not trusted_device_is_valid(
                user["id"], request.cookies.get(trusted_device_cookie_name(user["id"]))
            ):
                session["pending_user_id"] = user["id"]
                return redirect(url_for("verify_2fa"))
            session["user_id"] = user["id"]
            session["email"] = user["email"]
            if user["two_factor_enabled"]:
                flash("Dang nhap thanh cong. Tai khoan da xac nhan 2FA truoc do.", "success")
            else:
                flash("Dang nhap thanh cong. Hay bat 2FA de hoan tat ban demo.", "success")
            return redirect(url_for("dashboard"))
        flash("Email hoac mat khau chua chinh xac.", "error")
    return render_template("login.html", current_step="login")


@app.route("/register", methods=["GET", "POST"])
def register():
    if request.method == "POST":
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm = request.form.get("confirm_password", "")
        if not email or len(password) < 6:
            flash("Nhap email hop le va mat khau tu 6 ky tu.", "error")
        elif password != confirm:
            flash("Hai mat khau khong khop.", "error")
        elif get_user_by_email(email):
            flash("Email nay da co tai khoan. Hay dang nhap.", "error")
        else:
            with get_db() as conn:
                conn.execute("INSERT INTO users (email, password_hash) VALUES (?, ?)", (email, generate_password_hash(password)))
            flash("Tao tai khoan xong. Dang nhap de bat dau thiet lap 2FA.", "success")
            return redirect(url_for("login"))
    return render_template("register.html", current_step="register")


@app.route("/setup", methods=["GET", "POST"])
def setup_2fa():
    if "user_id" not in session:
        flash("Dang nhap truoc de thiet lap bao mat.", "error")
        return redirect(url_for("login"))
    user = get_user_by_id(session["user_id"])
    if user["two_factor_enabled"] and user["totp_secret"]:
        flash("2FA da duoc bat cho tai khoan nay.", "success")
        return redirect(url_for("dashboard"))
    secret = session.get("temp_totp_secret")
    if not secret:
        secret = pyotp.random_base32()
        session["temp_totp_secret"] = secret
    qr_path = make_qr_code(secret, user["email"])
    if request.method == "POST":
        token = request.form.get("token", "").strip()
        if verify_totp(secret, token):
            with get_db() as conn:
                conn.execute("UPDATE users SET totp_secret = ?, two_factor_enabled = 1 WHERE id = ?", (secret, user["id"]))
            delete_qr_code(secret)
            session.pop("temp_totp_secret", None)
            flash("Da xac nhan TOTP. Trinh duyet nay duoc tin cay trong 30 ngay.", "success")
            return remember_trusted_device(redirect(url_for("dashboard")), user["id"])
        flash("Ma chua dung. Mo ung dung xac thuc va thu ma 6 so moi nhat.", "error")
    return render_template("setup.html", qr_path=qr_path, current_step="setup")


@app.route("/confirm-setup", methods=["POST"])
def confirm_setup():
    return redirect(url_for("setup_2fa"))


@app.route("/verify", methods=["GET", "POST"])
def verify_2fa():
    user_id = session.get("pending_user_id")
    if not user_id:
        return redirect(url_for("login"))
    user = get_user_by_id(user_id)
    if not user or not user["totp_secret"]:
        session.clear()
        return redirect(url_for("login"))
    if request.method == "POST":
        token = request.form.get("token", "").strip()
        if verify_totp(user["totp_secret"], token):
            session.clear()
            session["user_id"] = user["id"]
            session["email"] = user["email"]
            flash("Xac thuc 2FA thanh cong. Ban da dang nhap an toan.", "success")
            return remember_trusted_device(redirect(url_for("dashboard")), user["id"])
        flash("Ma 2FA khong dung hoac da het han. Hay thu ma hien tai.", "error")
    return render_template("verify.html", email=user["email"], two_factor_enabled=True, current_step="verify")


@app.route("/dashboard")
def dashboard():
    if "user_id" not in session:
        return redirect(url_for("login"))
    user = get_user_by_id(session["user_id"])
    if not user:
        session.clear()
        return redirect(url_for("login"))
    enabled = bool(user["two_factor_enabled"])
    return render_template("dashboard.html", email=user["email"], two_factor_enabled=enabled, totp_secret_available=bool(user["totp_secret"]), current_step="dashboard" if enabled else "setup")


@app.route("/logout")
def logout():
    session.clear()
    flash("Da dang xuat. Hay dang nhap lai de thay buoc 2FA.", "success")
    return redirect(url_for("login"))


init_db()

if __name__ == "__main__":
    # The reloader was producing thread exceptions in server.log on Windows.
    app.run(
        debug=False,
        use_reloader=False,
        host=os.environ.get("HOST", "0.0.0.0"),
        port=int(os.environ.get("PORT", "5000")),
    )
