"""Local, route-free learning workflow with Markdown replies and streaming events."""
import hashlib
from uuid import uuid4
from .contracts import StreamEvent, WorkflowReply
from .markdown import quiz_markdown, result_markdown, parse_answers, label
from .orchestrator import OrchestrationError
from .preparation import SubjectPreparationError
from agents.verifier import _context_chunks


def _key(kind, identifier):
    return kind+':'+hashlib.sha256(identifier.encode()).hexdigest()


class LearningWorkflow:
    def __init__(self, *, orchestrator, repository, preparer, chat_tutor):
        self.orchestrator=orchestrator
        self.repository=repository
        self.preparer=preparer
        self.chat_tutor=chat_tutor

    def register_student(self, name):
        return self.repository.student(name)

    def prepare_subject(self, subject, **kwargs):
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
        return self.repository.publish_pair(student,cid,key,user,assistant)

    def start(self, student_id, subject, *, curriculum_version=None):
        try:self.repository.require_student(student_id)
        except ValueError:raise OrchestrationError('student','NOT_FOUND','Student not found') from None
        curriculum=self.prepare_subject(subject,version=curriculum_version)
        session=self.orchestrator.start_session(str(student_id),subject,curriculum=curriculum)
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

    def quiz(self, student_id, session_id):
        cid=self._conversation(student_id,session_id)
        view=self.orchestrator.get_session(session_id)
        if view.pending_batch is None:self.preparer.ensure_index(view.subject)
        batch=self.orchestrator.generate_batch(session_id)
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

    def stream_quiz(self, student_id, session_id):
        yield from self._stream_ready('preparing_verified_quiz',lambda:self.quiz(student_id,session_id))

    def stream_submit(self, student_id, session_id, batch_id, answers):
        yield from self._stream_ready('grading_and_tutoring',lambda:self.submit(student_id,session_id,batch_id,answers))

    @staticmethod
    def _completed(reply):
        for offset in range(0,len(reply.markdown),256):
            yield StreamEvent(type='delta',text=reply.markdown[offset:offset+256])
        yield StreamEvent(type='complete',reply=reply)

    def _stream_ready(self, stage, function):
        yield StreamEvent(type='status',stage=stage)
        try:
            reply=function()
            yield from self._completed(reply)
        except Exception as error:
            yield StreamEvent(type='error',error_code=error.code if isinstance(error,OrchestrationError) else 'PREPARATION_FAILED' if isinstance(error,SubjectPreparationError) else 'WORKFLOW_FAILED',
                              text=str(error) if isinstance(error,(OrchestrationError,SubjectPreparationError)) else 'The request could not be completed.')

    def chat(self, student_id, session_id, message, *, request_id=None):
        result=None
        for event in self.stream_chat(student_id,session_id,message,request_id=request_id):
            if event.type=='error':raise OrchestrationError('tutor',event.error_code,event.text)
            if event.type=='complete':result=event.reply
        return result

    def stream_chat(self, student_id, session_id, message, *, request_id=None):
        yield StreamEvent(type='status',stage='preparing_explanation')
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
            claimed=self.repository.claim(student_id,cid,message,key+':u')
            if not claimed:
                cached=self.repository.message(cid,key+':a')
                if cached:
                    yield from self._completed(self._reply('explanation',cached['content'],session_id,cid,request_id))
                    return
                raise OrchestrationError('tutor','INCOMPLETE_TURN','This request is still running or was interrupted. Use a new request ID to retry.')
            history=self.orchestrator.history
            if history is None:
                from contextlib import nullcontext
                scope=nullcontext()
            else:
                scope=history.span('tutor','conversation',session_id=session_id)
            with scope:
                self.preparer.ensure_index(view.subject)
                chunks=self.orchestrator._execute('retrieval','retrieve_chat_context',lambda:_context_chunks(
                    self.orchestrator.retriever.retrieve(view.subject,message)))
                recent=self.repository.recent(student_id,cid,exclude_key=key+':u')
                pieces=[];characters=0
                stream=self.chat_tutor.stream(subject=view.subject,message=message,messages=recent,context=chunks)
                try:
                    for piece in stream:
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
                self.repository.history.add_message(student_id,cid,'assistant',text,client_message_id=key+':a')
                reply=self._reply('explanation',text,session_id,cid,request_id)
            yield StreamEvent(type='complete',reply=reply)
        except Exception as error:
            yield StreamEvent(type='error',error_code=error.code if isinstance(error,OrchestrationError) else 'EXPLANATION_FAILED',
                              text='Explanation could not be completed. Partial text is not saved as a completed answer.')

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
