# Tutorly — Part 5: Assessment & Adaptation

Deterministic grading, progress tracking, adaptive difficulty and next-skill selection.
The Action Plan's Assessor uses "regular application logic rather than an AI agent":
no LLM grades, scores or chooses difficulty here.

## Files

| File | What it is | Changed? |
|---|---|---|
| `assessment.py` | Core rules: `grade_question`, `decide_difficulty`, `complete_batch`, `skill_accuracy`, `choose_next_skill` | 2 additions only (below) |
| `integration.py` | Adapters for Parts 2/3/4, JSON save/restore, backend functions | New |
| `tutor_handoff.py` | Builds the Part 6 Tutor Agent input | New |
| `tests/test_assessment.py` | Original 10 unit tests | Unchanged |
| `tests/test_integration.py` | 54 integration tests (names start with the scenario number 01–20) | New |
| `tests/fixtures.py`, `tests/teammate_contracts.py` | Test data + snapshot of teammates' Pydantic contracts | New |

Changes to `assessment.py` (nothing removed, no rule changed):
1. `grade_question` raises `ValueError` (not `AttributeError`) when the selection is not text.
2. New `performance_summary(state)`: totals, per-skill correct/incorrect/accuracy, last batch,
   last three answers, current trailing streaks, current difficulty.

## Rules (from the Action Plan, unchanged)

* Batches of exactly 5 questions, one skill, at the student's current difficulty.
* Accuracy = correct / 5. Streaks are counted backwards from the last answer (trailing).
* Up one level: accuracy ≥ 80% AND ≥ 2 correct in a row at the end.
* Down one level: accuracy ≤ 40%, OR (≤ 60% AND last three wrong), OR (≤ 60% AND ≥ 2 wrong in a row at the end).
* Otherwise stay. Never below Easy, never above Hard, never more than one level.
* Next skill: first exposure to every skill (prerequisites first), then the lowest observed accuracy (ties → earlier skill).
* Accuracy is observed performance, not a mastery probability.

## Backend functions (`integration.py`)

All functions take and return plain JSON-safe data, never change their inputs, and raise
`ValueError` with a clear message for bad input. Nothing is saved when an error is raised.

### `plan_next_batch(state, curriculum) -> dict`
* `state`: the student's saved state (`None` for a new student)
* `curriculum`: the Part 3 Curriculum Agent output (dict or Pydantic model)
* returns `{"skill_id", "difficulty", "reason": "first_exposure" | "lowest_observed_accuracy", "batch_size": 5}`

Pass `skill_id` + `difficulty` to Part 2 (Question Writer), then Part 4 (Verifier).

### `prepare_batch(state, curriculum, batch) -> dict`
Call **before** showing the questions. Checks the batch and returns the learner view with
no answer keys: `{"skill_id", "difficulty", "questions": [{"question_id", "prompt", "options": {"A".."D"}}]}`.

`batch` format (Parts 2 + 4 output):
```python
{"skill_id": "loops", "difficulty": "easy",
 "questions": [  # Part 2 QuestionWriter items + the pipeline's question_id
     {"question_id": "q1", "question": "...", "options": ["...", "...", "...", "..."],
      "correct_answer": "...", "explanation": "...", "evidence": "...", "sources": [...]}],
 "verifications": [  # Part 4 QuestionDecision for each question
     {"question_id": "q1", "status": "approved", "reasons": [], "sources": [...]}]}
```
A question is accepted only if its decision says `"approved"`. An answer key from Part 2 is
never treated as verified. Options are mapped to A–D in the writer's order. Duplicate or
equivalent options are rejected (spaces, capital letters, and numbers like `0.5` vs `1/2`, as the Action Plan says).

### `submit_batch(state, curriculum, batch, answers) -> dict`
* `answers`: `{question_id: "A".."D"}` for exactly the five questions (lowercase/spaces are fine)
* returns:
  * `state`: the new state. **The backend saves this.**
  * `result`: `skill_id, previous_difficulty, updated_skill_difficulty, accuracy, correct, total,
    last_three_results, ending_correct_streak, ending_incorrect_streak, reason,
    answers[{question_id, selected_option, correct_option, is_correct}], next_skill_id, next_difficulty`
  * `progress`: `performance_summary` of the new state
  * `tutor_payload`: input for the Part 6 Tutor Agent

### `get_progress(state) -> dict`
The student's dashboard data (`performance_summary`).

## How student state is stored

```json
{"schema_version": 1,
 "attempts": [{"question_id": "q1", "skill_id": "loops", "difficulty": "easy",
               "selected_option": "B", "correct_option": "A", "correct": false}],
 "difficulty_by_skill": {"loops": "easy"}}
```
One state per student. `state_from_dict` rejects corrupted data (unknown fields, bad letters,
`correct` that disagrees with the letters, unknown difficulty). The orchestrator branch's
`progress` shape (same keys, no `schema_version`) is also accepted. The DB step stores this
JSON as-is (one row per student/session).

## Hand-off to Part 6 (Tutor Agent)

`submit_batch(...)["tutor_payload"]` contains, per question: the question, options,
selected letter and text, verified correct letter and text, `is_correct`, explanation and
evidence; plus skill, difficulty, batch performance, next skill/difficulty and this skill's
history. It is a copy: changing it cannot change Part 5's grades. For the orchestrator,
`tutor_handoff.build_tutor_payload(batch, result)` builds the same payload from its
`StoredBatch` / `SubmissionResult`.

## Run the tests

```bash
cd part5_assessment_adaptation
python -m unittest discover -s tests -v      # 64 tests: 10 original + 54 integration
```
Needs Python 3.10+ (tested on 3.11, 3.12, 3.13) and `pydantic` (only for the contract-snapshot tests).

## Connecting to the orchestrator later

On `feature/curriculum-validation`, a teammate's `orchestration/adapters.py::ExistingAssessment`
already calls `complete_batch` and `choose_next_skill` from a copy of this folder (`assessment/`).
When merging:
1. Copy `assessment.py`, `integration.py`, `tutor_handoff.py` into `assessment/`.
2. Suggested 4-line change in `ExistingAssessment.grade`: build `feedback` from
   `state.attempts[-5:]` (Part 5's graded attempts) instead of comparing letters a second time,
   so there is only one grading path.
3. Pass `agents.tutor_agent.TutorAgent()` as `tutor=` to `build_orchestrator`.

## Combined staging checkout

Run tests from the repository root with `python -m unittest part5_assessment_adaptation.tests.test_assessment part5_assessment_adaptation.tests.test_integration -v`. The `assessment` package is a compatibility import of this canonical implementation. See `STAGING.md` for the full combined suite.
