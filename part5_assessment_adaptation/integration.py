"""Part 5 integration layer: the functions the backend calls.

This file does not change any Part 5 rule. It only:
  * converts teammates' outputs into Part 5 objects
      - Part 2 (Question Writer) question + Part 4 (Verifier) decision -> Question
      - Part 3 (Curriculum Agent) curriculum -> ordered skill IDs + prerequisites
  * saves / restores StudentState as plain JSON for the backend's storage
  * offers four backend functions that never mutate their inputs:
      plan_next_batch(), prepare_batch(), submit_batch(), get_progress()

Every grading and difficulty decision still comes from assessment.py.
"""
from __future__ import annotations

import re
from copy import deepcopy
from fractions import Fraction
from typing import Dict, List, Optional, Tuple

try:  # works both as a package (repo root) and from inside this folder
    from .assessment import (BATCH_SIZE, Attempt, Difficulty, Question, StudentState,
                             choose_next_skill, complete_batch, performance_summary)
    from .tutor_handoff import payload_from_part5
except ImportError:  # pragma: no cover - exercised when run from this folder
    from assessment import (BATCH_SIZE, Attempt, Difficulty, Question, StudentState,
                            choose_next_skill, complete_batch, performance_summary)
    from tutor_handoff import payload_from_part5

STATE_SCHEMA_VERSION = 1
LETTERS = ("A", "B", "C", "D")
_ATTEMPT_FIELDS = ("question_id", "skill_id", "difficulty", "selected_option",
                   "correct_option", "correct")


# ---------------------------------------------------------------------------
# 1. Student state <-> JSON (for the backend / database step)
# ---------------------------------------------------------------------------

def state_to_dict(state: StudentState) -> dict:
    """Turn a StudentState into JSON-safe data the backend can store."""
    return {
        "schema_version": STATE_SCHEMA_VERSION,
        "attempts": [{"question_id": a.question_id, "skill_id": a.skill_id,
                      "difficulty": Difficulty(a.difficulty).value,
                      "selected_option": a.selected_option,
                      "correct_option": a.correct_option, "correct": a.correct}
                     for a in state.attempts],
        "difficulty_by_skill": {skill: Difficulty(level).value
                                for skill, level in state.difficulty_by_skill.items()},
    }


def state_from_dict(data: Optional[dict]) -> StudentState:
    """Rebuild a StudentState from stored JSON, rejecting corrupted data.

    ``None`` or ``{}`` means a new student. Data without ``schema_version`` is
    accepted when it has the same two keys (the orchestrator branch stores that shape).
    """
    if data is None or data == {}:
        return StudentState()
    if not isinstance(data, dict):
        raise ValueError("Stored state must be a JSON object")
    version = data.get("schema_version", STATE_SCHEMA_VERSION)
    if version != STATE_SCHEMA_VERSION:
        raise ValueError("Unsupported stored state version")
    attempts_data = data.get("attempts", [])
    levels_data = data.get("difficulty_by_skill", {})
    if not isinstance(attempts_data, list) or not isinstance(levels_data, dict):
        raise ValueError("Stored state has the wrong structure")

    attempts: List[Attempt] = []
    for raw in attempts_data:
        if not isinstance(raw, dict) or set(raw) != set(_ATTEMPT_FIELDS):
            raise ValueError("Stored attempt has missing or unknown fields")
        if not all(isinstance(raw[k], str) and raw[k] for k in
                   ("question_id", "skill_id", "selected_option", "correct_option")):
            raise ValueError("Stored attempt has empty or non-text identifiers")
        if raw["selected_option"] not in LETTERS or raw["correct_option"] not in LETTERS:
            raise ValueError("Stored attempt has an invalid option letter")
        if type(raw["correct"]) is not bool:
            raise ValueError("Stored attempt correctness must be true/false")
        if raw["correct"] != (raw["selected_option"] == raw["correct_option"]):
            raise ValueError("Stored attempt correctness does not match its answers")
        attempts.append(Attempt(raw["question_id"], raw["skill_id"], _difficulty(raw["difficulty"]),
                                raw["selected_option"], raw["correct_option"], raw["correct"]))
    levels = {}
    for skill, level in levels_data.items():
        if not isinstance(skill, str) or not skill:
            raise ValueError("Stored skill ID must be text")
        levels[skill] = _difficulty(level)
    return StudentState(attempts=attempts, difficulty_by_skill=levels)


def _difficulty(value) -> Difficulty:
    try:
        return Difficulty(value.strip().lower() if isinstance(value, str) else value)
    except ValueError:
        raise ValueError("Difficulty must be easy, medium or hard") from None


# ---------------------------------------------------------------------------
# 2. Part 2 + Part 4 -> verified Part 5 Question
# ---------------------------------------------------------------------------

def _option_key(text: str) -> str:
    """Normalize an option the way the Action Plan describes (spaces, case, 0.5 == 1/2)."""
    key = " ".join(text.split()).casefold()
    try:
        return "number:" + str(Fraction(re.sub(r"\s*/\s*", "/", key)))
    except (ValueError, ZeroDivisionError):
        return key


def question_from_pipeline(question: dict, verification: Optional[dict], *,
                           skill_id: str, difficulty: str) -> Question:
    """Build a gradable Question from a Question Writer item and its Verifier decision.

    question:     Part 2 output item plus the pipeline's ``question_id``:
                  {"question_id", "question", "options" (4 texts), "correct_answer" (text),
                   "explanation", "evidence", optional "sources"}
    verification: Part 4 decision for the same ID: {"question_id", "status", ...}

    Only status == "approved" is accepted. Having an answer key is never enough.
    """
    if not isinstance(question, dict):
        raise ValueError("Question must be a dictionary")
    question_id = question.get("question_id")
    if not isinstance(question_id, str) or not question_id.strip():
        raise ValueError("Question needs a question_id")
    if not isinstance(verification, dict):
        raise ValueError(f"Question {question_id} has no verification result")
    if verification.get("question_id") != question_id:
        raise ValueError(f"Verification belongs to a different question than {question_id}")
    if verification.get("status") != "approved":
        raise ValueError(f"Question {question_id} was not approved by the Verifier")
    if not isinstance(skill_id, str) or not skill_id.strip():
        raise ValueError("skill_id is required")

    prompt = question.get("question")
    options = question.get("options")
    answer = question.get("correct_answer")
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError(f"Question {question_id} has no text")
    if (not isinstance(options, list) or len(options) != 4 or
            any(not isinstance(o, str) or not o.strip() for o in options)):
        raise ValueError(f"Question {question_id} must have exactly four non-empty options")
    keys = [_option_key(o) for o in options]
    if len(set(keys)) != 4:
        raise ValueError(f"Question {question_id} has duplicate or equivalent options")
    if not isinstance(answer, str) or _option_key(answer) not in keys:
        raise ValueError(f"Question {question_id}: correct answer is not one of the options")

    sources = question.get("sources") or verification.get("sources") or []
    first = sources[0] if isinstance(sources, list) and sources and isinstance(sources[0], dict) else {}
    return Question(
        question_id=question_id,
        skill_id=skill_id,
        difficulty=_difficulty(difficulty),
        prompt=prompt,
        options=dict(zip(LETTERS, options)),
        correct_option=LETTERS[keys.index(_option_key(answer))],
        source_id=str(first.get("locator") or ""),
        source_passage=str(question.get("evidence") or ""),
        source_url=str(first.get("source") or ""),
        explanation=str(question.get("explanation") or ""),
        verified=True,
    )


# ---------------------------------------------------------------------------
# 3. Part 3 curriculum -> skill order + prerequisites
# ---------------------------------------------------------------------------

def skill_map_from_curriculum(curriculum) -> Tuple[List[str], Dict[str, List[str]]]:
    """Read skill IDs and prerequisites from a Curriculum Agent curriculum.

    Accepts the Curriculum dict (or a Pydantic model with model_dump()). Skills keep
    the order the curriculum lists them in; a prerequisite is moved before the skill
    that needs it. Unknown, duplicate or circular prerequisites are rejected.
    """
    if hasattr(curriculum, "model_dump"):
        curriculum = curriculum.model_dump()
    if not isinstance(curriculum, dict) or not isinstance(curriculum.get("topics"), list):
        raise ValueError("Curriculum must contain a list of topics")
    authored: List[str] = []
    prerequisites: Dict[str, List[str]] = {}
    for topic in curriculum["topics"]:
        if not isinstance(topic, dict) or not isinstance(topic.get("skills"), list):
            raise ValueError("Every topic must contain a list of skills")
        for skill in topic["skills"]:
            skill_id = skill.get("id") if isinstance(skill, dict) else None
            if not isinstance(skill_id, str) or not skill_id.strip():
                raise ValueError("Every skill needs a text id")
            if skill_id in prerequisites:
                raise ValueError(f"Duplicate skill id: {skill_id}")
            parents = skill.get("prerequisites", []) or []
            if not isinstance(parents, list) or any(not isinstance(p, str) for p in parents):
                raise ValueError(f"Prerequisites of {skill_id} must be a list of skill ids")
            if len(parents) != len(set(parents)):
                raise ValueError(f"Duplicate prerequisite listed for {skill_id}")
            authored.append(skill_id)
            prerequisites[skill_id] = list(parents)
    if not authored:
        raise ValueError("Curriculum has no skills")
    for skill_id, parents in prerequisites.items():
        for parent in parents:
            if parent not in prerequisites:
                raise ValueError(f"{skill_id} needs unknown prerequisite {parent}")

    ordered: List[str] = []
    done, visiting = set(), set()

    def visit(skill_id: str) -> None:
        if skill_id in done:
            return
        if skill_id in visiting:
            raise ValueError("Circular prerequisite chain in curriculum")
        visiting.add(skill_id)
        for parent in prerequisites[skill_id]:
            visit(parent)
        visiting.discard(skill_id)
        done.add(skill_id)
        ordered.append(skill_id)

    for skill_id in authored:
        visit(skill_id)
    return ordered, prerequisites


# ---------------------------------------------------------------------------
# 4. Backend functions
# ---------------------------------------------------------------------------

def plan_next_batch(state_data: Optional[dict], curriculum) -> dict:
    """Which skill and difficulty the next five-question batch should use."""
    state = state_from_dict(deepcopy(state_data))
    ordered, prerequisites = skill_map_from_curriculum(curriculum)
    skill_id = choose_next_skill(state, ordered, prerequisites)
    attempted = {a.skill_id for a in state.attempts}
    return {
        "skill_id": skill_id,
        "difficulty": state.difficulty_by_skill.get(skill_id, Difficulty.EASY).value,
        "reason": "lowest_observed_accuracy" if skill_id in attempted else "first_exposure",
        "batch_size": BATCH_SIZE,
    }


def _batch_questions(state: StudentState, prerequisites: Dict[str, List[str]],
                     batch: dict) -> List[Question]:
    """Check a verified batch and convert it into five Part 5 Questions."""
    if not isinstance(batch, dict):
        raise ValueError("Batch must be a dictionary")
    skill_id = batch.get("skill_id")
    if skill_id not in prerequisites:
        raise ValueError("Batch skill is not in the curriculum")
    raw_questions = batch.get("questions")
    raw_decisions = batch.get("verifications")
    if not isinstance(raw_questions, list) or len(raw_questions) != BATCH_SIZE:
        raise ValueError("A batch must contain exactly five questions")
    if not isinstance(raw_decisions, list):
        raise ValueError("A batch must include the Verifier decisions")
    decisions: Dict[str, dict] = {}
    for decision in raw_decisions:
        qid = decision.get("question_id") if isinstance(decision, dict) else None
        if not isinstance(qid, str) or qid in decisions:
            raise ValueError("Verifier decisions must have unique question IDs")
        decisions[qid] = decision
    questions = [question_from_pipeline(q, decisions.get(q.get("question_id")) if isinstance(q, dict) else None,
                                        skill_id=skill_id, difficulty=batch.get("difficulty"))
                 for q in raw_questions]
    if len({q.question_id for q in questions}) != BATCH_SIZE:
        raise ValueError("Duplicate question IDs in batch")
    if set(decisions) != {q.question_id for q in questions}:
        raise ValueError("Verifier decisions do not match the batch questions")
    expected = state.difficulty_by_skill.get(skill_id, Difficulty.EASY)
    if questions[0].difficulty != expected:
        raise ValueError(f"Batch difficulty must be the student's current level ({expected.value})")
    return questions


def prepare_batch(state_data: Optional[dict], curriculum, batch: dict) -> dict:
    """Check a verified batch BEFORE the student sees it.

    Returns the learner view: question text and A-D options only, no answer keys,
    explanations or evidence. Raises ValueError if the batch can't be graded later.
    """
    state = state_from_dict(deepcopy(state_data))
    _, prerequisites = skill_map_from_curriculum(curriculum)
    questions = _batch_questions(state, prerequisites, deepcopy(batch))
    return {"skill_id": questions[0].skill_id,
            "difficulty": questions[0].difficulty.value,
            "questions": [{"question_id": q.question_id, "prompt": q.prompt,
                           "options": dict(q.options)} for q in questions]}


def submit_batch(state_data: Optional[dict], curriculum, batch: dict,
                 answers: Dict[str, str]) -> dict:
    """Grade one verified five-question batch and return the new state.

    batch:   {"skill_id", "difficulty",
              "questions": [Part 2 items with question_id],
              "verifications": [Part 4 decisions]}
    answers: {question_id: "A" | "B" | "C" | "D"} for exactly the batch's five questions

    Returns {"state", "result", "progress", "tutor_payload"}. The inputs are not
    changed; if anything is invalid, a ValueError is raised and nothing is saved.
    """
    state = state_from_dict(deepcopy(state_data))
    ordered, prerequisites = skill_map_from_curriculum(curriculum)
    questions = _batch_questions(state, prerequisites, deepcopy(batch))
    if not isinstance(answers, dict) or set(answers) != {q.question_id for q in questions}:
        raise ValueError("Answers must cover exactly the five batch question IDs")

    decision = complete_batch(state, questions, [answers[q.question_id] for q in questions])
    graded = state.attempts[-BATCH_SIZE:]
    next_skill = choose_next_skill(state, ordered, prerequisites)
    next_difficulty = state.difficulty_by_skill.get(next_skill, Difficulty.EASY)
    result = {
        "skill_id": decision.skill_id,
        "previous_difficulty": decision.previous_difficulty.value,
        "updated_skill_difficulty": decision.next_difficulty.value,
        "accuracy": decision.accuracy,
        "correct": sum(a.correct for a in graded),
        "total": BATCH_SIZE,
        "last_three_results": list(decision.recent_three_correct),
        "ending_correct_streak": decision.ending_correct_streak,
        "ending_incorrect_streak": decision.ending_incorrect_streak,
        "reason": decision.reason,
        "answers": [{"question_id": a.question_id, "selected_option": a.selected_option,
                     "correct_option": a.correct_option, "is_correct": a.correct} for a in graded],
        "next_skill_id": next_skill,
        "next_difficulty": next_difficulty.value,
    }
    progress = performance_summary(state)
    return {
        "state": state_to_dict(state),
        "result": result,
        "progress": progress,
        "tutor_payload": payload_from_part5(questions, graded, decision, next_skill,
                                            next_difficulty, progress["skills"].get(decision.skill_id)),
    }


def get_progress(state_data: Optional[dict]) -> dict:
    """Progress report for the student's dashboard (observed performance only)."""
    return performance_summary(state_from_dict(deepcopy(state_data)))
