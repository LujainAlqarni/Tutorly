# Tutorly — Part 6: Tutor Agent (`agents/tutor_agent.py`)

Explains a student's mistakes after Part 5 has graded a batch ("explain" and "say" in the Action Plan).

## What it does

| Method | Input | Output | Uses LLM? |
|---|---|---|---|
| `TutorAgent(provider).explain(payload)` | Part 5 `tutor_payload` | `TutorFeedback` (per-question message + tip, `say`, `encouragement`, `used_fallback`) | Only for wrong answers |
| `TutorAgent.say(payload)` | Part 5 `tutor_payload` | Short summary, e.g. "You answered 3 of 5 correctly on loops (easy). This skill stays at easy. Next: lists at easy." | No |
| `TutorAgent(provider).feedback(batch=, result=)` | Orchestrator `StoredBatch` + `SubmissionResult` JSON | Plain text | Only for wrong answers |

## Safety rules

* **Never grades.** `is_correct`, letters, accuracy and difficulty are copied from Part 5. The LLM schema
  (`TutorLLMOutput`) has only `question_id`, `explanation`, `tip`, `encouragement`.
* **Checks the LLM's text.** It is thrown away if it explains different questions, is empty or too long,
  names a different correct option ("the correct answer is B"), or tells the student a wrong answer was right.
  Encouragement that contains numbers is dropped (scores come only from Part 5).
* **Never blocks learning.** On any LLM problem (no key, timeout, bad JSON, failed check), each question
  shows its verified explanation from the question bank and `used_fallback` is true.
* **Prompt injection.** Question text, options and evidence are sent as JSON data inside `<data>` and the
  system prompt says to treat them as untrusted.
* No API keys in code or logs (only the error class name is logged).

## LLM provider

Pass any object with either interface:
* `generate(system_prompt, user_prompt, output_schema) -> JSON text`: `LLMProvider` in `agents/question_writer.py` (main, Gemini)
* `complete(system=, user=, schema=) -> model`: `OpenRouterClient` on `feature/curriculum-validation`

With no provider, it uses `agents.question_writer.get_provider()` (reads `GEMINI_API_KEY` and `GEMINI_MODEL` from `.env`).

```python
from agents.tutor_agent import TutorAgent
from part5_assessment_adaptation.integration import submit_batch

out = submit_batch(state, curriculum, batch, answers)
feedback = TutorAgent().explain(out["tutor_payload"])
print(feedback.as_text())
```

## Tests

```bash
python -m unittest tests.test_tutor_agent -v    # from the repo root; 23 tests, fake providers, no API calls
```
Not yet tested: a real Gemini/OpenRouter call, and explanation quality with real students.
