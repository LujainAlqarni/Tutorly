# Persistent chat context

The default `build_workflow()` assembles chat context through `ContextManager`.
It uses the orchestrator's shared SQLite database. Completed answers atomically
enqueue memory work; a separate worker compresses older messages. Chat streaming
never waits for a summary-model call.

## Backend integration

Keep the authenticated **student ID and session ID** for the chat. Reuse the
session on later requests and after restarts; `start()` creates a new learning
conversation. The workflow resolves its conversation ID and checks ownership.
The backend must authenticate the student before supplying this ID.

```python
from orchestration.factory import build_workflow

workflow = build_workflow(database="data/tutorly.db")
saved = workflow.resume(student_id, session_id)

for event in workflow.stream_chat(
    student_id, session_id, "Explain our earlier spacecraft example",
    request_id="stable-client-request-id",
):
    publish(event.model_dump(mode="json"))
```

`publish` represents the backend transport, not a provided route. Public chat,
quiz and submission method arguments remain unchanged. `StreamEvent` now also
supports [live agent/tool progress](STREAMING_PROGRESS.md). Responses
contain Markdown. Only `complete` confirms the final stored answer; deltas are
provisional until then. On disconnect, close the iterator. Cancellation/failure
leaves an interrupted user row and never stores a partial completed answer.

Repeating a completed request with the same ID/content replays saved Markdown
without another model call. Different content returns `REQUEST_CONFLICT`. An
unfinished same-ID request returns `INCOMPLETE_TURN`; intentionally retry with a
new ID. Another request while a chat answer is active returns `TURN_IN_PROGRESS`.
Expired leases permit a new turn and fence out old writers. If assessment state
changes during streaming, `SESSION_CHANGED` prevents saving a stale answer.
Pending quizzes continue to block explanations.

## Run the memory worker

Run this **alongside the backend**, with the same database path and OpenRouter
environment settings:

```bash
.venv/bin/python -m orchestration.memory_worker --database data/tutorly.db --watch
```

For a bounded drain in a scheduler or local script:

```bash
.venv/bin/python -m orchestration.memory_worker --database data/tutorly.db --max-jobs 10
```

Alternatively call `workflow.process_memory(max_jobs=10)` from an existing
background job. Do not call it inside the response generator. The default factory
uses the same OpenRouter model/reasoning setting for memory extraction. No new key
is needed. The CLI drains a bounded number of claims unless `--watch` is supplied;
watch polls an idle queue every two seconds. It never rebuilds indexes/curricula.

Jobs coalesce before starting and use exclusive leased claims. They checkpoint
the message cursor, fragment offset and draft memory so another process can
resume. A claim processes at most four bounded model batches before releasing
unfinished work. Successful partial progress does not consume a retry. Failures
back off and stop after three attempts; later jobs can cover the still-unprocessed
history. Stale workers cannot overwrite reclaimed leases or newer memory revisions.

If no worker runs, recent history and older-message recall still work; summaries
and extracted preferences stay at their last completed revision. Inspect owned
job status with:

```python
jobs = workflow.context_manager.repository.jobs(student_id, saved.conversation_id)
```

## What enters each prompt

The current question and compact authoritative learning state are protected.
Remaining budget selects the strongest educational source, newest complete turns,
explicit memory items, graded feedback, rolling summary, relevant older messages,
additional recent turns and additional sources. Every addition checks the fully
serialized prompt, including system instructions and envelope allowance. Memory
compaction also counts its structured-output schema.

- Default recent context: six complete turns, with the newest two prioritized.
- Older recall searches this conversation, ranks lexical matches and selects up
  to four message groups. It is bounded keyword retrieval, not semantic vector
  search or a promise to recall every old detail.
- Whole messages/turns are preferred. Oversized material can contribute whole
  paragraphs or fenced code blocks. An oversized code block is omitted rather
  than sliced into an apparently complete example. Raw transcript text remains.
- Summaries have at most twelve short evidence-linked points. The newest six
  turns remain raw rather than being immediately compacted.
- Memory slots cover language, explanation style, example style, learning goal,
  misconception observation and an open question. Values are literal user quotes
  with source IDs/sequences. Corrections replace the active value while retaining
  superseded history; explicit forgetting records an inactive tombstone.
- Every summary quote must occur in a completed message from this chat. Memory
  items must quote a user message. Foreign IDs, fabricated quotes and interrupted
  messages cannot become accepted memory. Provenance is checked deterministically;
  semantic summary quality still depends on the model.

Grades, correctness, progress and difficulty come from persisted grading state.
The prompt explicitly prioritizes these over recalled claims. Chat never writes
assessment tables. Conversation memory and educational sources have separate
fields; recalled assistant claims do not become RAG evidence. Supplied history
and sources are treated as untrusted data.

## Budgets and customization

Defaults in `.env.example`:

| Setting | Default |
|---|---:|
| `CONTEXT_INPUT_TOKENS` | 32000 |
| `CONTEXT_OUTPUT_TOKENS` | 8192 |
| `CONTEXT_REASONING_RESERVE` | 4096 |
| `CONTEXT_WINDOW_TOKENS` | 65536 |

Input + output + reasoning reserve must fit the configured window. Output is
passed as client `max_tokens`; reasoning reserve is application headroom, not a
separately enforced provider allocation. Configure limits for the runtime model;
they are not discovered automatically from OpenRouter.

The default counts UTF-8 bytes conservatively and labels diagnostics
`utf8_byte_estimate`. This is **not an exact model token count**. Inject a verified
matching tokenizer when available:

```python
from orchestration.context import ContextPolicy

class ModelCounter:
    name = "verified-runtime-tokenizer"
    def count(self, text):
        return len(tokenizer.encode(text))  # supply the actual matching tokenizer

workflow = build_workflow(database="data/tutorly.db",
    context_policy=ContextPolicy(), token_counter=ModelCounter())
```

Essential question/state that cannot fit returns `CONTEXT_INPUT_TOO_LARGE`
instead of silently truncating the question. Audit metadata stores counts,
estimate/counter name and revisions, not prompt bodies. Actual provider usage
stays separate. Custom chat adapters should accept `context_packet` and send its
`system`, `user` and `output_tokens` unchanged; `ConversationTutor` does so.

## Database additions

Initialization migrates existing databases without dropping transcript rows.

| Table | Data |
|---|---|
| `conversation_memory` | Per-chat summary, covered sequence, revision, active turn lease |
| `conversation_memory_items` | Quoted facts, source messages, active/superseded/forgotten history |
| `conversation_memory_jobs` | Job states, target sequence, attempts, leases, checkpoints |

`messages` adds `turn_state` (`pending`, `complete`, `interrupted`) and
`reply_to_id`. A completed assistant reply, user completion and queue update
commit in one transaction. Legacy completed messages remain available; old failed
chat requests without assistant counterparts are excluded from context. There
are now **16 application tables**.

## Verification

```bash
.venv/bin/python -m unittest tests.test_context_memory tests.test_context_manager tests.test_memory_worker tests.test_context_integration -v
# Explicitly billable live memory extraction and streamed-answer check:
.venv/bin/python -m evaluation.context_acceptance
```

Offline cases cover long histories, old-example recall, budgets, whole code
blocks, ownership/chat isolation, corrections/forgetting, transactional rollback,
parallel claims/turns, failures/retries, process restart, cancellation and stale
assessment state. The live check inspects a recalled example and recorded 3/5
score after memory correction/restart, compares streamed and saved text, and
checks replay without a provider call. It uses fixture retrieval/quiz generation,
real grading/storage, and real OpenRouter memory/tutor calls; indexed retrieval
is checked separately by `evaluation.preparation_acceptance`.
