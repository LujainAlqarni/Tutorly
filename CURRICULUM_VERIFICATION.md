# Curriculum and verification agents

Implemented agents live under `agents/` and share Pydantic contracts in `agents/contracts.py`. Default clients use the shared provider selection described in [MODEL_PROVIDERS.md](MODEL_PROVIDERS.md): Gemini when its key is nonblank, otherwise OpenRouter.

## Setup and tests

Python 3.10+ and Pydantic v2 are required. Install only these agents' dependencies if you do not need RAG/model downloads:

```bash
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements-agents.txt
.venv/bin/python -m unittest tests.test_curriculum_validation_agents tests.test_agents_regressions -v
```

Configure a git-ignored `.env` using `.env.example`. `OPENROUTER_MODEL=openai/gpt-6-luna` and `OPENROUTER_REASONING_EFFORT=high` are the selected runtime settings. Supply `OPENROUTER_API_KEY` when using OpenRouter, or `GEMINI_API_KEY` and `GEMINI_MODEL` to use Gemini instead. A configured Gemini key takes priority over OpenRouter. `OPENROUTER_BASE_URL` defaults to `https://openrouter.ai/api/v1`; `OPENROUTER_TIMEOUT` defaults to 45 seconds per attempt. The client retries transient HTTP/connection failures at most twice by default, never switches models, and requires structured-output support. Auth, malformed JSON, incomplete output and refusal failures are not retried. Errors exclude provider payloads and secrets.

Live, billable acceptance check (explicit opt-in; not run by unittest discovery):

```bash
.venv/bin/python -m tests.openrouter_smoke
```

This uses the repository's Python basics source, builds and roundtrips a curriculum, and checks supported MCQ/True-False approval and unsupported-answer rejection. It is a bounded acceptance sample, not proof of correctness for every future LLM response.

## Curriculum interface

```python
from agents.curriculum_agent import CurriculumAgent

chunks = [{
    'text': 'A list is an ordered and mutable collection of elements.',
    'source': 'python_basics.txt',
    'locator': None,  # optional page/section reference
}]
agent = CurriculumAgent()
map = agent.build(subject='python', chunks=chunks, curriculum_id='python', version=1)
agent.persist(map, 'data/curricula/python/v1.json')
loaded = agent.load('data/curricula/python/v1.json')
skills = agent.ordered_skills(loaded)
```

`build` returns `Curriculum`: schema_version, curriculum_id, version, subject, topics. Each topic has id/name/sources/skills; each skill has id/name/objectives/prerequisites/sources. Each objective has id/text. Source references contain source and optional locator. Prerequisites reference skill IDs, never display names.

The model drafts the content. Deterministic validation enforces nonempty fields, globally unique topic/skill/objective IDs, existing prerequisite references, no duplicate edges or cycles, requested identity/version, and source+locator membership in the supplied chunks. It cannot independently prove every generated learning objective is semantically grounded: review a generated curriculum before adoption.

IDs are stable within a persisted curriculum version. A fresh LLM build may change IDs or skill granularity; treat it as a new version and explicitly migrate learner progress later. No mastery thresholds or student-specific adaptation are invented here.

Sources are caller-supplied. The low-level single-request `CurriculumAgent.build` accepts at most 100 chunks, 12,000 characters per chunk and 100,000 text characters per request. Large collections use `BatchedCurriculumBuilder` through explicit subject preparation.
Source-local inventories feed a global scoped outline; original sources map to
fixed skill IDs with quoted evidence. Semantic review, objective consolidation,
coverage decisions and policy limits guard publication. The whole subject has no
character cap and is not silently truncated. See [outline-first curriculum
planning](CURRICULUM_PLANNING.md) and [persistent subject preparation](SUBJECT_PREPARATION.md).
The low-level `build` alone does not run this course-wide quality pipeline.


`validate`, `persist`, `load` and `ordered_skills` validate graph integrity, including models mutated after construction. `persist` atomically publishes a JSON file and refuses to replace an existing path. Prefer separate version paths; `overwrite=True` explicitly replaces a file. `load` rejects unreadable/corrupt/invalid files. `CurriculumError` reports invalid inputs/graphs/files; `OpenRouterError` reports generation/provider failures.

## Verification interface

```python
from agents.verifier import VerificationAgent

# `batch` may be the existing writer's QuestionBatch object, a questions wrapper,
# a list of question dictionaries, or a single question dictionary.
result = VerificationAgent().verify(
    batch,
    context=chunks,
    subject='python',
    skill_name='lists',
    learning_objective='Describe list mutability',
    difficulty='easy',
    question_type='MCQ',
)
for decision in result.decisions:
    print(decision.question_id, decision.status, decision.reasons, decision.sources)
```

The question format remains `question`, `options` (list of answer texts), `correct_answer` (one exact option), `explanation`, `evidence`. Optional wrapper/item metadata: question_id, subject, skill_name, difficulty, question_type. Explicit request metadata must agree with embedded metadata. Subject and skill must be supplied in one of those locations. `MCQ` defaults to four options; pass `TRUE_FALSE` explicitly for two True/False options when using the writer's metadata-free output. Difficulty, when supplied, is easy/medium/hard.

Pass stable IDs with each question when integrating assessment. Missing IDs receive batch-local `q_001`, etc.; these are not cross-session IDs. Explicit blank/null IDs are rejected. Duplicate IDs and duplicate prompts are rejected. These agents do not store or expose learner-facing questions: the future orchestrator/frontend must withhold answers, explanations and evidence until submission.

`context` preferably contains original RAG chunks with text/source/optional locator. A plain string is supported for compatibility and uses the source label `provided_context`. Evidence must match a contiguous quotation in one chunk's text, never a source label or concatenation across chunks. Formatting whitespace may differ; matching replaces it with the exact source quotation. Case, punctuation and code operators are preserved. The result includes matching source references. Limits: 1..50 questions, 1..100 context chunks, 30,000 text characters total; no silent truncation.

Each question gets a decision in original order:

- `approved`: structural checks pass and semantic reviewer marks answer support, unambiguous/unique correctness, explanation alignment and skill/objective alignment true.
- `rejected`: deterministic or semantic checks failed; reasons explain why.
- `error`: semantic provider failed or its response was malformed, partial, duplicated or referenced the wrong IDs. Never interpret this as approval.

A malformed question does not block review of valid neighbors. Invalid outer batch/context/request metadata raises `VerificationInputError` before provider calls. Structural failures avoid LLM calls; valid candidates share one independent review call. Source/question text is explicitly treated as untrusted prompt data; this reduces but does not eliminate LLM/prompt-injection risk. Semantic review remains probabilistic and is not a factual guarantee.

## Future integration

The orchestrator will load a curriculum, select an objective using adaptation, retrieve context once, pass that same context to writer and verifier, and forward only approved questions to assessment. Keep original chunks alongside the flattened writer context so provenance can be verified. Both agents accept an injected `client` with `complete(system=..., user=..., schema=...)`, allowing isolated tests and future provider adapters. Pydantic results serialize with `.model_dump()` / `.model_dump_json()`.

The subsequent session orchestrator is now implemented; see [ORCHESTRATOR.md](ORCHESTRATOR.md). UI remains future work; staging integrates the Part 6 Tutor Agent. The existing assessment policy is restored through an adapter.
