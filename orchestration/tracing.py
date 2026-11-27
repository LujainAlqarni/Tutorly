"""Best-effort structured execution history; never captures caller payloads."""
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from .progress import progress_step
import math
import re

_CURRENT = ContextVar('tutorly_execution_span', default=None)


class ExecutionHistory:
    def __init__(self, repository, *, model=None):
        self.repository = repository
        self.model = model

    @contextmanager
    def span(self, component, operation, *, session_id=None, batch_id=None, metadata=None):
        parent = _CURRENT.get()
        if parent is not None and parent['owner'] is not self:
            parent = None
        state = {'owner': self, 'id': None, 'session_id': session_id or (parent or {}).get('session_id'),
                 'batch_id': batch_id or (parent or {}).get('batch_id'), 'metadata': dict(metadata or {}),
                 'input_tokens': None, 'output_tokens': None, 'cost': None}
        try:
            state['id'] = self.repository.start_run(component=component, operation=operation,
                session_id=state['session_id'], batch_id=state['batch_id'],
                parent_run_id=parent['id'] if parent else None,
                model=self.model if component in ('question_generation', 'verification', 'tutor', 'curriculum', 'memory') else None,
                metadata=state['metadata'])
        except Exception:
            pass  # History availability cannot turn a valid grade into a failed submission.
        token = _CURRENT.set(state)
        status, error_code = 'succeeded', None
        try:
            yield state
        except BaseException as error:
            status = 'failed'
            # Symbolic application codes only; never store error messages or provider bodies.
            code = getattr(error, 'code', None)
            error_code = code if isinstance(code, str) and re.fullmatch('[A-Z][A-Z0-9_]{0,63}', code) else 'EXECUTION_FAILED'
            raise
        finally:
            _CURRENT.reset(token)
            if state['id'] is not None:
                try:
                    self.repository.finish_run(state['id'], status=status, error_code=error_code,
                        metadata=state['metadata'], input_tokens=state['input_tokens'],
                        output_tokens=state['output_tokens'], cost=state['cost'])
                except Exception:
                    pass

    def call(self, component, operation, function, *, metadata=None):
        with self.span(component, operation, metadata=metadata) as state:
            result = function()
            if isinstance(result, list):
                state['metadata']['items'] = len(result)
            decisions = getattr(result, 'decisions', None)
            if decisions is not None:
                for status in ('approved', 'rejected', 'error'):
                    state['metadata'][status] = sum(d.status == status for d in decisions)
            return result

    def record_usage(self, usage):
        state = _CURRENT.get()
        if state is None or state['owner'] is not self:
            return
        for key in ('input_tokens', 'output_tokens', 'cost'):
            value = usage.get(key)
            if key == 'cost':
                valid = type(value) in (int, float) and math.isfinite(value) and value >= 0
            else:
                valid = type(value) is int and value >= 0
            if valid:
                state[key] = (state[key] or 0) + value
        if type(usage.get('request_attempts')) is int:
            state['metadata']['provider_attempts'] = usage['request_attempts']


def traced(operation):
    """Correlate nested spans with an existing learning session; no raw arguments."""
    def decorate(function):
        @wraps(function)
        def wrapped(self, session_id, *args, **kwargs):
            with progress_step('orchestration',operation):
                return execute(self,session_id,*args,**kwargs)
        def execute(self, session_id, *args, **kwargs):
            if self.history is None:
                return function(self, session_id, *args, **kwargs)
            batch_id = (args[0] if args else kwargs.get('batch_id')) if operation == 'submit_batch' else None
            if not isinstance(batch_id, str):
                batch_id = None
            with self.history.span('orchestration', operation, session_id=session_id if isinstance(session_id, str) else None,
                                   batch_id=batch_id) as state:
                result = function(self, session_id, *args, **kwargs)
                result_batch = getattr(result, 'batch_id', None)
                if isinstance(result_batch, str):
                    state['metadata']['result_batch_id'] = result_batch
                return result
        return wrapped
    return decorate
