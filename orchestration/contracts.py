"""Public learner views, private durable state, and integration interfaces."""
from typing import Literal, Protocol
from pydantic import BaseModel, ConfigDict, Field, StrictStr
from agents.contracts import Curriculum, VerificationResult


class Model(BaseModel):
    model_config = ConfigDict(extra='forbid')


class LearnerQuestion(Model):
    question_id: str
    prompt: str
    options: dict[str, str]


class LearnerBatch(Model):
    batch_id: str
    skill_id: str
    objective_id: str
    difficulty: Literal['easy', 'medium', 'hard']
    questions: list[LearnerQuestion]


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


class SessionView(Model):
    session_id: str
    student_id: str
    subject: str
    curriculum_id: str
    curriculum_version: int
    pending_batch: LearnerBatch | None
    completed_batches: int
    performance: dict[str, dict]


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


class CompletedBatch(Model):
    batch: LearnerBatch | None = None
    answers: dict[str, str]
    result: SubmissionResult


class SessionRecord(Model):
    schema_version: Literal[1] = 1
    session_id: str
    student_id: StrictStr = Field(min_length=1)
    curriculum: Curriculum
    prepared_id: str | None = Field(default=None, pattern='^[a-f0-9]{32}$')
    progress: dict = Field(default_factory=lambda: {'attempts': [], 'difficulty_by_skill': {}})
    pending: StoredBatch | None = None
    completed: dict[str, CompletedBatch] = Field(default_factory=dict)


class SessionStore(Protocol):
    def create(self, sid: str, data: dict) -> None: ...
    def read(self, sid: str) -> tuple[int, dict]: ...
    def cas(self, sid: str, version: int, data: dict) -> bool: ...


class Retriever(Protocol):
    def retrieve(self, subject: str, query: str) -> list[dict]: ...


class Writer(Protocol):
    def generate(self, *, subject: str, skill: str, objective: str, difficulty: str,
                 context: str, excluded_prompts: list[str]) -> list[dict]: ...


class Verifier(Protocol):
    def verify(self, questions: list[dict], *, context: list[dict], subject: str,
               skill: str, objective: str, difficulty: str) -> VerificationResult: ...


class Assessment(Protocol):
    def select(self, progress: dict, curriculum: Curriculum) -> tuple[str, str]: ...
    def grade(self, progress: dict, batch: StoredBatch, answers: dict[str, str],
              curriculum: Curriculum) -> tuple[dict, SubmissionResult]: ...


class Tutor(Protocol):
    def feedback(self, *, batch: dict, result: dict) -> str: ...


class WorkflowReply(Model):
    kind: Literal['started','quiz','result','explanation','progress','pending']
    markdown: str
    session_id: str
    conversation_id: str
    request_id: str
    batch: LearnerBatch | None = None
    result: SubmissionResult | None = None


class ProgressUpdate(Model):
    stream_id: str
    sequence: int = Field(ge=1)
    step_id: str
    parent_step_id: str | None = None
    kind: Literal['workflow','agent','tool']
    component: str
    operation: str
    label: str
    status: Literal['started','succeeded','failed','cancelled']
    attempt: int | None = Field(default=None,ge=1,le=6)
    duration_ms: int | None = Field(default=None,ge=0)
    error_code: Literal['STEP_FAILED'] | None = None


class StreamEvent(Model):
    type: Literal['status','progress','delta','complete','error']
    text: str | None = None
    stage: str | None = None
    reply: WorkflowReply | None = None
    error_code: str | None = None
    progress: ProgressUpdate | None = None
