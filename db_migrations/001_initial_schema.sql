-- Supabase PostgreSQL schema for Notes-to-Exam multi-user system
-- Run these via the Supabase SQL Editor or migration tool

-- 1. Student profiles table
CREATE TABLE IF NOT EXISTS student_profiles (
    id UUID REFERENCES auth.users(id) ON DELETE CASCADE PRIMARY KEY,
    full_name TEXT NOT NULL,
    phone TEXT,
    email TEXT NOT NULL,
    created_at TIMESTAMPTZ DEFAULT now(),
    updated_at TIMESTAMPTZ DEFAULT now()
);

-- Enable row-level security
ALTER TABLE student_profiles ENABLE ROW LEVEL SECURITY;

-- Policy: students can read their own profile
CREATE POLICY "students_read_own_profile" ON student_profiles
    FOR SELECT USING (auth.uid() = id);

-- Policy: admins can read all profiles (we'll handle admin checks in the app)
-- For now, this is open to authenticated users with appropriate checks

-- 2. Student documents table - maps Supabase users to their uploaded documents
CREATE TABLE IF NOT EXISTS student_documents (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    user_id UUID REFERENCES auth.users(id) ON DELETE CASCADE NOT NULL,
    doc_id TEXT NOT NULL,       -- the document ID from the local Library (e.g., "doc_abc123")
    doc_title TEXT,
    doc_kind TEXT NOT NULL,    -- "pdf" or "notes"
    uploaded_at TIMESTAMPTZ DEFAULT now(),
    file_path TEXT,            -- optional: path in Supabase Storage
    UNIQUE(user_id, doc_id)    -- one doc per user (a doc can only belong to one student)
);

ALTER TABLE student_documents ENABLE ROW LEVEL SECURITY;

-- Policy: students can read/write their own document records
CREATE POLICY "students_manage_own_docs" ON student_documents
    FOR ALL USING (auth.uid() = user_id);

-- 3. Student quizzes table - maps users to their generated quizzes
CREATE TABLE IF NOT EXISTS student_quizzes (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    user_id UUID REFERENCES auth.users(id) ON DELETE CASCADE NOT NULL,
    quiz_id TEXT NOT NULL,     -- the quiz ID from the local Library/engine
    quiz_title TEXT,
    quiz_mode TEXT NOT NULL,   -- "mock" or "practice"
    created_at TIMESTAMPTZ DEFAULT now(),
    score_percentage INTEGER,
    grade_letter TEXT,
    UNIQUE(user_id, quiz_id)
);

ALTER TABLE student_quizzes ENABLE ROW LEVEL SECURITY;

CREATE POLICY "students_manage_own_quizzes" ON student_quizzes
    FOR ALL USING (auth.uid() = user_id);

-- 4. Student exam results table - stores graded quiz results
CREATE TABLE IF NOT EXISTS student_exam_results (
    id UUID DEFAULT gen_random_uuid() PRIMARY KEY,
    user_id UUID REFERENCES auth.users(id) ON DELETE CASCADE NOT NULL,
    quiz_id TEXT NOT NULL,
    percent INTEGER NOT NULL,
    grade TEXT NOT NULL,
    weak_topics JSONB,
    developing_topics JSONB,
    strong_topics JSONB,
    reviewed_topics JSONB,
    reviewed_questions JSONB,
    created_at TIMESTAMPTZ DEFAULT now()
);

ALTER TABLE student_exam_results ENABLE ROW LEVEL SECURITY;

CREATE POLICY "students_manage_own_results" ON student_exam_results
    FOR ALL USING (auth.uid() = user_id);

-- 5. Indexes for performance
CREATE INDEX IF NOT EXISTS idx_student_documents_user_id ON student_documents(user_id);
CREATE INDEX IF NOT EXISTS idx_student_documents_doc_id ON student_documents(doc_id);
CREATE INDEX IF NOT EXISTS idx_student_quizzes_user_id ON student_quizzes(user_id);
CREATE INDEX IF NOT EXISTS idx_student_quizzes_quiz_id ON student_quizzes(quiz_id);
CREATE INDEX IF NOT EXISTS idx_student_exam_results_user_id ON student_exam_results(user_id);
CREATE INDEX IF NOT EXISTS idx_student_exam_results_quiz_id ON student_exam_results(quiz_id);

-- 6. Update timestamps trigger for student_profiles
CREATE OR REPLACE FUNCTION update_student_profiles_updated_at()
RETURNS TRIGGER AS $$
BEGIN
    NEW.updated_at = now();
    RETURN NEW;
END;
$$ LANGUAGE plpgsql;

CREATE TRIGGER update_student_profiles_updated_at_trigger
    BEFORE UPDATE ON student_profiles
    FOR EACH ROW
    EXECUTE FUNCTION update_student_profiles_updated_at();

-- 7. Row security policies for other tables (students can only see their own data)
-- student_documents already has policy above
-- student_quizzes already has policy above
-- student_exam_results already has policy above

-- 8. Enable realtime for these tables (optional but recommended)
-- This is configured in the Supabase dashboard, not via SQL

-- 9. Sample trigger for updated_at on other tables if needed
-- The app will handle timestamps via the API layer.

-- ============================================================
-- SECURITY NOTES:
-- - All tables use auth.uid() = user_id for RLS, ensuring data isolation
-- - The app (app.py) checks auth session via Supabase Auth before any API call
-- - Admin actions use the supabase Service Role key, bypassing RLS intentionally
-- - Never store secret keys in frontend JavaScript
-- ============================================================