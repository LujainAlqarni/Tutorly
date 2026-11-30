# Persistent subject preparation and durable learning sessions

Preparation is an explicit administrative operation. Learner startup, quizzes and
chat never fetch the whole source collection, rebuild an index or regenerate a
curriculum. There is no total subject character cap.

## Commands the backend can run

From the repository root, using the existing Python 3.12 environment, full
`requirements.txt` dependencies and configured OpenRouter `.env`:

```bash
# One-time setup; this can download sources/models and make billable model calls.
.venv/bin/python -m orchestration.prepare python
# Inspect persisted state without loading RAG models or downloading sources.
.venv/bin/python -m orchestration.prepare python --status
# Check source changes explicitly. Unchanged sources reuse the published version.
.venv/bin/python -m orchestration.prepare python --refresh
# Repeat the SAME failed/interrupted command to resume its frozen source snapshot.
# To deliberately re-fetch instead of resuming that job:
.venv/bin/python -m orchestration.prepare python --refresh --restart
# Explicit new versions, retaining previous versions:
.venv/bin/python -m orchestration.prepare python --regenerate-curriculum
.venv/bin/python -m orchestration.prepare python --rebuild-index
```

`machine_learning` works through the same interface. Preparation processes the
configured subject/shared URLs and local files. A large corpus can require many
model calls; successful source-map batches are reused on retry. No temporary test
corpus is substituted for the production command.

Default artifact storage is the repository's absolute
`data/prepared_subjects`; exported curriculum files use `data/curricula`.
Override with `--artifacts /persistent/prepared --curricula /persistent/curricula`.
The console accepts the matching `--artifacts` option:

```bash
.venv/bin/python -m orchestration.console --student Alice --subject python \
  --database /persistent/tutorly.db --artifacts /persistent/prepared
# Continue the existing path/chat, including a pending quiz:
.venv/bin/python -m orchestration.console --student Alice --session SESSION_UUID \
  --database /persistent/tutorly.db --artifacts /persistent/prepared
```

The local student-name command is demo provisioning, not authentication.

## Application interface and persistent state

```python
from orchestration.factory import build_workflow

# Once per worker. Construction itself does not import native RAG or fetch sources.
workflow = build_workflow(database='/persistent/tutorly.db',
                          artifact_dir='/persistent/prepared')
# Separate administrative operation, before learner requests:
workflow.prepare_subject('python')
# Learner requests: student_id is an existing authenticated integer DB ID.
started = workflow.start(student_id, 'python')
sid = started.session_id
quiz = workflow.quiz(student_id, sid)
result = workflow.submit(student_id, sid, quiz.batch.batch_id, selections)
# Reconnect/restart: reuse this student/session ID, database and artifact directory.
reply = workflow.resume(student_id, sid)
```

`start` loads published files and fails with `SUBJECT_NOT_PREPARED` when no prepared
version exists. It does not silently fall back to preparation or an older corrupt
version. `curriculum_version=N` selects the matching prepared index AND curriculum.
The read path verifies local file fingerprints (cached against file stamps within
a process) without reading source documents or creating embeddings.

The same learning session retains its conversation UUID, full bounded transcript,
pending questions and presented option order, selected answers, completed results,
and adaptive progress in the shared SQLite database. The recent model context is
selected through the budgeted ContextManager, with recent complete turns, older
message recall and grounded summaries. Raw transcript rows remain persisted; see
[context management](CONTEXT_MEMORY.md).

A retry of a completed quiz returns the stored result/first rendered transcript,
without another practice round or five more attempts. Reusing a completed chat
request ID/content returns saved text; an incomplete same-ID turn is explicit.
None of these guarantees rely on process-local Python objects. The application
must retain the session ID; calling `start` again creates a new learning session.

## What preparation does

1. Acquire a per-subject OS lock (Linux/macOS local filesystem). A concurrent
   request receives `PREPARATION_IN_PROGRESS` and cannot duplicate the job.
2. Persist state `preparing`, with the target version/job and current phase.
3. Load sources once and atomically freeze their complete text, provenance and
   IDs. Retry uses this snapshot; `--restart` explicitly re-fetches it.
4. Partition all documents without sampling into bounded source-map requests.
   Defaults: 24,000 source characters and 96,000 serialized request bytes. The
   byte bound is conservative payload sizing, not an exact model-token count.
   CLI options `--batch-chars` / `--request-bytes` configure per-request bounds.
5. Validate each draft's identity, prerequisite graph and allowed source refs;
   require all supplied source references to be represented. Save it by input,
   builder schema, model/reasoning and request settings. A restart reuses valid
   completed checkpoints, including unchanged batches from earlier refreshes.
6. Build one global outline from bounded source inventories, semantically review
   it, and map original sources to its fixed skills. Consolidate objectives and
   validate scope, size, evidence and prerequisites. A quality report records
   source coverage and review results; failures preserve the old active version.
   See [curriculum planning policy](CURRICULUM_PLANNING.md). The model-based review
   does not prove perfect semantic deduplication or educational completeness.
7. Build FAISS and BM25 from those SAME frozen documents in an unpublished version
   directory. No second source download occurs. A curriculum-only regeneration
   can copy an unchanged verified index; forced reindexing never deletes the
   previous active version. Partial unpublished indexes are rebuilt on retry.
8. Hash/validate every persisted artifact and publish the version. Atomically
   switch `active.json` only after the index/curriculum are ready. Retain old
   snapshots; a failed refresh keeps the preceding ready version usable.

The low-level `CurriculumAgent.build` is still a bounded single-request interface.
Its old per-request validation is not a total subject-size limit in this workflow.
The compiler validates structure/provenance, not every generated educational claim.

## On-disk layout, status and failures

```text
data/prepared_subjects/
  checkpoints/<input-and-settings-hash>.json
  python/
    prepare.lock
    status.json
    active.json
    versions/v1.json
    snapshots/<artifact-id>/
      sources.json
      curriculum.json
      curriculum_quality.json
      index/...
      index_receipt.json
      manifest.json
```

JSON/checkpoint writes are atomic and fsynced. Process-owned locks release on
exit/crash. A stale `preparing` marker without a live lock is reported as
`failed` / `PREPARATION_INTERRUPTED`; the next matching prepare resumes it.
Status includes current phase, completed/total batches where known, target job
and active version. A failed refresh can have `state=failed` while the old active
version remains available. No learner read is redirected to an incomplete job.

Failure codes include `SOURCE_LOAD_FAILED`, `CURRICULUM_BUILD_FAILED`,
`INDEX_BUILD_FAILED`, `PUBLICATION_FAILED`, `PREPARED_ARTIFACT_INVALID`,
`INVALID_SUBJECT`, `INVALID_VERSION` and `VERSION_EXISTS`. Messages are sanitized;
provider bodies/credentials are not copied into status. Corrupt prepared files
fail explicitly; an administrative refresh/rebuild can publish a repaired new
version. It does not mutate the corrupt historical version in place.

The shared SQLite schema stays at 13 application tables: `prepared_id` is an
optional field in private session JSON, not an additional table. That identifier
is immutable in a session and resolves its precise index/curriculum pair. Real
RAG snapshot retrieval loads the recorded embedding model, so source/profile
refreshes do not point existing sessions at another model's vectors.

Pre-change core sessions without `prepared_id` remain readable and their saved
pending quizzes/results can still be submitted/replayed. They cannot silently
pretend to have a historical prepared index: the high-level prepared RAG adapter
rejects new unpinned retrieval. No invented retrospective pin or automatic legacy
store migration is performed. A new prepared learning session loads compatible
student assessment history; old conversation records are retained.

Keep BOTH the shared database and artifact directory across application restarts.
Default generated artifacts, checkpoints, DB files and SQLite sidecars are ignored
by Git; these are application data rather than checked-in build outputs.

## Verification

```bash
.venv/bin/python -m unittest tests.test_curriculum_batches \
  tests.test_preparation tests.test_prepared_workflow tests.test_workflow -v
# Explicitly billable scoped full learning workflow + actual model streaming:
OMP_NUM_THREADS=1 .venv/bin/python -m evaluation.workflow_acceptance
# Explicitly billable real sources >100,000 chars; persistent isolated artifacts:
OMP_NUM_THREADS=1 .venv/bin/python -m evaluation.preparation_acceptance
```

The last command uses `data/preparation_acceptance`, separate from production
prepared subjects. Repeats reuse successful preparation rather than intentionally
creating temporary indexes. The harness checks an offline fresh-process startup,
pinned real retrieval and streamed tutoring. It writes a scoped report under
`output/preparation_acceptance`; it does not claim that every production URL/PDF
or future generated question has been certified.

### Preparation throughput

Inventory extraction and fixed-outline source mapping run with up to four requests
in flight by default. Set `TUTORLY_PREPARATION_WORKERS` in the runtime environment
(or `.env` for Docker Compose) to an integer from 1 to 8; use 1 for serial execution
or lower the limit if the provider throttles requests. Global outline construction
and review remain sequential because later calls depend on earlier results.
Unique inventory concepts are consolidated across sources in groups of up to 48,
shrinking each group when necessary to respect the request byte budget.

Results are assembled in source order, and progress counts completed batches.
Completed validated requests retain their atomic checkpoints on interruption or
failure. Changing only the worker limit preserves checkpoint compatibility, so
repeating preparation resumes existing work. Model and reasoning settings are
unchanged. Concurrency reduces waiting time, not the amount of source coverage;
provider rate limits and dependent planning calls still affect total duration.
