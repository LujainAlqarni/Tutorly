# Learning session orchestrator

The orchestrator connects saved curricula, retrieval, question generation, independent verification, deterministic assessment/adaptation, and optional tutor feedback. It coordinates explicit Python steps; it is not an LLM supervisor. Public entry point: `orchestration.LearningOrchestrator`.

For the complete local learner interface, explicit resumable subject preparation,
Markdown quizzes/results, transcripts and streaming, use `build_workflow` as
described in [LOCAL_WORKFLOW.md](LOCAL_WORKFLOW.md). The low-level core interfaces
below remain available for teammate adapters and explicit curriculum snapshots.
The workflow requires a published prepared subject and pins the matching index
version. Low-level core sessions supplied with only a curriculum remain legacy,
unversioned-index integrations; they do not acquire a prepared snapshot implicitly.
See [SUBJECT_PREPARATION.md](SUBJECT_PREPARATION.md).

## Run and test

Install `requirements-agents.txt` into `.venv` (Pydantic v2, requests, dotenv). These dependencies are enough for the offline demo and source-fixture live smoke. The production RAG adapter additionally requires `requirements.txt`, embedding models, and indexes built using the existing RAG indexing command.

```bash
.venv/bin/python -m orchestration demo
.venv/bin/python -m unittest tests.test_curriculum_validation_agents tests.test_agents_regressions tests.test_orchestration assessment.tests.test_assessment -v
# Explicitly billable: configured OpenRouter writer + verifier, local source chunks
.venv/bin/python -m orchestration live-smoke
```

`demo` uses hardcoded writer/verifier fixtures and real assessment. It is not an AI quality test. `live-smoke` uses real OpenRouter generation and semantic verification, then real grading, SQLite persistence, restart and replay checks. Its retrieval is explicitly a local-text fixture, not a test of FAISS/BM25/model downloads. Both demos use temporary storage; persistent application usage is below.

## Default composition

```python
from agents.curriculum_agent import CurriculumAgent
from orchestration.factory import build_orchestrator

# Prepare/review a curriculum separately, then reuse a saved immutable version.
curriculum = CurriculumAgent.load('data/curricula/python/v1.json')
orch = build_orchestrator()  # shared data/tutorly.db; TUTORLY_DB_PATH can override
session = orch.start_session('student-001', 'python', curriculum=curriculum)
batch = orch.generate_batch(session.session_id)

# Present batch.questions: question_id, prompt, A-D options only.
# Collect one option letter for every question ID from the learner.
answers = {question.question_id: 'A' for question in batch.questions}  # demo selections
result = orch.submit_batch(session.session_id, batch.batch_id, answers)
view = orch.get_session(session.session_id)
```

Default composition uses `RAGRetriever` (lazy existing `rag.final_pipeline.retrieve`), `OpenRouterWriter` (existing writer prompt/schema/validation), `OpenRouterVerifier` (verification agent), `ExistingAssessment` (Part 5 implementation), and `SharedDatabaseStore`. The writer/verifier class names are retained for compatibility, but their default clients now use **Gemini when `GEMINI_API_KEY` is nonblank, otherwise OpenRouter**. The standalone question writer follows the same selection. See [MODEL_PROVIDERS.md](MODEL_PROVIDERS.md) for settings, streaming and restart requirements. Request failures do not switch providers.

No automatic curriculum generation occurs on session start: the orchestrator validates and snapshots the supplied curriculum. Later changes to the caller's object or curriculum file cannot rewrite an active session's skill map. The snapshot preserves curriculum version, skill IDs and objective IDs.

## Workflow and invariants

`start_session(student_id, subject, *, curriculum, question_type='MCQ') -> SessionView`

Starts a session, loading compatible shared student history when using the default database store (otherwise starts at easy difficulty). Rejects subject mismatch, invalid curriculum or non-MCQ type. The default shared store loads previous compatible MCQ attempts and difficulties for this student. Use an existing numeric database student ID as a string, or a non-numeric name for local demos. Active sessions keep snapshots; concurrent separate learning paths are not globally serialized. See [shared database integration](database/ORCHESTRATION.md).

`generate_batch(session_id) -> LearnerBatch`

1. Select a skill/difficulty using the restored adaptation policy and rotate that skill's curriculum objectives after completed batches.
2. Retrieve and validate original source chunks once for this generation request (maximum 30,000 text characters; oversized/empty context is rejected).
3. Pass their text directly to the question writer, avoiding the writer's optional second retrieval.
4. Assign UUID question IDs and session-owned metadata, validate structural/evidence invariants, then independently verify candidates.
5. Keep approved candidates and replace rejected candidates, excluding previously attempted prompts. At most three writer/verifier rounds run by default, configurable from one to five.
6. Publish exactly five approved four-option MCQs of one skill and difficulty. A partial batch never becomes pending and a failure does not change learner progress.

Pending batches are returned idempotently without new generation. Repeated prompts within one generation attempt sequence cannot fill a batch. There is no permanent cross-session question-bank deduplication. Provider retries are separately bounded by the OpenRouter client.

`submit_batch(session_id, batch_id, answers) -> SubmissionResult`

Requires a dictionary of exactly the five pending question IDs to A-D letters. Whitespace/lowercase letters are normalized. Lists (which could hide duplicate IDs), missing/foreign IDs and invalid letters are rejected atomically. Correct answers come only from the saved approved batch. The assessment adapter maps option text to A-D and calls the original deterministic grading policy.

The result includes per-question correctness/answer/explanation, accuracy in 0..1, the graded `skill_id` and its `updated_skill_difficulty`, plus the actual recommendation `next_skill_id`/`next_difficulty`. These can differ: finishing variables may raise variables to medium while recommending a first exposure to lists at easy.

Grading, progress changes, completed result and clearing the pending batch are saved atomically. Identical submissions return the saved result; different answers to a completed batch return `REPLAY_CONFLICT`. Older completed batches can still be replayed after later generation/restart. They cannot be regraded. A store compare-and-swap conflict reloads and checks the winning result, preventing double grading.

Optional tutor feedback runs only after successful grading persistence and only in the winning submission request. Failure falls back to verified per-question explanations. Tutor output is best-effort enrichment: a concurrent replay while the tutor is running may receive the already-durable fallback result; later replays receive saved enrichment. If the process stops during tutoring, grading remains valid and the tutor is not retried automatically. A future durable outbox is needed for guaranteed eventual tutor delivery.

`get_session(session_id) -> SessionView`

Returns IDs, pinned curriculum version, observed skill performance, completion count and learner-safe pending batch. It never returns private answer keys, explanations, evidence, source context or raw assessment history before submission. Public models are explicitly allowlisted and mutations do not alter stored state.

## Persistence and concurrent requests

`SQLiteStore` stores validated private session JSON with a revision number. Conditional UPDATE compare-and-swap writes are atomic across separate store instances/processes. SQLite connections are closed per operation. Network/LLM/tutor calls do not hold database locks. Concurrent generation may perform duplicated model work, but only one pending batch is published; the losing request returns the winner's batch if still pending, otherwise returns `CONFLICT`. It does not overwrite completed progress. Concurrent submissions cannot append attempts twice.

The shared database stores private snapshots in `orchestration_sessions`, and projects questions, rounds, attempts and progress into the team's existing reporting tables in the same transaction. [Database integration details](database/ORCHESTRATION.md) explain mappings, history hydration and mastery compatibility. Standalone `SQLiteStore` remains a test/legacy adapter. The private snapshots hold answer keys and source context. Its directory and SQLite sidecars are Git-ignored. This is a local application module, not an authenticated web API. The future frontend/backend must enforce session ownership before calling it; knowing a session ID is not an authorization design. Learner retention/deletion and global profile migration are future application work.

## Plugging in teammates' modules

All dependency interfaces are in `orchestration/contracts.py`. Supply implementations when constructing `LearningOrchestrator`; it does not need to know their LLM/framework/database details.

- `Retriever.retrieve(subject, query)` returns original dictionaries containing text/source/optional locator. `RAGRetriever` and `LocalChunksRetriever` are existing examples.
- `Writer.generate(*, subject, skill, objective, difficulty, context, excluded_prompts)` returns a list of writer-shaped question dictionaries. `OpenRouterWriter` reuses the existing writer prompt and validators. The orchestrator sets IDs and assessment metadata itself.
- `Verifier.verify(questions, *, context, subject, skill, objective, difficulty)` returns `VerificationResult` or its dictionary shape. Every candidate ID must appear exactly once. Unknown/duplicate/missing IDs fail closed. Only `approved` can progress; `rejected` and `error` cannot.
- `Assessment.select(progress, curriculum)` returns `(skill_id, difficulty)`; `grade(progress, batch, answers, curriculum)` returns `(updated_progress, SubmissionResult)`. Keep JSON progress compatible with the existing attempt/difficulty representation for now. The supplied adapter restores the team's existing implementation rather than inventing new rules.
- `SessionStore.create/read/cas` is the durable storage interface. `MemoryStore` is for tests; `SharedDatabaseStore` is the application default; standalone `SQLiteStore` remains available for isolated storage. Replacement implementations must return independent snapshots and preserve atomic compare-and-swap semantics.
- `Tutor.feedback(*, batch, result)` returns a feedback string. It receives only server-side graded data, including approved explanations/evidence/context and learner answer results.

Example future tutor adapter:

```python
class TeammateTutorAdapter:
    def __init__(self, tutor_agent):
        self.agent = tutor_agent

    def feedback(self, *, batch, result):
        # Translate these documented dictionaries into your agent's native input.
        return self.agent.explain({'approved_batch': batch, 'assessment': result})

orch = build_orchestrator(tutor=TeammateTutorAdapter(my_tutor_agent))
```

On staging, the implemented TutorAgent is enabled by default using the shared selected model client. Explicit tutor=None disables it; custom adapters can still be supplied. Tutor adapters must return plain learner-facing text, not raw provider objects.

## Policy, errors and verification limits

`assessment/assessment.py` is restored from the assessment branch; original tests are included. Its policy is batches of five, trailing batch-end streaks, first exposure then weakest observed skill. Prerequisites enforce exposure, not an invented mastery threshold. Accuracy is observed performance rather than mastery probability. True/False standalone verification still works, but the integrated assessment flow deliberately rejects True/False because the restored grading module only supports four-option MCQs.

`OrchestrationError` has `component`, `code`, and `as_dict()` with status/component/error_code/message. Retrieval/provider/storage errors are sanitized; no key or raw provider payload is surfaced. Examples: `NOT_FOUND`, `INVALID_CURRICULUM`, `UNSUPPORTED_TYPE`, `RETRIEVAL_FAILED`, `BATCH_UNAVAILABLE`, `INVALID_ANSWERS`, `WRONG_BATCH`, `REPLAY_CONFLICT`, `WRITE_FAILED`, `CONFLICT`. Invalid constructor configuration raises `ValueError`.

Offline tests cover real verifier + real assessment with controlled model/retrieval/writer adapters, public-response redaction, retry/rejection paths, SQLite restart, concurrent generation/submission, tutor fallback and persistence failure. Live acceptance is a limited sample. Independent LLM verification remains probabilistic, and no full production RAG/index download or frontend deployment is implied by the source-fixture smoke test.

## Real retrieval acceptance and reproducible environment

Install all dependencies with `pip install -r requirements.txt`. The tested version
snapshot is in `requirements-tested.txt` (captured on macOS/Python 3.12, not a
cross-platform wheel lock). RAG indexes and Hugging Face models are local generated
artifacts and are not committed.

```bash
TUTORLY_TEST_RAG=1 .venv/bin/python -m unittest tests.test_rag_runtime -v
.venv/bin/python -m evaluation.integration_acceptance
```

The opt-in acceptance harness creates isolated real indexes for Python (two
Python documentation pages plus the local basics text) and machine learning
(scikit-learn getting-started plus original textbook PDF pages 20-49). It checks
index reuse, hybrid reranking, curriculum build/persistence, five approved questions
per subject, deterministic grading, relational reports and restart/replay. A separate
handcrafted 12-case set checks expected semantic approvals/rejections across six
Python/ML concepts; it is an acceptance sample rather than a statistical benchmark.
The JSON result is saved to `evaluation/acceptance_results.json`.

On macOS the RAG module defaults `OMP_NUM_THREADS=1` before importing FAISS and
PyTorch. Unrestricted separate OpenMP worker pools in the installed wheels caused
a reproducible native crash on a single embedding call. The real-model subprocess
regression checks the fix without relying on an externally supplied thread setting.
An explicit `OMP_NUM_THREADS` override is honored; use it only with a known-compatible
native-library build. No model, embedding profile or ranking algorithm is disabled.

## Conversation and execution history

Chat now uses persistent budgeted context with completed-turn tracking, quoted
memory, older-message recall and durable compaction jobs. Run the separate memory
worker to keep summaries current. See [context integration and worker
commands](CONTEXT_MEMORY.md); chat, quiz and streaming method signatures remain
compatible.

Streaming workflow methods also emit live `progress` events for agent steps,
tool calls and retries. See [progress event handling](STREAMING_PROGRESS.md).

The default factory now enables correlated agent-run history with actual reported
OpenRouter token/cost usage when available. Diagnostic failures do not affect
learning-session correctness. Conversations/messages and explicit tool-call
lifecycle interfaces are documented in [database/HISTORY.md](database/HISTORY.md).
They are separate from authoritative grading records. The tutor is integrated;
frontend and HTTP transport remain application integration work.

See [STAGING.md](STAGING.md) for the combined Part 5/Part 6 integration and test commands.
