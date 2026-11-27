"""Compatibility import for the canonical, updated Part 5 implementation."""
from part5_assessment_adaptation.assessment import (
    BATCH_SIZE, DIFFICULTIES, Attempt, BatchDecision, Difficulty, Question,
    StudentState, choose_next_skill, complete_batch, decide_difficulty,
    grade_question, performance_summary, skill_accuracy,
)

__all__ = [
    'BATCH_SIZE', 'DIFFICULTIES', 'Attempt', 'BatchDecision', 'Difficulty', 'Question',
    'StudentState', 'choose_next_skill', 'complete_batch', 'decide_difficulty',
    'grade_question', 'performance_summary', 'skill_accuracy',
]
