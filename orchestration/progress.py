"""Request-local, allowlisted execution progress and a backpressured stream bridge.

Synchronous agent calls run on one worker per consumed stream. Events cross a
one-slot queue and are acknowledged when the consumer requests the next event.
This makes nested progress observable during blocked calls without buffering the
answer or allowing a fast producer to finish an abandoned chat in the background.
"""
from contextlib import contextmanager
from contextvars import ContextVar, copy_context
from queue import Queue, Empty, Full
from threading import Event, Thread
from time import monotonic
from uuid import uuid4

from .contracts import ProgressUpdate, StreamEvent


# Static public vocabulary only. No adapter-supplied names, arguments, output,
# exception messages or arbitrary tracing metadata enter the learner stream.
STEPS = {
    ('orchestration','generate_batch'): ('workflow','Preparing verified quiz'),
    ('orchestration','submit_batch'): ('workflow','Processing quiz answers'),
    ('adaptation','select_skill'): ('agent','Selecting the next skill'),
    ('retrieval','retrieve_context'): ('tool','Retrieving educational sources'),
    ('retrieval','retrieve_chat_context'): ('tool','Retrieving explanation sources'),
    ('question_generation','generate_questions'): ('agent','Generating quiz questions'),
    ('verification','verify_questions'): ('agent','Validating quiz questions'),
    ('assessment','grade_batch'): ('agent','Grading quiz answers'),
    ('tutor','provide_feedback'): ('agent','Explaining quiz results'),
    ('tutor','conversation'): ('agent','Preparing tutor response'),
    ('context','assemble_context'): ('tool','Loading and selecting chat memory'),
    ('curriculum','prepare_subject'): ('agent','Preparing the subject curriculum'),
    ('preparation','load_prepared_subject'): ('tool','Loading prepared subject'),
    ('storage','start_session'): ('tool','Creating learning session'),
    ('storage','save_session'): ('tool','Saving learning state'),
    ('storage','publish_transcript'): ('tool','Saving conversation exchange'),
    ('storage','complete_turn'): ('tool','Saving completed answer and memory job'),
    ('provider','gemini_complete'): ('tool','Requesting structured model output'),
    ('provider','gemini_request'): ('tool','Calling the model provider'),
    ('provider','gemini_stream'): ('tool','Streaming model response'),
    ('provider','openrouter_complete'): ('tool','Requesting structured model output'),
    ('provider','openrouter_request'): ('tool','Calling the model provider'),
    ('provider','openrouter_stream'): ('tool','Streaming model response'),
}

_PROGRESS = ContextVar('tutorly_progress',default=None)
_PARENT = ContextVar('tutorly_progress_parent',default=None)


class StreamCancelled(BaseException):
    """Cooperative cancellation must escape ordinary provider/fallback catches."""


class _Progress:
    def __init__(self,emit,cancel):
        self.emit=emit;self.cancel=cancel;self.stream_id=str(uuid4());self.sequence=0

    def check(self):
        if self.cancel.is_set():raise StreamCancelled()

    def publish(self,**fields):
        self.check();self.sequence+=1
        self.emit(StreamEvent(type='progress',progress=ProgressUpdate(
            stream_id=self.stream_id,sequence=self.sequence,**fields)))


@contextmanager
def progress_step(component,operation,*,attempt=None):
    """Report a registered step, or simply execute when no stream observes it."""
    context=_PROGRESS.get()
    if context is None:
        yield {}
        return
    context.check()
    description=STEPS.get((component,operation))
    if description is None:
        yield {}
        return
    kind,label=description
    if type(attempt) is not int or not 1<=attempt<=6:attempt=None
    step_id=str(uuid4());parent=_PARENT.get()
    common=dict(step_id=step_id,parent_step_id=parent,kind=kind,component=component,
                operation=operation,label=label,attempt=attempt)
    context.publish(**common,status='started')
    token=_PARENT.set(step_id);started=monotonic();outcome={'status':'succeeded'}
    try:
        yield outcome
    except BaseException as error:
        outcome['status']='cancelled' if isinstance(error,(StreamCancelled,GeneratorExit)) else 'failed'
        raise
    finally:
        _PARENT.reset(token)
        if not context.cancel.is_set():
            status=outcome['status'] if outcome['status'] in ('succeeded','failed','cancelled') else 'failed'
            context.publish(**common,status=status,duration_ms=max(0,int((monotonic()-started)*1000)),
                            error_code='STEP_FAILED' if status=='failed' else None)


def stream_execution(factory):
    """Yield an event iterator plus its nested progress while calls are running.

    Closing signals cancellation and joins briefly. A blocked synchronous I/O
    call cannot be killed safely; its configured timeout still applies. The next
    progress/delta checkpoint stops work and closes the producer on its own thread.
    Already committed grading remains durable.
    """
    queue=Queue(maxsize=1);cancel=Event();finished=object()
    def put(value):
        while not cancel.is_set():
            try:queue.put(value,timeout=.05);return
            except Full:continue
        raise StreamCancelled()
    def emit(event):
        acknowledgement=Event()
        put((event,acknowledgement))
        while not acknowledgement.wait(.05):
            if cancel.is_set():raise StreamCancelled()
        if cancel.is_set():raise StreamCancelled()
    def work():
        context_token=_PROGRESS.set(_Progress(emit,cancel));parent_token=_PARENT.set(None)
        iterator=None
        try:
            iterator=iter(factory())
            for event in iterator:emit(event)
        except StreamCancelled:
            pass
        except BaseException:
            if not cancel.is_set():
                try:emit(StreamEvent(type='error',error_code='WORKFLOW_FAILED',text='The request could not be completed.'))
                except StreamCancelled:pass
        finally:
            try:
                if iterator is not None:
                    close=getattr(iterator,'close',None)
                    if close is not None:
                        try:close()
                        except BaseException:pass  # Never leak adapter cleanup errors to thread stderr.
            finally:
                _PARENT.reset(parent_token);_PROGRESS.reset(context_token)
                try:put(finished)
                except StreamCancelled:pass
    copied=copy_context()
    worker=Thread(target=lambda:copied.run(work),name='tutorly-stream',daemon=True)
    worker.start()
    try:
        while True:
            try:item=queue.get(timeout=.1)
            except Empty:
                if not worker.is_alive():break
                continue
            if item is finished:break
            event,acknowledgement=item
            try:yield event
            except BaseException:
                cancel.set()
                raise
            finally:acknowledgement.set()
    finally:
        cancel.set()
        worker.join(timeout=1)
