# Suggested update for Section 3.5 — Testing and Improvements

This is a proposed replacement/addition for the report owner to review, not a direct edit of the team's report.

The figures and test counts in this section describe the original QA pilot,
before the outline-first curriculum optimization. Use a fresh regression run for
current automated-test totals; the pilot metrics have not been rerun here.

Tutorly was evaluated through automated regression testing, deterministic assessment checks, comparative retrieval evaluation, question-quality review, and a small conversational tutoring evaluation. The tests targeted the integrated Python components; they did not establish completed graphical frontend integration or educational effectiveness with real learners.

## Automated testing

The existing CI module selection was executed locally on the integrated staging version, with all 298 tests passing in 3.596 seconds. Twelve additional evaluation-related unit tests passed in 0.003 seconds. Exhaustive deterministic checks covered all 16 correct-option/selected-option combinations and 96 difficulty-adaptation scenarios (32 binary response patterns across three starting difficulty levels). All checked cases matched the expected outcomes. The adaptation oracle used a trailing-streak interpretation of the documented policy, which should be confirmed by the team. These exhaustive checks are exercised within the added tests and must not be counted again as separate unit tests.

## Retrieval and data quality

A pilot benchmark of 14 queries (6 Python and 8 Machine Learning) was evaluated against a fixed local corpus using both the baseline and improved RAG profiles. Both achieved source Precision@3 of 0.4048, source Recall@3 of 0.9762, and Hit@3 of 1.0. MRR@3 improved from 0.9643 to 1.0, while mean warm retrieval latency increased from 8.118 ms to 299.862 ms. The comparison indicates a ranking–latency trade-off on this sample; the profiles differ in multiple settings. Relevance labels are provisional source-unit labels, not independent semantic chunk annotations. The source audit also found 20 duplicate Python URL entries and two byte-identical ML PDFs. Their effect on retrieval was not measured.

## Question generation and verification

Twenty successfully generated candidate questions across Python (easy and hard) and Machine Learning (medium and hard) were reviewed with an AI-assisted rubric. The Verification Agent approved 19 and rejected one ambiguous question in which both list and dictionary could satisfy the stated requirements. Two earlier ML generation attempts failed exact evidence validation; a later run using selected and normalized source passages succeeded. This suggests input quality may matter, but the change in source selection and stochastic generation prevent causal attribution. Only 2 of 10 hard-labeled questions met the preliminary difficulty rubric. Limited source material and scenario diversity may contribute. The approval rate of 95% is conditional on successfully generated candidates and is not an estimate of overall verifier accuracy.

## Conversational evaluation

Four actual tutor responses generated with the improved retrieval contexts were scored with RAGAS 0.4.4, using GPT-4o-mini as the judge and text-embedding-3-small for answer relevancy. Mean Faithfulness was 0.9375 and mean Answer Relevancy was 0.6728. These are pilot metric scores, not factual accuracy or learner achievement percentages. The small sample and model-based judging limit generalization.

## Recommendations and limitations

Consider content-hash deduplication, more robust PDF text preprocessing, explicit difficulty rubrics, greater question diversity, a larger independently reviewed retrieval benchmark, and targeted evaluation of answer relevancy and latency. The existing team acceptance records remain separate historical evidence. The local evaluation used Python 3.13.0, FAISS 1.10.0 for macOS compatibility, and a separate RAGAS environment. No team implementation files were modified by the QA add-on. Full frontend usability, deployment and controlled studies with learners remain outside the verified scope.
