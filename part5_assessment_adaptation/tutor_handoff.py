"""Part 5 -> Part 6 hand-off: the data the Tutor Agent receives after grading.

Both builders return the same payload shape (the Tutor Agent's input contract):

{
  "skill_id": str, "objective_id": str | None, "difficulty": "easy|medium|hard",
  "performance": {"correct", "total", "accuracy", "updated_skill_difficulty",
                  "next_skill_id", "next_difficulty"},
  "skill_history": {...} | None,        # performance_summary() entry for this skill
  "questions": [{"question_id", "question", "options": {"A".."D"},
                 "selected_option", "selected_answer", "correct_option",
                 "correct_answer", "is_correct", "explanation", "evidence"}],
  "authority": str
}

The Tutor gets a copy. Correctness, accuracy and difficulty were already decided
by Part 5, and nothing the Tutor returns is written back into them.
"""
from __future__ import annotations

from copy import deepcopy
from typing import Dict, List, Optional, Sequence

LETTERS = "ABCD"
AUTHORITY_NOTE = ("Correctness, accuracy and difficulty were decided by Part 5 "
                  "(deterministic Python grading). Explain them; do not re-grade.")


def _question_item(question_id, prompt, options, selected, correct, is_correct,
                   explanation, evidence) -> dict:
    return {"question_id": question_id, "question": prompt, "options": dict(options),
            "selected_option": selected, "selected_answer": options.get(selected),
            "correct_option": correct, "correct_answer": options[correct],
            "is_correct": is_correct, "explanation": explanation, "evidence": evidence}


def payload_from_part5(questions: Sequence, attempts: Sequence, decision,
                       next_skill_id: str, next_difficulty, skill_history: Optional[dict] = None) -> dict:
    """Build the payload from Part 5's own objects (Question, Attempt, BatchDecision)."""
    if len(questions) != len(attempts):
        raise ValueError("Each question needs exactly one graded attempt")
    items: List[dict] = []
    for q, a in zip(questions, attempts):
        if q.question_id != a.question_id:
            raise ValueError("Questions and attempts are not in the same order")
        items.append(_question_item(q.question_id, q.prompt, q.options, a.selected_option,
                                    a.correct_option, a.correct, q.explanation, q.source_passage))
    return {
        "skill_id": decision.skill_id,
        "objective_id": None,
        "difficulty": getattr(decision.previous_difficulty, "value", decision.previous_difficulty),
        "performance": {
            "correct": sum(a.correct for a in attempts),
            "total": len(attempts),
            "accuracy": decision.accuracy,
            "updated_skill_difficulty": getattr(decision.next_difficulty, "value", decision.next_difficulty),
            "next_skill_id": next_skill_id,
            "next_difficulty": getattr(next_difficulty, "value", next_difficulty),
        },
        "skill_history": deepcopy(skill_history),
        "questions": items,
        "authority": AUTHORITY_NOTE,
    }


def build_tutor_payload(batch: dict, result: dict) -> dict:
    """Build the payload from the orchestrator's StoredBatch and SubmissionResult JSON.

    This is what ``Tutor.feedback(batch=..., result=...)`` receives on the
    feature/curriculum-validation branch.
    """
    batch, result = deepcopy(batch), deepcopy(result)
    if result.get("batch_id") != batch.get("batch_id"):
        raise ValueError("Result does not belong to this batch")
    questions = {q["question_id"]: q for q in batch["questions"]}
    feedback = result["feedback"]
    if sorted(f["question_id"] for f in feedback) != sorted(questions):
        raise ValueError("Result questions do not match the batch questions")
    items: List[dict] = []
    for f in feedback:
        q = questions[f["question_id"]]
        options: Dict[str, str] = dict(zip(LETTERS, q["options"]))
        if options.get(f["correct_option"]) != q["correct_answer"]:
            raise ValueError("Correct letter does not match the verified answer text")
        items.append(_question_item(f["question_id"], q["question"], options, f["selected_option"],
                                    f["correct_option"], f["is_correct"], q["explanation"], q["evidence"]))
    return {
        "skill_id": batch["skill_id"],
        "objective_id": batch.get("objective_id"),
        "difficulty": batch["difficulty"],
        "performance": {
            "correct": result["correct"],
            "total": result["total"],
            "accuracy": result["accuracy"],
            "updated_skill_difficulty": result["updated_skill_difficulty"],
            "next_skill_id": result["next_skill_id"],
            "next_difficulty": result["next_difficulty"],
        },
        "skill_history": None,
        "questions": items,
        "authority": AUTHORITY_NOTE,
    }
