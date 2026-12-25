"""Render deployment-readiness and Light/Dark theme checks (no network)."""
from __future__ import annotations

import fnmatch
import os
import re
import unittest
from contextlib import contextmanager

import app as app_module
from app import create_app
from backend import SupabaseBackend
from engine.library import Library
from tests.helpers import DEMO_DIR, ROOT, FakeBackend, cleanup, login_as, temp_data_dir

TEMPLATES = sorted((ROOT / "templates").glob("*.html"))
CSRF_META_RE = re.compile(r'<meta name="csrf-token" content="([^"]+)">')

ENV_KEYS = (
    "RENDER", "RENDER_EXTERNAL_URL", "PORT", "NTE_PORT", "NTE_HOST",
    "PUBLIC_BASE_URL", "NTE_PUBLIC_BASE_URL", "NTE_TRUST_PROXY",
    "SESSION_COOKIE_SECURE", "NTE_DATA_DIR",
    "SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_KEY", "SUPABASE_STORAGE_BUCKET",
)


@contextmanager
def clean_env(**overrides):
    """Run with a predictable subset of deployment env vars."""
    saved = {k: os.environ.get(k) for k in ENV_KEYS}
    try:
        for k in ENV_KEYS:
            os.environ.pop(k, None)
        for k, v in overrides.items():
            if v is not None:
                os.environ[k] = str(v)
        yield
    finally:
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v


def _make_app(testcase, **env_overrides):
    """Build a test app whose deployment env overrides stay active for the whole test.

    The .env file is loaded into os.environ when app.py is first imported, so the
    deployment keys must be stripped (and restored only at test cleanup) - routes like
    /api/auth/recovery read PUBLIC_BASE_URL at request time.
    """
    data_dir = temp_data_dir("nte_deploy_")
    testcase.addCleanup(cleanup, data_dir)
    backend = FakeBackend()
    lib = Library(data_dir=data_dir, demo_dir=DEMO_DIR)
    saved = {k: os.environ.get(k) for k in ENV_KEYS}
    for k in ENV_KEYS:
        os.environ.pop(k, None)
    os.environ["NTE_DATA_DIR"] = str(data_dir)
    for k, v in env_overrides.items():
        if v is not None:
            os.environ[k] = str(v)

    def restore():
        for k, v in saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    testcase.addCleanup(restore)
    app = create_app(library=lib, testing=True, backend=backend)
    app.config["SERVER_NAME"] = "localhost"
    return app, backend


# --------------------------------------------------------------------------- deployment
class DeploymentConfigTests(unittest.TestCase):
    def test_requirements_include_gunicorn_and_pinned_runtime_deps(self):
        text = (ROOT / "requirements.txt").read_text(encoding="utf-8")
        lines = [ln.strip() for ln in text.splitlines() if ln.strip() and not ln.strip().startswith("#")]
        pinned = {ln.split("==")[0].lower(): ln for ln in lines if "==" in ln}
        for pkg in ("flask", "waitress", "gunicorn", "pandas", "numpy", "scikit-learn",
                    "pymupdf", "joblib", "supabase", "python-dotenv"):
            self.assertIn(pkg, pinned, f"{pkg} must be pinned in requirements.txt")
        self.assertGreaterEqual(int(pinned["gunicorn"].split("==")[1].split(".")[0]), 22)

    def test_python_version_is_pinned_for_render(self):
        version = (ROOT / ".python-version").read_text(encoding="utf-8").strip()
        self.assertRegex(version, r"^3\.1[12]\.\d+$")
        # numpy 2.5 requires Python >= 3.12, so Render must not silently use 3.11.
        self.assertTrue(version.startswith(("3.12.", "3.13.", "3.14.")), version)

    def test_procfile_uses_gunicorn_on_render_port(self):
        procfile = (ROOT / "Procfile").read_text(encoding="utf-8").strip()
        self.assertTrue(procfile.startswith("web: gunicorn app:app "))
        self.assertIn("--bind 0.0.0.0:$PORT", procfile)
        self.assertIn("--workers 1", procfile)
        self.assertIn("--threads 8", procfile)
        self.assertIn("--worker-class gthread", procfile)
        self.assertNotIn("--dev", procfile)

    def test_render_blueprint_build_start_health_and_env_names(self):
        text = (ROOT / "render.yaml").read_text(encoding="utf-8")
        self.assertIn("runtime: python", text)
        self.assertIn("buildCommand: pip install --upgrade pip && pip install -r requirements.txt", text)
        self.assertIn("startCommand: gunicorn app:app --bind 0.0.0.0:$PORT", text)
        self.assertIn("healthCheckPath: /api/health", text)
        for name in ("SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_KEY",
                     "FLASK_SECRET_KEY", "PUBLIC_BASE_URL", "SUPABASE_STORAGE_BUCKET",
                     "SESSION_COOKIE_SECURE", "NTE_TRUST_PROXY"):
            self.assertIn(f"- key: {name}", text, f"{name} missing from render.yaml")
        # Secrets must be entered in the dashboard or generated - never stored in the repo.
        for secret in ("SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_KEY", "PUBLIC_BASE_URL"):
            block = text.split(f"- key: {secret}", 1)[1].split("- key:", 1)[0]
            self.assertIn("sync: false", block)
        flask_block = text.split("- key: FLASK_SECRET_KEY", 1)[1].split("- key:", 1)[0]
        self.assertIn("generateValue: true", flask_block)
        # No JWT-looking value (assembled at runtime so this test file itself stays clean).
        self.assertNotIn("ey" + "J", text)

    def test_wsgi_entrypoint_exists_for_gunicorn(self):
        # gunicorn imports "app:app": the attribute must be a callable WSGI app.
        self.assertIsNotNone(app_module.app)
        self.assertTrue(callable(app_module.app))
        self.assertEqual(app_module.app.name, "app")
        self.assertTrue(callable(app_module.app.wsgi_app))

    def test_port_and_host_defaults_for_render_and_local(self):
        with clean_env():
            self.assertEqual(app_module._default_host(), "127.0.0.1")
            self.assertEqual(app_module._default_port(), 8765)
        with clean_env(PORT="10000"):
            self.assertEqual(app_module._default_host(), "0.0.0.0")
            self.assertEqual(app_module._default_port(), 10000)
        with clean_env(PORT="10000", NTE_PORT="9123", NTE_HOST="127.0.0.1"):
            self.assertEqual(app_module._default_host(), "127.0.0.1")
            self.assertEqual(app_module._default_port(), 9123)
        with clean_env(PORT="not-a-number"):
            self.assertEqual(app_module._default_port(), 8765)

    def test_proxy_headers_and_https_cookie_defaults(self):
        from werkzeug.middleware.proxy_fix import ProxyFix

        app, _ = _make_app(self, NTE_TRUST_PROXY="true", RENDER="true")
        self.assertIsInstance(app.wsgi_app, ProxyFix)
        self.assertTrue(app.config["SESSION_COOKIE_SECURE"])
        r = app.test_client().get("/", headers={"X-Forwarded-Proto": "https"})
        self.assertIn("Strict-Transport-Security", r.headers)

        app_https, _ = _make_app(self, PUBLIC_BASE_URL="https://study.example")
        self.assertTrue(app_https.config["SESSION_COOKIE_SECURE"])
        self.assertNotIsInstance(app_https.wsgi_app, ProxyFix)

        app_http, _ = _make_app(self, PUBLIC_BASE_URL="http://127.0.0.1:8765")
        self.assertFalse(app_http.config["SESSION_COOKIE_SECURE"])

        # An explicit SESSION_COOKIE_SECURE always wins over the production default.
        app_explicit, _ = _make_app(self, RENDER="true", SESSION_COOKIE_SECURE="false")
        self.assertFalse(app_explicit.config["SESSION_COOKIE_SECURE"])

    def test_recovery_links_use_public_base_url_then_render_external_url(self):
        app, backend = _make_app(self, RENDER_EXTERNAL_URL="https://nte-demo.onrender.com/")
        client = app.test_client()
        csrf = CSRF_META_RE.search(client.get("/auth?mode=login").get_data(as_text=True)).group(1)
        r = client.post("/api/auth/recovery", json={"email": "student@example.com"}, headers={"X-CSRF-Token": csrf})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(backend.last_reset[1], "https://nte-demo.onrender.com/auth/confirm")

        app2, backend2 = _make_app(self, PUBLIC_BASE_URL="https://app.example/", RENDER_EXTERNAL_URL="https://nte-demo.onrender.com")
        client2 = app2.test_client()
        csrf2 = CSRF_META_RE.search(client2.get("/auth?mode=login").get_data(as_text=True)).group(1)
        client2.post("/api/auth/recovery", json={"email": "student@example.com"}, headers={"X-CSRF-Token": csrf2})
        self.assertEqual(backend2.last_reset[1], "https://app.example/auth/confirm")

    def test_gitignore_blocks_secrets_and_runtime_data(self):
        lines = [ln.strip() for ln in (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
                 if ln.strip() and not ln.strip().startswith("#")]

        def ignored(path: str) -> bool:
            result = False
            name = path.rsplit("/", 1)[-1]
            for pat in lines:
                neg = pat.startswith("!")
                p = pat[1:] if neg else pat
                match = fnmatch.fnmatch(path, p) or fnmatch.fnmatch(name, p)
                if p.endswith("/"):
                    match = path.startswith(p.rstrip("*")) or fnmatch.fnmatch(path, p.rstrip("/"))
                if match:
                    result = not neg
            return result

        for secret in (".env", ".env.local", ".env.production", "server.key", "cert.pem",
                       "credentials.json", "service-account.json", "secrets.txt"):
            self.assertTrue(ignored(secret), f"{secret} must be git-ignored")
        for private in ("data/users/user-1/library.json", "build/out.txt", "e2e_shots/30_dark.png",
                        "e2e_report.json", ".vscode/settings.json", "__pycache__/app.cpython-312.pyc"):
            self.assertTrue(ignored(private), f"{private} must be git-ignored")
        self.assertFalse(ignored(".env.example"))
        self.assertFalse(ignored("render.yaml"))
        self.assertFalse(ignored("requirements.txt"))

    def test_env_example_contains_placeholders_only(self):
        text = (ROOT / ".env.example").read_text(encoding="utf-8")
        self.assertNotIn("ey" + "J", text)
        self.assertIn("PUBLIC_BASE_URL=http://127.0.0.1:8765", text)
        self.assertIn("SUPABASE_URL=https://your-project-ref.supabase.co", text)
        for key in ("SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_KEY",
                    "FLASK_SECRET_KEY", "PUBLIC_BASE_URL", "SESSION_COOKIE_SECURE", "NTE_TRUST_PROXY"):
            self.assertIn(f"{key}=", text)

    def test_supabase_backend_uses_env_configuration_only(self):
        with clean_env(SUPABASE_URL="https://proj.supabase.co", SUPABASE_ANON_KEY="anon-placeholder",
                       SUPABASE_SERVICE_KEY="service-placeholder"):
            b = SupabaseBackend()
            self.assertTrue(b.configured)
            self.assertEqual(b.bucket, "student-files")
        with clean_env():
            self.assertFalse(SupabaseBackend().configured)


# --------------------------------------------------------------------------- theme
class ThemeTemplateTests(unittest.TestCase):
    def test_every_template_starts_light_and_loads_shared_theme_script(self):
        for path in TEMPLATES:
            html = path.read_text(encoding="utf-8")
            self.assertIn('<html lang="en" data-theme="light">', html, path.name)
            self.assertIn("js/theme.js", html, path.name)
            self.assertNotIn("prefers-color-scheme", html, f"{path.name} must not follow the OS theme on first visit")
            self.assertIn("if (t !== 'dark' && t !== 'light') t = 'light';", html, path.name)
            self.assertIn("document.documentElement.style.colorScheme = t;", html, path.name)
            # theme.js must run before the stylesheet/body content paints the page scripts
            head = html.split("</head>", 1)[0]
            self.assertIn("js/theme.js", head, f"{path.name}: theme script must be in <head>")
            self.assertIn("localStorage.getItem('nte.theme')", head)

    def test_every_template_has_one_visible_toggle_with_sun_and_moon_icons(self):
        for path in TEMPLATES:
            html = path.read_text(encoding="utf-8")
            self.assertEqual(html.count('id="themeToggle"'), 1, path.name)
            self.assertEqual(html.count("data-theme-toggle"), 1, path.name)
            self.assertEqual(html.count('class="ico-sun"'), 1, path.name)
            self.assertEqual(html.count('class="ico-moon"'), 1, path.name)
            self.assertIn('aria-label="Switch to dark theme"', html, path.name)
            self.assertIn('aria-pressed="false"', html, path.name)
            # The toggle lives in the page header, before </header>.
            header = html.split("</header>", 1)[0]
            self.assertIn('id="themeToggle"', header, f"{path.name}: toggle must be in the header")

    def test_theme_controller_persists_and_syncs(self):
        js = (ROOT / "static" / "js" / "theme.js").read_text(encoding="utf-8")
        for marker in ("var KEY = 'nte.theme';", "localStorage.getItem(KEY)", "localStorage.setItem(KEY, t)",
                       "addEventListener('click'", "window.NTE.theme", "CustomEvent('nte:theme'",
                       "addEventListener('storage'", "aria-pressed", "colorScheme"):
            self.assertIn(marker, js)
        self.assertNotIn("prefers-color-scheme", js)

    def test_core_js_no_longer_duplicates_theme_binding(self):
        core = (ROOT / "static" / "js" / "core.js").read_text(encoding="utf-8")
        self.assertNotIn("initTheme", core)
        self.assertNotIn("#themeToggle", core)
        self.assertIn("nte:theme", core)  # hero canvas still reacts to theme changes

    def test_css_has_dark_tokens_and_toggle_icon_rules(self):
        base = (ROOT / "static" / "css" / "base.css").read_text(encoding="utf-8")
        self.assertIn('[data-theme="dark"] {', base)
        self.assertIn("color-scheme: dark;", base)
        self.assertIn("color-scheme: light;", base)
        self.assertIn(".theme-toggle { flex: none; }", base)
        self.assertIn('[data-theme="light"] .ico-sun', base)
        self.assertIn('[data-theme="dark"] .ico-moon { display: none; }', base)
        # Dark tokens must be present in every surface stylesheet that has dark overrides.
        for name in ("hero.css", "studio.css", "lens.css", "practice.css", "results.css", "workspace.css"):
            css = (ROOT / "static" / "css" / name).read_text(encoding="utf-8")
            self.assertIn('data-theme="dark"', css, name)


class ThemeRenderTests(unittest.TestCase):
    def setUp(self):
        self.app, self.backend = _make_app(self)
        self.client = self.app.test_client()

    def _assert_theme_markup(self, html, label):
        self.assertIn('id="themeToggle"', html, label)
        self.assertIn('class="ico-sun"', html, label)
        self.assertIn('class="ico-moon"', html, label)
        self.assertIn("js/theme.js", html, label)
        self.assertIn("localStorage.getItem('nte.theme')", html, label)
        self.assertNotIn("prefers-color-scheme", html, label)

    def test_public_pages_include_theme_toggle(self):
        for path in ("/", "/auth", "/auth?mode=login", "/auth?mode=register", "/auth/confirm"):
            r = self.client.get(path)
            self.assertEqual(r.status_code, 200, path)
            self._assert_theme_markup(r.get_data(as_text=True), path)

    def test_signed_in_dashboard_and_admin_include_theme_toggle(self):
        uid = self.backend.add_user("themed@example.com", "Password123!", "Theme Student")
        login_as(self.client, self.backend, uid)
        r = self.client.get("/dashboard")
        self.assertEqual(r.status_code, 200)
        self._assert_theme_markup(r.get_data(as_text=True), "/dashboard")

        self.backend.set_admin(uid, True)
        r = self.client.get("/admin")
        self.assertEqual(r.status_code, 200)
        self._assert_theme_markup(r.get_data(as_text=True), "/admin")

    def test_theme_script_is_served(self):
        r = self.client.get("/static/js/theme.js")
        self.assertEqual(r.status_code, 200)
        body = r.get_data(as_text=True)
        self.assertIn("window.NTE.theme", body)
        r.close()


if __name__ == "__main__":
    unittest.main()
