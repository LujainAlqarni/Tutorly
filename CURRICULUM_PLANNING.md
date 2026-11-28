# Outline-first curriculum generation

The published curriculum is now a course-wide plan, not the union of independent
per-source skill lists. Existing prepared versions and sessions remain readable.
New preparation uses the `outline_first_v2` pipeline in
`agents/curriculum_outline.py`, called by `BatchedCurriculumBuilder`.

## Flow

1. **Inventory every source batch.** The low-level `CurriculumAgent.build` returns
   a concise source-local inventory. These candidate abilities are not published
   progress-tracking skills. Original source text stays intact for mapping/RAG.
2. **Build one global outline.** Bounded updates combine the current outline with
   the next concept summary. The model consolidates equivalent abilities against
   a shared course scope and level. Final IDs belong to this outline.
3. **Review and repair.** A semantic review checks distinct assessable abilities,
   granularity, scope and prerequisites. A failed review receives up to three bounded
   outline repair attempts; unresolved issues stop publication. Repairs receive the
   review history to preserve earlier fixes, and retries resume the latest repaired
   outline. Reasonable educational sequencing is allowed; prerequisites are not
   required to be a mathematically minimal dependency graph.
4. **Map original sources to fixed skill IDs.** Each assignment needs an existing
   canonical ID, an actionable objective, and an existing source-passage ID.
   The application copies that exact source excerpt (up to 480 characters), so
   the model cannot invent or mistype a quotation. The passages cover all text;
   this is not source sampling. Every input
   chunk gets a coverage decision: mapped, supporting, or out_of_scope with a reason.
   Essential missing abilities are proposals, not immediately added skills. One
   consolidation/remapping round is allowed; unresolved gaps stop publication.
   If an outlined skill received no assignment, a bounded focused pass searches
   original passages for just the missing IDs. It cannot expand the outline or
   invent evidence; unsupported skills still block publication.
5. **Consolidate objectives.** Bounded selections merge equivalent objective
   phrasing and keep a compact set of actual mapped objectives. The selector
   cannot invent or rewrite objectives. Source references from all mapped
   candidates remain attached to their canonical skill, including when redundant
   objective phrasing is removed.
6. **Validate and publish.** Structural/source/graph checks plus the semantic
   review guard publication. A quality report is fingerprinted in the prepared
   manifest. Prior active versions remain available if any step fails.

There is no total subject text cap. Source requests and planning/mapping/selection
requests are bounded. Mapping splits source payloads further when the full outline,
JSON schema, instructions allowance and text cannot fit together. A policy/outline
that cannot fit even a minimal request fails explicitly rather than truncating it.

## Course policy

Default `CurriculumPolicy`:

| Field | Default | Meaning |
|---|---|---|
| level | beginner_to_intermediate | Intended learner level |
| scope | Core practical proficiency | Specialist details support objectives |
| target_skills | 40 | Guidance; never pad a small course to this size |
| max_skills | 80 | Publication guard; excess is rejected, never sliced off |
| max_topics | 16 | Course organization guard |
| max_objectives_per_skill | 6 | Compact distinct objectives per ability |

These are configurable course design choices, not a claim that all Python courses
must have the same size. The structural policy supports up to 160 skills; larger
learning programs should be divided into scoped courses. A tiny source collection
can legitimately produce one or a few skills. Semantic review is model-based and
cannot guarantee educational completeness or perfect duplicate detection.

## Commands

```bash
# First preparation with defaults:
.venv/bin/python -m orchestration.prepare python

# Existing prepared maps are not rewritten automatically. Publish a NEW version:
.venv/bin/python -m orchestration.prepare python --regenerate-curriculum \
  --level beginner_to_intermediate --target-skills 40 --max-skills 80 \
  --scope "Core Python programming; specialist APIs are reference material"

# Inspect progress; curriculum_stage identifies inventory/outline/review/mapping/objectives:
.venv/bin/python -m orchestration.prepare python --status
```

Use the same policy arguments to resume an interrupted generation. Changing the
policy changes cache fingerprints. `--refresh` with a changed policy also creates
a new version, while plain preparation continues to load the existing ready map.
An unchanged index can be reused; curriculum regeneration does not require new
embeddings when sources/index settings are unchanged. Regeneration still reads
configured sources as part of explicit preparation, rather than learner requests.

Python integration:

```python
from agents.curriculum_outline import CurriculumPolicy
from orchestration.factory import build_workflow

policy = CurriculumPolicy(target_skills=40, max_skills=80,
                          max_objectives_per_skill=6)
workflow = build_workflow(database="data/tutorly.db", curriculum_policy=policy)
workflow.prepare_subject("python", regenerate_curriculum=True)
```

Learner start/quiz/submit/chat calls are unchanged. Existing sessions keep their
pinned curriculum/index and original skill IDs; there is no automatic migration
of old attempts to a newly consolidated map. The existing shared-store hydration
for compatible same-name skills still applies; this is not a semantic mapping of
renamed/merged abilities. New sessions use the published map.

## Quality report and checkpoints

Each new snapshot includes `curriculum_quality.json`: policy, skill/topic/objective
counts, target-size signal, per-chunk coverage decisions/reasons, candidate
objective counts, selected objective evidence, the canonical outline and review
history/flags. Quality reports are isolated for concurrent subject builds.
`manifest.json` stores its checksum and a compact `curriculum_summary`; current
preparation status exposes the summary as well. Out-of-scope/supporting text stays
in the frozen source snapshot and original RAG index. A coverage decision records
the model's classification, not a proof that every fact has been taught.

Inventories, outline updates, reviews, mappings and objective selections are
content-addressed checkpoints. Builder schema v2, full course policy,
model/reasoning settings, request limits and regeneration namespace are included
in keys. Planning-stage keys additionally fingerprint their exact instructions
and response schemas. Old v1 drafts cannot silently reappear in v2 planning. Changes to inventory prompts or the merge algorithm require a builder-schema bump. A structurally invalid planning or mapping response gets one corrective request
when its full context fits the budget; a repeated failure stops publication.
A fresh explicit regeneration uses a new namespace even for identical sources. Fingerprints are integrity checks
for trusted local storage, not authentication/signatures against a malicious host.

## Verification

```bash
.venv/bin/python -m unittest tests.test_curriculum_outline \
  tests.test_curriculum_batches tests.test_preparation tests.test_prepared_workflow -v
# Opt-in billable generation on the saved six-document acceptance source snapshot:
.venv/bin/python -m evaluation.curriculum_outline_acceptance
```

The synthetic growth regression supplies 1,568 candidate skills across 49 source
batches and verifies they can map to one canonical ability while retaining all
49 source references. This exercises orchestration/consolidation controls with a
planning double, not a claim about LLM semantic accuracy. The live check uses the
configured OpenRouter model and validates size, source quotes, graph structure,
coverage decisions and review outcomes. It writes a public summary under
`output/curriculum_outline_acceptance/`; local source/checkpoint data stays ignored.
