"""SQLite connection and schema for Tutorly.

Stores learner/question/attempt data only. RAG indexes live separately
in data/rag_stores and are never kept in this database.
"""

import os
import sqlite3
from contextlib import contextmanager
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parents[1]

# Override with TUTORLY_DB_PATH (useful for tests).
DB_PATH = Path(os.getenv("TUTORLY_DB_PATH", BASE_DIR / "data" / "tutorly.db"))

SCHEMA = """
CREATE TABLE IF NOT EXISTS students (
    student_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    name        TEXT NOT NULL,
    created_at  TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
);

CREATE TABLE IF NOT EXISTS skills (
    skill_id            INTEGER PRIMARY KEY AUTOINCREMENT,
    subject             TEXT NOT NULL,
    skill_name          TEXT NOT NULL,
    learning_objective  TEXT,
    UNIQUE (subject, skill_name)
);

CREATE TABLE IF NOT EXISTS questions (
    question_id       TEXT PRIMARY KEY,
    skill_id          INTEGER NOT NULL REFERENCES skills(skill_id),
    difficulty        TEXT NOT NULL CHECK (difficulty IN ('easy','medium','hard')),
    question_type     TEXT NOT NULL CHECK (question_type IN ('MCQ','TRUE_FALSE')),
    question_text     TEXT NOT NULL,
    options           TEXT NOT NULL,          -- JSON list
    correct_answer    TEXT NOT NULL,
    explanation       TEXT,
    evidence          TEXT,
    source            TEXT,
    status            TEXT NOT NULL DEFAULT 'pending'
                      CHECK (status IN ('pending','approved','rejected')),
    rejection_reason  TEXT,
    created_at        TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    UNIQUE (skill_id, difficulty, question_text)
);

-- One row per practice round (the app saves a round when its last question is answered).
CREATE TABLE IF NOT EXISTS sessions (
    session_id   INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id   INTEGER NOT NULL REFERENCES students(student_id),
    skill_id     INTEGER NOT NULL REFERENCES skills(skill_id),
    difficulty   TEXT NOT NULL,
    started_at   TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    finished_at  TEXT,
    score        INTEGER,
    total        INTEGER
);

CREATE TABLE IF NOT EXISTS attempts (
    attempt_id      INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id      INTEGER NOT NULL REFERENCES students(student_id),
    question_id     TEXT NOT NULL REFERENCES questions(question_id),
    student_answer  TEXT NOT NULL,
    is_correct      INTEGER NOT NULL CHECK (is_correct IN (0,1)),
    answered_at     TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    session_id      INTEGER REFERENCES sessions(session_id)
);

CREATE TABLE IF NOT EXISTS skill_progress (
    student_id          INTEGER NOT NULL REFERENCES students(student_id),
    skill_id            INTEGER NOT NULL REFERENCES skills(skill_id),
    current_difficulty  TEXT NOT NULL DEFAULT 'easy'
                        CHECK (current_difficulty IN ('easy','medium','hard')),
    mastery             REAL NOT NULL DEFAULT 0,
    rounds              INTEGER NOT NULL DEFAULT 0,
    updated_at          TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    PRIMARY KEY (student_id, skill_id)
);

CREATE INDEX IF NOT EXISTS idx_attempts_student ON attempts(student_id, attempt_id);
CREATE INDEX IF NOT EXISTS idx_questions_lookup ON questions(skill_id, difficulty, status);
"""

# Columns added after the first version of the schema. CREATE TABLE IF NOT EXISTS
# never alters an existing table, so an old tutorly.db gets these via ALTER TABLE.
MIGRATIONS = [
    ("attempts", "session_id", "INTEGER REFERENCES sessions(session_id)"),
    ("skill_progress", "mastery", "REAL NOT NULL DEFAULT 0"),
    ("skill_progress", "rounds", "INTEGER NOT NULL DEFAULT 0"),
]


@contextmanager
def get_connection(db_path=None):
    """Open a connection (foreign keys on, dict-like rows).

    Commits on success, rolls back on error, always closes. Existing callers
    keep using `with get_connection() as conn:` unchanged.
    """
    path = Path(db_path) if db_path is not None else DB_PATH
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def init_db(db_path=None):
    """Create all tables if they don't exist and add any missing columns. Safe to repeat."""
    with get_connection(db_path) as conn:
        conn.executescript(SCHEMA)
        for table, column, definition in MIGRATIONS:
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            if column not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


if __name__ == "__main__":
    init_db()
    print(f"Database ready: {DB_PATH}")