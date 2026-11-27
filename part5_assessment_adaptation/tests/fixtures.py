"""Shared test data shaped exactly like teammates' outputs (see teammate_contracts.py)."""
from copy import deepcopy

SOURCE = {"source": "data/sources/python/files/python_basics.txt", "locator": None}


def skill(skill_id, prerequisites=()):
    return {"id": skill_id, "name": skill_id.replace("_", " ").title(),
            "objectives": [{"id": f"{skill_id}_obj1", "text": f"Explain {skill_id}."}],
            "prerequisites": list(prerequisites), "sources": [SOURCE]}


# Part 3 Curriculum Agent output: authored order variables -> lists -> loops,
# and "loops" needs "lists". Alphabetical order would be lists, loops, variables.
CURRICULUM = {
    "schema_version": 1, "curriculum_id": "python_basics", "version": 1, "subject": "python",
    "topics": [{"id": "basics", "name": "Basics", "sources": [SOURCE],
                "skills": [skill("variables"), skill("lists"), skill("loops", ["lists"])]}],
}


def curriculum(**changes):
    data = deepcopy(CURRICULUM)
    data.update(changes)
    return data


def writer_question(qid, n=0):
    """One Part 2 Question Writer item, with the pipeline's question_id added."""
    return {"question_id": qid,
            "question": f"Q{n}: Which keyword starts a for loop in Python?",
            "options": ["for", "loop", "repeat", "each"],
            "correct_answer": "for",
            "explanation": "A for loop starts with the keyword for.",
            "evidence": "The for statement is used to iterate over a sequence.",
            "sources": [SOURCE]}


def decision(qid, status="approved"):
    """One Part 4 Verifier decision (QuestionDecision)."""
    return {"question_id": qid, "status": status, "reasons": [], "sources": [SOURCE]}


def verified_batch(skill_id="variables", difficulty="easy", prefix="q"):
    ids = [f"{prefix}{i}" for i in range(5)]
    return {"skill_id": skill_id, "difficulty": difficulty,
            "questions": [writer_question(qid, i) for i, qid in enumerate(ids)],
            "verifications": [decision(qid) for qid in ids]}


def answers_for(batch, pattern):
    """pattern like "CCWCC": C -> pick the correct option (A = "for"), W -> pick B."""
    return {q["question_id"]: ("A" if mark == "C" else "B")
            for q, mark in zip(batch["questions"], pattern)}
