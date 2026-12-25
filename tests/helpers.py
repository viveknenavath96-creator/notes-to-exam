"""Shared helpers for the Notes-to-Exam test-suite."""
from __future__ import annotations

import hashlib
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

from backend import BackendError

ROOT = Path(__file__).resolve().parent.parent
DEMO_DIR = ROOT / "demo_pack"


def temp_data_dir(prefix: str = "nte_test_") -> Path:
    return Path(tempfile.mkdtemp(prefix=prefix))


def cleanup(path: Path) -> None:
    shutil.rmtree(path, ignore_errors=True)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class FakeBackend:
    """In-memory stand-in for ``SupabaseBackend`` used by the unit tests.

    It mirrors the same contract (profiles, ownership rows, quizzes, exam results and
    mirrored files) without touching a real Supabase project. Passwords are stored only
    as salted hashes, matching the production rule that plaintext passwords are never
    kept by the application.
    """

    configured = True

    def __init__(self):
        self.users: dict[str, dict] = {}
        self.profiles: dict[str, dict] = {}
        self.documents: list[dict] = []
        self.quizzes: list[dict] = []
        self.results: list[dict] = []
        self.files: dict[str, bytes] = {}
        self.reset_tokens: dict[str, str] = {}
        self.last_reset: tuple[str, str | None] | None = None
        self.reset_attempts: list[tuple[str, str | None]] = []
        self.reset_rate_limited = False
        self.confirm_tokens: dict[str, str] = {}
        self.otp_tokens: dict[str, str] = {}
        self.last_signup_redirect: str | None = None
        self.last_resend: tuple[str, str | None] | None = None
        self.counter = 0

    # ------------------------------------------------------------------ helpers
    @staticmethod
    def _hash(password: str) -> str:
        return hashlib.sha256(("nte-test-salt:" + password).encode("utf-8")).hexdigest()

    def add_user(self, email: str, password: str = "Password123!", full_name: str = "Test Student",
                 phone: str = "", is_admin: bool = False) -> str:
        email = email.strip().lower()
        self.counter += 1
        uid = f"user-{self.counter:04d}"
        self.users[uid] = {
            "id": uid, "email": email, "full_name": full_name, "phone": phone,
            "password_hash": self._hash(password), "is_admin": bool(is_admin),
        }
        self.profiles[uid] = {
            "id": uid, "full_name": full_name, "email": email, "phone": phone or None,
            "is_admin": bool(is_admin), "created_at": _now(), "updated_at": _now(),
        }
        return uid

    def set_admin(self, user_id: str, flag: bool = True) -> None:
        if user_id not in self.profiles:
            raise BackendError("Student not found.", 404, "not_found")
        self.profiles[user_id]["is_admin"] = bool(flag)
        self.users[user_id]["is_admin"] = bool(flag)

    def _public_user(self, user_id: str) -> dict:
        u = self.users[user_id]
        p = self.profiles.get(user_id) or {}
        return {
            "id": uid_val(user_id), "email": p.get("email") or u["email"],
            "full_name": p.get("full_name") or u["full_name"],
            "is_admin": bool(p.get("is_admin", False)),
        }

    # ------------------------------------------------------------------ auth
    def sign_up(self, full_name: str, email: str, phone: str, password: str, redirect_to: str | None = None) -> dict:
        email = email.strip().lower()
        self.last_signup_redirect = redirect_to
        if any(u["email"] == email for u in self.users.values()):
            raise BackendError("An account with that email already exists.", 409, "duplicate_email")
        uid = self.add_user(email, password, full_name, phone, False)
        return {"id": uid, "email": email, "full_name": full_name, "needs_email_confirmation": False}

    _INVALID_CONFIRMATION = (
        "This confirmation link is invalid or has expired. Open the newest link from your email, "
        "or send yourself a new confirmation email from the sign-in page."
    )

    def confirm_email_token(self, access_token: str) -> dict:
        uid = self.confirm_tokens.get((access_token or "").strip())
        if uid not in self.users:
            raise BackendError(self._INVALID_CONFIRMATION, 400, "invalid_confirmation_token")
        return self._public_user(uid)

    def confirm_email_otp(self, token_hash: str, otp_type: str = "signup") -> dict:
        uid = self.otp_tokens.get((token_hash or "").strip())
        if uid not in self.users:
            raise BackendError(self._INVALID_CONFIRMATION, 400, "invalid_confirmation_token")
        return self._public_user(uid)

    def resend_confirmation(self, email: str, redirect_to: str | None = None) -> None:
        self.last_resend = (email.strip().lower(), redirect_to)

    def sign_in(self, email: str, password: str) -> dict:
        email = email.strip().lower()
        for uid, u in self.users.items():
            if u["email"] == email and u["password_hash"] == self._hash(password):
                return self._public_user(uid)
        raise BackendError("Incorrect email or password.", 401, "invalid_credentials")

    def request_password_reset(self, email: str, redirect_to: str | None = None) -> None:
        self.last_reset = (email.strip().lower(), redirect_to)
        self.reset_attempts.append(self.last_reset)
        if self.reset_rate_limited:
            raise BackendError(
                "Too many password reset emails have been requested right now, so no new reset email was sent. Please wait a while and try again.",
                429,
                "rate_limit",
            )

    def reset_password_with_token(self, access_token: str, new_password: str) -> dict:
        uid = self.reset_tokens.get(access_token)
        if uid not in self.users:
            raise BackendError("This password reset link is invalid or has expired. Request a new one.", 400, "invalid_reset_token")
        self.users[uid]["password_hash"] = self._hash(new_password)
        return {"id": uid, "email": self.users[uid]["email"]}

    # ------------------------------------------------------------------ profiles
    def upsert_profile(self, user_id: str, full_name: str, email: str, phone: str | None = None) -> None:
        existing = self.profiles.get(user_id) or {}
        self.profiles[user_id] = {
            "id": user_id, "full_name": full_name, "email": email, "phone": phone,
            "is_admin": bool(existing.get("is_admin", False)),
            "created_at": existing.get("created_at") or _now(), "updated_at": _now(),
        }

    def get_profile(self, user_id: str) -> dict | None:
        p = self.profiles.get(user_id)
        return dict(p) if p else None

    def is_admin(self, user_id: str) -> bool:
        p = self.profiles.get(user_id) or {}
        u = self.users.get(user_id) or {}
        return bool(p.get("is_admin") or u.get("is_admin"))

    # ------------------------------------------------------------------ documents
    def create_document(self, user_id: str, doc_id: str, title: str, kind: str, file_path: str | None = None) -> dict:
        row = next((d for d in self.documents if d["user_id"] == user_id and d["doc_id"] == doc_id), None)
        if row is None:
            row = {"id": f"docrow-{len(self.documents) + 1}", "user_id": user_id, "doc_id": doc_id, "uploaded_at": _now()}
            self.documents.append(row)
        row.update({"doc_title": title, "doc_kind": kind, "file_path": file_path})
        return dict(row)

    def get_document(self, user_id: str, doc_id: str) -> dict | None:
        row = next((d for d in self.documents if d["user_id"] == user_id and d["doc_id"] == doc_id), None)
        return dict(row) if row else None

    def list_documents(self, user_id: str) -> list[dict]:
        rows = [dict(d) for d in self.documents if d["user_id"] == user_id]
        rows.sort(key=lambda d: d.get("uploaded_at") or "", reverse=True)
        return rows

    def delete_document(self, user_id: str, doc_id: str) -> None:
        self.documents = [d for d in self.documents if not (d["user_id"] == user_id and d["doc_id"] == doc_id)]

    # ------------------------------------------------------------------ quizzes
    def create_quiz(self, user_id: str, quiz_id: str, title: str, mode: str) -> dict:
        row = next((q for q in self.quizzes if q["user_id"] == user_id and q["quiz_id"] == quiz_id), None)
        if row is None:
            row = {
                "id": f"quizrow-{len(self.quizzes) + 1}", "user_id": user_id, "quiz_id": quiz_id,
                "created_at": _now(), "score_percentage": None, "grade_letter": None,
            }
            self.quizzes.append(row)
        row.update({"quiz_title": title, "quiz_mode": mode})
        return dict(row)

    def get_quiz(self, user_id: str, quiz_id: str) -> dict | None:
        row = next((q for q in self.quizzes if q["user_id"] == user_id and q["quiz_id"] == quiz_id), None)
        return dict(row) if row else None

    def list_quizzes(self, user_id: str) -> list[dict]:
        rows = [dict(q) for q in self.quizzes if q["user_id"] == user_id]
        rows.sort(key=lambda q: q.get("created_at") or "", reverse=True)
        return rows

    def update_quiz_score(self, user_id: str, quiz_id: str, percent: int, grade: str) -> None:
        row = next((q for q in self.quizzes if q["user_id"] == user_id and q["quiz_id"] == quiz_id), None)
        if row is not None:
            row["score_percentage"] = int(percent)
            row["grade_letter"] = grade or ""

    # ------------------------------------------------------------------ exam results
    def add_exam_result(self, user_id: str, quiz_id: str, result: dict) -> dict:
        row = {
            "id": f"result-{len(self.results) + 1}", "user_id": user_id, "quiz_id": quiz_id,
            "percent": int(round(float(result.get("percent") or 0))),
            "grade": str(result.get("grade") or ""),
            "weak_topics": list(result.get("weak_topics") or []),
            "developing_topics": list(result.get("developing_topics") or []),
            "strong_topics": list(result.get("strong_topics") or []),
            "reviewed_topics": list(result.get("topics") or []),
            "reviewed_questions": [],
            "created_at": _now(),
        }
        self.results.append(row)
        return dict(row)

    def list_exam_results(self, user_id: str, limit: int = 50) -> list[dict]:
        rows = [dict(r) for r in self.results if r["user_id"] == user_id]
        rows.sort(key=lambda r: r.get("created_at") or "", reverse=True)
        return rows[:limit]

    # ------------------------------------------------------------------ storage
    def upload_file(self, user_id: str, doc_id: str, ext: str, data: bytes, content_type: str) -> str | None:
        if not data:
            return None
        path = f"users/{user_id}/{doc_id}.{ext}"
        self.files[path] = bytes(data)
        return path

    def download_file(self, path: str | None) -> bytes | None:
        return self.files.get(path) if path else None

    def delete_file(self, path: str | None) -> None:
        if path:
            self.files.pop(path, None)

    # ------------------------------------------------------------------ admin
    def admin_overview(self) -> dict:
        students = []
        for uid, p in self.profiles.items():
            docs = [d for d in self.documents if d["user_id"] == uid]
            quizzes = [q for q in self.quizzes if q["user_id"] == uid]
            results = [r for r in self.results if r["user_id"] == uid]
            percents = [float(r["percent"]) for r in results]
            students.append({
                "id": uid, "full_name": p.get("full_name") or "", "email": p.get("email") or "",
                "phone": p.get("phone") or "", "is_admin": bool(p.get("is_admin", False)),
                "created_at": p.get("created_at"), "document_count": len(docs),
                "quiz_count": len(quizzes), "attempt_count": len(results),
                "average_percent": round(sum(percents) / len(percents)) if percents else None,
            })
        students.sort(key=lambda s: s.get("created_at") or "", reverse=True)
        return {
            "students": students,
            "totals": {
                "students": len(self.profiles), "documents": len(self.documents),
                "quizzes": len(self.quizzes), "attempts": len(self.results),
            },
            "recent_documents": sorted(self.documents, key=lambda d: d.get("uploaded_at") or "", reverse=True)[:10],
            "recent_quizzes": sorted(self.quizzes, key=lambda q: q.get("created_at") or "", reverse=True)[:10],
            "recent_results": sorted(self.results, key=lambda r: r.get("created_at") or "", reverse=True)[:10],
        }

    def admin_student_detail(self, user_id: str) -> dict:
        profile = self.get_profile(user_id)
        if not profile:
            raise BackendError("Student not found.", 404, "not_found")
        return {
            "student": profile,
            "documents": self.list_documents(user_id),
            "quizzes": self.list_quizzes(user_id),
            "results": self.list_exam_results(user_id),
        }

    def admin_delete_student(self, user_id: str) -> None:
        if user_id not in self.users:
            raise BackendError("Student not found.", 404, "not_found")
        del self.users[user_id]
        self.profiles.pop(user_id, None)
        self.documents = [d for d in self.documents if d["user_id"] != user_id]
        self.quizzes = [q for q in self.quizzes if q["user_id"] != user_id]
        self.results = [r for r in self.results if r["user_id"] != user_id]
        prefix = f"users/{user_id}/"
        self.files = {k: v for k, v in self.files.items() if not k.startswith(prefix)}


def uid_val(user_id: str) -> str:
    return user_id


def login_as(client, backend: FakeBackend, user_id: str, csrf: str = "test-csrf-token"):
    """Attach a signed-in Flask session and default CSRF header to a test client."""
    user = backend._public_user(user_id)
    with client.session_transaction() as sess:
        sess["user"] = user
        sess["csrf_token"] = csrf
    client.environ_base["HTTP_X_CSRF_TOKEN"] = csrf
    return user
