"""Adapters preserve existing agents' interfaces and the Part 5 grading policy."""
from copy import deepcopy
from dataclasses import asdict
import json

from agents.contracts import VerificationResult
from agents.curriculum_agent import CurriculumAgent
from agents.openrouter_client import OpenRouterClient
from agents.question_writer import SYSTEM_PROMPT, build_user_prompt, QuestionBatch, validate_questions
from assessment.assessment import (Attempt, Difficulty, Question, StudentState,
                                   choose_next_skill, complete_batch)
from .contracts import AnswerFeedback, SubmissionResult


class OpenRouterWriter:
    def __init__(self, client=None):
        self.client = client if client is not None else OpenRouterClient()

    def generate(self, *, subject, skill, objective, difficulty, context, excluded_prompts):
        data = {'subject': subject, 'skill_name': skill, 'learning_objective': objective,
                'difficulty': difficulty, 'question_type': 'MCQ', 'num_questions': 5,
                'question_language': 'English', 'context': context}
        prompt = build_user_prompt(data) + '\nAvoid repeating these previous questions: ' + json.dumps(excluded_prompts)
        batch = self.client.complete(system=SYSTEM_PROMPT, user=prompt, schema=QuestionBatch)
        validate_questions(batch, data)
        return [q.model_dump() for q in batch.questions]


class OpenRouterVerifier:
    def __init__(self, client=None):
        from agents.verifier import VerificationAgent
        self.agent = VerificationAgent(client if client is not None else OpenRouterClient())

    def verify(self, questions, *, context, subject, skill, objective, difficulty):
        return self.agent.verify(questions, context=context, subject=subject, skill_name=skill,
                                 learning_objective=objective, difficulty=difficulty, question_type='MCQ')


class RAGRetriever:
    def retrieve(self, subject, query):
        # Heavy embedding/RAG imports stay out of ordinary orchestrator imports.
        from rag.final_pipeline import retrieve
        return retrieve(query=query, subject=subject)


class LocalChunksRetriever:
    """Explicit source-fixture adapter for demos; this is not vector retrieval."""
    def __init__(self, chunks):
        self.chunks = deepcopy(chunks)

    def retrieve(self, subject, query):
        return deepcopy(self.chunks)


def _state(progress):
    return StudentState(
        attempts=[Attempt(**dict(a, difficulty=Difficulty(a['difficulty']))) for a in progress['attempts']],
        difficulty_by_skill={k: Difficulty(v) for k, v in progress['difficulty_by_skill'].items()})


class ExistingAssessment:
    """Original Part 5 rules, plus serialization and question-format conversion."""
    def select(self, progress, curriculum):
        skills = CurriculumAgent.ordered_skills(curriculum)
        state = _state(progress)
        skill_id = choose_next_skill(state, [s.id for s in skills], {s.id: s.prerequisites for s in skills})
        return skill_id, state.difficulty_by_skill.get(skill_id, Difficulty.EASY).value

    def grade(self, progress, batch, answers, curriculum):
        state = _state(progress)
        questions = [Question(
            question_id=q.question_id, skill_id=batch.skill_id, difficulty=Difficulty(batch.difficulty),
            prompt=q.question, options=dict(zip('ABCD', q.options)),
            correct_option='ABCD'[q.options.index(q.correct_answer)],
            source_passage=q.evidence, explanation=q.explanation, verified=True) for q in batch.questions]
        decision = complete_batch(state, questions, [answers[q.question_id] for q in questions])
        updated = json.loads(json.dumps(asdict(state)))
        next_skill, next_difficulty = self.select(updated, curriculum)
        feedback = [AnswerFeedback(
            question_id=q.question_id, selected_option=answers[q.question_id], correct_option=q.correct_option,
            is_correct=answers[q.question_id] == q.correct_option, explanation=q.explanation) for q in questions]
        return updated, SubmissionResult(batch_id=batch.batch_id, skill_id=batch.skill_id,
            updated_skill_difficulty=decision.next_difficulty.value, correct=sum(f.is_correct for f in feedback),
            total=5, accuracy=decision.accuracy, next_difficulty=next_difficulty,
            next_skill_id=next_skill, feedback=feedback)
