# Runtime model providers

Every default model-backed runtime component uses
`agents.model_client.build_model_client()`:

1. A nonblank `GEMINI_API_KEY` selects Gemini, even when both keys exist.
2. Otherwise, `OPENROUTER_API_KEY` selects OpenRouter.
3. Without either key, model requests fail with a configuration error. Reading
   saved preparation status or learner data does not require a model request.

This applies to the standalone question writer, curriculum inventories and course
planning/review, quiz generation and verification, grading explanations, tutor
chat streaming, and the memory worker. Deterministic grading and local retrieval
remain local. Explicitly injected clients remain supported for tests/custom use.
The old `LLM_PROVIDER` setting no longer controls the standalone writer.

Configure the ignored `.env` file:

```dotenv
# Gemini wins whenever this key is nonblank.
GEMINI_API_KEY=
GEMINI_MODEL=gemini-3.1-flash-lite
GEMINI_TIMEOUT=45

# Used when GEMINI_API_KEY is absent, empty or whitespace.
OPENROUTER_API_KEY=
OPENROUTER_MODEL=openai/gpt-6-luna
OPENROUTER_REASONING_EFFORT=high
OPENROUTER_TIMEOUT=45
```

Keep the team's chosen model ID in the selected provider's model setting.
OpenRouter's reasoning setting is not sent to Gemini; Gemini uses its model's
defaults. Restart the app and any memory workers after changing credentials:
existing workflow clients (including Streamlit's cached workflow) keep their
original provider. Also check shell environment variables, which take precedence
over `.env` values. To select OpenRouter, clear the Gemini key from both locations.

Provider selection happens when clients are constructed. Authentication, rate
limit, network, validation or partial-stream failures do **not** switch to another
provider. Both adapters validate structured results against the requested
Pydantic contract. Gemini retries transient structured-request failures at most
twice; partial streams are never retried or accepted as complete. HTTP responses
close on completion, failure or cancellation. Progress events identify the
selected provider; history records its model and available token usage (Gemini
does not provide a per-request monetary cost here). Thought parts are never
forwarded as tutor text.

Prepared subjects/checkpoints stay local and are not distributed through Git.
Changing provider does not automatically replace a published curriculum. An
explicit refresh/regeneration uses the selected provider, with its model included
in checkpoint settings. New provider settings can prevent reuse of unfinished
checkpoints from the previous model.

Protocol references: [Gemini generate/stream API](https://ai.google.dev/api/generate-content)
and [JSON Schema output](https://ai.google.dev/gemini-api/docs/structured-output).

Offline verification:

```bash
.venv/bin/python -m unittest tests.test_model_clients -v
.venv/bin/python -m evaluation.qa.run_regression
```
