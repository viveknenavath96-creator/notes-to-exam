-- Notes-to-Exam — migration 002: admin role + private Storage bucket
-- Run once in the Supabase SQL Editor AFTER 001_initial_schema.sql has been applied.
-- Safe to re-run: every statement is idempotent.

-- ---------------------------------------------------------------------------
-- 1. Admin flag on student profiles
--    Registration never sets this column. Only the SQL editor / service role can
--    flip it, so students cannot make themselves admins through the API.
-- ---------------------------------------------------------------------------
ALTER TABLE student_profiles
    ADD COLUMN IF NOT EXISTS is_admin BOOLEAN NOT NULL DEFAULT false;

-- Students may read only their own profile (policy already created in 001).
-- There is deliberately NO student INSERT/UPDATE/DELETE policy on student_profiles:
-- profile rows are written by the Flask server with the service-role key, and every
-- admin check reads is_admin from the database, never from browser input.

-- Promote a registered admin from the Supabase SQL Editor:
--   UPDATE student_profiles SET is_admin = true WHERE email = 'teacher@example.com';
-- Demote again:
--   UPDATE student_profiles SET is_admin = false WHERE email = 'teacher@example.com';

-- ---------------------------------------------------------------------------
-- 2. Private Supabase Storage bucket for mirrored source files
--    Files live under users/<user_id>/<doc_id>.<ext>.
--    No public/anon policies are added: only the Flask server (service-role key)
--    reads or writes this bucket. Per-student row ownership is enforced by the
--    API and by the existing RLS policies on the four tables in 001.
-- ---------------------------------------------------------------------------
INSERT INTO storage.buckets (id, name, public)
VALUES ('student-files', 'student-files', false)
ON CONFLICT (id) DO UPDATE SET public = false;

-- The app also creates this bucket automatically on the first upload if it is
-- missing (via the Storage API with the service-role key).
