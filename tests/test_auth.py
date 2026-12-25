"""Authentication, session, CSRF, admin and per-student isolation tests."""
from __future__ import annotations

import io
import os
import re
import unittest
from unittest import mock
from urllib.parse import parse_qs, urlparse

from app import create_app
from backend import BackendError, SupabaseBackend, _is_rate_limit_error
from engine.library import Library
from tests.helpers import DEMO_DIR, ROOT, FakeBackend, cleanup, login_as, temp_data_dir

CSRF_META_RE = re.compile(r'<meta name="csrf-token" content="([^"]+)">')

STUDY_NOTES = (
    "# Photosynthesis\n\n"
    "## Light reactions\n\n"
    "The light reactions take place in the thylakoid membranes of the chloroplast. "
    "Chlorophyll absorbs light energy and uses it to split water molecules, releasing oxygen. "
    "The electron transport chain pumps protons into the thylakoid lumen and produces ATP and NADPH.\n\n"
    "## Calvin cycle\n\n"
    "The Calvin cycle occurs in the stroma and uses ATP and NADPH to fix carbon dioxide into sugar. "
    "RuBisCO catalyses the first step by attaching carbon dioxide to ribulose bisphosphate. "
    "Each turn of the Calvin cycle produces three-carbon sugars that can be assembled into glucose.\n\n"
    "## Limiting factors\n\n"
    "The rate of photosynthesis is limited by light intensity, carbon dioxide concentration and temperature. "
    "When light intensity rises, the rate increases until another factor becomes limiting. "
    "Enzymes such as RuBisCO work best near their optimum temperature and lose activity when overheated.\n"
)


def make_app(testcase, prefix="nte_auth_"):
    data_dir = temp_data_dir(prefix)
    testcase.addCleanup(cleanup, data_dir)
    backend = FakeBackend()
    lib = Library(data_dir=data_dir, demo_dir=DEMO_DIR)
    app = create_app(library=lib, testing=True, backend=backend)
    app.config["SERVER_NAME"] = "localhost"
    return app, backend, lib


def get_csrf(client, path="/auth"):
    resp = client.get(path)
    assert resp.status_code == 200, resp.get_data(as_text=True)[:300]
    match = CSRF_META_RE.search(resp.get_data(as_text=True))
    assert match, "csrf meta tag missing"
    return match.group(1)


def post_json(client, path, payload, csrf=None, **headers):
    hdrs = dict(headers)
    if csrf:
        hdrs["X-CSRF-Token"] = csrf
    return client.post(path, json=payload, headers=hdrs)


class AuthPageTests(unittest.TestCase):
    def setUp(self):
        self.app, self.backend, self.lib = make_app(self)
        self.client = self.app.test_client()

    # ------------------------------------------------------------------ pages
    def test_homepage_stays_public_with_login_link(self):
        r = self.client.get("/")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn('id="heroCanvas"', html)
        self.assertIn('id="authLoginBtn"', html)
        self.assertIn('href="/auth?mode=login"', html)
        self.assertIn('name="csrf-token"', html)

    def test_auth_page_renders_real_registration_form(self):
        r = self.client.get("/auth")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("<title>Notes-to-Exam — Create your account</title>", html)
        self.assertIn('<form id="registerForm"', html)
        for marker in ('name="full_name"', 'name="email"', 'name="phone"', 'name="password"',
                       'name="confirm_password"', 'id="registerSubmit"', 'autocomplete="new-password"'):
            self.assertIn(marker, html)
        self.assertIn('href="/auth?mode=login"', html)
        self.assertIn('name="csrf-token"', html)
        # the main element must contain the form, not be an empty shell
        main_match = re.search(r"<main[^>]*>(.*?)</main>", html, re.S)
        self.assertTrue(main_match and "<form" in main_match.group(1))

    def test_auth_page_login_mode_renders_login_form(self):
        r = self.client.get("/auth?mode=login")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        self.assertIn("Notes-to-Exam — Sign in", html)
        self.assertIn('<form id="loginForm"', html)
        self.assertNotIn('<form id="registerForm"', html)
        self.assertIn('id="forgotPassword"', html)
        self.assertIn('href="/auth?mode=register"', html)
        self.assertIn('id="recoveryForm"', html)

    def test_dashboard_and_admin_redirect_anonymous_visitors(self):
        r = self.client.get("/dashboard")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/auth?mode=login", r.headers["Location"])
        self.assertRegex(r.headers["Location"], r"next=(/|%2F)dashboard")
        r = self.client.get("/admin")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/auth?mode=login", r.headers["Location"])
        self.assertRegex(r.headers["Location"], r"next=(/|%2F)admin")

    def test_anonymous_api_calls_are_rejected_json_401(self):
        for method, path in (
            ("get", "/api/overview"),
            ("get", "/api/auth/me"),
            ("get", "/api/dashboard"),
            ("get", "/api/admin/overview"),
            ("post", "/api/ask"),
            ("post", "/api/quizzes"),
            ("get", "/api/sample-attempt"),
        ):
            if method == "get":
                r = self.client.get(path)
            else:
                r = self.client.open(path, method="POST", json={})
            self.assertEqual(r.status_code, 401, path)
            self.assertTrue(r.is_json, path)
            self.assertTrue(r.get_json().get("error"), path)

        h = self.client.get("/api/health")
        self.assertEqual(h.status_code, 200)
        self.assertTrue(h.get_json()["auth_configured"])
        self.assertEqual(h.get_json()["docs"], 0)

    # ------------------------------------------------------------------ CSRF
    def test_csrf_token_is_required_for_writes(self):
        self.client.get("/auth")
        r = self.client.post("/api/auth/register", json={"full_name": "No Token", "email": "n@example.com"})
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.get_json().get("code"), "csrf")

        token = get_csrf(self.client)
        r = post_json(self.client, "/api/auth/register", {"full_name": "X"}, csrf="wrong-token")
        self.assertEqual(r.status_code, 403)

        r = post_json(self.client, "/api/auth/register", {
            "full_name": "Cross Site", "email": "cross@example.com", "password": "Password123!",
            "confirm_password": "Password123!",
        }, csrf=token, Origin="http://evil.example")
        self.assertEqual(r.status_code, 403)
        self.assertIn("Cross-site", r.get_json()["error"])
        self.assertEqual(len(self.backend.users), 0)

    # ------------------------------------------------------------------ registration
    def _register(self, payload, token=None):
        token = token or get_csrf(self.client, "/auth")
        return post_json(self.client, "/api/auth/register", payload, csrf=token)

    def test_registration_validation_rules(self):
        good = {
            "full_name": "Ama Mensah", "email": "ama@example.com", "phone": "+233 20 123 4567",
            "password": "Password123!", "confirm_password": "Password123!",
        }
        bad_cases = [
            ({**good, "full_name": "A"}, "full_name"),
            ({**good, "email": "not-an-email"}, "email"),
            ({**good, "phone": "123"}, "phone"),
            ({**good, "password": "short", "confirm_password": "short"}, "password"),
            ({**good, "confirm_password": ""}, "confirm_password"),
            ({**good, "confirm_password": "Different123!"}, "confirm_password"),
        ]
        for payload, field in bad_cases:
            r = self._register(payload)
            self.assertEqual(r.status_code, 400, payload)
            self.assertEqual(r.get_json().get("field"), field)
            self.assertTrue(r.get_json()["error"])
        self.assertEqual(len(self.backend.users), 0)

    def test_registration_creates_profile_without_plaintext_password_or_admin(self):
        token = get_csrf(self.client, "/auth")
        r = post_json(self.client, "/api/auth/register", {
            "full_name": "  Ama Mensah  ", "email": "  Ama@Example.com ", "phone": "+233 20 123 4567",
            "password": "Password123!", "confirm_password": "Password123!",
            "is_admin": True, "role": "admin", "user_metadata": {"is_admin": True},
        }, csrf=token)
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        body = r.get_json()
        self.assertTrue(body["ok"])
        self.assertFalse(body["needs_email_confirmation"])
        uid = body["user"]["id"]
        self.assertEqual(body["user"]["email"], "ama@example.com")
        self.assertEqual(body["user"]["full_name"], "Ama Mensah")

        profile = self.backend.get_profile(uid)
        self.assertEqual(profile["email"], "ama@example.com")
        self.assertEqual(profile["full_name"], "Ama Mensah")
        self.assertFalse(profile["is_admin"])
        stored = self.backend.users[uid]
        self.assertNotIn("password", stored)
        self.assertNotEqual(stored["password_hash"], "Password123!")
        self.assertNotIn("Password123!", " ".join(str(v) for v in stored.values()))

        # registration does not log the visitor in automatically
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

        # duplicate email (different case/whitespace) is blocked
        token = get_csrf(self.client, "/auth")
        dup = post_json(self.client, "/api/auth/register", {
            "full_name": "Another Ama", "email": "AMA@example.com", "password": "Password123!",
            "confirm_password": "Password123!",
        }, csrf=token)
        self.assertEqual(dup.status_code, 409)
        self.assertIn("already exists", dup.get_json()["error"].lower())
        self.assertEqual(len(self.backend.users), 1)

    # ------------------------------------------------------------------ login / logout
    def test_login_me_dashboard_and_logout_flow(self):
        uid = self.backend.add_user("kofi@example.com", "Password123!", "Kofi Boateng")
        token = get_csrf(self.client, "/auth?mode=login")

        wrong = post_json(self.client, "/api/auth/login", {"email": "kofi@example.com", "password": "WrongPass1!"}, csrf=token)
        self.assertEqual(wrong.status_code, 401)
        self.assertIn("Incorrect email or password", wrong.get_json()["error"])

        unknown = post_json(self.client, "/api/auth/login", {"email": "nobody@example.com", "password": "Password123!"}, csrf=token)
        self.assertEqual(unknown.status_code, 401)
        self.assertEqual(unknown.get_json()["error"], wrong.get_json()["error"])

        ok = post_json(self.client, "/api/auth/login", {"email": " KOFI@example.com ", "password": "Password123!"}, csrf=token)
        self.assertEqual(ok.status_code, 200, ok.get_data(as_text=True))
        body = ok.get_json()
        self.assertEqual(body["redirect"], "/dashboard")
        self.assertEqual(body["user"]["id"], uid)
        self.assertFalse(body["user"]["is_admin"])
        session_csrf = body["csrf_token"]
        self.assertTrue(session_csrf)

        me = self.client.get("/api/auth/me")
        self.assertEqual(me.status_code, 200)
        self.assertEqual(me.get_json()["user"]["full_name"], "Kofi Boateng")
        self.assertEqual(me.get_json()["user"]["email"], "kofi@example.com")

        dash = self.client.get("/dashboard")
        self.assertEqual(dash.status_code, 200)
        html = dash.get_data(as_text=True)
        self.assertIn("Kofi Boateng", html)
        self.assertIn("My uploaded notes", html)
        self.assertIn("My generated quizzes", html)
        self.assertIn("My learning progress", html)
        self.assertNotIn("supabase.from", html)

        # already signed in -> /auth goes to dashboard
        r = self.client.get("/auth")
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r.headers["Location"].endswith("/dashboard"))

        api_dash = self.client.get("/api/dashboard")
        self.assertEqual(api_dash.status_code, 200)
        self.assertEqual(api_dash.get_json()["progress"]["documents"], 0)

        # logout requires the current session CSRF token (but never gets stuck)
        bad = self.client.post("/api/auth/logout", headers={"X-CSRF-Token": "stale"})
        self.assertEqual(bad.status_code, 200)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

        token = get_csrf(self.client, "/auth?mode=login")
        ok = post_json(self.client, "/api/auth/login", {"email": "kofi@example.com", "password": "Password123!"}, csrf=token)
        self.assertEqual(ok.status_code, 200)
        out = self.client.post("/api/auth/logout")
        self.assertEqual(out.status_code, 200)
        self.assertEqual(out.get_json()["redirect"], "/")
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)
        self.assertEqual(self.client.get("/api/overview").status_code, 401)
        self.assertEqual(self.client.get("/dashboard").status_code, 302)

    def test_login_honours_safe_next_only(self):
        self.backend.add_user("next@example.com", "Password123!")
        token = get_csrf(self.client, "/auth?mode=login")
        r = post_json(self.client, "/api/auth/login", {
            "email": "next@example.com", "password": "Password123!", "next": "//evil.example/phish",
        }, csrf=token)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.get_json()["redirect"], "/dashboard")

        self.client.post("/api/auth/logout")
        token = get_csrf(self.client, "/auth?mode=login")
        r = post_json(self.client, "/api/auth/login", {
            "email": "next@example.com", "password": "Password123!", "next": "/dashboard?tab=library",
        }, csrf=token)
        self.assertEqual(r.get_json()["redirect"], "/dashboard?tab=library")

    # ------------------------------------------------------------------ password recovery
    def test_password_recovery_and_reset_flow(self):
        uid = self.backend.add_user("reset@example.com", "OldPassword1!", "Reset Student")
        token = get_csrf(self.client, "/auth?mode=login")

        r = post_json(self.client, "/api/auth/recovery", {"email": "unknown@example.com"}, csrf=token)
        self.assertEqual(r.status_code, 200)
        self.assertIn("If an account exists", r.get_json()["message"])

        r = post_json(self.client, "/api/auth/recovery", {"email": "reset@example.com"}, csrf=token)
        self.assertEqual(r.status_code, 200)
        self.assertEqual(self.backend.last_reset[0], "reset@example.com")
        self.assertTrue(self.backend.last_reset[1].startswith("http://") and self.backend.last_reset[1].endswith("/auth/confirm"), self.backend.last_reset[1])

        bad = post_json(self.client, "/api/auth/reset-password", {
            "access_token": "not-a-token", "password": "NewPassword1!", "confirm_password": "NewPassword1!",
        }, csrf=token)
        self.assertEqual(bad.status_code, 400)

        self.backend.reset_tokens["valid-reset-token"] = uid
        mismatch = post_json(self.client, "/api/auth/reset-password", {
            "access_token": "valid-reset-token", "password": "NewPassword1!", "confirm_password": "Different1!",
        }, csrf=token)
        self.assertEqual(mismatch.status_code, 400)
        self.assertEqual(mismatch.get_json().get("field"), "confirm_password")

        done = post_json(self.client, "/api/auth/reset-password", {
            "access_token": "valid-reset-token", "password": "NewPassword1!", "confirm_password": "NewPassword1!",
        }, csrf=token)
        self.assertEqual(done.status_code, 200)

        token = get_csrf(self.client, "/auth?mode=login")
        old = post_json(self.client, "/api/auth/login", {"email": "reset@example.com", "password": "OldPassword1!"}, csrf=token)
        self.assertEqual(old.status_code, 401)
        new = post_json(self.client, "/api/auth/login", {"email": "reset@example.com", "password": "NewPassword1!"}, csrf=token)
        self.assertEqual(new.status_code, 200)

    def test_password_recovery_rate_limit_is_surfaced_not_hidden(self):
        self.backend.add_user("limited@example.com", "OldPassword1!", "Limited Student")
        token = get_csrf(self.client, "/auth?mode=login")
        self.backend.reset_rate_limited = True
        before = len(self.backend.reset_attempts)
        r = post_json(self.client, "/api/auth/recovery", {"email": "limited@example.com"}, csrf=token)
        self.assertEqual(r.status_code, 429)
        self.assertTrue(r.is_json)
        body = r.get_json()
        self.assertEqual(body.get("code"), "rate_limit")
        self.assertIn("Too many password reset emails", body.get("error", ""))
        self.assertIn("no new reset email was sent", body.get("message", ""))
        self.assertNotIn("on its way", body.get("message", "").lower())
        self.assertNotIn("ok", body)
        self.assertEqual(len(self.backend.reset_attempts) - before, 1)

        # Once Supabase accepts requests again the endpoint returns the generic success
        # message (still no account enumeration) and records exactly one call per request.
        self.backend.reset_rate_limited = False
        ok = post_json(self.client, "/api/auth/recovery", {"email": "limited@example.com"}, csrf=token)
        self.assertEqual(ok.status_code, 200)
        self.assertIn("If an account exists", ok.get_json()["message"])
        self.assertEqual(len(self.backend.reset_attempts) - before, 2)

    def test_recovery_form_prevents_duplicate_submits_and_handles_429(self):
        html = (ROOT / "templates" / "auth.html").read_text(encoding="utf-8")
        for marker in (
            "recoveryBusy", "recoveryCooldown", "startRecoveryCooldown",
            "if (recoveryBusy) return", "if (result.status === 429) startRecoveryCooldown(btn, 30)",
            "result.status === 429",
        ):
            self.assertIn(marker, html)

    # ------------------------------------------------------------------ admin
    def test_admin_pages_and_apis_are_blocked_for_normal_students(self):
        uid = self.backend.add_user("student@example.com", "Password123!", "Normal Student")
        client = self.app.test_client()
        login_as(client, self.backend, uid)

        for path in ("/api/admin/overview", "/api/admin/students", f"/api/admin/students/{uid}"):
            r = client.get(path)
            self.assertEqual(r.status_code, 403, path)
            self.assertIn("Admin access required", r.get_json()["error"])
        r = client.delete(f"/api/admin/students/{uid}")
        self.assertEqual(r.status_code, 403)
        page = client.get("/admin")
        self.assertEqual(page.status_code, 403)
        self.assertIn("Admin access required", page.get_data(as_text=True))

        # a normal student still sees their own dashboard
        self.assertEqual(client.get("/dashboard").status_code, 200)

        # promoting in the database (never via the API) unlocks the admin area
        self.backend.set_admin(uid, True)
        overview = client.get("/api/admin/overview")
        self.assertEqual(overview.status_code, 200, overview.get_data(as_text=True))
        self.assertEqual(overview.get_json()["totals"]["students"], 1)
        self.assertTrue(overview.get_json()["students"][0]["is_admin"])
        page = client.get("/admin")
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn("Admin", html)
        self.assertIn("Normal Student", html)

        # demoting again revokes access immediately (fresh DB check on every request)
        self.backend.set_admin(uid, False)
        self.assertEqual(client.get("/api/admin/overview").status_code, 403)
        self.assertEqual(client.get("/admin").status_code, 403)

    def test_admin_can_list_and_delete_students_but_not_self(self):
        admin_id = self.backend.add_user("admin@example.com", "Password123!", "Ada Admin", is_admin=True)
        victim_id = self.backend.add_user("victim@example.com", "Password123!", "Vic Tim")
        backend = self.backend
        backend.create_document(victim_id, "doc-x", "Victim notes", "notes", "users/victim/doc-x.txt")

        client = self.app.test_client()
        login_as(client, backend, admin_id)

        detail = client.get(f"/api/admin/students/{victim_id}")
        self.assertEqual(detail.status_code, 200)
        self.assertEqual(detail.get_json()["student"]["email"], "victim@example.com")
        self.assertEqual(len(detail.get_json()["documents"]), 1)

        self_delete = client.delete(f"/api/admin/students/{admin_id}")
        self.assertEqual(self_delete.status_code, 400)

        deleted = client.delete(f"/api/admin/students/{victim_id}")
        self.assertEqual(deleted.status_code, 200)
        self.assertNotIn(victim_id, backend.users)
        self.assertIsNone(backend.get_profile(victim_id))
        self.assertEqual(backend.list_documents(victim_id), [])
        self.assertEqual(client.get(f"/api/admin/students/{victim_id}").status_code, 404)


class PasswordRecoveryBackendTests(unittest.TestCase):
    """Rate-limit handling in SupabaseBackend.request_password_reset (no network)."""

    class _FakeAuth:
        def __init__(self, exc):
            self.exc = exc
            self.calls = []

        def reset_password_for_email(self, email, options=None):
            self.calls.append((email, options))
            if self.exc:
                raise self.exc

    class _FakeClient:
        def __init__(self, exc):
            self.auth = PasswordRecoveryBackendTests._FakeAuth(exc)

    def _make(self, exc):
        backend = SupabaseBackend(url="http://127.0.0.1:9", anon_key="anon-key", service_key="service-key")
        fake = self._FakeClient(exc)
        return backend, fake

    def test_rate_limit_detection_patterns(self):
        def err(msg="", status=None, code=None):
            e = Exception(msg)
            if status is not None:
                e.status = status
            if code is not None:
                e.code = code
            return e

        self.assertTrue(_is_rate_limit_error(err("email rate limit exceeded", 429, "over_email_send_rate_limit")))
        self.assertTrue(_is_rate_limit_error(err("Email rate limit exceeded")))
        self.assertTrue(_is_rate_limit_error(err("over_email_send_rate_limit")))
        self.assertTrue(_is_rate_limit_error(err("Too many requests", 429)))
        self.assertFalse(_is_rate_limit_error(err("Incorrect email or password", 401)))

    def test_supabase_rate_limit_is_reported_as_429_and_not_swallowed(self):
        exc = Exception("email rate limit exceeded")
        exc.status = 429
        backend, fake = self._make(exc)
        with mock.patch.object(SupabaseBackend, "_new_anon", return_value=fake), \
             mock.patch.object(SupabaseBackend, "_close_anon", return_value=None):
            with self.assertLogs("backend", level="WARNING") as logs:
                with self.assertRaises(BackendError) as ctx:
                    backend.request_password_reset("student@example.com", "http://127.0.0.1:8765/auth/confirm")
        self.assertEqual(ctx.exception.status, 429)
        self.assertEqual(ctx.exception.code, "rate_limit")
        self.assertIn("no new reset email was sent", ctx.exception.message)
        self.assertNotIn("on its way", ctx.exception.message.lower())
        self.assertTrue(any("Password reset email not sent: Supabase email rate limit reached." in line for line in logs.output))
        self.assertEqual(fake.auth.calls, [("student@example.com", {"redirect_to": "http://127.0.0.1:8765/auth/confirm"})])

    def test_supabase_other_failures_stay_generic_to_avoid_account_enumeration(self):
        backend, fake = self._make(RuntimeError("smtp temporarily unavailable"))
        with mock.patch.object(SupabaseBackend, "_new_anon", return_value=fake), \
             mock.patch.object(SupabaseBackend, "_close_anon", return_value=None):
            with self.assertLogs("backend", level="WARNING") as logs:
                backend.request_password_reset("unknown@example.com")
        self.assertEqual(fake.auth.calls, [("unknown@example.com", None)])
        self.assertTrue(any("details hidden from user" in line for line in logs.output))


class EmailConfirmationTests(unittest.TestCase):
    """Signup confirmation callback, token verification and resend flow."""

    def setUp(self):
        self.app, self.backend, self.lib = make_app(self, "nte_confirm_")
        self.client = self.app.test_client()

    def _register(self, email="ama@example.com"):
        token = get_csrf(self.client, "/auth")
        r = post_json(self.client, "/api/auth/register", {
            "full_name": "Ama Mensah", "email": email, "phone": "",
            "password": "Password123!", "confirm_password": "Password123!",
        }, csrf=token)
        self.assertEqual(r.status_code, 201, r.get_data(as_text=True))
        return r.get_json()

    def test_registration_sends_confirmation_back_to_flask_callback(self):
        with mock.patch.dict(os.environ, {"PUBLIC_BASE_URL": "", "NTE_PUBLIC_BASE_URL": ""}):
            self._register()
        self.assertEqual(self.backend.last_signup_redirect, "http://localhost/auth/confirm")

    def test_public_base_url_env_controls_email_callback(self):
        with mock.patch.dict(os.environ, {"PUBLIC_BASE_URL": "https://study.example/"}):
            self._register()
        self.assertEqual(self.backend.last_signup_redirect, "https://study.example/auth/confirm")

    def test_auth_confirm_page_renders_safe_landing(self):
        r = self.client.get("/auth/confirm")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        for marker in (
            'id="confirmBusy"', 'id="confirmDone"', 'id="confirmError"', 'name="csrf-token"',
            "/api/auth/confirm", 'href="/auth?mode=login&confirmed=1"', 'name="robots" content="noindex',
        ):
            self.assertIn(marker, html)
        self.assertEqual(r.headers.get("Referrer-Policy"), "no-referrer")
        self.assertIn("no-store", r.headers.get("Cache-Control", ""))
        self.assertEqual(r.headers.get("X-Robots-Tag"), "noindex, nofollow")
        # The callback page never embeds Supabase keys or URLs.
        self.assertNotIn("supabase.co", html)
        self.assertNotIn("ey" + "J", html)  # no JWT-shaped strings on the page

    def test_confirm_token_confirms_email_then_student_can_sign_in(self):
        body = self._register()
        uid = body["user"]["id"]
        self.backend.confirm_tokens["one-time-token-abc"] = uid
        token = get_csrf(self.client, "/auth/confirm")
        r = post_json(self.client, "/api/auth/confirm", {"access_token": "one-time-token-abc"}, csrf=token)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        data = r.get_json()
        self.assertTrue(data["ok"])
        self.assertEqual(data["email"], "ama@example.com")
        self.assertEqual(data["redirect"], "/auth?mode=login&confirmed=1")
        self.assertNotIn("one-time-token-abc", r.get_data(as_text=True))

        # Confirming does not start a login session on its own.
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

        # The registered email + password now works and lands on the dashboard.
        token = get_csrf(self.client, "/auth?mode=login")
        ok = post_json(self.client, "/api/auth/login", {"email": "ama@example.com", "password": "Password123!"}, csrf=token)
        self.assertEqual(ok.status_code, 200, ok.get_data(as_text=True))
        self.assertEqual(ok.get_json()["redirect"], "/dashboard")
        dash = self.client.get("/dashboard")
        self.assertEqual(dash.status_code, 200)
        self.assertIn("Ama Mensah", dash.get_data(as_text=True))

    def test_confirm_token_hash_flow(self):
        body = self._register("otp@example.com")
        uid = body["user"]["id"]
        self.backend.otp_tokens["hash-token-123"] = uid
        token = get_csrf(self.client, "/auth/confirm")
        r = post_json(self.client, "/api/auth/confirm", {"token_hash": "hash-token-123", "type": "email"}, csrf=token)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(r.get_json()["redirect"], "/auth?mode=login&confirmed=1")

    def test_confirm_endpoint_rejects_missing_invalid_and_unprotected_requests(self):
        self._register()
        token = get_csrf(self.client, "/auth/confirm")
        missing = post_json(self.client, "/api/auth/confirm", {}, csrf=token)
        self.assertEqual(missing.status_code, 400)
        self.assertEqual(missing.get_json().get("code"), "invalid_confirmation_token")

        bad = post_json(self.client, "/api/auth/confirm", {"access_token": "not-a-real-token"}, csrf=token)
        self.assertEqual(bad.status_code, 400)
        self.assertIn("invalid or has expired", bad.get_json()["error"])
        self.assertNotIn("not-a-real-token", bad.get_data(as_text=True))

        no_csrf = self.client.post("/api/auth/confirm", json={"access_token": "not-a-real-token"})
        self.assertEqual(no_csrf.status_code, 403)

        cross_site = post_json(self.client, "/api/auth/confirm", {"access_token": "not-a-real-token"},
                               csrf=token, Origin="http://evil.example")
        self.assertEqual(cross_site.status_code, 403)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_resend_confirmation_is_generic_and_uses_callback(self):
        self._register("resend@example.com")
        token = get_csrf(self.client, "/auth?mode=login")
        r = post_json(self.client, "/api/auth/resend-confirmation", {"email": " RESEND@example.com "}, csrf=token)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertIn("If an account", r.get_json()["message"])
        self.assertEqual(self.backend.last_resend[0], "resend@example.com")
        self.assertTrue(self.backend.last_resend[1].endswith("/auth/confirm"), self.backend.last_resend[1])

        unknown = post_json(self.client, "/api/auth/resend-confirmation", {"email": "nobody@example.com"}, csrf=token)
        self.assertEqual(unknown.status_code, 200)
        self.assertEqual(unknown.get_json()["message"], r.get_json()["message"])

        bad = post_json(self.client, "/api/auth/resend-confirmation", {"email": "not-an-email"}, csrf=token)
        self.assertEqual(bad.status_code, 400)
        self.assertEqual(bad.get_json().get("field"), "email")

        missing = self.client.post("/api/auth/resend-confirmation", json={"email": "resend@example.com"})
        self.assertEqual(missing.status_code, 403)

    def test_login_page_has_confirmed_notice_and_resend_panel(self):
        r = self.client.get("/auth?mode=login&confirmed=1")
        self.assertEqual(r.status_code, 200)
        html = r.get_data(as_text=True)
        for marker in (
            'id="resendPanel"', 'id="resendForm"', 'id="openResend"', "query.get('confirmed') === '1'",
            "Email confirmed! Sign in below", "/api/auth/resend-confirmation",
        ):
            self.assertIn(marker, html)


class StudentRouteProtectionTests(unittest.TestCase):
    """Student-only pages and APIs must be gated by the existing Flask session."""

    PROTECTED = {
        "get": [
            "/api/dashboard",
            "/api/overview",
            "/api/sample-attempt",
            "/api/quizzes/quiz-123",
            "/api/documents/doc-123/pages/1",
            "/api/documents/doc-123/pages/1/image",
            "/api/documents/doc-123/file",
            "/api/admin/overview",
            "/api/admin/students",
            "/api/admin/students/00000000-0000-0000-0000-000000000001",
        ],
        "post": [
            "/api/ask",
            "/api/upload",
            "/api/notes",
            "/api/demo/restore",
            "/api/quizzes",
            "/api/quizzes/quiz-123/check",
            "/api/quizzes/quiz-123/grade",
        ],
        "delete": [
            "/api/demo",
            "/api/documents/doc-123",
            "/api/admin/students/00000000-0000-0000-0000-000000000001",
        ],
    }

    def setUp(self):
        self.app, self.backend, self.lib = make_app(self, "nte_protect_")
        self.client = self.app.test_client()

    def test_api_route_registry_keeps_only_auth_and_health_public(self):
        public = set(self.app.extensions["public_api_endpoints"])
        self.assertEqual(public, {
            "auth_register", "auth_login", "auth_logout", "auth_me", "auth_confirm",
            "auth_resend_confirmation", "auth_recovery", "auth_reset_password", "health",
        })
        api_endpoints = {rule.endpoint for rule in self.app.url_map.iter_rules() if rule.rule.startswith("/api/")}
        self.assertEqual(api_endpoints - public, {
            "api_dashboard", "api_overview", "api_ask", "document_page", "document_page_image",
            "document_file", "upload", "add_notes", "delete_document", "restore_demo",
            "remove_demo", "create_quiz", "get_quiz", "check_answer", "grade",
            "sample_attempt", "api_admin_overview", "api_admin_students",
            "api_admin_student_detail", "api_admin_delete_student",
        })

    def test_every_student_api_returns_json_401_for_anonymous_callers(self):
        # No session, no CSRF header, no cookies at all: every student/admin API must
        # answer with a JSON 401 (never an HTML login page, never a CSRF 403).
        for method, paths in self.PROTECTED.items():
            for path in paths:
                kwargs = {"method": method.upper()}
                if method == "post":
                    kwargs["json"] = {}
                r = self.client.open(path, **kwargs)
                label = f"{method.upper()} {path}"
                self.assertEqual(r.status_code, 401, label)
                self.assertTrue(r.is_json, label)
                self.assertIn("application/json", r.headers.get("Content-Type", ""), label)
                body = r.get_json()
                self.assertIn("Authentication required", body.get("error", ""), label)
                self.assertEqual(body.get("code"), "auth_required", label)
                self.assertNotIn("<html", r.get_data(as_text=True).lower(), label)
        # The rejected calls had no side effects.
        self.assertEqual(len(self.backend.users), 0)
        self.assertEqual(self.backend.documents, [])
        self.assertEqual(self.backend.quizzes, [])

    def test_anonymous_api_post_with_valid_csrf_still_gets_401(self):
        # Even a same-site caller holding a valid CSRF token (like the public homepage's
        # anonymous session) is rejected by the auth gate, not just by CSRF.
        token = get_csrf(self.client, "/")
        r = post_json(self.client, "/api/quizzes", {"mode": "mock"}, csrf=token)
        self.assertEqual(r.status_code, 401)
        self.assertEqual(r.get_json().get("code"), "auth_required")
        r = post_json(self.client, "/api/ask", {"question": "What is dropout?"}, csrf=token)
        self.assertEqual(r.status_code, 401)
        self.assertEqual(self.client.get("/api/auth/me").status_code, 401)

    def test_studio_tab_deep_links_redirect_anonymous_to_login_with_next(self):
        for tab in ("ask", "practice", "progress", "library"):
            r = self.client.get(f"/?tab={tab}")
            self.assertEqual(r.status_code, 302, tab)
            loc = r.headers["Location"]
            self.assertIn("/auth?mode=login", loc)
            self.assertEqual(parse_qs(urlparse(loc).query).get("next"), [f"/?tab={tab}"], loc)
        # The landing page itself (and an unknown tab value) stays public.
        self.assertEqual(self.client.get("/").status_code, 200)
        self.assertEqual(self.client.get("/?tab=not-a-tab").status_code, 200)

    def test_login_returns_student_to_requested_tab_then_dashboard_works(self):
        self.backend.add_user("tab@example.com", "Password123!", "Tab Student")
        anon = self.client.get("/?tab=practice")
        self.assertEqual(anon.status_code, 302)
        login_url = anon.headers["Location"]
        self.assertEqual(parse_qs(urlparse(login_url).query).get("next"), ["/?tab=practice"])

        page = self.client.get(login_url)
        self.assertEqual(page.status_code, 200)
        html = page.get_data(as_text=True)
        self.assertIn('id="loginForm"', html)
        self.assertIn('name="next" value="/?tab=practice"', html)
        token = CSRF_META_RE.search(html).group(1)

        r = post_json(self.client, "/api/auth/login", {
            "email": "tab@example.com", "password": "Password123!", "next": "/?tab=practice",
        }, csrf=token)
        self.assertEqual(r.status_code, 200, r.get_data(as_text=True))
        self.assertEqual(r.get_json()["redirect"], "/?tab=practice")

        # Signed in: the requested tab page loads (no redirect loop back to login).
        target = self.client.get("/?tab=practice")
        self.assertEqual(target.status_code, 200)
        self.assertIn('id="panel-practice"', target.get_data(as_text=True))
        # Signed in: /auth honours a safe next target instead of forcing the dashboard.
        again = self.client.get("/auth?mode=login&next=/?tab=progress")
        self.assertEqual(again.status_code, 302)
        self.assertEqual(again.headers["Location"], "/?tab=progress")
        # Dashboard still works normally after the tab redirect flow.
        dash = self.client.get("/dashboard")
        self.assertEqual(dash.status_code, 200)
        self.assertIn("Tab Student", dash.get_data(as_text=True))
        self.assertEqual(self.client.get("/auth?mode=login").headers["Location"], "/dashboard")

    def test_login_next_rejects_open_redirect_variants(self):
        self.backend.add_user("safe@example.com", "Password123!")
        bad_targets = (
            "//evil.example/phish", "https://evil.example/", "http://evil.example",
            "/\\evil.example", "/\t/evil.example", "/\n/evil.example",
            "javascript:alert(1)", "evil.example", "",
        )
        for bad in bad_targets:
            token = get_csrf(self.client, "/auth?mode=login")
            r = post_json(self.client, "/api/auth/login", {
                "email": "safe@example.com", "password": "Password123!", "next": bad,
            }, csrf=token)
            self.assertEqual(r.status_code, 200, repr(bad))
            self.assertEqual(r.get_json()["redirect"], "/dashboard", repr(bad))
            self.client.post("/api/auth/logout")
        # Control characters encoded in the query string are dropped when rendering login.
        page = self.client.get("/auth?mode=login&next=/%09/evil.example")
        self.assertIn('name="next" value=""', page.get_data(as_text=True))

    def test_authenticated_student_keeps_access_and_admin_stays_protected(self):
        uid = self.backend.add_user("student@example.com", "Password123!", "Student One")
        login_as(self.client, self.backend, uid, csrf="csrf-student")

        dash = self.client.get("/api/dashboard")
        self.assertEqual(dash.status_code, 200)
        self.assertEqual(dash.get_json()["user"]["email"], "student@example.com")
        self.assertEqual(self.client.get("/api/overview").status_code, 200)
        self.assertEqual(self.client.get("/api/sample-attempt").status_code, 404)  # empty library, not 401
        self.assertEqual(self.client.get("/api/quizzes/quiz-123").status_code, 404)
        page = self.client.get("/?tab=practice")
        self.assertEqual(page.status_code, 200)
        self.assertIn('id="panel-practice"', page.get_data(as_text=True))
        self.assertEqual(self.client.get("/dashboard").status_code, 200)

        # Authenticated non-admin: 403 JSON on admin APIs (not 401, not HTML).
        r = self.client.get("/api/admin/overview")
        self.assertEqual(r.status_code, 403)
        self.assertEqual(r.get_json().get("error"), "Admin access required.")

        # Authenticated writes still need the CSRF header.
        wrong = self.client.post("/api/notes", json={"text": "x" * 40}, headers={"X-CSRF-Token": "wrong"})
        self.assertEqual(wrong.status_code, 403)
        self.assertEqual(wrong.get_json().get("code"), "csrf")

    def test_expired_session_falls_back_to_401_and_login_redirect(self):
        uid = self.backend.add_user("expired@example.com", "Password123!", "Expired Student")
        login_as(self.client, self.backend, uid, csrf="csrf-expired")
        self.assertEqual(self.client.get("/api/overview").status_code, 200)
        with self.client.session_transaction() as sess:
            sess.clear()
        self.assertEqual(self.client.get("/api/overview").status_code, 401)
        self.assertEqual(self.client.post("/api/quizzes", json={"mode": "mock"}).status_code, 401)
        r = self.client.get("/dashboard")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/auth?mode=login", r.headers["Location"])
        r = self.client.get("/?tab=progress")
        self.assertEqual(r.status_code, 302)
        self.assertIn("/auth?mode=login", r.headers["Location"])

    def test_frontend_guard_wiring_exists(self):
        core_js = (ROOT / "static" / "js" / "core.js").read_text(encoding="utf-8")
        for marker in (
            "NTE.studentTabs", "NTE.redirectToLogin", "NTE.requireAuth", "NTE.overviewGate",
            "redirectingToLogin", "NTE.markAuthChecked", "/?tab=",
        ):
            self.assertIn(marker, core_js)
        practice_js = (ROOT / "static" / "js" / "practice.js").read_text(encoding="utf-8")
        self.assertIn("NTE.overviewGate('practice'", practice_js)
        library_js = (ROOT / "static" / "js" / "library.js").read_text(encoding="utf-8")
        self.assertIn("NTE.overviewGate('library'", library_js)
        progress_js = (ROOT / "static" / "js" / "progress.js").read_text(encoding="utf-8")
        self.assertIn("NTE.overviewGate('progress'", progress_js)
        ask_js = (ROOT / "static" / "js" / "ask.js").read_text(encoding="utf-8")
        self.assertIn("NTE.requireAuth('/?tab=ask')", ask_js)


class IsolationTests(unittest.TestCase):
    def setUp(self):
        self.app, self.backend, self.lib = make_app(self, "nte_iso_")
        self.uid_a = self.backend.add_user("alice@example.com", "Password123!", "Alice A")
        self.uid_b = self.backend.add_user("bob@example.com", "Password123!", "Bob B")
        self.client_a = self.app.test_client()
        self.client_b = self.app.test_client()
        login_as(self.client_a, self.backend, self.uid_a, csrf="csrf-a")
        login_as(self.client_b, self.backend, self.uid_b, csrf="csrf-b")

    def test_students_cannot_read_each_others_documents_quizzes_or_results(self):
        a, b = self.client_a, self.client_b

        # Alice adds notes, generates a quiz and grades it
        notes = a.post("/api/notes", json={"text": STUDY_NOTES, "title": "Alice Biology Notes"})
        self.assertEqual(notes.status_code, 201, notes.get_data(as_text=True))
        doc = notes.get_json()["added"][0]
        doc_id = doc["id"]

        quiz_resp = a.post("/api/quizzes", json={"mode": "mock", "counts": {"mcq": 2, "truefalse": 1, "short": 0}, "seed": 3})
        self.assertEqual(quiz_resp.status_code, 201, quiz_resp.get_data(as_text=True))
        quiz = quiz_resp.get_json()
        quiz_id = quiz["id"]
        qid = quiz["questions"][0]["id"]

        graded = a.post(f"/api/quizzes/{quiz_id}/grade", json={"answers": {}})
        self.assertEqual(graded.status_code, 200, graded.get_data(as_text=True))

        # Bob's shelf, dashboard and APIs stay empty
        ov_b = b.get("/api/overview").get_json()
        self.assertEqual(ov_b["docs"], [])
        self.assertEqual(ov_b["default_scope"], "empty")
        ask_b = b.post("/api/ask", json={"question": "What does RuBisCO do?"}).get_json()
        self.assertFalse(ask_b["found"])
        self.assertEqual(ask_b["citations"], [])
        dash_b = b.get("/api/dashboard").get_json()
        self.assertEqual(dash_b["documents"], [])
        self.assertEqual(dash_b["quizzes"], [])
        self.assertEqual(dash_b["results"], [])
        self.assertEqual(dash_b["progress"]["documents"], 0)
        self.assertEqual(dash_b["progress"]["attempts"], 0)
        self.assertEqual(b.get("/api/sample-attempt").status_code, 404)
        self.assertEqual(b.post("/api/quizzes", json={"mode": "mock"}).status_code, 400)

        # Bob cannot touch Alice's document through any route
        self.assertEqual(b.get(f"/api/documents/{doc_id}/pages/1").status_code, 404)
        self.assertEqual(b.get(f"/api/documents/{doc_id}/pages/1/image").status_code, 404)
        self.assertEqual(b.get(f"/api/documents/{doc_id}/file").status_code, 404)
        self.assertEqual(b.delete(f"/api/documents/{doc_id}").status_code, 404)
        leak = b.post("/api/ask", json={"question": "What does RuBisCO do?", "doc_ids": [doc_id]}).get_json()
        self.assertFalse(leak["found"])
        self.assertEqual(leak["citations"], [])

        # Bob cannot read, check or grade Alice's quiz (nor forge someone else's quiz id)
        self.assertEqual(b.get(f"/api/quizzes/{quiz_id}").status_code, 404)
        self.assertEqual(b.post(f"/api/quizzes/{quiz_id}/check", json={"question_id": qid, "answer": "A"}).status_code, 404)
        self.assertEqual(b.post(f"/api/quizzes/{quiz_id}/grade", json={"answers": {qid: "A"}}).status_code, 404)

        # Alice can still use all of her own data, and her dashboard shows it
        self.assertTrue(a.get(f"/api/documents/{doc_id}/pages/1").get_json()["blocks"])
        file_resp = a.get(f"/api/documents/{doc_id}/file")
        self.assertEqual(file_resp.status_code, 200)
        file_resp.close()
        ask_a = a.post("/api/ask", json={"question": "What does RuBisCO do?"}).get_json()
        self.assertTrue(ask_a["found"])
        self.assertTrue(all(c["doc_id"] == doc_id for c in ask_a["citations"]))
        self.assertEqual(a.get(f"/api/quizzes/{quiz_id}").status_code, 200)
        dash_a = a.get("/api/dashboard").get_json()
        self.assertEqual(len(dash_a["documents"]), 1)
        self.assertEqual(dash_a["documents"][0]["doc_title"], "Alice Biology Notes")
        self.assertEqual(len(dash_a["quizzes"]), 1)
        self.assertEqual(dash_a["quizzes"][0]["quiz_id"], quiz_id)
        self.assertEqual(len(dash_a["results"]), 1)
        self.assertEqual(dash_a["progress"]["attempts"], 1)
        self.assertEqual(dash_a["progress"]["documents"], 1)
        self.assertEqual(dash_a["progress"]["quizzes"], 1)

        # dashboard HTML is private too
        html_a = a.get("/dashboard").get_data(as_text=True)
        self.assertIn("Alice Biology Notes", html_a)
        html_b = b.get("/dashboard").get_data(as_text=True)
        self.assertNotIn("Alice Biology Notes", html_b)
        self.assertIn("No notes yet", html_b)

        # ownership rows and mirrored files exist only under Alice's account
        self.assertEqual([d["doc_id"] for d in self.backend.list_documents(self.uid_a)], [doc_id])
        self.assertEqual(self.backend.list_documents(self.uid_b), [])
        self.assertTrue(any(p.startswith(f"users/{self.uid_a}/") for p in self.backend.files))
        self.assertFalse(any(p.startswith(f"users/{self.uid_b}/") for p in self.backend.files))

        # deleting Alice's document also removes her ownership row; Bob's own upload is untouched
        b_notes = b.post("/api/notes", json={"text": STUDY_NOTES, "title": "Bob Biology Notes"})
        self.assertEqual(b_notes.status_code, 201)
        bob_doc_id = b_notes.get_json()["added"][0]["id"]
        self.assertNotEqual(bob_doc_id, doc_id)
        self.assertEqual(a.get(f"/api/documents/{bob_doc_id}/pages/1").status_code, 404)
        self.assertEqual(a.delete(f"/api/documents/{bob_doc_id}").status_code, 404)

        self.assertEqual(a.delete(f"/api/documents/{doc_id}").status_code, 200)
        self.assertEqual(self.backend.list_documents(self.uid_a), [])
        self.assertEqual(len(self.backend.list_documents(self.uid_b)), 1)
        self.assertEqual(b.get(f"/api/documents/{bob_doc_id}/pages/1").status_code, 200)

    def test_uploads_are_mirrored_and_isolated(self):
        md = (
            "# Cell Division\n\n## Mitosis\n\n"
            "Mitosis is the process by which a eukaryotic cell separates its chromosomes into two identical nuclei. "
            "Prophase condenses chromatin into chromosomes and the spindle begins to form. "
            "Prometaphase breaks down the nuclear envelope so spindle microtubules can attach to kinetochores. "
            "Metaphase aligns all chromosomes along the metaphase plate at the centre of the cell. "
            "Anaphase separates sister chromatids as motor proteins pull them toward opposite poles. "
            "Telophase reforms the nuclear envelope around each set of chromosomes and the chromosomes decondense. "
            "Cytokinesis then divides the cytoplasm to produce two separate daughter cells. " * 3
        ).encode("utf-8")
        up = self.client_a.post(
            "/api/upload",
            data={"files": [(io.BytesIO(md), "cell-division.md")]},
            content_type="multipart/form-data",
        )
        self.assertEqual(up.status_code, 201, up.get_data(as_text=True))
        doc = up.get_json()["added"][0]
        self.assertEqual(doc["filename"], "cell-division.md")

        row = self.backend.get_document(self.uid_a, doc["id"])
        self.assertIsNotNone(row)
        self.assertEqual(row["file_path"], f"users/{self.uid_a}/{doc['id']}.txt")
        self.assertIn(row["file_path"], self.backend.files)
        self.assertIsNone(self.backend.get_document(self.uid_b, doc["id"]))

        ok = self.client_a.get(f"/api/documents/{doc['id']}/file?download=1")
        self.assertEqual(ok.status_code, 200)
        ok.close()
        self.assertEqual(self.client_b.get(f"/api/documents/{doc['id']}/file?download=1").status_code, 404)
        self.assertEqual(self.client_b.post("/api/ask", json={"question": "What happens during anaphase of mitosis?"}).get_json()["found"], False)
        self.assertTrue(self.client_a.post("/api/ask", json={"question": "What happens during anaphase of mitosis?"}).get_json()["found"])

    def test_demo_pack_is_opt_in_per_student(self):
        a, b = self.client_a, self.client_b
        self.assertEqual(a.get("/api/overview").get_json()["docs"], [])
        self.assertEqual(b.get("/api/overview").get_json()["docs"], [])
        restored = a.post("/api/demo/restore")
        self.assertEqual(restored.status_code, 200)
        self.assertEqual(len(restored.get_json()["added"]), 5)
        self.assertEqual(len(a.get("/api/overview").get_json()["docs"]), 5)
        self.assertEqual(b.get("/api/overview").get_json()["docs"], [])
        self.assertEqual(b.get("/api/documents/demo_l01/pages/1").status_code, 404)
        self.assertEqual(b.get("/api/documents/demo_l01/file").status_code, 404)
        # Bob's health count stays at zero even though Alice has a full shelf
        self.assertEqual(b.get("/api/health").get_json()["docs"], 0)
        self.assertEqual(a.get("/api/health").get_json()["docs"], 5)


if __name__ == "__main__":
    unittest.main()
