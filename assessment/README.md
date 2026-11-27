# Restored assessment implementation

`assessment.py` is restored unchanged from
`origin/part5-assessment-adaptation`, commit `e0ff790`, path
`part5_assessment_adaptation/assessment.py`. Its original tests are restored under
`tests/` with only their import adjusted to the new package location.

The orchestrator adapter converts approved question option lists into A-D options,
then calls these original deterministic grading and adaptation functions. Accuracy
is 0..1; batches contain exactly five MCQs of one skill and current difficulty.
Difficulty uses trailing batch-end streaks. Skill selection gives first exposure,
then revisits the lowest observed accuracy. Prerequisites require exposure, not a
newly invented mastery threshold.
