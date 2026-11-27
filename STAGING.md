# Combined branch integration

`staging/integration` combines the fetched branch heads:

- `origin/main`: `28e22d6`
- `origin/feature/curriculum-validation`: `734c150`
- `origin/part5-assessment-adaptation`: `5c12a41`
- `origin/part6-tutor-agent`: `f19e5f8`
- `origin/feature/rag-question-generation`: already included in main.

Main and all source feature branches are unchanged by creating staging.

## Integration fixes

Git detected the old assessment directory as renamed to `assessment/`, conflicting
with the updated branch's `part5_assessment_adaptation/` additions. The updated
Part 5 package is the canonical implementation. `assessment/` is a compatibility
import, so existing orchestrator callers and new Part 5/Tutor callers share the
same classes and grading functions rather than maintaining two copies.

The orchestrator now uses Part 5's validated state serialization and question
conversion. Its stricter equivalent-option checks run before publishing a batch.
The grading/difficulty policy itself is unchanged. Tutor handoff accepts the real
orchestrator batch/result models.

The default factory now enables `TutorAgent` with the shared OpenRouter client,
including usage recording. Pass `tutor=None` explicitly to disable tutoring or
supply a custom tutor adapter. Provider failure still falls back to verified
explanations after durable grading.

Tests use package-qualified imports rather than relying on folder-local names or
modifying `sys.path`. Run Part 5 tests from the repository root.

## Verification

```bash
.venv/bin/python -m unittest \
 tests.test_curriculum_validation_agents tests.test_agents_regressions \
 tests.test_orchestration tests.test_shared_database tests.test_history \
 tests.test_history_regressions assessment.tests.test_assessment \
 part5_assessment_adaptation.tests.test_assessment \
 part5_assessment_adaptation.tests.test_integration tests.test_tutor_agent \
 tests.test_staging_integration -v

# Explicitly billable, local-text retrieval (no native RAG model loads):
.venv/bin/python -m evaluation.staging_acceptance
```

The offline command runs 192 unittest checks, including legacy compatibility and
canonical assessment tests. It covers real Part 5-to-tutor handoff, default factory
composition, incorrect-answer explanations, tutor failure fallback, replay without
repeated tutoring, equivalent-option rejection, shared database/history, and the
existing curriculum/verifier suite. The GitHub workflow includes all these modules.

The live command exercises actual OpenRouter generation, verification and tutor
explanations, grading five incorrect selections, usage history and restart/replay.
It asserts that live tutor explanations were used, rather than silently accepting
fallback as proof of a successful live Tutor Agent call. It uses the local Python
basics source; it is not a new test of the complete production RAG corpus.

This branch is for integration review. It does not supply a frontend, HTTP API,
authentication, production deployment or a general educational-quality benchmark.
