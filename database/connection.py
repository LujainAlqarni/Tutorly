"""SQLite connection and schema for Tutorly.

Stores learner, assessment, conversation and execution-history records. RAG indexes live separately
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

CREATE TABLE IF NOT EXISTS orchestration_sessions(
 id TEXT PRIMARY KEY, version INTEGER NOT NULL, data TEXT NOT NULL,
 student_id INTEGER NOT NULL REFERENCES students(student_id), curriculum_version INTEGER NOT NULL);
CREATE TABLE IF NOT EXISTS orchestration_question_map(
 private_id TEXT PRIMARY KEY, canonical_id TEXT NOT NULL REFERENCES questions(question_id));
CREATE TABLE IF NOT EXISTS orchestration_skill_map(
 curriculum_id TEXT NOT NULL, version INTEGER NOT NULL, skill_key TEXT NOT NULL,
 canonical_id INTEGER NOT NULL REFERENCES skills(skill_id), PRIMARY KEY(curriculum_id,version,skill_key));

CREATE TABLE IF NOT EXISTS conversations(
 conversation_id TEXT PRIMARY KEY, student_id INTEGER NOT NULL REFERENCES students(student_id),
 orchestration_session_id TEXT REFERENCES orchestration_sessions(id), title TEXT NOT NULL,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 CHECK(length(trim(title))>0 AND length(title)<=256));
CREATE TABLE IF NOT EXISTS messages(
 message_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
 sequence INTEGER NOT NULL CHECK(sequence>0), role TEXT NOT NULL CHECK(role IN ('user','assistant','system','tool')),
 content TEXT NOT NULL CHECK(length(trim(content))>0 AND length(content)<=32768), client_message_id TEXT,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(conversation_id,sequence),
 UNIQUE(conversation_id,client_message_id));
CREATE TABLE IF NOT EXISTS agent_runs(
 run_id TEXT PRIMARY KEY, session_id TEXT REFERENCES orchestration_sessions(id), parent_run_id TEXT REFERENCES agent_runs(run_id),
 conversation_id TEXT REFERENCES conversations(conversation_id), message_id TEXT REFERENCES messages(message_id),
 batch_id TEXT, component TEXT NOT NULL CHECK(length(trim(component))>0), operation TEXT NOT NULL CHECK(length(trim(operation))>0),
 model TEXT, status TEXT NOT NULL CHECK(status IN ('running','succeeded','failed','rejected')),
 started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, finished_at TEXT, duration_ms INTEGER CHECK(duration_ms>=0),
 attempts INTEGER NOT NULL DEFAULT 1 CHECK(attempts>0), error_code TEXT,
 metadata TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(metadata) AND json_type(metadata)='object' AND length(CAST(metadata AS BLOB))<=16384), input_tokens INTEGER CHECK(input_tokens IS NULL OR (typeof(input_tokens)='integer' AND input_tokens>=0)),
 output_tokens INTEGER CHECK(output_tokens IS NULL OR (typeof(output_tokens)='integer' AND output_tokens>=0)), cost REAL CHECK(cost IS NULL OR cost>=0));
CREATE TABLE IF NOT EXISTS tool_calls(
 call_id TEXT PRIMARY KEY, agent_run_id TEXT NOT NULL REFERENCES agent_runs(run_id) ON DELETE CASCADE,
 name TEXT NOT NULL CHECK(length(trim(name))>0), status TEXT NOT NULL CHECK(status IN ('running','succeeded','failed','rejected')),
 started_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, finished_at TEXT, duration_ms INTEGER CHECK(duration_ms>=0),
 error_code TEXT, metadata TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(metadata) AND json_type(metadata)='object' AND length(CAST(metadata AS BLOB))<=16384));
CREATE INDEX IF NOT EXISTS idx_conversations_student ON conversations(student_id,updated_at);
CREATE INDEX IF NOT EXISTS idx_messages_conversation ON messages(conversation_id,sequence);
CREATE INDEX IF NOT EXISTS idx_runs_session ON agent_runs(session_id,started_at);
CREATE INDEX IF NOT EXISTS idx_runs_parent ON agent_runs(parent_run_id);
CREATE INDEX IF NOT EXISTS idx_toolcalls_run ON tool_calls(agent_run_id,started_at);

CREATE TABLE IF NOT EXISTS conversation_memory(
 conversation_id TEXT PRIMARY KEY REFERENCES conversations(conversation_id) ON DELETE CASCADE,
 revision INTEGER NOT NULL DEFAULT 0, through_sequence INTEGER NOT NULL DEFAULT 0,
 summary_json TEXT NOT NULL DEFAULT '[]' CHECK(json_valid(summary_json) AND json_type(summary_json)='array'),
 active_turn_token TEXT, active_request_key TEXT, turn_lease_until REAL,
 updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE TABLE IF NOT EXISTS conversation_memory_items(
 item_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
 kind TEXT NOT NULL CHECK(kind IN ('preference','goal','misconception','open_question')),
 memory_key TEXT NOT NULL, value TEXT NOT NULL, source_message_id TEXT NOT NULL REFERENCES messages(message_id),
 source_sequence INTEGER NOT NULL, active INTEGER NOT NULL CHECK(active IN (0,1)),
 action TEXT NOT NULL CHECK(action IN ('remember','forget')), supersedes_id TEXT REFERENCES conversation_memory_items(item_id),
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP);
CREATE UNIQUE INDEX IF NOT EXISTS idx_memory_active_key ON conversation_memory_items(conversation_id,memory_key) WHERE active=1;
CREATE INDEX IF NOT EXISTS idx_memory_item_history ON conversation_memory_items(conversation_id,memory_key,source_sequence);
CREATE TABLE IF NOT EXISTS conversation_memory_jobs(
 job_id TEXT PRIMARY KEY, conversation_id TEXT NOT NULL REFERENCES conversations(conversation_id) ON DELETE CASCADE,
 target_sequence INTEGER NOT NULL, state TEXT NOT NULL CHECK(state IN ('pending','running','succeeded','failed')),
 attempts INTEGER NOT NULL DEFAULT 0, lease_token TEXT, lease_until REAL, expected_revision INTEGER,
 checkpoint_json TEXT NOT NULL DEFAULT '{}' CHECK(json_valid(checkpoint_json) AND json_type(checkpoint_json)='object'),
 error_code TEXT, available_at REAL NOT NULL DEFAULT 0, started_at TEXT,
 created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
 UNIQUE(conversation_id,target_sequence));
CREATE INDEX IF NOT EXISTS idx_memory_jobs_ready ON conversation_memory_jobs(state,available_at,created_at);
"""

# Columns added after the first version of the schema. CREATE TABLE IF NOT EXISTS
# never alters an existing table, so an old tutorly.db gets these via ALTER TABLE.
MIGRATIONS = [
    ("attempts", "session_id", "INTEGER REFERENCES sessions(session_id)"),
    ("skill_progress", "mastery", "REAL NOT NULL DEFAULT 0"),
    ("skill_progress", "rounds", "INTEGER NOT NULL DEFAULT 0"),
    ("messages", "turn_state", "TEXT NOT NULL DEFAULT 'complete' CHECK(turn_state IN ('pending','complete','interrupted'))"),
    ("messages", "reply_to_id", "TEXT REFERENCES messages(message_id)"),
    # NULL for learners created before passwords; they set one on their first sign-in.
    ("students", "password_hash", "TEXT"),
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
        # Serialize first-run migrations across service workers as well as normal writes.
        conn.executescript('BEGIN IMMEDIATE;\n'+SCHEMA)
        for table, column, definition in MIGRATIONS:
            existing = {r["name"] for r in conn.execute(f"PRAGMA table_info({table})")}
            if column not in existing:
                conn.execute(f"ALTER TABLE {table} ADD COLUMN {column} {definition}")


if __name__ == "__main__":
    init_db()
    print(f"Database ready: {DB_PATH}")
