# Live execution progress

The existing `stream_start`, `stream_quiz`, `stream_submit`, `stream_chat` and
`stream_respond` generators now yield **`progress` events** alongside `status`,
`delta`, `complete` and `error`. Method arguments remain unchanged. No routes or
frontend are included; the backend forwards these events through its transport.

## Handling events

```python
events = workflow.stream_respond(student_id, session_id, message, request_id=request_id)
try:
    for event in events:
        if event.type == "progress":
            update = event.progress
            # Display/update a status row by update.step_id.
            # Keep progress separate from the Markdown response.
        elif event.type == "delta":
            pass  # Append event.text to the provisional Markdown answer.
        elif event.type == "complete":
            pass  # Confirm event.reply as the completed answer.
        elif event.type == "error":
            pass  # Mark provisional output as failed; show the safe error.
        forward(event.model_dump(mode="json"))
finally:
    events.close()
```

`forward` represents the backend's existing streaming transport. Do not collect
the generator with `list()` before forwarding it; doing so buffers all updates.
An asynchronous route must bridge this synchronous iterator using its framework's
worker facilities rather than blocking its event loop. Keep transport keep-alives
separate; no percentage or fabricated model-thinking messages are generated.

Example `progress` payload (other `StreamEvent` fields may be null):

```json
{
  "type": "progress",
  "progress": {
    "stream_id": "per-invocation-uuid",
    "sequence": 5,
    "step_id": "unique-step-uuid",
    "parent_step_id": "parent-step-uuid",
    "kind": "agent",
    "component": "question_generation",
    "operation": "generate_questions",
    "label": "Generating quiz questions",
    "status": "started",
    "attempt": 1,
    "duration_ms": null,
    "error_code": null
  }
}
```

- `sequence` increases from 1 for progress events within this invocation.
- `step_id` links a start with its terminal update; `parent_step_id` groups nested
  work. These IDs are separate from database agent-run IDs.
- `kind` is `workflow`, `agent` or `tool`.
- `status` is `started`, `succeeded`, `failed` or `cancelled`. On disconnect there
  may be no final cancellation event because the consumer has closed the stream.
- `attempt` distinguishes question-generation/validation attempts and actual
  provider request attempts. They are separate counters on separate steps.
- Terminal updates include `duration_ms` and a fixed `STEP_FAILED` code on failure.
  Duration is wall time and may include consumer backpressure.

`succeeded` means the operation returned successfully. In particular, a validation
call can complete successfully while rejecting its questions; it does not mean
every question was approved. A following generation attempt is a new pair of
events. Only verified questions reach quiz Markdown. Only `complete` confirms the
whole request; a failed tutor step may be followed by a successful graded result
using the existing verified explanation fallback.

## Reported work

| Flow | Live steps and tools |
|---|---|
| Start | Load prepared subject, create learning session |
| Quiz | Select skill, retrieve sources, generate questions, validate questions, save state/transcript |
| Submission | Grade answers, save grade, tutor feedback when configured, save transcript |
| Chat | Tutor step, retrieve sources, select memory/context, stream model response, save completed answer/memory job |
| OpenRouter | Structured request, each real HTTP request attempt, streamed response |

Model tools appear only when a real configured adapter calls OpenRouter. A custom
offline adapter does not produce fictional provider events. Cached quiz/chat/
submission retries report only work actually performed; they do not replay old
agent steps. Pending quizzes continue to block chat explanations.

Prepared curricula are loaded at learner startup. Curriculum generation and
index building remain separate administrative preparation work. Background memory
compaction also remains separate from the learner's response stream; unrelated
jobs never appear in a chat request's progress.

## Timing, cancellation and isolation

Nested synchronous calls run on one worker thread per actively consumed stream
in the same process. A bounded one-slot queue and acknowledgements forward events
as work happens, including while retrieval or a model request is blocked. The
producer waits for consumption, so it cannot race through an abandoned stream
and save an unseen partial chat answer. No subprocess is started for streaming.
Custom adapters execute on this worker thread; create database connections per
call rather than sharing a connection tied to the caller's thread. The supplied
SQLite repositories already open connections per operation.

Close the iterator on disconnect. Cancellation stops at the next progress/delta
checkpoint and closes the upstream response on the producer thread. A currently
blocked synchronous I/O call cannot be forcibly terminated; its configured timeout
still applies, and close waits at most one second for worker cleanup. Closing a
Python iterator must not race another thread actively executing `next()` on that
same iterator. Already committed grades remain durable, including if the client
disconnects before receiving the final result; resubmission/replay remains safe.

Progress uses request-local context, so concurrent chats have independent IDs,
sequences and parent steps. It works even when execution-history logging is
disabled or unavailable. Events contain only registered labels, operation names,
IDs, statuses, attempts and durations. They exclude tool arguments/results,
questions and private answer keys, retrieved text, chat content, credentials,
provider error bodies and model reasoning. Progress is transient; existing
execution history remains the durable diagnostic record.

## Adding an agent/tool

Existing orchestrator adapters already run through `_execute`. Add the static
`(component, operation)` entry to `orchestration.progress.STEPS` to expose a new
public label. For additional nested tool work, wrap the actual call:

```python
from orchestration.progress import progress_step

with progress_step("retrieval", "retrieve_context"):
    chunks = retriever.retrieve(subject, query)
```

Use a registered name that describes the actual work. Unknown names are omitted;
never use user text, arguments or provider bodies as labels. Outside an active
stream, the wrapper executes normally without emitting progress. There is no
global subscriber to install or change on a shared workflow instance.

## Verification

```bash
.venv/bin/python -m unittest tests.test_progress tests.test_workflow tests.test_context_integration tests.test_streaming -v
# Opt-in live indexed retrieval + streamed model/progress check:
OMP_NUM_THREADS=1 .venv/bin/python -m evaluation.preparation_acceptance
```

Offline checks gate blocking calls and verify their start events arrive before
completion, plus nested order, provider retries, verification retries, privacy,
parallel isolation, backpressure, cancellation, fallback grading and replay.
The live check saves a report and progress sample in `output/preparation_acceptance/`.
