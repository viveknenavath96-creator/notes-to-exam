"""Notes-to-Exam — Flask application with multi-user Supabase Auth.

Run locally:
    python app.py                 # waitress on http://127.0.0.1:8765
    python app.py --dev           # Flask development server (no auto-reload)
    python app.py --port 9000     # custom port

When a host sets PORT (e.g. Render), the same entry point binds 0.0.0.0:$PORT.

Production (Render): WSGI entry point ``app:app`` served by gunicorn, e.g.
    gunicorn app:app --bind 0.0.0.0:$PORT --workers 1 --threads 8 --worker-class gthread --timeout 180
See Procfile / render.yaml and the "Deploying on Render" section of README.md.

Pages:
    /            public homepage + study studio (requires sign-in for its API calls)
    /auth        registration / login / password recovery / resend-confirmation page
    /auth/confirm  landing page for Supabase email links (confirmation + password reset)
    /dashboard   private student dashboard (documents, quizzes, results, progress)
    /admin       admin-only overview (requires an admin profile)

Every /api route except /api/health and the /api/auth/* endpoints requires a signed-in
session. Each student gets a physically separate Library under data/users/<user_id>/
and database rows are scoped by user_id, so one student can never read another
student's documents, quizzes or exam results.
"""

from __future__ import annotations

from dotenv import load_dotenv

load_dotenv()

import argparse
import hmac
import io
import json
import os
import re
import secrets
import shutil
import tempfile
import threading
import time
from datetime import timedelta
from functools import wraps
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

from flask import Flask, jsonify, make_response, redirect, render_template, request, send_file, session, url_for
from werkzeug.exceptions import HTTPException, RequestEntityTooLarge
from werkzeug.middleware.proxy_fix import ProxyFix
from werkzeug.utils import secure_filename

from backend import BackendError, SupabaseBackend
from engine.library import Library, LibraryError

MAX_UPLOAD_BYTES = 40 * 1024 * 1024  # 40 MB per request
ALLOWED_UPLOAD_EXT = {".pdf", ".txt", ".md", ".markdown"}
APP_VERSION = "1.0.0"
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]{2,}$")
PHONE_RE = re.compile(r"^\+?[\d\s().-]{7,20}$")
USER_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
USER_PATH_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

CSP_POLICY = (
    "default-src 'self'; "
    "img-src 'self' data: blob:; "
    "style-src 'self' 'unsafe-inline'; "
    "script-src 'self' 'unsafe-inline'; "
    "font-src 'self' data:; "
    "connect-src 'self'; "
    "frame-ancestors 'self'; "
    "base-uri 'self'; "
    "form-action 'self'"
)


# ──────────────────────────────────────────────────────────────────────
# Small module-level helpers
# ──────────────────────────────────────────────────────────────────────
def _env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except (TypeError, ValueError):
        return default


def _json_error(message: str, status: int = 400, **extra: Any):
    """Consistent JSON error payload (both ``error`` and ``message`` keys)."""
    payload: dict[str, Any] = {"error": message, "message": message}
    payload.update(extra)
    return jsonify(payload), status


def _json_payload() -> dict[str, Any]:
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


def _valid_email(email: str) -> bool:
    return bool(email) and len(email) <= 254 and bool(EMAIL_RE.fullmatch(email))


def _valid_phone(phone: str) -> bool:
    if not phone:
        return True
    if not PHONE_RE.fullmatch(phone):
        return False
    digits = re.sub(r"\D", "", phone)
    return 7 <= len(digits) <= 15


def _safe_next(value: Any) -> str | None:
    """Only allow same-site relative redirect targets.

    Rejects absolute URLs, protocol-relative targets (``//host``), backslashes and control
    characters: browsers strip tabs/newlines from URLs, so ``"/\\t/evil"`` would otherwise
    become ``//evil`` and leave the site after login.
    """
    if not isinstance(value, str) or len(value) > 2048:
        return None
    if not value.startswith("/") or value.startswith("//") or "\\" in value:
        return None
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in value):
        return None
    parsed = urlparse(value)
    if parsed.scheme or parsed.netloc:
        return None
    return value


# Studio tabs on the homepage that are student-only. Deep links like /?tab=practice
# redirect anonymous visitors to the login page, then return them to that tab.
STUDENT_STUDIO_TABS = ("ask", "practice", "progress", "library")

# /api/ endpoint names that must stay reachable without a signed-in session.
# Everything else under /api/ is private and answered with JSON 401 by _api_auth_gate.
PUBLIC_API_ENDPOINTS = frozenset(
    {
        "auth_register",
        "auth_login",
        "auth_logout",
        "auth_me",
        "auth_confirm",
        "auth_resend_confirmation",
        "auth_recovery",
        "auth_reset_password",
        "health",
    }
)


def _public_user(user: dict[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(user, dict):
        return None
    return {
        "id": user.get("id"),
        "email": user.get("email") or "",
        "full_name": user.get("full_name") or "",
        "is_admin": bool(user.get("is_admin")),
    }


def _read_text_file(path: Path) -> str | None:
    raw = path.read_bytes()
    for enc in ("utf-8-sig", "utf-8", "utf-16", "cp1252", "latin-1"):
        try:
            return raw.decode(enc)
        except UnicodeDecodeError:
            continue
    return None


def _public_doc(doc: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": doc["id"], "title": doc["title"], "short_title": doc["short_title"],
        "filename": doc["filename"], "kind": doc["kind"], "page_count": doc["page_count"],
        "word_count": doc["word_count"], "chunk_count": doc["chunk_count"],
        "topics": doc.get("topics", []), "is_demo": doc["is_demo"], "accent": doc["accent"],
        "course": doc.get("course", "Your sources"),
    }


def _progress_summary(results: list[dict[str, Any]], docs: list[dict[str, Any]], quizzes: list[dict[str, Any]]) -> dict[str, Any]:
    percents: list[float] = []
    weak_counts: dict[str, int] = {}
    for row in results or []:
        try:
            percents.append(float(row.get("percent")))
        except (TypeError, ValueError):
            continue
        weak = row.get("weak_topics") or []
        if isinstance(weak, str):
            weak = [weak]
        if isinstance(weak, list):
            for topic in weak:
                if isinstance(topic, str) and topic.strip():
                    weak_counts[topic] = weak_counts.get(topic, 0) + 1
    return {
        "documents": len(docs or []),
        "quizzes": len(quizzes or []),
        "attempts": len(results or []),
        "average_percent": round(sum(percents) / len(percents)) if percents else 0,
        "best_percent": round(max(percents)) if percents else 0,
        "weak_topics": [t for t, _ in sorted(weak_counts.items(), key=lambda kv: (-kv[1], kv[0]))[:5]],
    }


# ──────────────────────────────────────────────────────────────────────
# Flask app factory
# ──────────────────────────────────────────────────────────────────────
def create_app(library: Library | None = None, testing: bool = False, backend: Any = None) -> Flask:
    here = Path(__file__).resolve().parent
    app = Flask(
        __name__,
        template_folder=str(here / "templates"),
        static_folder=str(here / "static"),
        static_url_path="/static",
    )

    # ---- session / cookie configuration ---------------------------------
    secret_key = (os.environ.get("FLASK_SECRET_KEY") or "").strip()
    if not secret_key or len(secret_key) < 16:
        if not testing:
            app.logger.warning(
                "FLASK_SECRET_KEY is missing or too short — using an ephemeral key. "
                "Sessions will be invalidated when the server restarts. Set a long random value in .env."
            )
        secret_key = secrets.token_hex(32)

    # Behind Render's HTTPS proxy the browser talks to the proxy, not to us directly.
    # NTE_TRUST_PROXY=true lets ProxyFix read X-Forwarded-Proto/Host so request.is_secure
    # (HSTS header) and generated URLs see https://. Off by default for local runs.
    if _env_bool("NTE_TRUST_PROXY", False):
        app.wsgi_app = ProxyFix(app.wsgi_app, x_for=1, x_proto=1, x_host=1, x_port=1)

    # Secure cookies in production: explicit SESSION_COOKIE_SECURE wins; otherwise
    # default to Secure when the public URL is https:// or when running on Render.
    _public_url_env = (os.environ.get("PUBLIC_BASE_URL") or os.environ.get("NTE_PUBLIC_BASE_URL") or "").strip().lower()
    _secure_cookie_default = _public_url_env.startswith("https://") or os.environ.get("RENDER") == "true"

    app.config.update(
        MAX_CONTENT_LENGTH=MAX_UPLOAD_BYTES,
        TESTING=testing,
        SEND_FILE_MAX_AGE_DEFAULT=3600,
        SECRET_KEY=secret_key,
        SESSION_COOKIE_HTTPONLY=True,
        SESSION_COOKIE_SAMESITE="Lax",
        SESSION_COOKIE_SECURE=_env_bool("SESSION_COOKIE_SECURE", _secure_cookie_default),
        PERMANENT_SESSION_LIFETIME=timedelta(hours=max(1, _env_int("NTE_SESSION_HOURS", 12))),
        CSRF_ENABLED=True,
    )
    app.json.ensure_ascii = False  # keep typographic quotes and math symbols readable
    app.json.sort_keys = False

    if os.environ.get("RENDER") == "true" and not (os.environ.get("NTE_DATA_DIR") or "").strip():
        app.logger.warning(
            "Running on Render without NTE_DATA_DIR: the local study cache under data/ is "
            "ephemeral and is cleared on restart/redeploy. Uploads mirrored to Supabase Storage "
            "and database rows are kept, but local indexes and generated quizzes are not restored "
            "automatically. Attach a persistent disk and set NTE_DATA_DIR to keep them."
        )

    # Base library: only used as the root data directory (per-user libraries live in
    # <data_dir>/users/<user_id>/) and never serves student content directly.
    base_lib = library or Library()
    app.extensions["library"] = base_lib
    active_backend = backend if backend is not None else SupabaseBackend()
    app.extensions["auth_backend"] = active_backend
    app.extensions["public_api_endpoints"] = PUBLIC_API_ENDPOINTS
    started_at = time.time()

    # ---- per-student libraries ------------------------------------------
    user_libs: dict[str, Library] = {}
    user_libs_lock = threading.Lock()

    def _library_for(user_id: str) -> Library:
        """Return the isolated Library for one student (created on first use)."""
        if not isinstance(user_id, str) or not USER_ID_RE.fullmatch(user_id):
            raise LibraryError("Invalid account identifier.")
        with user_libs_lock:
            user_lib = user_libs.get(user_id)
            if user_lib is None:
                user_lib = Library(
                    data_dir=base_lib.data_dir / "users" / user_id,
                    demo_dir=base_lib.demo_dir,
                )
                user_libs[user_id] = user_lib
            return user_lib

    app.extensions["library_for"] = _library_for

    # ---- session helpers ------------------------------------------------
    def _current_user() -> dict[str, Any] | None:
        user = session.get("user")
        if isinstance(user, dict) and user.get("id"):
            return user
        return None

    def _is_authenticated() -> bool:
        return _current_user() is not None

    def _current_user_id() -> str | None:
        user = _current_user()
        return user["id"] if user else None

    def _login_user(user: dict[str, Any]) -> None:
        """Start a fresh authenticated session (prevents session fixation)."""
        session.clear()
        session.permanent = True
        session["user"] = _public_user(user)
        session["csrf_token"] = secrets.token_urlsafe(32)

    def _backend_is_admin(user_id: str) -> bool:
        """Ask the server-side backend whether this account is an admin (never trust the session)."""
        checker = getattr(active_backend, "is_admin", None)
        if callable(checker):
            try:
                return bool(checker(user_id))
            except BackendError:
                return False
        try:
            profile = active_backend.get_profile(user_id)
        except BackendError:
            return False
        return bool(profile and profile.get("is_admin"))

    def _is_admin_user() -> bool:
        """Admins are verified against the database on every check (never trusted from the client)."""
        user = _current_user()
        if not user:
            return False
        is_admin = _backend_is_admin(user["id"])
        if bool(user.get("is_admin")) != is_admin:
            # Keep the display flag in the session in sync with the database.
            session["user"] = {**_public_user(user), "is_admin": is_admin}
        return is_admin

    def _ensure_csrf_token() -> str:
        token = session.get("csrf_token")
        if not token:
            token = secrets.token_urlsafe(32)
            session["csrf_token"] = token
        return token

    def _page_context(**extra: Any) -> dict[str, Any]:
        user = _current_user()
        ctx: dict[str, Any] = {
            "version": APP_VERSION,
            "current_user": _public_user(user) if user else None,
            "csrf_token": _ensure_csrf_token(),
            "is_admin": bool(user and user.get("is_admin")),
        }
        ctx.update(extra)
        return ctx

    # ---- public URLs used in Supabase emails ---------------------------
    def _public_base_url() -> str:
        """Canonical public base URL of this app (e.g. http://127.0.0.1:8765).

        Set PUBLIC_BASE_URL in .env (or in the Render Dashboard) so confirmation/reset
        links always point at the same host (and match the Supabase Redirect URLs
        allowlist), whichever hostname the student happened to use. On Render, when
        PUBLIC_BASE_URL is unset, RENDER_EXTERNAL_URL (the service's own https URL) is
        used; otherwise it falls back to the current request's host.
        """
        configured = (os.environ.get("PUBLIC_BASE_URL") or os.environ.get("NTE_PUBLIC_BASE_URL") or "").strip().rstrip("/")
        if not configured.startswith(("http://", "https://")):
            configured = (os.environ.get("RENDER_EXTERNAL_URL") or "").strip().rstrip("/")
        if configured.startswith(("http://", "https://")):
            return configured
        return request.url_root.rstrip("/")

    def _auth_callback_url() -> str:
        """Redirect target Supabase sends students to after verifying an email link."""
        return _public_base_url() + url_for("auth_confirm_page")

    # ---- authentication gate + CSRF + security headers ------------------
    def _auth_required_response():
        """Consistent JSON 401 for anonymous API calls (never an HTML login page)."""
        return _json_error("Authentication required. Please sign in.", 401, code="auth_required")

    @app.before_request
    def _api_auth_gate():
        """Every /api/ endpoint is private unless it is explicitly listed as public.

        Runs before CSRF validation so anonymous write attempts always get a clear JSON
        401 (not a confusing CSRF 403); authenticated writes still go through CSRF checks.
        """
        if not request.path.startswith("/api/"):
            return None
        endpoint = request.endpoint or ""
        if not endpoint:
            return None  # unknown route: let the normal JSON 404 handler answer
        if endpoint in PUBLIC_API_ENDPOINTS:
            return None
        if not _is_authenticated():
            return _auth_required_response()
        return None

    @app.before_request
    def _csrf_protect():
        if request.method in ("GET", "HEAD", "OPTIONS"):
            return None
        if not request.path.startswith("/api/"):
            return None
        if request.path == "/api/auth/logout":
            return None  # logging out is always safe and must never get stuck
        # 1) Reject cross-site browser requests (Origin / Fetch Metadata).
        origin = request.headers.get("Origin") or request.headers.get("Referer")
        if origin:
            try:
                netloc = urlparse(origin).netloc.lower()
            except Exception:
                netloc = ""
            if netloc != request.host.lower():
                return _json_error("Cross-site request blocked.", 403)
        sec_fetch_site = (request.headers.get("Sec-Fetch-Site") or "").lower()
        if sec_fetch_site and sec_fetch_site not in ("same-origin", "none"):
            return _json_error("Cross-site request blocked.", 403)
        # 2) Require the per-session CSRF token sent in the X-CSRF-Token header.
        if app.config.get("CSRF_ENABLED", True):
            sent = request.headers.get("X-CSRF-Token") or ""
            expected = session.get("csrf_token") or ""
            if not sent or not expected or not hmac.compare_digest(str(sent), str(expected)):
                return _json_error(
                    "Security check failed (missing or invalid CSRF token). Refresh the page and try again.",
                    403,
                    code="csrf",
                )
        return None

    @app.after_request
    def _headers(resp):
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        resp.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
        resp.headers.setdefault("Content-Security-Policy", CSP_POLICY)
        if request.is_secure:
            resp.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
        if request.path.startswith("/api/"):
            resp.headers["Cache-Control"] = "no-store"
        return resp

    # ---- auth decorators ------------------------------------------------
    def _require_auth(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not _is_authenticated():
                return _auth_required_response()
            return view(*args, **kwargs)

        return wrapped

    def _require_admin(view):
        @wraps(view)
        def wrapped(*args, **kwargs):
            if not _is_authenticated():
                return _auth_required_response()
            if not _is_admin_user():
                return _json_error("Admin access required.", 403)
            return view(*args, **kwargs)

        return wrapped

    # ================================================================== pages
    @app.get("/")
    def index():
        # The landing page is public, but deep links into a studio tab (for example
        # /?tab=practice or /?tab=progress) are student-only: send visitors to sign in
        # first and bring them back to that exact tab afterwards.
        tab = (request.args.get("tab") or "").strip().lower()
        if tab in STUDENT_STUDIO_TABS and not _is_authenticated():
            return redirect(url_for("auth_page", mode="login", next=f"/?tab={tab}"))
        return render_template("index.html", **_page_context())

    @app.get("/auth")
    def auth_page():
        if _is_authenticated():
            # Already signed in: honour a safe requested destination (e.g. from a
            # protected-tab redirect), otherwise go to the dashboard as before.
            return redirect(_safe_next(request.args.get("next")) or url_for("dashboard"))
        mode = (request.args.get("mode") or "register").strip().lower()
        if mode not in ("login", "register"):
            mode = "register"
        next_url = _safe_next(request.args.get("next")) or ""
        title = "Create your account" if mode == "register" else "Sign in"
        return render_template("auth.html", **_page_context(form_type=mode, mode=mode, next_url=next_url, title=title))

    @app.get("/auth/confirm")
    def auth_confirm_page():
        """Landing page for Supabase email links (signup confirmation and recovery).

        Supabase verifies the emailed token on its own domain and then redirects here with
        the one-time tokens in the URL *fragment* (after ``#``), so they never reach the
        server access log. The page's script validates the token with Flask and then sends
        the student to the sign-in page.
        """
        resp = make_response(render_template("auth_confirm.html", **_page_context(title="Confirm your email")))
        resp.headers["Cache-Control"] = "no-store"
        resp.headers["Referrer-Policy"] = "no-referrer"
        resp.headers["X-Robots-Tag"] = "noindex, nofollow"
        return resp

    @app.get("/favicon.ico")
    def favicon():
        icon = here / "static" / "favicon.svg"
        if icon.exists():
            return send_file(icon, mimetype="image/svg+xml")
        return ("", 404)

    # ================================================================== authentication API
    @app.route("/api/auth/register", methods=["POST"])
    def auth_register():
        """Register a student via Supabase Auth, then create their profile row."""
        payload = _json_payload()
        full_name = str(payload.get("full_name") or "").strip()
        email = str(payload.get("email") or "").strip().lower()
        phone = str(payload.get("phone") or "").strip()
        password = payload.get("password") if isinstance(payload.get("password"), str) else ""
        confirm_password = payload.get("confirm_password") if isinstance(payload.get("confirm_password"), str) else ""

        # ---- server-side validation (never rely on the browser) ----
        if len(full_name) < 2:
            return _json_error("Full name must be at least 2 characters.", 400, field="full_name")
        if len(full_name) > 120:
            return _json_error("Full name is too long (120 characters max).", 400, field="full_name")
        if not _valid_email(email):
            return _json_error("Enter a valid email address, like you@example.com.", 400, field="email")
        if not _valid_phone(phone):
            return _json_error("Enter a valid phone number (7–15 digits, optional + and spaces).", 400, field="phone")
        if len(password) < 8:
            return _json_error("Password must be at least 8 characters long.", 400, field="password")
        if len(password) > 128:
            return _json_error("Password is too long (128 characters max).", 400, field="password")
        if not confirm_password:
            return _json_error("Please confirm your password.", 400, field="confirm_password")
        if password != confirm_password:
            return _json_error("Passwords do not match.", 400, field="confirm_password")

        # NOTE: is_admin/role fields in the request are deliberately ignored. Only a
        # database administrator can grant admin rights (see db_migrations/002).
        # email_redirect_to = our /auth/confirm callback so the emailed link comes back
        # to this Flask app instead of Supabase's default Site URL.
        result = active_backend.sign_up(full_name, email, phone, password, redirect_to=_auth_callback_url())
        needs_confirmation = bool(result.get("needs_email_confirmation"))
        message = (
            "Account created! Check your email inbox (and spam folder), click the confirmation "
            "link, then sign in here."
            if needs_confirmation
            else "Account created! You can sign in now."
        )
        return (
            jsonify(
                {
                    "ok": True,
                    "user": {"id": result["id"], "email": result["email"], "full_name": result["full_name"]},
                    "needs_email_confirmation": needs_confirmation,
                    "message": message,
                }
            ),
            201,
        )

    @app.route("/api/auth/login", methods=["POST"])
    def auth_login():
        payload = _json_payload()
        email = str(payload.get("email") or "").strip().lower()
        password = payload.get("password") if isinstance(payload.get("password"), str) else ""
        if not _valid_email(email):
            return _json_error("Enter a valid email address.", 400, field="email")
        if not password:
            return _json_error("Enter your password.", 400, field="password")

        user = active_backend.sign_in(email, password)
        _login_user(user)
        redirect_to = _safe_next(payload.get("next")) or _safe_next(request.args.get("next")) or "/dashboard"
        return jsonify(
            {
                "ok": True,
                "user": _public_user(user),
                "redirect": redirect_to,
                "csrf_token": session.get("csrf_token"),
            }
        )

    @app.route("/api/auth/logout", methods=["POST"])
    def auth_logout():
        session.clear()
        return jsonify({"ok": True, "redirect": "/"})

    @app.get("/api/auth/me")
    def auth_me():
        user = _current_user()
        if not user:
            return _json_error("Not authenticated.", 401)
        fresh = dict(user)
        try:
            profile = active_backend.get_profile(user["id"])
        except BackendError:
            profile = None
        if profile:
            fresh["full_name"] = profile.get("full_name") or fresh.get("full_name", "")
            fresh["email"] = profile.get("email") or fresh.get("email", "")
        fresh["is_admin"] = _backend_is_admin(user["id"])
        if _public_user(fresh) != _public_user(user):
            session["user"] = _public_user(fresh)
        return jsonify({"ok": True, "user": _public_user(fresh), "csrf_token": _ensure_csrf_token()})

    @app.post("/api/auth/confirm")
    def auth_confirm():
        """Validate the one-time token from a Supabase email link and confirm the address.

        The token arrives in the POST body (never in a query string that could be logged).
        We ask Supabase Auth to verify it, do not create a login session here, and tell the
        browser to continue to the sign-in page.
        """
        payload = _json_payload()
        access_token = payload.get("access_token") if isinstance(payload.get("access_token"), str) else ""
        token_hash = payload.get("token_hash") if isinstance(payload.get("token_hash"), str) else ""
        otp_type = payload.get("type") if isinstance(payload.get("type"), str) else "signup"
        access_token = access_token.strip()
        token_hash = token_hash.strip()
        if not access_token and not token_hash:
            return _json_error(
                "This confirmation link is incomplete. Open the newest link from your email, or request a new one.",
                400,
                code="invalid_confirmation_token",
            )
        if access_token:
            result = active_backend.confirm_email_token(access_token)
        else:
            result = active_backend.confirm_email_otp(token_hash, otp_type)
        return jsonify(
            {
                "ok": True,
                "message": "Email confirmed! You can sign in now.",
                "email": result.get("email", ""),
                "redirect": url_for("auth_page", mode="login", confirmed=1),
            }
        )

    @app.post("/api/auth/resend-confirmation")
    def auth_resend_confirmation():
        payload = _json_payload()
        email = str(payload.get("email") or "").strip().lower()
        if not _valid_email(email):
            return _json_error("Enter a valid email address.", 400, field="email")
        active_backend.resend_confirmation(email, _auth_callback_url())
        return jsonify(
            {
                "ok": True,
                "message": "If an account with that email is waiting for confirmation, a new confirmation email is on its way. Check your inbox and spam folder.",
            }
        )

    @app.post("/api/auth/recovery")
    def auth_recovery():
        payload = _json_payload()
        email = str(payload.get("email") or "").strip().lower()
        if not _valid_email(email):
            return _json_error("Enter a valid email address.", 400, field="email")
        # Recovery links also land on /auth/confirm (single allowlisted Redirect URL); the
        # confirm page forwards recovery tokens to /auth, where the reset form lives.
        redirect_to = _auth_callback_url()
        active_backend.request_password_reset(email, redirect_to)
        return jsonify(
            {
                "ok": True,
                "message": "If an account exists for that email, a password reset link is on its way. Check your inbox.",
            }
        )

    @app.post("/api/auth/reset-password")
    def auth_reset_password():
        """Complete a password-reset link (the one-time token arrives from the email link)."""
        payload = _json_payload()
        access_token = str(payload.get("access_token") or "").strip()
        password = payload.get("password") if isinstance(payload.get("password"), str) else ""
        confirm_password = payload.get("confirm_password") if isinstance(payload.get("confirm_password"), str) else ""
        if not access_token:
            return _json_error("This password reset link is incomplete. Request a new one.", 400)
        if len(password) < 8:
            return _json_error("Password must be at least 8 characters long.", 400, field="password")
        if len(password) > 128:
            return _json_error("Password is too long (128 characters max).", 400, field="password")
        if password != confirm_password:
            return _json_error("Passwords do not match.", 400, field="confirm_password")
        result = active_backend.reset_password_with_token(access_token, password)
        session.clear()
        return jsonify(
            {
                "ok": True,
                "message": "Your password has been updated. Sign in with your new password.",
                "email": result.get("email", ""),
            }
        )

    # ================================================================== dashboard
    def _dashboard_data(user_id: str) -> dict[str, Any]:
        profile = active_backend.get_profile(user_id)
        docs = active_backend.list_documents(user_id)
        quizzes = active_backend.list_quizzes(user_id)
        results = active_backend.list_exam_results(user_id)
        return {"profile": profile or {}, "documents": docs, "quizzes": quizzes, "results": results}

    @app.get("/dashboard")
    def dashboard():
        user = _current_user()
        if not user:
            return redirect(url_for("auth_page", mode="login", next="/dashboard"))
        data_error = None
        try:
            data = _dashboard_data(user["id"])
        except BackendError:
            app.logger.exception("Could not load dashboard data for %s", user["id"])
            data = {"profile": {}, "documents": [], "quizzes": [], "results": []}
            data_error = "We could not load your saved data right now. Please refresh this page in a moment."
        profile = data["profile"]
        full = {
            **_public_user(user),
            "full_name": profile.get("full_name") or user.get("full_name") or (user.get("email") or "").split("@")[0],
            "email": profile.get("email") or user.get("email") or "",
            "is_admin": _backend_is_admin(user["id"]),
        }
        if _public_user(full) != _public_user(user):
            session["user"] = _public_user(full)
        return render_template(
            "dashboard.html",
            **_page_context(
                user=full,
                documents=data["documents"],
                quizzes=data["quizzes"],
                results=data["results"],
                progress=_progress_summary(data["results"], data["documents"], data["quizzes"]),
                data_error=data_error,
                title="Dashboard",
            ),
        )

    @app.get("/api/dashboard")
    @_require_auth
    def api_dashboard():
        user_id = _current_user_id()
        user = _current_user() or {}
        data = _dashboard_data(user_id)
        profile = data["profile"]
        full = {
            **_public_user(user),
            "full_name": profile.get("full_name") or user.get("full_name") or (user.get("email") or "").split("@")[0],
            "email": profile.get("email") or user.get("email") or "",
            "is_admin": _backend_is_admin(user["id"]),
        }
        return jsonify(
            {
                "ok": True,
                "user": full,
                "documents": data["documents"],
                "quizzes": data["quizzes"],
                "results": data["results"],
                "progress": _progress_summary(data["results"], data["documents"], data["quizzes"]),
            }
        )

    # ================================================================== admin
    @app.get("/admin")
    def admin_page():
        user = _current_user()
        if not user:
            return redirect(url_for("auth_page", mode="login", next="/admin"))
        if not _is_admin_user():
            return (
                "<!doctype html><html lang='en'><head><meta charset='utf-8'>"
                "<meta name='viewport' content='width=device-width, initial-scale=1'>"
                "<title>Access denied — Notes-to-Exam</title></head><body>"
                "<main style='max-width:560px;margin:12vh auto;padding:24px;font-family:system-ui,sans-serif'>"
                "<h1>Admin access required</h1><p>This area is only for administrators.</p>"
                "<p><a href='/dashboard'>Go to your dashboard</a></p></main></body></html>",
                403,
            )
        data = active_backend.admin_overview()
        student_names = {
            s.get("id"): (s.get("full_name") or s.get("email") or "Student")
            for s in data.get("students", [])
        }
        return render_template(
            "admin.html",
            **_page_context(admin=data, student_names=student_names, title="Admin"),
        )

    @app.get("/api/admin/overview")
    @_require_admin
    def api_admin_overview():
        data = active_backend.admin_overview()
        return jsonify({"ok": True, **data})

    @app.get("/api/admin/students")
    @_require_admin
    def api_admin_students():
        data = active_backend.admin_overview()
        return jsonify({"ok": True, "students": data["students"], "totals": data["totals"]})

    @app.get("/api/admin/students/<user_id>")
    @_require_admin
    def api_admin_student_detail(user_id: str):
        if not USER_ID_RE.fullmatch(user_id or ""):
            return _json_error("Student not found.", 404)
        detail = active_backend.admin_student_detail(user_id)
        return jsonify({"ok": True, **detail})

    @app.delete("/api/admin/students/<user_id>")
    @_require_admin
    def api_admin_delete_student(user_id: str):
        if not USER_ID_RE.fullmatch(user_id or ""):
            return _json_error("Student not found.", 404)
        if user_id == _current_user_id():
            return _json_error("You cannot delete your own admin account.", 400)
        active_backend.admin_delete_student(user_id)
        # Remove this student's private local library cache as well.
        with user_libs_lock:
            user_libs.pop(user_id, None)
        target = (base_lib.data_dir / "users").resolve() / user_id
        users_root = (base_lib.data_dir / "users").resolve()
        try:
            if target.parent == users_root and target.is_dir():
                shutil.rmtree(target, ignore_errors=True)
        except Exception:
            app.logger.warning("Could not remove local library for deleted user %s", user_id)
        return jsonify({"ok": True, "deleted": user_id})

    # ================================================================== study studio API (private)
    @app.get("/api/health")
    def health():
        payload: dict[str, Any] = {
            "ok": True,
            "version": APP_VERSION,
            "uptime_s": round(time.time() - started_at, 1),
            "auth_configured": bool(getattr(active_backend, "configured", True)),
            "docs": 0,
            "chunks": 0,
        }
        user = _current_user()
        if user:
            try:
                user_lib = _library_for(user["id"])
                payload["docs"] = len(user_lib.docs)
                payload["chunks"] = user_lib.index.n_chunks
            except Exception:
                pass
        return jsonify(payload)

    @app.get("/api/overview")
    @_require_auth
    def api_overview():
        user_lib = _library_for(_current_user_id())
        with user_lib.lock:
            data = user_lib.overview()
        data["version"] = APP_VERSION
        return jsonify(data)

    @app.post("/api/ask")
    @_require_auth
    def api_ask():
        payload = _json_payload()
        question = str(payload.get("question") or "").strip()
        if len(question) < 2:
            return _json_error("Type a question first.", 400)
        if len(question) > 600:
            question = question[:600]

        user_lib = _library_for(_current_user_id())
        raw_doc_ids = payload.get("doc_ids")
        if isinstance(raw_doc_ids, str):
            raw_doc_ids = [raw_doc_ids]
        doc_ids = [x for x in raw_doc_ids if isinstance(x, str)] if isinstance(raw_doc_ids, list) else None
        topics = payload.get("topics") if isinstance(payload.get("topics"), list) else None
        # The student's library contains ONLY their own documents, so any other ids
        # are simply "no longer in your library" and can never be used as evidence.
        with user_lib.lock:
            answer = user_lib.ask(question, doc_ids=doc_ids, topics=topics)
        return jsonify(answer)

    # ---- source lens / downloads (own documents only) ----
    def _own_doc(user_lib: Library, doc_id: str) -> dict[str, Any] | None:
        with user_lib.lock:
            return next((d for d in user_lib.docs if d["id"] == doc_id), None)

    @app.get("/api/documents/<doc_id>/pages/<int:page_no>")
    @_require_auth
    def document_page(doc_id: str, page_no: int):
        user_lib = _library_for(_current_user_id())
        if not _own_doc(user_lib, doc_id):
            return _json_error("Document not found in your library.", 404)

        quotes: list[str] = []
        if request.args.get("quote"):
            quotes.append(request.args["quote"])
        quotes.extend(request.args.getlist("quotes"))
        raw_quotes = request.args.get("quotes_json")
        if raw_quotes:
            try:
                parsed = json.loads(raw_quotes)
                if isinstance(parsed, list):
                    quotes.extend(str(q) for q in parsed if isinstance(q, str))
            except Exception:
                pass
        try:
            with user_lib.lock:
                view = user_lib.page_view(doc_id, page_no, quotes=quotes)
        except LibraryError as exc:
            return _json_error(str(exc), 404)
        return jsonify(view)

    @app.get("/api/documents/<doc_id>/pages/<int:page_no>/image")
    @_require_auth
    def document_page_image(doc_id: str, page_no: int):
        user_lib = _library_for(_current_user_id())
        if not _own_doc(user_lib, doc_id):
            return _json_error("Document not found in your library.", 404)
        try:
            with user_lib.lock:
                path = user_lib.page_image(doc_id, page_no)
        except LibraryError as exc:
            return _json_error(str(exc), 404)
        resp = send_file(path, mimetype="image/png", max_age=3600)
        resp.headers["Cache-Control"] = "private, max-age=3600"
        return resp

    @app.get("/api/documents/<doc_id>/file")
    @_require_auth
    def document_file(doc_id: str):
        user_id = _current_user_id()
        user_lib = _library_for(user_id)
        doc = _own_doc(user_lib, doc_id)
        if not doc:
            return _json_error("Document not found in your library.", 404)
        row = None
        if not doc.get("is_demo"):
            # Ownership row in PostgreSQL is required for every uploaded/pasted source.
            row = active_backend.get_document(user_id, doc_id)
            if row is None:
                return _json_error("Document not found in your library.", 404)
        path = user_lib.files_dir / f"{doc_id}.{doc['ext']}"
        if not path.exists() and row and row.get("file_path"):
            data_bytes = active_backend.download_file(row["file_path"])
            if data_bytes:
                path.write_bytes(data_bytes)
        if not path.exists():
            return _json_error("Source file is missing.", 404)
        download = request.args.get("download") == "1"
        mimetype = "application/pdf" if doc["ext"] == "pdf" else "text/plain; charset=utf-8"
        resp = send_file(path, mimetype=mimetype, as_attachment=download, download_name=doc["filename"])
        resp.headers["Cache-Control"] = "private, max-age=600"
        return resp

    # ---- library writes (recorded under the signed-in student) ----
    def _mirror_to_storage(user_id: str, user_lib: Library, doc: dict[str, Any]) -> str | None:
        local_file = user_lib.files_dir / f"{doc['id']}.{doc['ext']}"
        if not local_file.exists():
            return None
        content_type = "application/pdf" if doc["ext"] == "pdf" else "text/plain; charset=utf-8"
        return active_backend.upload_file(user_id, doc["id"], doc["ext"], local_file.read_bytes(), content_type)

    @app.post("/api/upload")
    @_require_auth
    def upload():
        user_id = _current_user_id()
        user_lib = _library_for(user_id)
        files = request.files.getlist("files") or ([request.files["file"]] if "file" in request.files else [])
        files = [f for f in files if f and f.filename]
        if not files:
            return _json_error("Choose a PDF or notes file to upload.", 400)
        if len(files) > 8:
            return _json_error("Upload up to 8 files at a time.", 400)
        title_hint = (request.form.get("title") or "").strip() or None
        added: list[dict[str, Any]] = []
        errors: list[dict[str, str]] = []
        backend_failed = False

        for storage in files:
            original = storage.filename or "upload"
            safe = secure_filename(original) or "upload"
            ext = Path(safe).suffix.lower()
            if ext not in ALLOWED_UPLOAD_EXT:
                errors.append({"file": original, "error": "Unsupported file type. Upload a PDF, .txt or .md file."})
                continue
            tmp_dir = Path(tempfile.mkdtemp(prefix="nte_upload_"))
            tmp_path = tmp_dir / safe
            doc: dict[str, Any] | None = None
            file_path: str | None = None
            try:
                storage.save(str(tmp_path))
                if tmp_path.stat().st_size == 0:
                    errors.append({"file": original, "error": "That file is empty."})
                    continue
                if tmp_path.stat().st_size > MAX_UPLOAD_BYTES:
                    errors.append({"file": original, "error": "That file is larger than 40 MB."})
                    continue
                with user_lib.lock:
                    if ext == ".pdf":
                        doc = user_lib.add_pdf(tmp_path, original, title=title_hint if len(files) == 1 else None)
                    else:
                        text = _read_text_file(tmp_path)
                        if text is None:
                            errors.append({"file": original, "error": "Could not read that notes file as UTF-8 text."})
                            continue
                        doc = user_lib.add_notes(
                            text,
                            title=(title_hint or Path(original).stem.replace("_", " ").replace("-", " ").strip().title())
                            if len(files) == 1
                            else None,
                        )
                        doc["filename"] = original
                        user_lib._save_library()

                file_path = _mirror_to_storage(user_id, user_lib, doc)
                active_backend.create_document(user_id, doc["id"], doc["title"], doc["kind"], file_path)
                added.append(_public_doc(doc))
            except BackendError as exc:
                backend_failed = True
                if doc is not None:
                    try:
                        with user_lib.lock:
                            user_lib.delete_document(doc["id"])
                    except Exception:
                        pass
                    if file_path:
                        active_backend.delete_file(file_path)
                errors.append({"file": original, "error": exc.message})
            except LibraryError as exc:
                errors.append({"file": original, "error": str(exc)})
            except Exception as exc:  # pragma: no cover - defensive
                app.logger.exception("upload failed for %s", original)
                errors.append({"file": original, "error": f"Could not process this file ({type(exc).__name__})."})
            finally:
                try:
                    if tmp_path.exists():
                        tmp_path.unlink()
                    tmp_dir.rmdir()
                except Exception:
                    pass

        if added:
            with user_lib.lock:
                overview_data = user_lib.overview()
            return jsonify({"added": added, "errors": errors, "overview": overview_data}), 201 if not errors else 200
        status = 503 if backend_failed else 400
        return _json_error(errors[0]["error"] if errors else "Upload failed.", status, errors=errors)

    @app.post("/api/notes")
    @_require_auth
    def add_notes():
        payload = _json_payload()
        text = str(payload.get("text") or "").strip()
        title = str(payload.get("title") or "").strip() or None
        if len(text) < 20:
            return _json_error("Add a little more text — notes need at least a couple of sentences.", 400)
        if len(title or "") > 120:
            return _json_error("Keep the title under 120 characters.", 400)
        user_id = _current_user_id()
        user_lib = _library_for(user_id)
        doc: dict[str, Any] | None = None
        file_path: str | None = None
        try:
            with user_lib.lock:
                doc = user_lib.add_notes(text, title=title)
            file_path = _mirror_to_storage(user_id, user_lib, doc)
            active_backend.create_document(user_id, doc["id"], doc["title"], doc["kind"], file_path)
        except LibraryError as exc:
            return _json_error(str(exc), 400)
        except BackendError:
            if doc is not None:
                try:
                    with user_lib.lock:
                        user_lib.delete_document(doc["id"])
                except Exception:
                    pass
                if file_path:
                    active_backend.delete_file(file_path)
            raise
        with user_lib.lock:
            overview_data = user_lib.overview()
        return jsonify({"added": [_public_doc(doc)], "overview": overview_data}), 201

    @app.delete("/api/documents/<doc_id>")
    @_require_auth
    def delete_document(doc_id: str):
        user_id = _current_user_id()
        user_lib = _library_for(user_id)
        doc = _own_doc(user_lib, doc_id)
        if not doc:
            return _json_error("Document not found in your library.", 404)
        row = None
        if not doc.get("is_demo"):
            row = active_backend.get_document(user_id, doc_id)
            if row is None:
                return _json_error("Document not found in your library.", 404)
        with user_lib.lock:
            ok = user_lib.delete_document(doc_id)
            if not ok:
                return _json_error("Document not found.", 404)
            data = user_lib.overview()
        if not doc.get("is_demo"):
            try:
                active_backend.delete_document(user_id, doc_id)
            except BackendError:
                app.logger.warning("Could not delete ownership row for doc %s", doc_id)
            if row and row.get("file_path"):
                active_backend.delete_file(row["file_path"])
        return jsonify({"deleted": doc_id, "overview": data})

    @app.post("/api/demo/restore")
    @_require_auth
    def restore_demo():
        """Explicit opt-in: load the bundled demo pack into this student's library."""
        user_lib = _library_for(_current_user_id())
        with user_lib.lock:
            added = user_lib.restore_demo()
            data = user_lib.overview()
        return jsonify({"added": [_public_doc(d) for d in added], "overview": data})

    @app.delete("/api/demo")
    @_require_auth
    def remove_demo():
        """Remove the demo pack from this student's shelf; their own sources are untouched."""
        user_lib = _library_for(_current_user_id())
        with user_lib.lock:
            removed = user_lib.remove_demo()
            data = user_lib.overview()
        return jsonify({"removed": removed, "overview": data})

    # ---- quizzes (generated from, and visible to, the signed-in student only) ----
    @app.post("/api/quizzes")
    @_require_auth
    def create_quiz():
        payload = request.get_json(silent=True)
        if not isinstance(payload, dict):
            return _json_error("Invalid request body.", 400)
        user_id = _current_user_id()
        user_lib = _library_for(user_id)
        try:
            with user_lib.lock:
                quiz = user_lib.generate_quiz(payload)
        except LibraryError as exc:
            return _json_error(str(exc), 400)
        quiz_id = quiz.get("id")
        try:
            active_backend.create_quiz(user_id, quiz_id, quiz.get("title", ""), quiz.get("mode", "mock"))
        except BackendError:
            try:
                (user_lib.quizzes_dir / f"{quiz_id}.json").unlink(missing_ok=True)
            except Exception:
                pass
            raise
        return jsonify(user_lib.quiz_public(quiz)), 201

    @app.get("/api/quizzes/<quiz_id>")
    @_require_auth
    def get_quiz(quiz_id: str):
        user_id = _current_user_id()
        if not active_backend.get_quiz(user_id, quiz_id):
            return _json_error("Quiz not found or access denied.", 404)
        user_lib = _library_for(user_id)
        with user_lib.lock:
            quiz = user_lib.get_quiz(quiz_id)
        if not quiz:
            return _json_error("Quiz not found. It may have expired — generate a fresh one.", 404)
        return jsonify(user_lib.quiz_public(quiz))

    @app.post("/api/quizzes/<quiz_id>/check")
    @_require_auth
    def check_answer(quiz_id: str):
        payload = _json_payload()
        qid = str(payload.get("question_id") or "")
        if not qid:
            return _json_error("Missing question id.", 400)
        user_id = _current_user_id()
        if not active_backend.get_quiz(user_id, quiz_id):
            return _json_error("Quiz not found or access denied.", 404)
        user_lib = _library_for(user_id)
        with user_lib.lock:
            result = user_lib.check_answer(quiz_id, qid, payload.get("answer"))
        if result is None:
            return _json_error("Question not found in that quiz.", 404)
        return jsonify(result)

    @app.post("/api/quizzes/<quiz_id>/grade")
    @_require_auth
    def grade(quiz_id: str):
        payload = _json_payload()
        answers = payload.get("answers")
        if not isinstance(answers, dict):
            return _json_error("Send answers as an object of question id to answer.", 400)
        user_id = _current_user_id()
        if not active_backend.get_quiz(user_id, quiz_id):
            return _json_error("Quiz not found or access denied.", 404)
        user_lib = _library_for(user_id)
        with user_lib.lock:
            result = user_lib.grade_quiz(quiz_id, answers)
        if result is None:
            return _json_error("Quiz not found. It may have expired — generate a fresh one.", 404)
        # Persist the attempt so it appears on this student's dashboard and feeds progress.
        try:
            active_backend.add_exam_result(user_id, quiz_id, result)
            active_backend.update_quiz_score(user_id, quiz_id, int(round(float(result.get("percent") or 0))), str(result.get("grade") or ""))
        except BackendError:
            app.logger.exception("Could not save exam result for quiz %s", quiz_id)
        return jsonify(result)

    @app.get("/api/sample-attempt")
    @_require_auth
    def sample_attempt():
        user_lib = _library_for(_current_user_id())
        with user_lib.lock:
            result = user_lib.sample_attempt()
        if not result:
            return _json_error("No sources are indexed yet, so a sample attempt cannot be built.", 404)
        result["is_sample"] = True
        return jsonify(result)

    # ================================================================== error handling
    @app.errorhandler(BackendError)
    def handle_backend_error(exc: BackendError):
        if request.path.startswith("/api/"):
            extra = {"code": exc.code} if exc.code else {}
            return _json_error(exc.message, exc.status, **extra)
        return (f"<!doctype html><title>Notes-to-Exam</title><p>{exc.message}</p>", exc.status)

    @app.errorhandler(RequestEntityTooLarge)
    def too_large(_exc):
        return _json_error("That upload is too large. The limit is 40 MB.", 413)

    @app.errorhandler(404)
    def not_found(_exc):
        if request.path.startswith("/api/"):
            return _json_error("Not found.", 404)
        return render_template("index.html", **_page_context()), 404

    @app.errorhandler(Exception)
    def unhandled(exc):
        if isinstance(exc, HTTPException):
            if request.path.startswith("/api/"):
                return _json_error(exc.description or exc.name, exc.code or 500)
            return exc
        app.logger.exception("unhandled error on %s", request.path)
        if request.path.startswith("/api/"):
            return _json_error("Something went wrong on the server. Please try again.", 500)
        return ("Internal server error", 500)

    return app


# Module-level app so `python app.py` and WSGI servers (waitress/gunicorn) get the same instance.
app = create_app() if os.environ.get("NTE_FACTORY_ONLY") != "1" else None


def _default_host() -> str:
    """Local runs bind to 127.0.0.1; a host that sets PORT (Render) gets 0.0.0.0."""
    explicit = (os.environ.get("NTE_HOST") or "").strip()
    if explicit:
        return explicit
    return "0.0.0.0" if (os.environ.get("PORT") or "").strip() else "127.0.0.1"


def _default_port() -> int:
    """NTE_PORT wins locally; Render's PORT is used when NTE_PORT is not set."""
    raw = (os.environ.get("NTE_PORT") or os.environ.get("PORT") or "8765").strip()
    try:
        return int(raw)
    except ValueError:
        return 8765


def main() -> None:
    parser = argparse.ArgumentParser(description="Run Notes-to-Exam")
    parser.add_argument("--host", default=_default_host())
    parser.add_argument("--port", type=int, default=_default_port())
    parser.add_argument("--dev", action="store_true", help="use Flask's development server (no auto-reload)")
    args = parser.parse_args()
    # Always serve the same module-level Flask instance that owns every registered route.
    application = app or create_app()
    print(f"Notes-to-Exam running at http://{args.host}:{args.port}", flush=True)
    if args.dev:
        application.run(host=args.host, port=args.port, debug=True, use_reloader=False)
        return
    try:
        from waitress import serve
    except Exception:
        application.run(host=args.host, port=args.port, threaded=True, use_reloader=False)
        return
    serve(application, host=args.host, port=args.port, threads=8, max_request_body_size=MAX_UPLOAD_BYTES + 1024 * 1024)


if __name__ == "__main__":
    main()
