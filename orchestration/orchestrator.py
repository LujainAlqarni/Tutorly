"""Coordinate approved practice batches and atomic, replay-safe grading."""
from uuid import uuid4
from random import SystemRandom
from .tracing import traced
from .progress import progress_step

from agents.contracts import Curriculum, VerificationResult
from agents.curriculum_agent import CurriculumAgent
from agents.verifier import _context_chunks
from agents.evidence import source_quote
from assessment.assessment import skill_accuracy
from .adapters import ExistingAssessment, _state
from part5_assessment_adaptation.integration import question_from_pipeline
from .contracts import (CompletedBatch, LearnerBatch, LearnerQuestion, SessionRecord,
                        SessionView, StoredBatch, StoredQuestion, SubmissionResult)


class OrchestrationError(RuntimeError):
    def __init__(self, component, code, message):
        super().__init__(message)
        self.component = component
        self.code = code

    def as_dict(self):
        return {'status': 'error', 'component': self.component, 'error_code': self.code, 'message': str(self)}


class LearningOrchestrator:
    def __init__(self, *, store, retriever, writer, verifier, assessment=None, tutor=None, max_generation_attempts=3, history=None, shuffle_options=False):
        if type(max_generation_attempts) is not int or not 1 <= max_generation_attempts <= 5:
            raise ValueError('max_generation_attempts must be in 1..5')
        self.history = history
        self.store = store
        self.retriever = retriever
        self.writer = writer
        self.verifier = verifier
        self.assessment = assessment if assessment is not None else ExistingAssessment()
        self.tutor = tutor
        self.max_generation_attempts = max_generation_attempts
        self.shuffle_options = shuffle_options

    def _execute(self, component, operation, function, *, metadata=None):
        with progress_step(component,operation,attempt=(metadata or {}).get('attempt')):
            if self.history is None:
                return function()
            return self.history.call(component, operation, function, metadata=metadata)

    def _read(self, session_id):
        if not isinstance(session_id, str) or not session_id.strip():
            raise OrchestrationError('session', 'INVALID_SESSION', 'A session ID is required')
        try:
            version, data = self.store.read(session_id)
            record = SessionRecord.model_validate(data)
            CurriculumAgent.validate(record.curriculum)
            return version, record
        except KeyError:
            raise OrchestrationError('session', 'NOT_FOUND', 'Session not found') from None
        except Exception:
            raise OrchestrationError('storage', 'READ_FAILED', 'Session could not be loaded') from None

    def _save(self, version, record):
        try:
            with progress_step('storage','save_session'):
                return self.store.cas(record.session_id, version, record.model_dump(mode='json'))
        except Exception:
            raise OrchestrationError('storage', 'WRITE_FAILED', 'Session could not be saved') from None

    @staticmethod
    def _batch_view(batch):
        return LearnerBatch(batch_id=batch.batch_id, skill_id=batch.skill_id, objective_id=batch.objective_id,
            difficulty=batch.difficulty, questions=[LearnerQuestion(question_id=q.question_id, prompt=q.question,
            options=dict(zip('ABCD', q.options))) for q in batch.questions])

    def start_session(self, student_id, subject, *, curriculum, question_type='MCQ', prepared_id=None):
        if question_type != 'MCQ':
            raise OrchestrationError('session', 'UNSUPPORTED_TYPE', 'Integrated assessment supports MCQ batches only')
        if not isinstance(student_id, str) or not student_id.strip() or not isinstance(subject, str) or not subject.strip():
            raise OrchestrationError('session', 'INVALID_INPUT', 'Student ID and subject are required')
        try:
            snapshot = Curriculum.model_validate(curriculum.model_dump() if hasattr(curriculum, 'model_dump') else curriculum)
            CurriculumAgent.validate(snapshot)
            if snapshot.subject != subject:
                raise ValueError('subject mismatch')
        except Exception:
            raise OrchestrationError('curriculum', 'INVALID_CURRICULUM', 'A valid matching curriculum is required') from None
        record = SessionRecord(session_id=str(uuid4()), student_id=student_id.strip(), curriculum=snapshot, prepared_id=prepared_id)
        try:
            self.store.create(record.session_id, record.model_dump(mode='json'))
        except Exception:
            raise OrchestrationError('storage', 'WRITE_FAILED', 'Session could not be created') from None
        return self.get_session(record.session_id)

    def get_session(self, session_id):
        _, record = self._read(session_id)
        return SessionView(session_id=record.session_id, student_id=record.student_id,
            subject=record.curriculum.subject, curriculum_id=record.curriculum.curriculum_id,
            curriculum_version=record.curriculum.version,
            pending_batch=self._batch_view(record.pending) if record.pending else None,
            completed_batches=len(record.completed), performance=skill_accuracy(_state(record.progress)))

    def retrieve_context(self, record, query):
        if record.prepared_id is not None:
            return self.retriever.retrieve_prepared(record.curriculum.subject, query, record.prepared_id)
        return self.retriever.retrieve(record.curriculum.subject, query)

    @traced('generate_batch')
    def generate_batch(self, session_id, skill_id=None):
        """Generate the next quiz. A learner-chosen skill_id overrides adaptive selection for this quiz only,
        at the difficulty the learner has reached on that skill."""
        version, record = self._read(session_id)
        if record.pending:
            return self._batch_view(record.pending)
        if skill_id is not None and skill_id not in {s.id for t in record.curriculum.topics for s in t.skills}:
            raise OrchestrationError('adaptation', 'UNKNOWN_SKILL', 'That skill is not part of this course')
        try:
            if skill_id is None:
                skill_id, difficulty = self._execute('adaptation', 'select_skill', lambda: self.assessment.select(record.progress, record.curriculum))
            else:
                level = (record.progress.get('difficulty_by_skill') or {}).get(skill_id, 'easy')
                difficulty = getattr(level, 'value', level)
            skills = {s.id: s for t in record.curriculum.topics for s in t.skills}
            skill = skills[skill_id]
            if difficulty not in ('easy', 'medium', 'hard'):
                raise ValueError('invalid difficulty')
            # Rotate objectives within this skill on completed batches.
            count = sum(a['skill_id'] == skill_id for a in record.progress['attempts']) // 5
            objective = skill.objectives[count % len(skill.objectives)]
        except Exception:
            raise OrchestrationError('adaptation', 'SELECTION_FAILED', 'Next skill could not be selected') from None
        try:
            chunks = self._execute('retrieval', 'retrieve_context', lambda: _context_chunks(self.retrieve_context(record,
                f'{record.curriculum.subject}: {skill.name}. Learning objective: {objective.text}')))
        except Exception:
            raise OrchestrationError('retrieval', 'RETRIEVAL_FAILED', 'Learning context could not be retrieved') from None
        flattened = '\n\n'.join(c['text'] for c in chunks)
        accepted, excluded = [], set()
        last_component = 'question_generation'
        for attempt in range(self.max_generation_attempts):
            try:
                generated = self._execute('question_generation', 'generate_questions', lambda: self.writer.generate(
                    subject=record.curriculum.subject, skill=skill.name, objective=objective.text, difficulty=difficulty,
                    context=flattened, excluded_prompts=sorted(excluded)), metadata={'attempt': attempt+1})
            except Exception:
                last_component = 'question_generation'
                continue
            if not isinstance(generated, list) or not 1 <= len(generated) <= 5:
                continue
            candidates = []
            for raw in generated:
                data = raw.model_dump() if hasattr(raw, 'model_dump') else raw
                if not isinstance(data, dict):
                    continue
                prompt = data.get('question')
                options = data.get('options')
                quoted = next((quote for c in chunks if (quote := source_quote(data.get('evidence'),c['text'])) is not None), None)
                if not isinstance(prompt, str) or not prompt.strip():
                    continue
                normalized = ' '.join(prompt.split())
                if normalized in excluded:
                    continue
                excluded.add(normalized)
                if (not isinstance(options, list) or len(options) != 4 or
                    any(not isinstance(o, str) or not o.strip() for o in options) or
                    len({' '.join(o.split()) for o in options}) != 4 or
                    data.get('correct_answer') not in options or
                    not isinstance(data.get('explanation'), str) or not data['explanation'].strip() or
                    not isinstance(data.get('evidence'), str) or not data['evidence'].strip() or
                    quoted is None):
                    continue
                data = dict(data, evidence=quoted)
                # Metadata and IDs belong to the session, not generated text.
                candidates.append({**data, 'question_id': str(uuid4()), 'subject': record.curriculum.subject,
                    'skill_name': skill.name, 'difficulty': difficulty, 'question_type': 'MCQ'})
            if not candidates:
                continue
            try:
                output = self._execute('verification', 'verify_questions', lambda: self.verifier.verify(
                    candidates, context=chunks, subject=record.curriculum.subject, skill=skill.name,
                    objective=objective.text, difficulty=difficulty), metadata={'attempt': attempt+1})
                result = VerificationResult.model_validate(output.model_dump() if hasattr(output, 'model_dump') else output)
                expected = {q['question_id'] for q in candidates}
                if len(result.decisions) != len(candidates) or {d.question_id for d in result.decisions} != expected:
                    raise ValueError('mismatched verification decisions')
                decisions = {d.question_id: d for d in result.decisions}
                for candidate in candidates:
                    decision = decisions[candidate['question_id']]
                    if decision.status == 'approved':
                        try:
                            question_from_pipeline(candidate, decision.model_dump(), skill_id=skill.id, difficulty=difficulty)
                        except ValueError:
                            continue  # Part 5 rejects equivalent options before they reach a learner.
                        sources = [{'source': c['source'], 'locator': c['locator']} for c in chunks if candidate['evidence'] in c['text']]
                        accepted.append(StoredQuestion(**{k: candidate[k] for k in
                            ('question_id', 'question', 'options', 'correct_answer', 'explanation', 'evidence')}, sources=sources))
            except Exception:
                last_component = 'verification'
                continue
            if len(accepted) >= 5:
                break
            last_component = 'verification'
        if len(accepted) < 5:
            raise OrchestrationError(last_component, 'BATCH_UNAVAILABLE', 'Could not prepare five approved questions within the attempt limit')
        if self.shuffle_options:
            # Persist the shuffled order once so refreshes and grading use the same letters.
            rng = SystemRandom()
            positions = [0, 1, 2, 3, rng.randrange(4)]
            rng.shuffle(positions)
            for question, position in zip(accepted[:5], positions):
                distractors = [option for option in question.options if option != question.correct_answer]
                rng.shuffle(distractors)
                distractors.insert(position, question.correct_answer)
                question.options = distractors
        record.pending = StoredBatch(batch_id=str(uuid4()), skill_id=skill.id, objective_id=objective.id,
                                     difficulty=difficulty, context=chunks, questions=accepted[:5])
        if not self._save(version, record):
            _, current = self._read(session_id)
            if current.pending:
                return self._batch_view(current.pending)
            raise OrchestrationError('session', 'CONFLICT', 'Session changed during generation; retry the request')
        return self._batch_view(record.pending)

    @staticmethod
    def _answers(answers):
        if not isinstance(answers, dict) or len(answers) != 5:
            raise OrchestrationError('assessment', 'INVALID_ANSWERS', 'Submit exactly five question-ID to option-letter answers')
        if any(not isinstance(k, str) or not isinstance(v, str) or v.strip().upper() not in 'ABCD' or len(v.strip()) != 1 for k, v in answers.items()):
            raise OrchestrationError('assessment', 'INVALID_ANSWERS', 'Answer selections must be A, B, C or D')
        return {k: v.strip().upper() for k, v in answers.items()}

    @traced('submit_batch')
    def submit_batch(self, session_id, batch_id, answers):
        if not isinstance(batch_id, str) or not batch_id.strip():
            raise OrchestrationError('assessment', 'WRONG_BATCH', 'A batch ID is required')
        answers = self._answers(answers)
        for _ in range(3):
            version, record = self._read(session_id)
            if batch_id in record.completed:
                completed = record.completed[batch_id]
                if completed.answers != answers:
                    raise OrchestrationError('assessment', 'REPLAY_CONFLICT', 'This batch was already submitted with different answers')
                return completed.result
            if not record.pending or record.pending.batch_id != batch_id:
                raise OrchestrationError('assessment', 'WRONG_BATCH', 'The batch is not pending in this session')
            batch = record.pending
            if set(answers) != {q.question_id for q in batch.questions}:
                raise OrchestrationError('assessment', 'INVALID_ANSWERS', 'Answers must match the pending question IDs exactly')
            try:
                progress, result = self._execute('assessment', 'grade_batch', lambda: self.assessment.grade(
                    record.progress, batch, answers, record.curriculum))
                result = SubmissionResult.model_validate(result.model_dump() if hasattr(result, 'model_dump') else result)
            except Exception:
                raise OrchestrationError('assessment', 'GRADING_FAILED', 'Answers could not be graded') from None
            record.progress = progress
            record.pending = None
            record.completed[batch_id] = CompletedBatch(batch=self._batch_view(batch), answers=answers, result=result)
            if self._save(version, record):
                # Only the winning grader calls the tutor. Fallback explanations are already durable.
                if self.tutor is not None:
                    try:
                        feedback = self._execute('tutor', 'provide_feedback', lambda: self.tutor.feedback(
                            batch=batch.model_dump(mode='json'), result=result.model_dump(mode='json')))
                        if not isinstance(feedback, str) or not feedback.strip():
                            raise ValueError('invalid tutor feedback')
                        fresh_version, fresh = self._read(session_id)
                        fresh.completed[batch_id].result.tutor_feedback = feedback
                        if self._save(fresh_version, fresh):
                            result = fresh.completed[batch_id].result
                    except Exception:
                        pass  # A tutor/network error must not roll back or hide a successful grade.
                return result
        raise OrchestrationError('session', 'CONFLICT', 'Session changed during submission; retry the request')
