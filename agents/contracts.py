from __future__ import annotations
from typing import Literal
from pydantic import BaseModel, Field, ConfigDict, StrictBool, StrictStr, StrictInt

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

class ReviewItem(Contract):
    question_id: StrictStr = Field(min_length=1)
    supported: StrictBool
    unambiguous: StrictBool
    explanation_aligned: StrictBool
    skill_aligned: StrictBool
    reason: StrictStr

class ReviewBatch(Contract):
    reviews: list[ReviewItem]

class QuestionDecision(Contract):
    question_id: StrictStr = Field(min_length=1)
    status: Literal['approved','rejected','error']
    reasons: list[str] = Field(default_factory=list)
    sources: list[SourceRef] = Field(default_factory=list)

class VerificationResult(Contract):
    decisions: list[QuestionDecision]
