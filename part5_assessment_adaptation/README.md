# Tutorly — Part 5: Assessment & Adaptation

Standalone Python implementation for **Part 5 only**. Part 6 (Tutor Agent) is intentionally excluded.

## Features
- Deterministic grading for verified four-option multiple-choice questions
- Tracks attempts and observed accuracy per skill
- Updates difficulty only after a batch of 5 questions, using Group 10 Action Plan thresholds
- Selects skills using a provisional diagnostic/weak-skill policy and optional prerequisites

## Run tests
From this folder:

```bash
python -m unittest discover -s tests -v
```

## Main functions
`grade_question`, `complete_batch`, `decide_difficulty`, `skill_accuracy`, `choose_next_skill` in `assessment.py`.

## Integration notes
- The question-generation/validation pipeline must provide `verified=True` only for accepted questions.
- The backend must save/restore `StudentState` across sessions; persistence is not included.
- A batch must contain 5 questions of the same skill and current difficulty.
- The implementation defines streaks as *consecutive answers at the end of the batch*; confirm this interpretation with your team.
- Skill accuracy is observed performance, **not** a validated mastery score.
- This module does not train an AI model and uses no external API.
