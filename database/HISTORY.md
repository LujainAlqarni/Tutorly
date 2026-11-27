# Conversation and execution history

`init_db(path)` now creates sixteen application tables: six original learning
records, three orchestration tables, four history tables and three context-memory
tables. Existing databases
are extended without dropping learner data; initialization is repeatable. The
private orchestration table definitions now live in the shared schema so their
foreign keys exist even when initializing without the orchestrator factory.

## Conversations and messages

`HistoryRepository(path)` initializes the schema and exposes:

```python
from database.history import HistoryRepository

repo = HistoryRepository(db_path)
conversation = repo.create_conversation(student_id, 'Python lists',
    orchestration_session_id=learning_session_id)  # session link is optional
message = repo.add_message(student_id, conversation, 'user', 'Why is my list mutable?',
    client_message_id='client-turn-001')
repo.add_message(student_id, conversation, 'assistant', 'Lists allow changes to their elements.')
page = repo.list_messages(student_id, conversation, after_sequence=0, limit=100)
# Next ascending page: after_sequence=page[-1]['sequence'].
conversations = repo.list_conversations(student_id, limit=100, offset=0)
record = repo.get_conversation(student_id, conversation)
```

Every chat read/write is student-scoped. The application must supply an
authenticated student ID; these repository methods are not themselves login or
network authorization. Linking a conversation to a learning session requires the
same student owner. Messages are separate from assessment attempts/progress and
never update grades.

Roles are user/assistant/system/tool. Content is nonempty, preserved verbatim up to
32,768 characters; titles are limited to 256 characters. Messages append under an
immediate SQLite transaction with unique, increasing per-conversation sequence
numbers. Concurrent writers cannot receive the same sequence. An optional
`client_message_id` makes retries idempotent; reuse with different role/content
raises `ValueError`. No client ID means every append is a new message. Reads sort
ascending, support `after_sequence` and optional `before_sequence`, with limits
from 1 to 500. Cross-student reads return no data; writes fail.

The learning workflow uses these interfaces for streamed tutoring. `messages`
also has `turn_state` and `reply_to_id`; the context repository owns the
pending/complete/interrupted lifecycle. `conversation_memory`,
`conversation_memory_items` and `conversation_memory_jobs` store derived memory
and durable background work. See [persistent context](../CONTEXT_MEMORY.md) for
worker setup and transaction behavior. There is no duplicate `chat_history` table.

## Agent runs

The default orchestrator factory enables `ExecutionHistory` in the same shared
SQLite database. `generate_batch` and `submit_batch` produce correlated root runs,
with child runs for adaptation, retrieval, question generation, verification,
assessment and optional tutoring. Retry rounds have separate child runs and an
attempt number in metadata. Replaying a submission produces a request run but
does not regrade or create duplicate assessment attempts. `get_session` polling is
not logged as an agent run.

Runs contain session/batch/parent references, component/operation, model when
known, status, timing, bounded metadata, error codes, and nullable input/output
usage and cost. The shared OpenRouter client reports actual successful-response
usage through an optional observer; no tokens/cost are estimated when unavailable.
Failed/refused/malformed provider responses may have unknown usage even if billed.
Provider transport attempts are recorded when available. Root rows do not sum
child token fields, avoiding double-counting.

Standalone modules may opt into the same interface:

```python
from orchestration.tracing import ExecutionHistory

history = ExecutionHistory(repo, model='openai/gpt-6-luna')
with history.span('curriculum', 'build_map', session_id=learning_session_id):
    curriculum = curriculum_agent.build(subject='python', chunks=source_chunks)
```

For model usage in an explicit span, set `client.usage_observer = history.record_usage`.
A curriculum built before a learning session can use an unlinked run instead.

Direct repository lifecycle methods are `start_run`, `finish_run`, `get_run` and
`list_runs`. Session/message/conversation/parent references must agree; parent
runs must still be running. Finishing is atomic and terminal: identical repeated
finishes preserve the existing record, while changing terminal values fails.
Omitted metadata and usage preserve existing values. Finish children before their
parent. Symbolic uppercase error codes are accepted; arbitrary exception text is
not. Server-side diagnostic run queries are administrative interfaces, not
student-facing endpoints.

History recording in the orchestrator is best effort: diagnostics/database errors
cannot undo a committed grade or hide its result. A process crash can leave a
running row unfinished; do not interpret it as a completed success. Cleanup or
abandoned-run reconciliation is a future operational policy.

## Tool calls

Tools can use `start_tool_call(run_id, name, metadata=...)`,
`finish_tool_call(call_id, status=..., error_code=..., metadata=...)` and
`list_tool_calls(run_id)`. A tool call requires an existing running agent run,
and its parent cannot finish while a child tool call is running. Timings/statuses
are persisted independently of learner messages.

The current deterministic Python workflow does not pretend its module calls are
LLM-selected tools. Its `tool_calls` table stays empty unless an actual tool
integration explicitly records a call. These interfaces are ready for later
agents; no tool-execution engine is introduced by this migration.

## Data bounds and regression tests

Execution metadata is caller-selected JSON object data limited to 16 KiB and
20 nesting levels. Keys resembling credentials are redacted recursively. Automatic
instrumentation writes counts, IDs and statuses, never prompts, retrieved context,
answer keys, provider bodies or exception messages. Do not put secrets or raw
request/response payloads in ordinary metadata strings: key redaction is not a
universal sensitive-text detector. Learner-visible message content is stored as
conversation content, not copied into diagnostic metadata.

Run offline tests (no API keys or RAG model downloads):

```bash
.venv/bin/python -m unittest tests.test_history tests.test_history_regressions -v
```

They cover original-schema migration/data preservation, ownership and link
checks, sequence pagination and concurrent appends, idempotency/conflicts,
agent/tool transitions, secret-key redaction, JSON/usage limits, orchestrator
stage correlation, provider usage and best-effort logging failure.
