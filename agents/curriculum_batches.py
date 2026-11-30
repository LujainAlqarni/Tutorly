"""Bounded source-map requests with content-addressed, validated checkpoints.

The subject has no total character cap. Only individual model requests are bounded.
Source inventories feed one bounded global outline; original sources map to its fixed skills.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from contextvars import ContextVar, copy_context
from concurrent.futures import ThreadPoolExecutor, wait, FIRST_COMPLETED

from .contracts import Curriculum, SourceRef
from .curriculum_agent import CurriculumAgent, CurriculumError


def digest(value):
    encoded = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()
    return hashlib.sha256(encoded).hexdigest()


def atomic_json(path, value):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=path.name+'.', dir=path.parent)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream, ensure_ascii=False, sort_keys=True)
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(temporary, path)
        # Persist the rename as well as the contents on the supported POSIX hosts.
        directory_fd = os.open(path.parent, os.O_RDONLY)
        try:
            os.fsync(directory_fd)
        finally:
            os.close(directory_fd)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def normalized(value):
    return ' '.join(value.casefold().split())


def identifier(prefix, value):
    readable = re.sub('[^a-z0-9]+', '_', value.casefold()).strip('_')[:48] or prefix
    return f'{prefix}_{readable}_{digest(value)[:12]}'


def references(node):
    return {(r.source, r.locator) for r in node.sources}


class BatchedCurriculumBuilder:
    SCHEMA = 2

    def __init__(self, agent, *, checkpoint_dir, batch_chars=24000, request_bytes=96000, policy=None, planner=None, workers=None):
        if type(batch_chars) is not int or not 1 <= batch_chars <= 80000:
            raise ValueError('batch_chars must be in 1..80000')
        if type(request_bytes) is not int or not 4096 <= request_bytes <= 1000000:
            raise ValueError('request_bytes must be in 4096..1000000')
        from .curriculum_outline import CurriculumPolicy, OutlineAgent
        self.policy = CurriculumPolicy.model_validate(policy.model_dump() if hasattr(policy,"model_dump") else policy or {}).checked()
        self.planner = planner or getattr(agent,"planner",None) or OutlineAgent(agent.client)
        self._report = ContextVar('curriculum_quality_report',default=None)
        workers = int(os.getenv("TUTORLY_PREPARATION_WORKERS", "4")) if workers is None else workers
        if type(workers) is not int or not 1 <= workers <= 8:
            raise ValueError("workers must be in 1..8")
        self.workers = workers
        self.agent = agent
        self.directory = Path(checkpoint_dir)
        self.batch_chars = batch_chars
        self.request_bytes = request_bytes

    def parallel_batches(self, function, batches, progress):
        """Bound in-flight requests, report completions, return in source order.

        Progress callbacks run on the caller thread. On failure, finish in-flight
        work (which can checkpoint) but never submit the remaining collection.
        """
        results = [None] * len(batches)
        with ThreadPoolExecutor(max_workers=self.workers) as pool:
            pending = {}
            next_index = 0
            completed = 0
            while next_index < len(batches) or pending:
                while next_index < len(batches) and len(pending) < self.workers:
                    future = pool.submit(copy_context().run, function, batches[next_index])
                    pending[future] = next_index
                    next_index += 1
                done, _ = wait(pending, return_when=FIRST_COMPLETED)
                for future in done:
                    index = pending.pop(future)
                    results[index] = future.result()
                    completed += 1
                    progress(completed, len(batches))
        return results

    @property
    def last_report(self):
        return self._report.get()

    @last_report.setter
    def last_report(self,value):
        self._report.set(value)

    def signature(self):
        client = getattr(self.agent, 'client', None)
        return {'schema': self.SCHEMA, 'policy': self.policy.model_dump(), 'batch_chars': self.batch_chars,
                'request_bytes': self.request_bytes,
                'model': getattr(client, 'model', None),
                'reasoning': getattr(client, 'reasoning', None)}

    def _request(self, subject, chunks):
        return dict(subject=subject, chunks=chunks, curriculum_id=subject, version=1)

    def _batches(self, subject, documents):
        if not isinstance(documents, list) or not documents:
            raise CurriculumError('Subject needs at least one source document')
        batches, batch, size = [], [], 0
        envelope=len(json.dumps(Curriculum.model_json_schema()).encode())+4096
        available=self.request_bytes-envelope
        if available<1024:
            raise CurriculumError('Request byte budget cannot fit curriculum schema and source data')
        for doc in documents:
            if not isinstance(doc, dict) or not isinstance(doc.get('text'), str) or not doc['text'].strip():
                raise CurriculumError('Every source requires nonempty text')
            ref = SourceRef(source=doc.get('source'), locator=doc.get('locator')).model_dump()
            # Leave conservative room for JSON metadata and multibyte source text.
            unit = min(12000, self.batch_chars, max(1, (self.request_bytes-2048)//8))
            offset=0
            while offset<len(doc['text']):
                count=min(unit,len(doc['text'])-offset)
                while count:
                    chunk=dict(ref,text=doc['text'][offset:offset+count])
                    if len(json.dumps(self._request(subject,[chunk]),ensure_ascii=False).encode())<=available:break
                    count//=2
                if not count:raise CurriculumError('Source metadata exceeds the per-request byte budget')
                offset+=count
                candidate = batch + [chunk]
                byte_count = len(json.dumps(self._request(subject,candidate), ensure_ascii=False).encode())
                if batch and (size+len(chunk['text']) > self.batch_chars or len(candidate)>100 or byte_count>available):
                    batches.append(batch); batch=[]; size=0
                if len(json.dumps(self._request(subject,[chunk]), ensure_ascii=False).encode())>available:
                    raise CurriculumError('Source metadata exceeds the per-request byte budget')
                batch.append(chunk); size+=len(chunk['text'])
        if batch:
            batches.append(batch)
        return batches

    @staticmethod
    def _validate(draft, subject, chunks):
        current = Curriculum.model_validate(draft.model_dump() if hasattr(draft,'model_dump') else draft)
        CurriculumAgent.validate(current)
        if (current.subject,current.curriculum_id,current.version)!=(subject,subject,1):
            raise CurriculumError('Draft identity differs from request')
        allowed = {(c['source'], c.get('locator')) for c in chunks}
        used = set()
        for topic in current.topics:
            for node in [topic,*topic.skills]:
                refs = references(node)
                if not refs <= allowed:
                    raise CurriculumError('Draft cites an unknown source')
                used.update(refs)
        if used != allowed:
            raise CurriculumError('Draft omitted a supplied source reference')
        return current

    def build(self, *, subject, documents, version, progress=None, cache_namespace=None):
        if not isinstance(subject,str) or not subject.strip() or type(version) is not int or version<1:
            raise CurriculumError('A subject and positive version are required')
        from .curriculum_outline import build_course
        return build_course(self,subject=subject,documents=documents,version=version,
                            progress=progress,cache_namespace=cache_namespace)
