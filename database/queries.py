"""Database operations for Tutorly - the single place that reads and writes the database.

Agents never write SQL. The app (or an orchestrator) calls an agent, then passes its
output to one of these functions.

Sections (who uses what):
  1. Students ............ Frontend
  2. Skills / curriculum . Curriculum Agent, Question Writer, Adaptation, Frontend
  3. Questions ........... Question Writer (save), Verifier (review), Assessment (serve)
  4. Rounds and answers .. Assessment Engine (finish_session, or submit_answer one by one)
  5. Progress ............ Assessment (mastery), Adaptation (difficulty, performance)
  6. Reports ............. Tutor Agent, Frontend

Two ways to record answers (both write to `attempts`):
  - round-based:  start_session -> finish_session   (what app.py uses; also updates mastery)
  - per answer:   submit_answer                     (does NOT update mastery)
Pick one per feature so they never disagree.
"""

import json
import uuid

from database.connection import get_connection, init_db

try:  # optional static skill map, seeded by setup() when the file exists
    from database.curriculum import CURRICULUM
except ImportError:
    CURRICULUM = {}

DIFFICULTIES = ["easy", "medium", "hard"]
QUESTION_TYPES = ["MCQ", "TRUE_FALSE"]
VALID_STATUSES = {"pending", "approved", "rejected"}
MASTERED = 0.8   # a skill counts as learned at this mastery

# Mastery (0.0-1.0) after a finished round. Acing an easy round must not count as
# full mastery, so the best possible value is capped by the round's difficulty.
# The Assessment Engine owner can replace update_mastery() below.
DIFFICULTY_CAP = {"easy": 0.6, "medium": 0.85, "hard": 1.0}
SMOOTHING = 0.5  # weight of the newest round once the skill has history


def update_mastery(old: float, score: int, total: int, difficulty: str, first_round: bool) -> float:
    if total <= 0:
        return old
    evidence = (score / total) * DIFFICULTY_CAP[difficulty]
    if first_round:  # quick check: take it as the starting estimate
        return round(evidence, 3)
    return round((1 - SMOOTHING) * old + SMOOTHING * evidence, 3)


def setup():
    """Create/migrate tables and seed the static curriculum. Safe to call on every rerun."""
    init_db()
    seed_curriculum(CURRICULUM)


# =====================================================
# 1. Students  (Frontend)
# =====================================================


def create_student(name: str) -> int:
    init_db()
    with get_connection() as conn:
        cursor = conn.execute("INSERT INTO students (name) VALUES (?)", (name,))
        return cursor.lastrowid


def get_or_create_student(name: str) -> dict:
    """Login: same name (any capitalisation) returns the same student."""
    name = name.strip()
    if not name:
        raise ValueError("name is empty")
    with get_connection() as conn:
        row = conn.execute(
            "SELECT student_id, name FROM students WHERE lower(name) = lower(?)", (name,)
        ).fetchone()
        if row is None:
            cur = conn.execute("INSERT INTO students (name) VALUES (?)", (name,))
            return {"id": cur.lastrowid, "name": name}
        return {"id": row["student_id"], "name": row["name"]}


# =====================================================
# 2. Skills / curriculum  (Curriculum Agent writes; others read)
# =====================================================


def get_or_create_skill(subject: str, skill_name: str, learning_objective: str = "") -> int:
    """Return the skill_id for (subject, skill_name), creating it if needed."""
    init_db()
    with get_connection() as conn:
        conn.execute(
            "INSERT OR IGNORE INTO skills (subject, skill_name, learning_objective) "
            "VALUES (?, ?, ?)",
            (subject, skill_name, learning_objective),
        )
        row = conn.execute(
            "SELECT skill_id FROM skills WHERE subject = ? AND skill_name = ?",
            (subject, skill_name),
        ).fetchone()
        return row["skill_id"]


def seed_curriculum(curriculum: dict):
    """Insert/update skills from {subject: [(skill_name, learning_objective), ...]}.

    Insert order = prerequisite order (skill_id decides the order of list_skills),
    so list each subject's skills earliest prerequisite first.
    """
    with get_connection() as conn:
        for subject, skills in curriculum.items():
            for name, objective in skills:
                conn.execute(
                    "INSERT INTO skills (subject, skill_name, learning_objective) VALUES (?, ?, ?) "
                    "ON CONFLICT (subject, skill_name) DO UPDATE SET "
                    "learning_objective = excluded.learning_objective",
                    (subject, name, objective),
                )


def get_skill(skill_id: int):
    """One skill (no student data) or None."""
    with get_connection() as conn:
        r = conn.execute("SELECT * FROM skills WHERE skill_id = ?", (skill_id,)).fetchone()
    if r is None:
        return None
    return {"id": r["skill_id"], "subject": r["subject"], "name": r["skill_name"],
            "learning_objective": r["learning_objective"] or ""}


def list_subjects() -> list:
    with get_connection() as conn:
        rows = conn.execute("SELECT DISTINCT subject FROM skills ORDER BY subject").fetchall()
    return [r["subject"] for r in rows]


def list_skills(subject: str, student_id: int) -> list:
    """Skills of a subject in curriculum order, with this student's mastery and answer count."""
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT s.skill_id, s.subject, s.skill_name, s.learning_objective,
                      COALESCE(p.mastery, 0) AS mastery,
                      COALESCE(p.rounds, 0) AS rounds,
                      COALESCE(p.current_difficulty, 'easy') AS current_difficulty,
                      (SELECT COUNT(*) FROM attempts a
                         JOIN questions q ON q.question_id = a.question_id
                        WHERE a.student_id = ? AND q.skill_id = s.skill_id) AS attempts
               FROM skills s
               LEFT JOIN skill_progress p
                      ON p.skill_id = s.skill_id AND p.student_id = ?
               WHERE s.subject = ?
               ORDER BY s.skill_id""",
            (student_id, student_id, subject),
        ).fetchall()
    return [
        {"id": r["skill_id"], "subject": r["subject"], "name": r["skill_name"],
         "learning_objective": r["learning_objective"] or "",
         "mastery": r["mastery"], "attempts": r["attempts"],
         "rounds": r["rounds"], "current_difficulty": r["current_difficulty"]}
        for r in rows
    ]


# =====================================================
# 3. Questions
# =====================================================


def _question_dict(r) -> dict:
    return {
        "id": r["question_id"], "skill_id": r["skill_id"], "difficulty": r["difficulty"],
        "question_type": r["question_type"], "question": r["question_text"],
        "options": json.loads(r["options"]), "correct_answer": r["correct_answer"],
        "explanation": r["explanation"], "evidence": r["evidence"],
        "status": r["status"], "rejection_reason": r["rejection_reason"],
    }


def save_questions(skill_id, difficulty, question_type, questions,
                   status="approved", reasons=None) -> list:
    """Store a Question Writer batch (pydantic objects or dicts); return them as dicts with ids.

    status:  'approved' (default), 'pending' (a Verifier will review later) or 'rejected'.
    reasons: optional rejection reasons, one per question.
    A question already stored (same skill, difficulty, text) is not duplicated; an existing
    'approved' question keeps its status, anything else takes the new status.
    """
    if status not in VALID_STATUSES:
        raise ValueError(f"status must be one of {VALID_STATUSES}")
    difficulty, question_type = difficulty.lower(), question_type.upper()
    saved = []
    with get_connection() as conn:
        for i, item in enumerate(questions):
            q = item if isinstance(item, dict) else item.model_dump()
            conn.execute(
                """INSERT INTO questions
                   (question_id, skill_id, difficulty, question_type, question_text, options,
                    correct_answer, explanation, evidence, status, rejection_reason)
                   VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                   ON CONFLICT (skill_id, difficulty, question_text) DO UPDATE SET
                       status = excluded.status, rejection_reason = excluded.rejection_reason
                   WHERE questions.status != 'approved'""",
                ("q_" + uuid.uuid4().hex[:10], skill_id, difficulty, question_type, q["question"],
                 json.dumps(q["options"], ensure_ascii=False), q["correct_answer"],
                 q.get("explanation"), q.get("evidence"), status,
                 reasons[i] if reasons else None),
            )
            row = conn.execute(
                "SELECT * FROM questions WHERE skill_id = ? AND difficulty = ? AND question_text = ?",
                (skill_id, difficulty, q["question"]),
            ).fetchone()
            saved.append(_question_dict(row))
    return saved


def save_question_batch(batch, subject: str, skill_name: str, difficulty: str,
                        question_type: str, learning_objective: str = "",
                        source: str = None) -> list:
    """Original contract: save a QuestionBatch (or dict) as 'pending'. Returns question_ids."""
    questions = batch.questions if hasattr(batch, "questions") else batch["questions"]
    skill_id = get_or_create_skill(subject, skill_name, learning_objective)
    saved = save_questions(skill_id, difficulty, question_type, questions, status="pending")
    if source:
        with get_connection() as conn:
            for q in saved:
                conn.execute("UPDATE questions SET source = ? WHERE question_id = ?",
                             (source, q["id"]))
    return [q["id"] for q in saved]


def get_question(question_id: str):
    """One full question or None."""
    with get_connection() as conn:
        r = conn.execute("SELECT * FROM questions WHERE question_id = ?", (question_id,)).fetchone()
    return _question_dict(r) if r else None


def count_questions(skill_id: int, difficulty: str, question_type: str, status: str = "approved") -> int:
    """How many questions are stored (lets the app decide whether to generate more)."""
    with get_connection() as conn:
        return conn.execute(
            "SELECT COUNT(*) AS n FROM questions "
            "WHERE skill_id = ? AND difficulty = ? AND question_type = ? AND status = ?",
            (skill_id, difficulty.lower(), question_type.upper(), status),
        ).fetchone()["n"]


def list_pending_questions(skill_id: int = None, limit: int = 50) -> list:
    """Questions waiting for the Verifier (oldest first)."""
    sql, params = "SELECT * FROM questions WHERE status = 'pending'", []
    if skill_id is not None:
        sql += " AND skill_id = ?"
        params.append(skill_id)
    sql += " ORDER BY created_at, question_id LIMIT ?"
    params.append(limit)
    with get_connection() as conn:
        rows = conn.execute(sql, params).fetchall()
    return [_question_dict(r) for r in rows]


def set_question_status(question_id: str, status: str, reason: str = None):
    """Verifier calls this: 'approved' or 'rejected' (with a reason)."""
    if status not in VALID_STATUSES:
        raise ValueError(f"status must be one of {VALID_STATUSES}")
    with get_connection() as conn:
        cursor = conn.execute(
            "UPDATE questions SET status = ?, rejection_reason = ? WHERE question_id = ?",
            (status, reason, question_id),
        )
        if cursor.rowcount == 0:
            raise ValueError(f"Unknown question_id: {question_id}")


def get_unseen_questions(student_id, skill_id, difficulty, question_type, limit) -> list:
    """Approved questions this student has not answered yet.

    Returns full rows including correct_answer, because the app grades in code.
    """
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT * FROM questions
               WHERE skill_id = ? AND difficulty = ? AND question_type = ? AND status = 'approved'
                 AND question_id NOT IN (SELECT question_id FROM attempts WHERE student_id = ?)
               ORDER BY RANDOM() LIMIT ?""",
            (skill_id, difficulty.lower(), question_type.upper(), student_id, limit),
        ).fetchall()
    return [_question_dict(r) for r in rows]


def get_questions_for_student(student_id: int, skill_id: int, difficulty: str, limit: int = 5) -> list:
    """Approved, unanswered questions WITHOUT correct_answer/explanation/evidence,
    so a UI that grades through submit_answer cannot leak the answer."""
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT * FROM questions
               WHERE skill_id = ? AND difficulty = ? AND status = 'approved'
                 AND question_id NOT IN (SELECT question_id FROM attempts WHERE student_id = ?)
               ORDER BY created_at, question_id LIMIT ?""",
            (skill_id, difficulty.lower(), student_id, limit),
        ).fetchall()
    return [
        {"question_id": r["question_id"], "skill_id": r["skill_id"], "difficulty": r["difficulty"],
         "question_type": r["question_type"], "question": r["question_text"],
         "options": json.loads(r["options"])}
        for r in rows
    ]


# =====================================================
# 4. Rounds and answers  (Assessment Engine)
# =====================================================


def start_session(student_id, skill_id, difficulty) -> int:
    """Open a practice round; returns session_id."""
    with get_connection() as conn:
        cur = conn.execute(
            "INSERT INTO sessions (student_id, skill_id, difficulty) VALUES (?, ?, ?)",
            (student_id, skill_id, difficulty.lower()),
        )
        return cur.lastrowid


def get_session(session_id: int):
    with get_connection() as conn:
        r = conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
    return dict(r) if r else None


def finish_session(session_id, results) -> dict:
    """Save a finished round: attempts, score, new mastery. One transaction.

    results: [{"question_id", "selected", "is_correct"}, ...]
    Returns {"score", "total", "mastery"}.
    """
    with get_connection() as conn:
        s = conn.execute("SELECT * FROM sessions WHERE session_id = ?", (session_id,)).fetchone()
        if s is None:
            raise ValueError(f"Unknown session_id: {session_id}")
        if s["finished_at"] is not None:
            raise ValueError("This session is already finished.")

        sid, skill_id = s["student_id"], s["skill_id"]
        prior = conn.execute(
            """SELECT COUNT(*) AS n FROM attempts a JOIN questions q ON q.question_id = a.question_id
               WHERE a.student_id = ? AND q.skill_id = ?""", (sid, skill_id)).fetchone()["n"]

        for r in results:
            conn.execute(
                "INSERT INTO attempts (student_id, question_id, student_answer, is_correct, session_id) "
                "VALUES (?, ?, ?, ?, ?)",
                (sid, r["question_id"], r["selected"], int(r["is_correct"]), session_id),
            )
        score, total = sum(1 for r in results if r["is_correct"]), len(results)

        p = conn.execute(
            "SELECT mastery, rounds FROM skill_progress WHERE student_id = ? AND skill_id = ?",
            (sid, skill_id)).fetchone()
        old = p["mastery"] if p else 0.0
        rounds = p["rounds"] if p else 0
        mastery = update_mastery(old, score, total, s["difficulty"], first_round=(prior == 0))

        conn.execute(
            """INSERT INTO skill_progress (student_id, skill_id, current_difficulty, mastery, rounds)
               VALUES (?, ?, ?, ?, ?)
               ON CONFLICT (student_id, skill_id) DO UPDATE SET
                   current_difficulty = excluded.current_difficulty, mastery = excluded.mastery,
                   rounds = excluded.rounds, updated_at = CURRENT_TIMESTAMP""",
            (sid, skill_id, s["difficulty"], mastery, rounds + 1),
        )
        conn.execute(
            "UPDATE sessions SET finished_at = CURRENT_TIMESTAMP, score = ?, total = ? "
            "WHERE session_id = ?", (score, total, session_id))
    return {"score": score, "total": total, "mastery": mastery}


def submit_answer(student_id: int, question_id: str, student_answer: str, session_id: int = None) -> dict:
    """Per-answer flow: grade deterministically, record the attempt, return the Tutor payload.
    Does not change mastery (use finish_session for that)."""
    with get_connection() as conn:
        q = conn.execute(
            """SELECT q.*, s.skill_name FROM questions q
               JOIN skills s ON s.skill_id = q.skill_id
               WHERE q.question_id = ?""",
            (question_id,),
        ).fetchone()
        if q is None:
            raise ValueError(f"Unknown question_id: {question_id}")
        if q["status"] != "approved":
            raise ValueError(f"Question {question_id} is not approved.")
        if conn.execute("SELECT 1 FROM attempts WHERE student_id = ? AND question_id = ?",
                        (student_id, question_id)).fetchone():
            raise ValueError("This student already answered this question.")

        is_correct = student_answer.strip() == q["correct_answer"].strip()
        conn.execute(
            "INSERT INTO attempts (student_id, question_id, student_answer, is_correct, session_id) "
            "VALUES (?, ?, ?, ?, ?)",
            (student_id, question_id, student_answer, int(is_correct), session_id),
        )

    # Same shape as contract section 2.7 (Assessment -> Tutor / Frontend)
    return {
        "question_id": question_id,
        "question": q["question_text"],
        "student_answer": student_answer,
        "correct_answer": q["correct_answer"],
        "is_correct": is_correct,
        "explanation": q["explanation"],
        "evidence": q["evidence"],
        "skill_name": q["skill_name"],
        "difficulty": q["difficulty"],
    }


# =====================================================
# 5. Progress and adaptation  (Assessment writes mastery; Adaptation reads)
# =====================================================


def get_skill_progress(student_id: int, skill_id: int) -> dict:
    """Stored standing on one skill (defaults when the student has not started it)."""
    with get_connection() as conn:
        p = conn.execute(
            "SELECT current_difficulty, mastery, rounds FROM skill_progress "
            "WHERE student_id = ? AND skill_id = ?", (student_id, skill_id)).fetchone()
    if p is None:
        return {"current_difficulty": "easy", "mastery": 0.0, "rounds": 0}
    return dict(p)


def get_performance(student_id: int, skill_id: int, window: int = 5) -> dict:
    """Performance over the student's last `window` answers on a skill.

    Computed from attempts each time, never stored, so it can't go stale.
    Accuracy is a percentage (0-100).
    """
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT a.is_correct FROM attempts a
               JOIN questions q ON q.question_id = a.question_id
               WHERE a.student_id = ? AND q.skill_id = ?
               ORDER BY a.attempt_id DESC LIMIT ?""",
            (student_id, skill_id, window),
        ).fetchall()
        progress = conn.execute(
            "SELECT current_difficulty FROM skill_progress "
            "WHERE student_id = ? AND skill_id = ?", (student_id, skill_id)).fetchone()
        skill = conn.execute(
            "SELECT skill_name FROM skills WHERE skill_id = ?", (skill_id,)).fetchone()

    results = [bool(r["is_correct"]) for r in rows]  # newest first
    total, correct = len(results), sum(results)
    streak = 0
    for outcome in results:
        if not outcome:
            break
        streak += 1
    return {
        "skill_name": skill["skill_name"] if skill else None,
        "total_questions": total,
        "correct_answers": correct,
        "accuracy": round(100 * correct / total, 1) if total else 0,
        "recent_performance": list(reversed(results[:3])),  # oldest -> newest
        "streak": streak,
        "current_difficulty": progress["current_difficulty"] if progress else "easy",
    }


def get_recent_sessions(student_id: int, skill_id: int, limit: int = 5) -> list:
    """Last finished rounds on a skill, newest first: [{difficulty, score, total, finished_at}]."""
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT session_id, difficulty, score, total, finished_at FROM sessions
               WHERE student_id = ? AND skill_id = ? AND finished_at IS NOT NULL
               ORDER BY session_id DESC LIMIT ?""",
            (student_id, skill_id, limit)).fetchall()
    return [dict(r) for r in rows]


def set_current_difficulty(student_id: int, skill_id: int, difficulty: str):
    """Adaptation calls this after deciding the next difficulty."""
    difficulty = difficulty.lower()
    if difficulty not in DIFFICULTIES:
        raise ValueError(f"difficulty must be one of {DIFFICULTIES}")
    with get_connection() as conn:
        conn.execute(
            """INSERT INTO skill_progress (student_id, skill_id, current_difficulty)
               VALUES (?, ?, ?)
               ON CONFLICT (student_id, skill_id) DO UPDATE SET
                   current_difficulty = excluded.current_difficulty,
                   updated_at = CURRENT_TIMESTAMP""",
            (student_id, skill_id, difficulty),
        )


# =====================================================
# 6. Reports  (Tutor Agent, Frontend)
# =====================================================


def get_wrong_answers(student_id: int, skill_id: int, limit: int = 5) -> list:
    """The student's most recent wrong answers on a skill, for the Tutor to personalise feedback."""
    with get_connection() as conn:
        rows = conn.execute(
            """SELECT q.question_text, a.student_answer, q.correct_answer, q.explanation, q.evidence
               FROM attempts a JOIN questions q ON q.question_id = a.question_id
               WHERE a.student_id = ? AND q.skill_id = ? AND a.is_correct = 0
               ORDER BY a.attempt_id DESC LIMIT ?""",
            (student_id, skill_id, limit)).fetchall()
    return [{"question": r["question_text"], "your_answer": r["student_answer"],
             "right": r["correct_answer"], "explanation": r["explanation"],
             "evidence": r["evidence"]} for r in rows]


def get_student_report(student_id: int, subject: str) -> dict:
    """Overview for one subject: per-skill standing, strengths, weaknesses, overall mastery."""
    skills = list_skills(subject, student_id)
    tried = [s for s in skills if s["attempts"] > 0]
    return {
        "subject": subject,
        "skills": skills,
        "overall_mastery": round(sum(s["mastery"] for s in skills) / len(skills), 3) if skills else 0.0,
        "strengths": [s["name"] for s in tried if s["mastery"] >= MASTERED],
        "weaknesses": [s["name"] for s in tried if s["mastery"] < 0.4],
        "not_started": [s["name"] for s in skills if s["attempts"] == 0],
    }