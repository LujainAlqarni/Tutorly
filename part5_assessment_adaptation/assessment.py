"""Tutorly Part 5: deterministic assessment and adaptive question selection.

The difficulty policy follows Group 10's fixed Action Plan. Mastery is not assigned
an undocumented 0.15/0.8 formula: observed per-skill accuracy is reported instead.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Dict, Iterable, List, Optional, Sequence

BATCH_SIZE = 5

class Difficulty(str, Enum):
    EASY = "easy"
    MEDIUM = "medium"
    HARD = "hard"

DIFFICULTIES = (Difficulty.EASY, Difficulty.MEDIUM, Difficulty.HARD)

@dataclass(frozen=True)
class Question:
    question_id: str
    skill_id: str
    difficulty: Difficulty
    prompt: str
    options: Dict[str, str]
    correct_option: str
    source_id: str = ""
    source_passage: str = ""
    source_url: str = ""
    explanation: str = ""
    verified: bool = False

    def __post_init__(self) -> None:
        if set(self.options) != {"A", "B", "C", "D"}:
            raise ValueError("Questions must have exactly A/B/C/D options")
        if self.correct_option not in self.options:
            raise ValueError("Invalid correct option")
        if not self.verified:
            raise ValueError("Only externally verified questions may be graded")

@dataclass(frozen=True)
class Attempt:
    question_id: str
    skill_id: str
    difficulty: Difficulty
    selected_option: str
    correct_option: str
    correct: bool

@dataclass(frozen=True)
class BatchDecision:
    skill_id: str
    previous_difficulty: Difficulty
    next_difficulty: Difficulty
    accuracy: float
    recent_three_correct: List[bool]
    ending_correct_streak: int
    ending_incorrect_streak: int
    reason: str

@dataclass
class StudentState:
    """Session state; backend owner may serialize and persist it."""
    attempts: List[Attempt] = field(default_factory=list)
    difficulty_by_skill: Dict[str, Difficulty] = field(default_factory=dict)


def grade_question(question: Question, selected_option: str) -> Attempt:
    """Grade a verified four-option MCQ, never with an LLM."""
    if not isinstance(selected_option, str):
        # Integration fix: None/int/list used to raise AttributeError instead of ValueError.
        raise ValueError("Selected option must be A, B, C or D")
    selected = selected_option.strip().upper()
    if selected not in ("A", "B", "C", "D"):
        raise ValueError("Selected option must be A, B, C or D")
    return Attempt(question.question_id, question.skill_id, question.difficulty,
                   selected, question.correct_option, selected == question.correct_option)


def _ending_streak(answers: Sequence[bool], value: bool) -> int:
    count = 0
    for answer in reversed(answers):
        if answer != value:
            break
        count += 1
    return count


def decide_difficulty(skill_id: str, current: Difficulty, attempts: Sequence[Attempt]) -> BatchDecision:
    """Apply Action Plan rules after exactly one complete five-question skill batch.

    Streak is implemented as a *trailing* streak at the end of the batch; this
    interpretation should be agreed at integration since the plan does not define
    whether streaks can occur earlier within the batch.
    """
    if len(attempts) != BATCH_SIZE:
        raise ValueError("Difficulty updates require exactly five answers")
    if any(a.skill_id != skill_id for a in attempts):
        raise ValueError("Every attempt must belong to the same skill")
    answers = [a.correct for a in attempts]
    accuracy = sum(answers) / BATCH_SIZE
    correct_streak = _ending_streak(answers, True)
    wrong_streak = _ending_streak(answers, False)
    recent = answers[-3:]
    if accuracy >= .80 and correct_streak >= 2:
        direction = 1
        reason = "accuracy >= 80% and at least two consecutive correct at batch end"
    elif (accuracy <= .40 or
          (accuracy <= .60 and not any(recent)) or
          (accuracy <= .60 and wrong_streak >= 2)):
        direction = -1
        reason = "decrease threshold met"
    else:
        direction = 0
        reason = "maintain current difficulty"
    index = DIFFICULTIES.index(current)
    next_level = DIFFICULTIES[max(0, min(2, index + direction))]
    return BatchDecision(skill_id, current, next_level, accuracy, recent,
                         correct_streak, wrong_streak, reason)


def complete_batch(state: StudentState, questions: Sequence[Question], selections: Sequence[str]) -> BatchDecision:
    """Grade a complete skill batch and update session state exactly once."""
    if len(questions) != BATCH_SIZE or len(selections) != BATCH_SIZE:
        raise ValueError("A batch consists of exactly five questions and selections")
    skill_id = questions[0].skill_id
    if any(q.skill_id != skill_id for q in questions):
        raise ValueError("Mixed-skill batches are not supported")
    if len({q.question_id for q in questions}) != BATCH_SIZE:
        raise ValueError("Duplicate question IDs in batch")
    level = state.difficulty_by_skill.get(skill_id, Difficulty.EASY)
    if any(q.difficulty != level for q in questions):
        raise ValueError("Question difficulty must match current level")
    attempts = [grade_question(q, s) for q, s in zip(questions, selections)]
    decision = decide_difficulty(skill_id, level, attempts)
    state.attempts.extend(attempts)
    state.difficulty_by_skill[skill_id] = decision.next_difficulty
    return decision


def skill_accuracy(state: StudentState) -> Dict[str, dict]:
    """Observed performance only, not an unvalidated mastery probability."""
    grouped: Dict[str, List[Attempt]] = {}
    for a in state.attempts:
        grouped.setdefault(a.skill_id, []).append(a)
    return {skill: {"correct": sum(a.correct for a in items),
                    "total": len(items),
                    "accuracy": sum(a.correct for a in items) / len(items)}
            for skill, items in grouped.items()}


def performance_summary(state: StudentState) -> Dict[str, object]:
    """Read-only progress report built only from the stored attempt history.

    Integration addition. It applies no new rule or threshold: counts, accuracy,
    the last batch, the last three answers and trailing streaks are the same
    quantities decide_difficulty uses. Accuracy is observed performance, not mastery.
    """
    grouped: Dict[str, List[Attempt]] = {}
    for a in state.attempts:
        grouped.setdefault(a.skill_id, []).append(a)
    for skill in state.difficulty_by_skill:
        grouped.setdefault(skill, [])
    skills: Dict[str, dict] = {}
    for skill, items in grouped.items():
        answers = [a.correct for a in items]
        skills[skill] = {
            "correct": sum(answers),
            "incorrect": len(answers) - sum(answers),
            "total": len(answers),
            "accuracy": sum(answers) / len(answers) if answers else None,
            "completed_batches": len(answers) // BATCH_SIZE,
            "last_batch_results": answers[-BATCH_SIZE:],
            "last_three_results": answers[-3:],
            "current_correct_streak": _ending_streak(answers, True),
            "current_incorrect_streak": _ending_streak(answers, False),
            "current_difficulty": Difficulty(state.difficulty_by_skill.get(skill, Difficulty.EASY)).value,
        }
    total_correct = sum(a.correct for a in state.attempts)
    return {"total_answered": len(state.attempts),
            "total_correct": total_correct,
            "total_incorrect": len(state.attempts) - total_correct,
            "skills": skills}


def choose_next_skill(state: StudentState, ordered_skills: Sequence[str],
                      prerequisites: Optional[Dict[str, Sequence[str]]] = None) -> str:
    """Choose lowest observed-accuracy skill; unattempted skills get first exposure.

    Optional prerequisite fallback is a configurable implementation policy, not a
    validated mastery rule from the Action Plan. Missing prerequisites are taught first.
    """
    if not ordered_skills:
        raise ValueError("Skill map cannot be empty")
    stats = skill_accuracy(state)
    skills = set(ordered_skills)
    dependency = prerequisites or {}
    if any(p not in skills for parents in dependency.values() for p in parents):
        raise ValueError("Prerequisite missing from skill map")

    def resolve(skill: str, visiting: set[str]) -> str:
        if skill in visiting:
            raise ValueError("Cyclic prerequisite map")
        for prerequisite in dependency.get(skill, []):
            if prerequisite not in stats:
                return resolve(prerequisite, visiting | {skill})
        return skill

    # Give every skill an initial diagnostic before revisiting low performers.
    for skill in ordered_skills:
        if skill not in stats:
            return resolve(skill, set())
    target = min(ordered_skills, key=lambda s: stats[s]["accuracy"])
    return resolve(target, set())
