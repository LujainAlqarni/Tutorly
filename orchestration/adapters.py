"""Adapters preserve existing agents' interfaces and the Part 5 grading policy."""
from copy import deepcopy
import json

from agents.contracts import VerificationResult
from agents.curriculum_agent import CurriculumAgent
from agents.model_client import build_model_client
from agents.question_writer import SYSTEM_PROMPT, build_user_prompt, QuestionBatch, validate_questions
from assessment.assessment import Difficulty, choose_next_skill, complete_batch
from .contracts import AnswerFeedback, SubmissionResult
from part5_assessment_adaptation.integration import state_from_dict, state_to_dict, question_from_pipeline


class OpenRouterWriter:
    def __init__(self, client=None):
        self.client = client if client is not None else build_model_client()

    def generate(self, *, subject, skill, objective, difficulty, context, excluded_prompts):
        data = {'subject': subject, 'skill_name': skill, 'learning_objective': objective,
                'difficulty': difficulty, 'question_type': 'MCQ', 'num_questions': 5,
                'question_language': 'English', 'context': context}
        prompt = build_user_prompt(data) + '\nAvoid repeating these previous questions: ' + json.dumps(excluded_prompts)
        prompt += ('\nLearners see ONLY each question and its options, never this source context. '
                   'Every question must be self-contained. Include all code, variable definitions, '
                   'input data and examples needed to determine its answer inside the question. '
                   'Never ask about "the example", "the context" or an undefined variable from the source. '
                   'Options must be independent of their order; do not refer to option letters or positions.')
        batch = self.client.complete(system=SYSTEM_PROMPT, user=prompt, schema=QuestionBatch)
        validate_questions(batch, data)
        return [q.model_dump() for q in batch.questions]


class OpenRouterVerifier:
    def __init__(self, client=None):
        from agents.verifier import VerificationAgent
        self.agent = VerificationAgent(client if client is not None else build_model_client())

    def verify(self, questions, *, context, subject, skill, objective, difficulty):
        return self.agent.verify(questions, context=context, subject=subject, skill_name=skill,
                                 learning_objective=objective, difficulty=difficulty, question_type='MCQ')


class RAGRetriever:
    def __init__(self, preparer=None):
        self.preparer = preparer

    def retrieve(self, subject, query):
        if self.preparer is not None:
            raise ValueError('This learning session has no pinned prepared version; start a prepared session')
        # Heavy embedding/RAG imports stay out of ordinary orchestrator imports.
        from rag.final_pipeline import retrieve
        return retrieve(query=query, subject=subject)

    def retrieve_prepared(self, subject, query, artifact_id):
        if self.preparer is None:
            raise ValueError('Prepared retrieval requires an artifact registry')
        bundle = self.preparer.artifact(subject, artifact_id)
        from rag.final_pipeline import retrieve
        return retrieve(query=query, subject=subject, store_dir=bundle.index_dir)


class LocalChunksRetriever:
    """Explicit source-fixture adapter for demos; this is not vector retrieval."""
    def __init__(self, chunks):
        self.chunks = deepcopy(chunks)

    def retrieve(self, subject, query):
        return deepcopy(self.chunks)


def _state(progress):
    return state_from_dict(progress)


class ExistingAssessment:
    """Original Part 5 rules, plus serialization and question-format conversion."""
    def select(self, progress, curriculum):
        skills = CurriculumAgent.ordered_skills(curriculum)
        state = _state(progress)
        skill_id = choose_next_skill(state, [s.id for s in skills], {s.id: s.prerequisites for s in skills})
        return skill_id, state.difficulty_by_skill.get(skill_id, Difficulty.EASY).value

    def grade(self, progress, batch, answers, curriculum):
        state = _state(progress)
        questions = [question_from_pipeline(q.model_dump(),
            {'question_id': q.question_id, 'status': 'approved'},
            skill_id=batch.skill_id, difficulty=batch.difficulty) for q in batch.questions]
        decision = complete_batch(state, questions, [answers[q.question_id] for q in questions])
        updated = state_to_dict(state)
        next_skill, next_difficulty = self.select(updated, curriculum)
        feedback = [AnswerFeedback(
            question_id=q.question_id, selected_option=answers[q.question_id], correct_option=q.correct_option,
            is_correct=answers[q.question_id] == q.correct_option, explanation=q.explanation) for q in questions]
        return updated, SubmissionResult(batch_id=batch.batch_id, skill_id=batch.skill_id,
            updated_skill_difficulty=decision.next_difficulty.value, correct=sum(f.is_correct for f in feedback),
            total=5, accuracy=decision.accuracy, next_difficulty=next_difficulty,
            next_skill_id=next_skill, feedback=feedback)
