# Assessment compatibility imports

The canonical updated implementation is in `part5_assessment_adaptation/`, merged
from branch head `5c12a41`. `assessment/assessment.py` re-exports its public classes
and functions for existing orchestrator callers. There is one grading implementation.

The adapter uses the updated state serializer and pipeline-question converter.
All original difficulty/skill policies remain intact. The separate tests under
`assessment/tests/` verify legacy import compatibility; canonical Part 5 regression
and integration tests live under `part5_assessment_adaptation/tests/`.
