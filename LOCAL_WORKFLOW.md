# Local learning workflow and streaming

This workflow is integrated on `staging/integration`.
No frontend, HTTP routes, server or deployment is introduced. The underlying
`LearningOrchestrator` still exposes its existing typed interfaces. The new
`LearningWorkflow` composes it with subject preparation, transcripts, a grounded
conversation tutor, Markdown output and transport-independent streaming events.

## Use directly from Python

```python
from orchestration.factory import build_workflow

workflow = build_workflow(database='data/tutorly.db')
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

## Preparation and limits

`start` calls `SubjectPreparer.prepare`: ensure/reuse the subject's actual RAG
index, load the latest valid saved curriculum, or generate and atomically save an
initial version. Within a preparer instance the index is checked once; call
`prepare_subject(subject, rebuild_index=True)` after source/config changes.
Curriculum versions are immutable. Explicit regeneration chooses the next version;
`curriculum_version=N` pins session start to a requested saved/generated version.
Corrupt latest versions cause a clear error, never a silent downgrade.

Source documents are loaded through the existing pipeline and split without
omitting source text. The current CurriculumAgent limit is 100 chunks, 12,000
characters/chunk and 100,000 characters total. Large production collections must
be separated into focused subjects or have a separately reviewed curriculum
installed with `CurriculumAgent.persist(curriculum, 'data/curricula/SUBJECT/vN.json')`.
Oversized automatic curriculum builds fail explicitly; this implementation does
not silently describe a few retrieval hits as a complete book/subject curriculum.
The full production URL/PDF collection is not automatically certified by the
scoped acceptance test.

## Streaming contract

```python
for event in workflow.stream_respond(student, started.session_id,
                                     'Explain tuple immutability', request_id='turn-002'):
    if event.type == 'delta':
        print(event.text, end='', flush=True)
    elif event.type == 'complete':
        reply = event.reply
    elif event.type == 'error':
        print(event.error_code, event.text)
```

Available generators: `stream_start`, `stream_quiz`, `stream_submit`, `stream_chat`
and `stream_respond`. Each event is a Pydantic `StreamEvent` and can be serialized
with `.model_dump_json()` by a future transport. Event types:

- `status`: work began; stage describes preparation/generation/grading/chat.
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
as completed; the learner request remains in the transcript.

**Quiz and graded-tutor responses are buffered for validation first**, then their
safe Markdown is emitted in chunks. Status events are immediate, but raw generated
questions, evidence/answer keys and unvalidated tutor explanation fragments are
never streamed before their required checks. A synchronous blocked provider call
cannot be interrupted just by inspecting another event; transports may close the
iterator, and configured network timeouts remain the upper bound on blocked I/O.

Pending quizzes block conversational explanations to prevent answer-key bypass.
After grading, chat retrieves source context and uses recent user/assistant
messages (up to 20 turns / 12,000 characters; long prior messages are explicitly
shortened for context). Source material and chat history are treated as untrusted
data. The transcript stores full bounded content; diagnostics store only selected
metadata. Chat never changes the authoritative score/progress tables.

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
```

The opt-in check prepares a real scoped Python index from local material and one
official Python 3.12 documentation page (matching the project runtime), generates
a curriculum, obtains five verified questions,
submits a known three-correct/two-incorrect pattern, verifies exactly 3/5 (60%),
checks replay, and streams a live lists/tuples explanation without changing grades.
It writes inspectable Markdown examples and a report under `output/local_workflow/`.
This is an acceptance sample, not a general guarantee of all future model answers.
