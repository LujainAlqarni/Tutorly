"""SNAPSHOT of teammates' data contracts, used only to check test fixtures.

Copied on 2026-11-25 from LujainAlqarni/Tutorly (read through GitHub's file view):
  * agents/contracts.py            (feature/curriculum-validation)  Part 3 + Part 4
  * agents/question_writer.py      (main)                           Part 2 output schema
  * orchestration/contracts.py     (feature/curriculum-validation)  orchestrator batch/result

Field names and types are unchanged. If a teammate changes a contract, update this
file and re-run the tests. This is NOT their live code; it proves our fixtures have
the same shape as their models.
"""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, StrictInt, StrictStr


# ----- agents/contracts.py (Part 3 Curriculum, Part 4 Verifier) -----------------
class Contract(BaseModel):
    model_config = ConfigDict(extra='forbid', str_strip_whitespace=True)


class SourceRef(Contract):
    source: StrictStr = Field(min_length=1)
    locator: StrictStr | None = None


class LearningObjective(Contract):
    id: StrictStr = Field(min_length=1)
    text: StrictStr = Field(min_length=1)


class Skill(Contract):
    id: StrictStr = Field(min_length=1)
    name: StrictStr = Field(min_length=1)
    objectives: list[LearningObjective] = Field(min_length=1)
    prerequisites: list[StrictStr] = Field(default_factory=list)
    sources: list[SourceRef] = Field(min_length=1)


class Topic(Contract):
    id: StrictStr = Field(min_length=1)
    name: StrictStr = Field(min_length=1)
    skills: list[Skill] = Field(min_length=1)
    sources: list[SourceRef] = Field(min_length=1)


class Curriculum(Contract):
    schema_version: Literal[1] = 1
    curriculum_id: StrictStr = Field(min_length=1)
    version: StrictInt = Field(ge=1)
    subject: StrictStr = Field(min_length=1)
    topics: list[Topic] = Field(min_length=1)


class QuestionDecision(Contract):
    question_id: StrictStr = Field(min_length=1)
    status: Literal['approved', 'rejected', 'error']
    reasons: list[str] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)


class VerificationResult(Contract):
    decisions: list[QuestionDecision]


# ----- agents/question_writer.py on main (Part 2 output) ------------------------
class WriterQuestion(BaseModel):
    question: str
    options: list[str]
    correct_answer: str
    explanation: str
    evidence: str


class QuestionBatch(BaseModel):
    questions: list[WriterQuestion]


# ----- orchestration/contracts.py (what Tutor.feedback receives) ----------------
class Model(BaseModel):
    model_config = ConfigDict(extra='forbid')


class AnswerFeedback(Model):
    question_id: str
    selected_option: str
    correct_option: str
    is_correct: bool
    explanation: str


class SubmissionResult(Model):
    batch_id: str
    skill_id: str
    updated_skill_difficulty: str
    correct: int
    total: int
    accuracy: float
    next_difficulty: str
    next_skill_id: str
    feedback: list[AnswerFeedback]
    tutor_feedback: str | None = None


class StoredQuestion(Model):
    question_id: str
    question: str
    options: list[str] = Field(min_length=4, max_length=4)
    correct_answer: str
    explanation: str
    evidence: str
    sources: list[dict]


class StoredBatch(Model):
    batch_id: str
    skill_id: str
    objective_id: str
    difficulty: Literal['easy', 'medium', 'hard']
    context: list[dict]
    questions: list[StoredQuestion] = Field(min_length=5, max_length=5)
