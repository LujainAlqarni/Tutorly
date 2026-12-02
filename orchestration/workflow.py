"""Local, route-free learning workflow with Markdown replies and streaming events."""
import hashlib
from uuid import uuid4
from .contracts import StreamEvent, WorkflowReply
from .markdown import quiz_markdown, result_markdown, parse_answers, label
from .orchestrator import OrchestrationError
from .preparation import SubjectPreparationError
from agents.verifier import _context_chunks
from database.context_memory import ContextError
from .progress import progress_step, stream_execution


def _key(kind, identifier):
    return kind+':'+hashlib.sha256(identifier.encode()).hexdigest()


class LearningWorkflow:
    def __init__(self, *, orchestrator, repository, preparer, chat_tutor, context_manager=None, memory_extractor=None):
        self.orchestrator=orchestrator
        self.repository=repository
        self.preparer=preparer
        self.chat_tutor=chat_tutor
        if context_manager is None:
            from .context import ContextManager
            from database.context_memory import ContextRepository
            context_manager=ContextManager(ContextRepository(repository.path))
        self.context_manager=context_manager
        self.memory_extractor=memory_extractor

    def process_memory(self, *, max_jobs=10, extractor=None):
        """Explicit worker/drain hook. Never performs compaction on the answer stream."""
        from .memory_worker import MemoryWorker
        chosen=extractor if extractor is not None else self.memory_extractor
        if chosen is None:
            raise ValueError('Supply a memory extractor for a custom orchestrator')
        return MemoryWorker(self.context_manager.repository,chosen,budget=self.context_manager.budget,
                            history=self.orchestrator.history).drain(max_jobs=max_jobs)

    def register_student(self, name):
        """Name-only lookup for local tools and tests; the app uses sign_in/sign_up."""
        return self.repository.student(name)

    def sign_up(self, name, password):
        """Create an account (or claim a learner from before passwords). Returns (student_id, claimed)."""
        return self.repository.sign_up(name, password)

    def sign_in(self, name, password):
        """Returns (student_id, claimed); raises database.auth.AuthError with a learner-safe message."""
        return self.repository.sign_in(name, password)

    def prepare_subject(self, subject, **kwargs):
        with progress_step('curriculum','prepare_subject'):
            return self._prepare_subject(subject,**kwargs)

    def _prepare_subject(self, subject, **kwargs):
        if self.orchestrator.history is not None:
            with self.orchestrator.history.span('curriculum','prepare_subject'):
                return self.preparer.prepare(subject,**kwargs)
        return self.preparer.prepare(subject,**kwargs)

    def _conversation(self, student_id, session_id):
        try:return self.repository.conversation(student_id,session_id)
        except ValueError:
            raise OrchestrationError('session','NOT_FOUND','Session not found for this student') from None

    def _skill_name(self, session_id, skill_id):
        _,record=self.orchestrator._read(session_id)
        return next((skill.name for topic in record.curriculum.topics for skill in topic.skills if skill.id==skill_id),skill_id)

    def _reply(self, kind, text, sid, cid, request_id=None, **kwargs):
        return WorkflowReply(kind=kind,markdown=text,session_id=sid,conversation_id=cid,
                             request_id=request_id or str(uuid4()),**kwargs)

    def _pair(self, student, cid, key, user, assistant):
        with progress_step('storage','publish_transcript'):
            return self.repository.publish_pair(student,cid,key,user,assistant)

    def start(self, student_id, subject, *, curriculum_version=None):
        try:self.repository.require_student(student_id)
        except ValueError:raise OrchestrationError('student','NOT_FOUND','Student not found') from None
        try:
            with progress_step('preparation','load_prepared_subject'):
                prepared=self.preparer.load(subject,version=curriculum_version)
        except SubjectPreparationError as error:
            raise OrchestrationError('preparation',error.code,str(error)) from None
        curriculum=prepared.curriculum
        with progress_step('storage','start_session'):
            session=self.orchestrator.start_session(str(student_id),subject,curriculum=curriculum,prepared_id=prepared.artifact_id)
        cid=self._conversation(student_id,session.session_id)
        text=f'## Ready to learn {label(subject)}\n\nYour learning session is ready. Request a **quiz** to begin. Curriculum version: **{curriculum.version}**.'
        self.repository.history.add_message(student_id,cid,'assistant',text,client_message_id='welcome')
        return self._reply('started',text,session.session_id,cid)

    def resume(self, student_id, session_id):
        cid=self._conversation(student_id,session_id)
        view=self.orchestrator.get_session(session_id)
        if view.pending_batch:
            return self._reply('quiz',quiz_markdown(view.pending_batch,skill_name=self._skill_name(session_id,view.pending_batch.skill_id)),session_id,cid,batch=view.pending_batch)
        lines=['## Learning progress',f'Completed quizzes: **{view.completed_batches}**','']
        for skill,stats in view.performance.items():
            lines.append(f'- **{label(skill)}:** {stats["correct"]}/{stats["total"]} correct ({stats["accuracy"]:.0%}).')
        return self._reply('progress','\n'.join(lines),session_id,cid)

    def quiz(self, student_id, session_id, skill_id=None):
        cid=self._conversation(student_id,session_id)
        view=self.orchestrator.get_session(session_id)
        batch=(self.orchestrator.generate_batch(session_id) if skill_id is None
               else self.orchestrator.generate_batch(session_id,skill_id=skill_id))
        text=quiz_markdown(batch,skill_name=self._skill_name(session_id,batch.skill_id))
        text=self._pair(student_id,cid,'quiz:'+batch.batch_id,'Request a quiz.',text)
        return self._reply('quiz',text,session_id,cid,request_id=batch.batch_id,batch=batch)

    def submit(self, student_id, session_id, batch_id, answers):
        cid=self._conversation(student_id,session_id)
        _,record=self.orchestrator._read(session_id)
        completed=record.completed.get(batch_id)
        batch=completed.batch if completed else record.pending and self.orchestrator._batch_view(record.pending)
        if batch is None or batch.batch_id!=batch_id:
            raise OrchestrationError('assessment','WRONG_BATCH','Quiz not found in this session')
        try:parsed=parse_answers(answers,batch)
        except ValueError as error:
            raise OrchestrationError('assessment','INVALID_ANSWERS',str(error)) from None
        if set(parsed)!={q.question_id for q in batch.questions}:
            raise OrchestrationError('assessment','INVALID_ANSWERS','Answers must match this quiz exactly')
        result=self.orchestrator.submit_batch(session_id,batch_id,parsed)
        key='submission:'+batch_id
        cached=self.repository.message(cid,key+':a')
        text=cached['content'] if cached else result_markdown(result,batch,next_skill_name=self._skill_name(session_id,result.next_skill_id))
        canonical='Quiz answers: '+', '.join(f'{i}:{parsed[q.question_id].strip().upper()}' for i,q in enumerate(batch.questions,1))
        text=self._pair(student_id,cid,key,canonical,text)
        return self._reply('result',text,session_id,cid,request_id=batch_id,result=result)

    def stream_start(self, student_id, subject, **kwargs):
        yield from self._stream_ready('preparing_subject',lambda:self.start(student_id,subject,**kwargs))

    def stream_quiz(self, student_id, session_id, skill_id=None):
        yield from self._stream_ready('preparing_verified_quiz',lambda:self.quiz(student_id,session_id,skill_id=skill_id))

    def stream_submit(self, student_id, session_id, batch_id, answers):
        yield from self._stream_ready('grading_and_tutoring',lambda:self.submit(student_id,session_id,batch_id,answers))

    @staticmethod
    def _completed(reply):
        for offset in range(0,len(reply.markdown),256):
            yield StreamEvent(type='delta',text=reply.markdown[offset:offset+256])
        yield StreamEvent(type='complete',reply=reply)

    def _stream_ready(self, stage, function):
        yield from stream_execution(lambda:self._ready_events(stage,function))

    def _ready_events(self, stage, function):
        yield StreamEvent(type='status',stage=stage)
        try:
            reply=function()
            yield from self._completed(reply)
        except Exception as error:
            yield StreamEvent(type='error',error_code=error.code if isinstance(error,(OrchestrationError,SubjectPreparationError)) else 'WORKFLOW_FAILED',
                              text=str(error) if isinstance(error,(OrchestrationError,SubjectPreparationError)) else 'The request could not be completed.')

    def chat(self, student_id, session_id, message, *, request_id=None):
        result=None
        for event in self.stream_chat(student_id,session_id,message,request_id=request_id):
            if event.type=='error':raise OrchestrationError('tutor',event.error_code,event.text)
            if event.type=='complete':result=event.reply
        return result

    def stream_chat(self, student_id, session_id, message, *, request_id=None):
        yield from stream_execution(lambda:self._chat_events(student_id,session_id,message,request_id=request_id))

    def _chat_events(self, student_id, session_id, message, *, request_id=None):
        yield StreamEvent(type='status',stage='preparing_explanation')
        token=None;cid=None;completed=False
        try:
            cid=self._conversation(student_id,session_id)
            if not isinstance(message,str) or not message.strip() or len(message)>8000:
                raise OrchestrationError('tutor','INVALID_MESSAGE','Supply a nonempty message up to 8000 characters')
            request_id=request_id or str(uuid4())
            if not isinstance(request_id,str) or not request_id.strip() or len(request_id)>128:
                raise OrchestrationError('tutor','INVALID_REQUEST','A request ID must be nonempty and at most 128 characters')
            view=self.orchestrator.get_session(session_id)
            if view.pending_batch:
                yield from self._completed(self._reply('pending',
                    'Please submit your pending quiz before requesting explanations. Your answer key stays hidden until grading.',session_id,cid,request_id))
                return
            key=_key('chat',request_id)
            turn=self.context_manager.repository.begin_turn(student_id,cid,key,message)
            if turn['cached'] is not None:
                yield from self._completed(self._reply('explanation',turn['cached'],session_id,cid,request_id))
                return
            token=turn['token']
            history=self.orchestrator.history
            if history is None:
                from contextlib import nullcontext
                scope=nullcontext()
            else:
                scope=history.span('tutor','conversation',session_id=session_id)
            with progress_step('tutor','conversation'), scope as span:
                _,record=self.orchestrator._read(session_id)
                chunks=self.orchestrator._execute('retrieval','retrieve_chat_context',lambda:_context_chunks(
                    self.orchestrator.retrieve_context(record,message)))
                with progress_step('context','assemble_context'):
                    packet=self.context_manager.build(student_id,cid,session_id,message,chunks)
                if isinstance(span,dict):
                    span['metadata'].update(context_input_estimate=packet.audit['estimated_input_tokens'],
                        context_counter=packet.audit['counter'],memory_revision=packet.audit['memory_revision'],
                        context_messages=packet.audit['selected_messages'],context_omissions=packet.audit['omitted_items'])
                memory=self.context_manager.repository
                memory.renew_turn(student_id,cid,token)
                renew_at=memory.clock()+memory.turn_seconds/3
                pieces=[];characters=0
                stream=self.chat_tutor.stream(subject=view.subject,message=message,messages=packet.recent_messages,
                                             context=packet.sources,context_packet=packet)
                try:
                    for piece in stream:
                        if memory.clock()>=renew_at:
                            memory.renew_turn(student_id,cid,token)
                            renew_at=memory.clock()+memory.turn_seconds/3
                        if not isinstance(piece,str):raise ValueError('Invalid stream delta')
                        characters+=len(piece)
                        if characters>30000:raise ValueError('Explanation too large')
                        pieces.append(piece)
                        yield StreamEvent(type='delta',text=piece)
                finally:
                    close=getattr(stream,'close',None)
                    if close is not None:close()
                text=''.join(pieces)
                if not text.strip():raise ValueError('Empty explanation')
                with progress_step('storage','complete_turn'):
                    memory.complete_turn(student_id,cid,key,token,text,session_version=packet.session_version)
                completed=True
                reply=self._reply('explanation',text,session_id,cid,request_id)
            yield StreamEvent(type='complete',reply=reply)
        except Exception as error:
            yield StreamEvent(type='error',error_code=error.code if isinstance(error,(OrchestrationError,ContextError)) else 'EXPLANATION_FAILED',
                              text='Explanation could not be completed. Partial text is not saved as a completed answer.')
        finally:
            if token is not None and not completed:
                try:self.context_manager.repository.abort_turn(student_id,cid,token)
                except Exception:pass  # A storage outage leaves a pending, expiring lease, never a fake success.

    def respond(self, student_id, session_id, message, *, request_id=None):
        if not isinstance(message,str):raise ValueError('message must be text')
        command=message.strip().casefold()
        if command in ('quiz','next','next quiz'):return self.quiz(student_id,session_id)
        if command=='progress':return self.resume(student_id,session_id)
        self._conversation(student_id,session_id)
        pending=self.orchestrator.get_session(session_id).pending_batch
        if pending:return self.submit(student_id,session_id,pending.batch_id,message)
        return self.chat(student_id,session_id,message,request_id=request_id)

    def stream_respond(self, student_id, session_id, message, *, request_id=None):
        if not isinstance(message,str):
            yield StreamEvent(type='error',error_code='INVALID_MESSAGE',text='Message must be text.')
            return
        command=message.strip().casefold()
        if command in ('quiz','next','next quiz'):
            yield from self.stream_quiz(student_id,session_id)
        elif command=='progress':
            yield from self._stream_ready('loading_progress',lambda:self.resume(student_id,session_id))
        else:
            try:
                self._conversation(student_id,session_id)
                pending=self.orchestrator.get_session(session_id).pending_batch
            except OrchestrationError as error:
                yield StreamEvent(type='error',error_code=error.code,text='Session not found for this student.')
                return
            if pending:
                yield from self.stream_submit(student_id,session_id,pending.batch_id,message)
            else:
                yield from self.stream_chat(student_id,session_id,message,request_id=request_id)
