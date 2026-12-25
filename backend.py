"""Server-side adapters for Notes-to-Exam accounts and cloud data.

``SupabaseBackend`` is the only place that talks to Supabase:

* **Auth** – passwords go straight to Supabase Auth; we never see or store a
  password hash. A fresh anonymous client is created for each auth call so one
  student's session can never leak into another request (even with threads).
* **PostgreSQL** – profiles, document ownership, quizzes and exam results are
  read/written with the service-role key (server-side only; RLS still protects
  every table from direct client access with the anon key).
* **Storage** – raw uploaded files are mirrored to a private Supabase Storage
  bucket under ``users/<user_id>/<doc_id>.<ext>``.

Every failure is translated into a :class:`BackendError` with a safe message and
an HTTP status so raw Supabase details are never shown to students.
"""
from __future__ import annotations

import logging
import os
import threading
from typing import Any

logger = logging.getLogger(__name__)

DEFAULT_STORAGE_BUCKET = "student-files"
NOT_CONFIGURED_MESSAGE = (
    "The account service is not configured yet. Add SUPABASE_URL, SUPABASE_ANON_KEY "
    "and SUPABASE_SERVICE_KEY to your .env file and restart the app."
)
DB_UNAVAILABLE_MESSAGE = "The database is temporarily unavailable. Please try again in a moment."
INVALID_CONFIRMATION_MESSAGE = (
    "This confirmation link is invalid or has expired. Open the newest link from your email, "
    "or send yourself a new confirmation email from the sign-in page."
)


class BackendError(Exception):
    """An error that is safe to show to the end user."""

    def __init__(self, message: str, status: int = 400, code: str | None = None):
        super().__init__(message)
        self.message = message
        self.status = int(status or 400)
        self.code = code


def _error_text(exc: Exception) -> str:
    text = getattr(exc, "message", None) or str(exc) or ""
    code = getattr(exc, "code", None)
    if code:
        text = f"{code}: {text}"
    return text.strip()


def _is_duplicate_error(exc: Exception) -> bool:
    low = _error_text(exc).lower()
    return any(part in low for part in ("already registered", "already been registered", "user already exists", "already exists", "duplicate key", "email_exists"))


def _is_unconfirmed_error(exc: Exception) -> bool:
    low = _error_text(exc).lower()
    return "email not confirmed" in low or "email_not_confirmed" in low or "not confirmed" in low


def _is_rate_limit_error(exc: Exception) -> bool:
    low = _error_text(exc).lower()
    status = getattr(exc, "status", None)
    return (
        status == 429
        or "rate limit" in low
        or "rate_limit" in low
        or "too many requests" in low
    )


class SupabaseBackend:
    """Real Supabase implementation (Auth + Postgres + Storage)."""

    configured = False

    def __init__(
        self,
        url: str | None = None,
        anon_key: str | None = None,
        service_key: str | None = None,
        bucket: str | None = None,
    ):
        self.url = (url or os.environ.get("SUPABASE_URL") or "").strip().rstrip("/")
        self.anon_key = (anon_key or os.environ.get("SUPABASE_ANON_KEY") or "").strip()
        self.service_key = (service_key or os.environ.get("SUPABASE_SERVICE_KEY") or "").strip()
        self.bucket = (bucket or os.environ.get("SUPABASE_STORAGE_BUCKET") or DEFAULT_STORAGE_BUCKET).strip()
        self.configured = bool(self.url and self.anon_key and self.service_key)
        self._service = None
        self._service_lock = threading.Lock()
        self._bucket_ready = False
        self._bucket_lock = threading.Lock()

    # ------------------------------------------------------------------ clients
    def _require_config(self) -> None:
        if not self.configured:
            raise BackendError(NOT_CONFIGURED_MESSAGE, 503, "not_configured")

    def _svc(self):
        """Shared service-role client (server only)."""
        self._require_config()
        with self._service_lock:
            if self._service is None:
                from supabase import create_client

                self._service = create_client(self.url, self.service_key)
            return self._service

    def _new_anon(self):
        """A brand-new anonymous client (its auth state is isolated to one call)."""
        self._require_config()
        from supabase import create_client

        return create_client(self.url, self.anon_key)

    @staticmethod
    def _close_anon(client) -> None:
        try:
            client.auth.close()
        except Exception:  # pragma: no cover - best-effort cleanup
            pass

    # ------------------------------------------------------------------ auth
    def sign_up(
        self,
        full_name: str,
        email: str,
        phone: str,
        password: str,
        redirect_to: str | None = None,
    ) -> dict[str, Any]:
        """Create a Supabase Auth user.

        ``redirect_to`` becomes the ``emailRedirectTo`` of the confirmation email. It must
        be a URL that is allowed in Supabase Dashboard -> Authentication -> URL Configuration
        (Redirect URLs); otherwise Supabase silently falls back to the project's Site URL.
        """
        self._require_config()
        client = self._new_anon()
        options: dict[str, Any] = {"data": {"full_name": full_name, "phone": phone or ""}}
        if redirect_to:
            options["email_redirect_to"] = redirect_to
        try:
            resp = client.auth.sign_up(
                {
                    "email": email,
                    "password": password,
                    "options": options,
                }
            )
        except Exception as exc:
            if _is_duplicate_error(exc):
                raise BackendError("An account with that email already exists.", 409, "duplicate_email") from None
            if _is_rate_limit_error(exc):
                raise BackendError(
                    "Too many confirmation emails have been sent right now. Please wait a little while and try again.",
                    429,
                    "rate_limit",
                ) from None
            low = _error_text(exc).lower()
            if "password" in low and ("weak" in low or "least" in low or "length" in low):
                raise BackendError("Password is too weak. Use at least 8 characters.", 400, "weak_password") from None
            if ("email" in low and ("invalid" in low or "unable to validate" in low)) or "email_address_invalid" in low:
                raise BackendError("That email address was rejected. Check it and try again.", 400, "invalid_email") from None
            logger.exception("Supabase sign_up failed")
            raise BackendError("Could not create your account right now. Please try again.", 502, "signup_failed") from None
        finally:
            self._close_anon(client)

        user = getattr(resp, "user", None)
        if user is None or not getattr(user, "id", None):
            raise BackendError("Could not create your account. Please try again.", 502, "signup_failed")

        # With email confirmation enabled Supabase hides existing accounts by returning a
        # user with an empty identities list instead of raising an error.
        identities = getattr(user, "identities", None)
        if identities is not None and len(identities) == 0:
            raise BackendError("An account with that email already exists.", 409, "duplicate_email")

        # Create the student profile row with the service role. If this fails the auth
        # user still exists; sign_in() will create the missing profile later.
        try:
            self.upsert_profile(user.id, full_name, getattr(user, "email", None) or email, phone or None)
        except BackendError:
            logger.exception("Profile row could not be created for new user %s", user.id)

        return {
            "id": user.id,
            "email": getattr(user, "email", None) or email,
            "full_name": full_name,
            "needs_email_confirmation": getattr(resp, "session", None) is None,
        }

    # ------------------------------------------------------------------ email confirmation
    def confirm_email_token(self, access_token: str) -> dict[str, Any]:
        """Verify the one-time access token Supabase put in the confirmation redirect.

        The token is checked against Supabase Auth itself (never decoded or trusted locally),
        used once for this call, never logged and never stored in the Flask session.
        """
        self._require_config()
        token = (access_token or "").strip() if isinstance(access_token, str) else ""
        if not token or len(token) > 4096:
            raise BackendError(INVALID_CONFIRMATION_MESSAGE, 400, "invalid_confirmation_token")
        client = self._new_anon()
        try:
            user_resp = client.auth.get_user(token)
        except Exception:
            raise BackendError(INVALID_CONFIRMATION_MESSAGE, 400, "invalid_confirmation_token") from None
        finally:
            self._close_anon(client)
        user = getattr(user_resp, "user", None)
        if user is None or not getattr(user, "id", None):
            raise BackendError(INVALID_CONFIRMATION_MESSAGE, 400, "invalid_confirmation_token")
        confirmed_at = getattr(user, "email_confirmed_at", None) or getattr(user, "confirmed_at", None)
        if not confirmed_at:
            raise BackendError(
                "Your email address is not confirmed yet. Open the confirmation link from your inbox first.",
                400,
                "email_not_confirmed",
            )
        return self._profile_user(user)

    def confirm_email_otp(self, token_hash: str, otp_type: str = "signup") -> dict[str, Any]:
        """Confirm an email from a ``?token_hash=...&type=...`` template link.

        Only used when the Supabase email template links straight to the app with a
        token hash; the default ``{{ .ConfirmationURL }}`` template uses the hash-token
        redirect handled by :meth:`confirm_email_token`.
        """
        self._require_config()
        token = (token_hash or "").strip() if isinstance(token_hash, str) else ""
        kind = (otp_type or "signup").strip().lower() if isinstance(otp_type, str) else "signup"
        if kind not in ("signup", "email", "email_change"):
            kind = "signup"
        if not token or len(token) > 2048:
            raise BackendError(INVALID_CONFIRMATION_MESSAGE, 400, "invalid_confirmation_token")
        client = self._new_anon()
        try:
            resp = client.auth.verify_otp({"token_hash": token, "type": kind})
        except Exception:
            raise BackendError(INVALID_CONFIRMATION_MESSAGE, 400, "invalid_confirmation_token") from None
        finally:
            self._close_anon(client)
        user = getattr(resp, "user", None)
        if user is None or not getattr(user, "id", None):
            raise BackendError(INVALID_CONFIRMATION_MESSAGE, 400, "invalid_confirmation_token")
        return self._profile_user(user)

    def resend_confirmation(self, email: str, redirect_to: str | None = None) -> None:
        """Send a fresh signup confirmation email (generic result; never reveals account state)."""
        self._require_config()
        client = self._new_anon()
        options: dict[str, Any] = {}
        if redirect_to:
            options["email_redirect_to"] = redirect_to
        try:
            client.auth.resend({"type": "signup", "email": email, "options": options})
        except Exception as exc:
            if _is_rate_limit_error(exc):
                raise BackendError(
                    "Too many confirmation emails have been sent right now. Please wait a little while and try again.",
                    429,
                    "rate_limit",
                ) from None
            # Unknown address, already-confirmed account and other details are never revealed.
            logger.warning("Resend confirmation email failed (%s); details hidden from user.", type(exc).__name__)
        finally:
            self._close_anon(client)

    def sign_in(self, email: str, password: str) -> dict[str, Any]:
        self._require_config()
        client = self._new_anon()
        try:
            resp = client.auth.sign_in_with_password({"email": email, "password": password})
        except Exception as exc:
            if _is_unconfirmed_error(exc):
                raise BackendError("Please confirm your email address using the link we sent you, then sign in.", 403, "email_not_confirmed") from None
            if _is_rate_limit_error(exc):
                raise BackendError("Too many sign-in attempts. Please wait a minute and try again.", 429, "rate_limit") from None
            # Invalid credentials and anything else that is not a configuration problem
            # look the same to the visitor (no account enumeration).
            if getattr(exc, "status", None) in (400, 401, 422) or "invalid" in _error_text(exc).lower():
                raise BackendError("Incorrect email or password.", 401, "invalid_credentials") from None
            logger.exception("Supabase sign_in failed")
            raise BackendError("Could not sign you in right now. Please try again.", 502, "signin_failed") from None
        finally:
            self._close_anon(client)

        user = getattr(resp, "user", None)
        if user is None or not getattr(user, "id", None):
            raise BackendError("Incorrect email or password.", 401, "invalid_credentials")
        return self._profile_user(user)

    def _profile_user(self, user) -> dict[str, Any]:
        meta = getattr(user, "user_metadata", None) or {}
        email = getattr(user, "email", None) or ""
        profile = None
        try:
            profile = self.get_profile(user.id)
            if not profile:
                full_name = (meta.get("full_name") or email.split("@")[0] or "Student").strip()
                self.upsert_profile(user.id, full_name, email, meta.get("phone") or None)
                profile = self.get_profile(user.id)
        except BackendError:
            logger.warning("Could not load/create profile for %s; continuing with auth metadata", user.id)
        normalised = _normalise_user(user, email, profile, meta)
        # app_metadata is writable only with the service-role key, so it is a safe
        # fallback until db_migrations/002 adds student_profiles.is_admin.
        normalised["is_admin"] = bool(normalised["is_admin"] or self._auth_user_is_admin(user))
        return normalised

    def request_password_reset(self, email: str, redirect_to: str | None = None) -> None:
        self._require_config()
        client = self._new_anon()
        try:
            if redirect_to:
                client.auth.reset_password_for_email(email, {"redirect_to": redirect_to})
            else:
                client.auth.reset_password_for_email(email)
        except BackendError:
            raise
        except Exception as exc:
            # Never reveal whether an email is registered or leak request URLs; log only
            # a short, secret-free hint (rate limits on the default SMTP are common).
            if _is_rate_limit_error(exc):
                logger.warning("Password reset email not sent: Supabase email rate limit reached.")
                # Tell the student the truth instead of claiming a link is on its way.
                raise BackendError(
                    "Too many password reset emails have been requested right now, so no new reset email was sent. Please wait a while and try again.",
                    429,
                    "rate_limit",
                ) from None
            else:
                logger.warning("Password reset email request failed (%s); details hidden from user.", type(exc).__name__)
        finally:
            self._close_anon(client)

    def reset_password_with_token(self, access_token: str, new_password: str) -> dict[str, Any]:
        """Complete a recovery link: verify the one-time token, then set the new password."""
        self._require_config()
        client = self._new_anon()
        try:
            user_resp = client.auth.get_user(access_token)
        except Exception:
            raise BackendError("This password reset link is invalid or has expired. Request a new one.", 400, "invalid_reset_token") from None
        finally:
            self._close_anon(client)
        user = getattr(user_resp, "user", None)
        if user is None or not getattr(user, "id", None):
            raise BackendError("This password reset link is invalid or has expired. Request a new one.", 400, "invalid_reset_token")
        try:
            self._svc().auth.admin.update_user_by_id(user.id, {"password": new_password})
        except Exception as exc:
            if _is_rate_limit_error(exc):
                raise BackendError("Too many attempts right now. Please wait a minute and try again.", 429, "rate_limit") from None
            low = _error_text(exc).lower()
            if "password" in low and ("weak" in low or "least" in low):
                raise BackendError("Password is too weak. Use at least 8 characters.", 400, "weak_password") from None
            logger.exception("Could not update password after recovery")
            raise BackendError("Could not update your password. The reset link may have expired — request a new one.", 400, "reset_failed") from None
        return {"id": user.id, "email": getattr(user, "email", None) or ""}

    # ------------------------------------------------------------------ profiles
    def upsert_profile(self, user_id: str, full_name: str, email: str, phone: str | None = None) -> None:
        row = {"id": user_id, "full_name": full_name, "email": email, "phone": phone or None}
        self._execute(self._svc().table("student_profiles").upsert(row, on_conflict="id"))

    def get_profile(self, user_id: str) -> dict[str, Any] | None:
        rows = self._execute(self._svc().table("student_profiles").select("*").eq("id", user_id).limit(1))
        return rows[0] if rows else None

    # ------------------------------------------------------------------ admin role
    @staticmethod
    def _auth_user_is_admin(user: Any) -> bool:
        meta = getattr(user, "app_metadata", None) or {}
        if not isinstance(meta, dict):
            return False
        return bool(meta.get("is_admin")) or str(meta.get("role") or "").lower() == "admin"

    def _list_auth_users(self) -> list[Any]:
        try:
            users = self._svc().auth.admin.list_users()
            return list(users or [])
        except Exception:
            logger.warning("Could not list Supabase auth users", exc_info=True)
            return []

    def is_admin(self, user_id: str) -> bool:
        """Server-side admin check: profile flag (migration 002) OR auth app_metadata.

        ``app_metadata`` can only be changed with the service-role key, so a student
        can never grant this to themselves through the public API.
        """
        self._require_config()
        try:
            profile = self.get_profile(user_id)
        except BackendError:
            profile = None
        if profile and profile.get("is_admin"):
            return True
        try:
            resp = self._svc().auth.admin.get_user_by_id(user_id)
            user = getattr(resp, "user", None) or resp
            return self._auth_user_is_admin(user)
        except Exception:
            return False

    def set_admin(self, user_id: str, flag: bool = True) -> None:
        """Grant/revoke admin. Used by the local ``manage.py`` CLI, never by a web route."""
        self._require_config()
        profile = self.get_profile(user_id)
        if not profile:
            raise BackendError("Student not found.", 404, "not_found")
        try:
            resp = self._svc().auth.admin.get_user_by_id(user_id)
            user = getattr(resp, "user", None) or resp
            meta = dict(getattr(user, "app_metadata", None) or {})
            meta["is_admin"] = bool(flag)
            if flag:
                meta["role"] = "admin"
            elif str(meta.get("role") or "").lower() == "admin":
                meta["role"] = "authenticated"
            self._svc().auth.admin.update_user_by_id(user_id, {"app_metadata": meta})
        except Exception:
            logger.exception("Could not update auth app_metadata for %s", user_id)
            raise BackendError("Could not update the admin role right now. Please try again.", 502, "admin_update_failed") from None
        # Mirror into student_profiles.is_admin when migration 002 has been applied.
        try:
            self._svc().table("student_profiles").update({"is_admin": bool(flag)}).eq("id", user_id).execute()
        except Exception:
            logger.info("student_profiles.is_admin not updated (run db_migrations/002 if you want the DB mirror)")

    # ------------------------------------------------------------------ generic DB helper
    def _execute(self, query) -> list[dict[str, Any]]:
        try:
            res = query.execute()
        except BackendError:
            raise
        except Exception:
            logger.exception("Supabase database request failed")
            raise BackendError(DB_UNAVAILABLE_MESSAGE, 503, "db_unavailable") from None
        return list(getattr(res, "data", None) or [])

    # ------------------------------------------------------------------ documents
    def create_document(self, user_id: str, doc_id: str, title: str, kind: str, file_path: str | None = None) -> dict[str, Any]:
        row = {
            "user_id": user_id,
            "doc_id": doc_id,
            "doc_title": title,
            "doc_kind": kind,
            "file_path": file_path,
        }
        rows = self._execute(
            self._svc().table("student_documents").upsert(row, on_conflict="user_id,doc_id")
        )
        return rows[0] if rows else row

    def get_document(self, user_id: str, doc_id: str) -> dict[str, Any] | None:
        rows = self._execute(
            self._svc().table("student_documents").select("*").eq("user_id", user_id).eq("doc_id", doc_id).limit(1)
        )
        return rows[0] if rows else None

    def list_documents(self, user_id: str) -> list[dict[str, Any]]:
        return self._execute(
            self._svc().table("student_documents").select("*").eq("user_id", user_id).order("uploaded_at", desc=True)
        )

    def delete_document(self, user_id: str, doc_id: str) -> None:
        self._execute(
            self._svc().table("student_documents").delete().eq("user_id", user_id).eq("doc_id", doc_id)
        )

    # ------------------------------------------------------------------ quizzes
    def create_quiz(self, user_id: str, quiz_id: str, title: str, mode: str) -> dict[str, Any]:
        row = {"user_id": user_id, "quiz_id": quiz_id, "quiz_title": title, "quiz_mode": mode}
        rows = self._execute(self._svc().table("student_quizzes").upsert(row, on_conflict="user_id,quiz_id"))
        return rows[0] if rows else row

    def get_quiz(self, user_id: str, quiz_id: str) -> dict[str, Any] | None:
        rows = self._execute(
            self._svc().table("student_quizzes").select("*").eq("user_id", user_id).eq("quiz_id", quiz_id).limit(1)
        )
        return rows[0] if rows else None

    def list_quizzes(self, user_id: str) -> list[dict[str, Any]]:
        return self._execute(
            self._svc().table("student_quizzes").select("*").eq("user_id", user_id).order("created_at", desc=True)
        )

    def update_quiz_score(self, user_id: str, quiz_id: str, percent: int, grade: str) -> None:
        self._execute(
            self._svc()
            .table("student_quizzes")
            .update({"score_percentage": int(percent), "grade_letter": grade or ""})
            .eq("user_id", user_id)
            .eq("quiz_id", quiz_id)
        )

    # ------------------------------------------------------------------ exam results
    def add_exam_result(self, user_id: str, quiz_id: str, result: dict[str, Any]) -> dict[str, Any]:
        row = {
            "user_id": user_id,
            "quiz_id": quiz_id,
            "percent": int(round(float(result.get("percent") or 0))),
            "grade": str(result.get("grade") or ""),
            "weak_topics": list(result.get("weak_topics") or []),
            "developing_topics": list(result.get("developing_topics") or []),
            "strong_topics": list(result.get("strong_topics") or []),
            "reviewed_topics": list(result.get("topics") or []),
            "reviewed_questions": [
                {k: item.get(k) for k in ("question_id", "topic", "verdict", "earned", "max_points", "prompt")}
                for item in (result.get("review") or [])
                if isinstance(item, dict)
            ],
        }
        rows = self._execute(self._svc().table("student_exam_results").insert(row))
        return rows[0] if rows else row

    def list_exam_results(self, user_id: str, limit: int = 50) -> list[dict[str, Any]]:
        return self._execute(
            self._svc()
            .table("student_exam_results")
            .select("*")
            .eq("user_id", user_id)
            .order("created_at", desc=True)
            .limit(limit)
        )

    # ------------------------------------------------------------------ storage
    def _ensure_bucket(self) -> bool:
        """Best-effort: make sure the private Storage bucket exists before the first upload."""
        if self._bucket_ready:
            return True
        with self._bucket_lock:
            if self._bucket_ready:
                return True
            storage = self._svc().storage
            try:
                storage.get_bucket(self.bucket)
                self._bucket_ready = True
                return True
            except Exception:
                pass
            try:
                storage.create_bucket(self.bucket, options={"public": False})
                self._bucket_ready = True
                return True
            except Exception as exc:
                low = _error_text(exc).lower()
                if "already exists" in low or "duplicate" in low or "conflict" in low:
                    self._bucket_ready = True
                    return True
                logger.warning(
                    "Supabase Storage bucket '%s' is not ready yet (%s). Uploads remain in the student's private server folder.",
                    self.bucket,
                    _error_text(exc)[:160],
                )
                return False

    def upload_file(self, user_id: str, doc_id: str, ext: str, data: bytes, content_type: str) -> str | None:
        """Mirror an uploaded source to private Storage. Returns its object path (or None)."""
        if not data:
            return None
        if not self._ensure_bucket():
            return None
        path = f"users/{user_id}/{doc_id}.{ext}"
        try:
            self._svc().storage.from_(self.bucket).upload(
                path, data, {"content-type": content_type, "upsert": "true"}
            )
            return path
        except Exception as exc:
            # Local per-student storage keeps working if the bucket is missing/offline.
            logger.warning("Supabase Storage upload failed for %s (%s). Is the '%s' bucket created?", path, type(exc).__name__, self.bucket)
            return None

    def download_file(self, path: str | None) -> bytes | None:
        if not path:
            return None
        try:
            data = self._svc().storage.from_(self.bucket).download(path)
            return bytes(data) if data is not None else None
        except Exception as exc:
            logger.warning("Supabase Storage download failed for %s (%s)", path, type(exc).__name__)
            return None

    def delete_file(self, path: str | None) -> None:
        if not path:
            return
        try:
            self._svc().storage.from_(self.bucket).remove([path])
        except Exception as exc:
            logger.warning("Supabase Storage delete failed for %s (%s)", path, type(exc).__name__)

    # ------------------------------------------------------------------ admin
    def admin_overview(self) -> dict[str, Any]:
        profiles = self._execute(self._svc().table("student_profiles").select("*").order("created_at", desc=True))
        docs = self._execute(
            self._svc().table("student_documents").select("user_id,doc_id,doc_title,doc_kind,uploaded_at,file_path")
        )
        quizzes = self._execute(self._svc().table("student_quizzes").select("*"))
        results = self._execute(
            self._svc().table("student_exam_results").select("user_id,quiz_id,percent,grade,created_at")
        )
        auth_admin_ids = {
            str(getattr(u, "id", ""))
            for u in self._list_auth_users()
            if getattr(u, "id", None) and self._auth_user_is_admin(u)
        }

        docs_by_user: dict[str, list[dict[str, Any]]] = {}
        for d in docs:
            docs_by_user.setdefault(d.get("user_id"), []).append(d)
        quizzes_by_user: dict[str, list[dict[str, Any]]] = {}
        for q in quizzes:
            quizzes_by_user.setdefault(q.get("user_id"), []).append(q)
        results_by_user: dict[str, list[dict[str, Any]]] = {}
        for r in results:
            results_by_user.setdefault(r.get("user_id"), []).append(r)

        students: list[dict[str, Any]] = []
        for p in profiles:
            uid = p.get("id")
            mine = results_by_user.get(uid, [])
            percents = []
            for r in mine:
                try:
                    percents.append(float(r.get("percent")))
                except (TypeError, ValueError):
                    pass
            students.append(
                {
                    "id": uid,
                    "full_name": p.get("full_name") or "",
                    "email": p.get("email") or "",
                    "phone": p.get("phone") or "",
                    "is_admin": bool(p.get("is_admin", False)) or str(uid) in auth_admin_ids,
                    "created_at": p.get("created_at"),
                    "document_count": len(docs_by_user.get(uid, [])),
                    "quiz_count": len(quizzes_by_user.get(uid, [])),
                    "attempt_count": len(mine),
                    "average_percent": round(sum(percents) / len(percents)) if percents else None,
                }
            )

        recent_documents = sorted(docs, key=lambda d: d.get("uploaded_at") or "", reverse=True)[:10]
        recent_quizzes = sorted(quizzes, key=lambda q: q.get("created_at") or "", reverse=True)[:10]
        recent_results = sorted(results, key=lambda r: r.get("created_at") or "", reverse=True)[:10]
        return {
            "students": students,
            "totals": {
                "students": len(profiles),
                "documents": len(docs),
                "quizzes": len(quizzes),
                "attempts": len(results),
            },
            "recent_documents": recent_documents,
            "recent_quizzes": recent_quizzes,
            "recent_results": recent_results,
        }

    def admin_student_detail(self, user_id: str) -> dict[str, Any]:
        profile = self.get_profile(user_id)
        if not profile:
            raise BackendError("Student not found.", 404, "not_found")
        profile["is_admin"] = self.is_admin(user_id)
        docs = self._execute(self._svc().table("student_documents").select("*").eq("user_id", user_id).order("uploaded_at", desc=True))
        quizzes = self._execute(self._svc().table("student_quizzes").select("*").eq("user_id", user_id).order("created_at", desc=True))
        results = self._execute(self._svc().table("student_exam_results").select("*").eq("user_id", user_id).order("created_at", desc=True))
        return {"student": profile, "documents": docs, "quizzes": quizzes, "results": results}

    def admin_delete_student(self, user_id: str) -> None:
        try:
            self._svc().auth.admin.delete_user(user_id)
        except Exception as exc:
            low = _error_text(exc).lower()
            if "not found" in low or "does not exist" in low:
                raise BackendError("Student not found.", 404, "not_found") from None
            logger.exception("Admin delete_user failed")
            raise BackendError("Could not delete that student right now. Please try again.", 502, "delete_failed") from None
        # Best-effort cleanup of their mirrored files in Storage.
        try:
            bucket = self._svc().storage.from_(self.bucket)
            items = bucket.list(f"users/{user_id}") or []
            paths = [f"users/{user_id}/{item.get('name')}" for item in items if isinstance(item, dict) and item.get("name")]
            if paths:
                bucket.remove(paths)
        except Exception:
            logger.warning("Could not remove Storage files for deleted user %s", user_id)


def _normalise_user(user, email: str, profile: dict[str, Any] | None, meta: dict[str, Any] | None = None) -> dict[str, Any]:
    meta = meta or {}
    profile = profile or {}
    full_name = (profile.get("full_name") or meta.get("full_name") or email.split("@")[0] or "Student").strip()
    return {
        "id": user.id,
        "email": profile.get("email") or email,
        "full_name": full_name,
        "is_admin": bool(profile.get("is_admin", False)),
    }
