# Shared orchestrator persistence

`SharedDatabaseStore` is the default orchestrator store. It uses the same
`database.connection.DB_PATH` as the team's query layer (`data/tutorly.db`, or
`TUTORLY_DB_PATH` configured before import). A constructor/factory path override
initializes and migrates that specific file; it does not mutate the global path.

Existing tables and public query functions remain intact. Orchestrator learning
sessions are saved in a separate `orchestration_sessions` table because the team's
`sessions` table means a five-question practice round, not a whole learning path.
Mappings preserve stable versioned curriculum skill keys and private question UUIDs
while relating them to the existing integer skills and canonical question bank.

On generation, independently approved questions enter the shared question bank.
Existing equal skill/difficulty/prompt rows are reused only when question type,
options, answer, explanation and evidence also agree. Different content fails
atomically rather than overwriting another member's question. Mappings preserve
both caller UUIDs and canonical row IDs. On submission, one shared practice round,
five attempts, and updated difficulty/mastery/round counts are saved together with
the private session revision and result, in one SQLite transaction. Tutor-only
updates and replays do not write more attempts or increment rounds. The orchestrator
does not call `finish_session` or `submit_answer` again, avoiding double recording.
Legacy reports and performance queries can read these same rows immediately.

A numeric student label means an existing database student ID and must exist.
Pass `str(student['id'])` from the frontend's student lookup. Non-numeric labels
are resolved case-insensitively as names for local CLI compatibility, under the
same transaction; this is not authentication. Curriculum skills are registered in
prerequisite order. Renaming a stable skill key requires a new curriculum version.
Snapshots remain pinned to the supplied version.

New sessions load historical compatible MCQ attempts and current difficulties for
that student and curriculum skills from the shared database. Existing active
sessions retain their own snapshots. Simultaneous separate learning sessions for
one student are not globally serialized as one learning path; applications should
resume a session rather than opening parallel paths when a single adaptive sequence
is desired. The reporting database still records each completed round once.

Assessment accuracy remains observed performance in 0..1. The team's existing
`update_mastery` heuristic is reused for report compatibility (easy/medium/hard
caps and smoothing); it is separate from the assessment difficulty-selection policy
and is not a validated probability of mastery. No new mastery thresholds are
introduced by this integration. Legacy True/False attempts are excluded when
reconstructing MCQ-specific assessment state.

Run regression tests with:

```bash
.venv/bin/python -m unittest tests.test_shared_database -v
```

Old standalone orchestration SQLite files remain readable through `SQLiteStore`;
they are not silently imported into the shared database. If persistent learner
records were created during earlier prototypes, migrating them requires an explicit
mapping/import rather than copying the incompatible `sessions` table.

Legacy callers can resolve identifiers with
`store.canonical_question_id(private_uuid)` and
`store.canonical_skill_id(curriculum_id, version, skill_key)` before using existing
query functions. A reused bank question can have a different canonical ID from the
batch's private UUID. Submissions must still go through the orchestrator, not through
`submit_answer` as a second write path.
