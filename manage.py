"""Local admin helper for Notes-to-Exam.

Run this from the project folder on your own computer (never expose it on the web):

    python manage.py list
    python manage.py grant-admin teacher@example.com
    python manage.py revoke-admin teacher@example.com

It uses SUPABASE_SERVICE_KEY from your .env, so the person running it must already
control the server. There is no web route that calls this code.
"""
from __future__ import annotations

import argparse
import os
import sys

from dotenv import load_dotenv

load_dotenv()

from backend import BackendError, SupabaseBackend  # noqa: E402


def _find_user(backend: SupabaseBackend, email: str) -> tuple[str, str]:
    """Return (user_id, email) for a registered account, or raise BackendError."""
    email = email.strip().lower()
    if not email:
        raise BackendError("Enter the student's email address.", 400)
    if not backend.configured:
        raise BackendError("Supabase is not configured. Fill in SUPABASE_URL, SUPABASE_ANON_KEY and SUPABASE_SERVICE_KEY in .env.", 503)
    rows = backend._execute(
        backend._svc().table("student_profiles").select("id,email").eq("email", email).limit(1)
    )
    if rows:
        return rows[0]["id"], rows[0]["email"]
    # Fall back to the auth user list in case the profile row was not created yet.
    for user in backend._list_auth_users():
        if (getattr(user, "email", "") or "").lower() == email:
            return user.id, user.email
    raise BackendError(f"No account found for {email}. Register that email on the /auth page first.", 404)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Manage Notes-to-Exam admin accounts (local CLI only).")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("list", help="list every account and show who is an admin")
    for name in ("grant-admin", "revoke-admin"):
        p = sub.add_parser(name, help=f"{name.replace('-', ' ')} for an email address")
        p.add_argument("email", help="the student's login email")
    args = parser.parse_args(argv)

    backend = SupabaseBackend()
    if not backend.configured:
        print("Supabase is not configured. Add SUPABASE_URL, SUPABASE_ANON_KEY and SUPABASE_SERVICE_KEY to .env.", file=sys.stderr)
        return 2

    try:
        if args.command == "list":
            overview = backend.admin_overview()
            students = overview.get("students") or []
            if not students:
                print("No registered students yet.")
                return 0
            print(f"{'ADMIN':<6}  {'EMAIL':<36}  {'NAME':<28}  DOCS  QUIZZES  ATTEMPTS")
            for s in students:
                print(
                    f"{'yes' if s.get('is_admin') else 'no':<6}  "
                    f"{(s.get('email') or '')[:36]:<36}  "
                    f"{(s.get('full_name') or '')[:28]:<28}  "
                    f"{s.get('document_count', 0):<4}  {s.get('quiz_count', 0):<7}  {s.get('attempt_count', 0)}"
                )
            return 0

        user_id, found_email = _find_user(backend, args.email)
        flag = args.command == "grant-admin"
        backend.set_admin(user_id, flag)
        if flag:
            print(f"{found_email} can now open /admin and use the admin APIs. They should log out and log back in to refresh the menu.")
        else:
            print(f"{found_email} is no longer an admin.")
        return 0
    except BackendError as exc:
        print(f"Error: {exc.message}", file=sys.stderr)
        return 1
    except Exception as exc:  # never dump secrets or raw request details
        print(f"Unexpected error ({type(exc).__name__}). Check your internet connection and .env settings.", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
