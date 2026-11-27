"""Bounded source-map requests with content-addressed, validated checkpoints.

The subject has no total character cap. Only individual model requests are bounded.
Reduction is deterministic and incremental: no final model request contains all drafts.
"""
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile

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
    SCHEMA = 1

    def __init__(self, agent, *, checkpoint_dir, batch_chars=24000, request_bytes=96000):
        if type(batch_chars) is not int or not 1 <= batch_chars <= 80000:
            raise ValueError('batch_chars must be in 1..80000')
        if type(request_bytes) is not int or not 4096 <= request_bytes <= 1000000:
            raise ValueError('request_bytes must be in 4096..1000000')
        self.agent = agent
        self.directory = Path(checkpoint_dir)
        self.batch_chars = batch_chars
        self.request_bytes = request_bytes

    def signature(self):
        client = getattr(self.agent, 'client', None)
        return {'schema': self.SCHEMA, 'batch_chars': self.batch_chars,
                'request_bytes': self.request_bytes,
                'model': getattr(client, 'model', None),
                'reasoning': getattr(client, 'reasoning', None)}

    def _request(self, subject, chunks):
        return dict(subject=subject, chunks=chunks, curriculum_id=subject, version=1)

    def _batches(self, subject, documents):
        if not isinstance(documents, list) or not documents:
            raise CurriculumError('Subject needs at least one source document')
        batches, batch, size = [], [], 0
        for doc in documents:
            if not isinstance(doc, dict) or not isinstance(doc.get('text'), str) or not doc['text'].strip():
                raise CurriculumError('Every source requires nonempty text')
            ref = SourceRef(source=doc.get('source'), locator=doc.get('locator')).model_dump()
            # Leave conservative room for JSON metadata and multibyte source text.
            unit = min(12000, self.batch_chars, max(1, (self.request_bytes-2048)//8))
            for offset in range(0, len(doc['text']), unit):
                chunk = dict(ref, text=doc['text'][offset:offset+unit])
                candidate = batch + [chunk]
                byte_count = len(json.dumps(self._request(subject,candidate), ensure_ascii=False).encode())
                if batch and (size+len(chunk['text']) > self.batch_chars or len(candidate)>100 or byte_count>self.request_bytes):
                    batches.append(batch); batch=[]; size=0
                if len(json.dumps(self._request(subject,[chunk]), ensure_ascii=False).encode())>self.request_bytes:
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
        batches = self._batches(subject, documents)
        topics, skills, edges = {}, {}, set()
        for index, chunks in enumerate(batches):
            key = digest({'request':self._request(subject,chunks),'settings':self.signature(),
                          'regeneration':cache_namespace})
            path = self.directory / f'{key}.json'
            if path.exists():
                saved = json.loads(path.read_text(encoding='utf-8'))
                if saved.get('input_hash') != key:
                    raise CurriculumError('Checkpoint fingerprint is invalid')
                draft = self._validate(saved['curriculum'],subject,chunks)
            else:
                draft = self._validate(self.agent.build(**self._request(subject,chunks)),subject,chunks)
                atomic_json(path,dict(input_hash=key,curriculum=draft.model_dump(mode='json')))
            # Fold each validated draft into canonical nodes; preserve all objectives and refs.
            local = {}
            for topic in draft.topics:
                tk = normalized(topic.name)
                target = topics.setdefault(tk,dict(id=identifier('topic',tk),name=topic.name,refs=set(),skills=[]))
                target['refs'].update(references(topic))
                for skill in topic.skills:
                    sk = normalized(skill.name)
                    sid = identifier('skill',sk)
                    local[skill.id] = sid
                    if sid not in skills:
                        skills[sid] = dict(id=sid,name=skill.name,objectives={},refs=set(),prerequisites=set(),owner=tk)
                        target['skills'].append(sid)
                    item = skills[sid]
                    topics[item['owner']]['refs'].update(references(topic))
                    item['refs'].update(references(skill))
                    for objective in skill.objectives:
                        ok = normalized(objective.text)
                        item['objectives'].setdefault(ok,dict(id=identifier('objective',sid+'|'+ok),text=objective.text))
            for topic in draft.topics:
                for skill in topic.skills:
                    edges.update((local[skill.id],local[parent]) for parent in skill.prerequisites)
            if progress:
                progress(dict(completed_batches=index+1,total_batches=len(batches)))
        for child,parent in edges:
            if child == parent:
                raise CurriculumError('Merged duplicate skills create a self prerequisite')
            skills[child]['prerequisites'].add(parent)
        def refs(values):
            return [dict(source=s,locator=l) for s,l in sorted(values,key=lambda r:(r[0],r[1] or ''))]
        result_topics = []
        for topic in topics.values():
            if not topic['skills']:
                continue
            result_skills = []
            for sid in topic['skills']:
                item=skills[sid]
                result_skills.append(dict(id=sid,name=item['name'],objectives=list(item['objectives'].values()),
                    sources=refs(item['refs']),prerequisites=sorted(item['prerequisites'])))
            # A consolidated skill can cite sources from several original topic drafts.
            topic_refs=set(topic['refs'])
            for sid in topic['skills']:
                topic_refs.update(skills[sid]['refs'])
            result_topics.append(dict(id=topic['id'],name=topic['name'],sources=refs(topic_refs),skills=result_skills))
        result = Curriculum.model_validate(dict(curriculum_id=subject,subject=subject,version=version,topics=result_topics))
        CurriculumAgent.validate(result)
        return result
