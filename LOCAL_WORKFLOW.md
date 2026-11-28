# Local learning workflow and streaming

This workflow is integrated on `staging/integration`.
No frontend, HTTP routes, server or deployment is introduced. The underlying
`LearningOrchestrator` still exposes its existing typed interfaces. The new
`LearningWorkflow` composes it with subject preparation, transcripts, a grounded
conversation tutor, Markdown output and transport-independent streaming events.

See [model provider configuration](MODEL_PROVIDERS.md): Gemini takes priority when its key is configured; otherwise the workflow uses OpenRouter.

## Use directly from Python

```python
from orchestration.factory import build_workflow

workflow = build_workflow(database='data/tutorly.db')
# Explicit administration, once before serving learner requests:
workflow.prepare_subject('python')
student = workflow.register_student('Alice')  # local name lookup, not authentication
started = workflow.start(student, 'python')
quiz = workflow.quiz(student, started.session_id)
print(quiz.markdown)                         # five verified MCQs; no answers
result = workflow.submit(student, started.session_id, quiz.batch.batch_id,
                         '1:A, 2:B, 3:C, 4:D, 5:A')
print(result.markdown)                       # deterministic score + corrections + tutor
explanation = workflow.chat(student, started.session_id,
    'Can you explain lists versus tuples?', request_id='turn-001')
print(explanation.markdown)
```

`submit` accepts five ordered letters as text/list or a question-ID -> A-D mapping.
Numbered answers may be supplied out of order, but must contain each number once.
Malformed, partial, duplicate-number, foreign-question and conflicting replay
answers do not update grades. A completed quiz retains its public batch shape so
answer replay remains interpretable after another quiz or process restart.
The default factory balances correct answers across A-D and persists the option
order before presenting a quiz; grading uses the stored answer text and order.
The shared question bank permits option permutations of identical content while
each session retains its own presented order and letter mapping.
Question generation and semantic verification require self-contained questions:
source-only examples and variable values must be included in the learner's prompt.

`respond(student, session_id, message, request_id=...)` dispatches explicit
`quiz`/`next`/`next quiz`, `progress`, pending-quiz answer text, or a conversational
study question. It does not use an LLM to grade or guess ambiguous selections.
`resume(student, session_id)` returns the pending quiz or progress in Markdown.
Owner checks happen before reading another student's session or calling a model.
Caller authentication remains the future application's responsibility.

For optional local interactive use:

```bash
.venv/bin/python -m orchestration.console --student Alice --subject python
# Resume after restarting:
.venv/bin/python -m orchestration.console --student Alice --session SESSION_UUID
```

This is a terminal client, not a frontend integration or web route.

## Explicit persistent preparation

`start` now loads a published prepared subject. It never downloads source text,
builds an index or generates a curriculum. An absent version returns
`SUBJECT_NOT_PREPARED`. Prepare once with:

```bash
.venv/bin/python -m orchestration.prepare python
.venv/bin/python -m orchestration.prepare python --status
# Only when checking source changes:
.venv/bin/python -m orchestration.prepare python --refresh
```

Preparation freezes full sources, inventories their concepts in bounded requests,
builds a global outline, and maps original source text to fixed course skill IDs.
Semantic review, compact objective selection and coverage receipts prevent
independent per-batch skill lists from multiplying the published map. Default
policy targets 40 skills with an 80-skill publication guard; it never pads or
silently truncates a course. See [outline-first planning](CURRICULUM_PLANNING.md)
for scope/level settings, regeneration, quality reports and limitations.

Prepared data lives in `data/prepared_subjects`: source snapshots, checkpoints,
immutable per-version indexes/curricula and an atomically switched active pointer.
The SQLite learning session pins `prepared_id` alongside its curriculum snapshot.
Refreshes cannot move a continuing session onto a newer index. Failed/interrupted
refreshes preserve completed checkpoints and the previous ready version. A fresh
process loads local artifacts without fetching sources or rebuilding embeddings.
Use the same database and artifact directory across worker restarts.

See [SUBJECT_PREPARATION.md](SUBJECT_PREPARATION.md) for runnable commands, paths,
resumption, error/status handling, legacy-session behavior and verification.

## Streaming contract

```python
for event in workflow.stream_respond(student, started.session_id,
                                     'Explain tuple immutability', request_id='turn-002'):
    if event.type == 'delta':
        print(event.text, end='', flush=True)
    elif event.type == 'progress':
        step = event.progress
        print(step.kind, step.label, step.status, step.attempt)
    elif event.type == 'complete':
        reply = event.reply
    elif event.type == 'error':
        print(event.error_code, event.text)
```

Available generators: `stream_start`, `stream_quiz`, `stream_submit`, `stream_chat`
and `stream_respond`. Each event is a Pydantic `StreamEvent` and can be serialized
with `.model_dump_json()` by a future transport. Event types:

- `status`: work began; stage describes preparation/generation/grading/chat.
- `progress`: live agent/tool start and terminal updates; `event.progress`
  identifies the step, parent, status and attempt. Keep these separate from Markdown.
- `delta`: a piece of learner-visible Markdown text.
- `complete`: one finished `WorkflowReply` with final Markdown and allowlisted
  typed quiz/result data when applicable.
- `error`: sanitized code/message; no completed reply is implied.

**Chat deltas are actual OpenRouter SSE content deltas**, not a delayed split of
an already-completed model response. Reasoning fields are never exposed. SSE must
end with a successful stop and DONE sentinel. Malformed/refused/truncated streams
fail; streams are not automatically retried after partial output. Closing an
iterator closes its HTTP response. Provider calls have configured timeouts and
output bounds. Cancellation or failure does not persist a partial assistant answer
as completed; the learner request remains in the transcript. Close the iterator
on disconnect. Blocked I/O still runs until its next checkpoint or configured
timeout; cleanup closes the HTTP response on the producer thread.

Nested steps are forwarded while synchronous calls are running, using a bounded
worker-thread bridge. See [live progress handling](STREAMING_PROGRESS.md) for
the event schema, cancellation behavior, retries, safe labels and backend usage.

**Quiz and graded-tutor responses are buffered for validation first**, then their
safe Markdown is emitted in chunks. Status events are immediate, but raw generated
questions, evidence/answer keys and unvalidated tutor explanation fragments are
never streamed before their required checks. A synchronous blocked provider call
cannot be interrupted just by inspecting another event; transports may close the
iterator, and configured network timeouts remain the upper bound on blocked I/O.

Pending quizzes block conversational explanations to prevent answer-key bypass.
After grading, chat uses a budgeted context packet containing authoritative
grading state, educational sources, recent complete turns, grounded summaries
and preferences, and relevant older message excerpts. Whole code blocks remain
intact. Source material and chat history are treated as untrusted data. The
transcript stores full bounded content; diagnostics store only selected metadata.
Chat never changes authoritative score/progress tables. Run the separate memory
worker alongside the backend to maintain summaries; see [context setup and
budgets](CONTEXT_MEMORY.md). Recent history and recall work while it is offline.

A stable `request_id` makes completed chat retries return saved Markdown without
another model call. Reusing it with different content fails. Simultaneous/interrupted
same-ID requests without a completed assistant response return `INCOMPLETE_TURN`;
retry intentionally with a new ID rather than duplicating a possibly active model
call. Quiz/result transcript publication is atomic and idempotent; a committed
first rendered response wins over later best-effort tutor enrichment.

## Tests and inspected output

```bash
.venv/bin/python -m unittest tests.test_workflow tests.test_streaming tests.test_preparation -v
# Explicitly billable scoped real-index + live-model output acceptance:
OMP_NUM_THREADS=1 .venv/bin/python -m evaluation.workflow_acceptance
# Explicitly billable large-source preparation, durable storage and offline restart:
OMP_NUM_THREADS=1 .venv/bin/python -m evaluation.preparation_acceptance
```

The opt-in check prepares a real scoped Python index from local material and one
official Python 3.12 documentation page (matching the project runtime), generates
a curriculum, obtains five verified questions,
submits a known three-correct/two-incorrect pattern, verifies exactly 3/5 (60%),
checks replay, and streams a live lists/tuples explanation without changing grades.
It writes inspectable Markdown examples and a report under `output/local_workflow/`.
This is an acceptance sample, not a general guarantee of all future model answers.
