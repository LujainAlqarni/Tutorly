"""Lazy, versioned subject setup using the actual RAG and curriculum modules."""
from pathlib import Path
import re
import threading

from agents.curriculum_agent import CurriculumAgent
from agents.contracts import SourceRef


class SubjectPreparationError(ValueError):
    pass


class SubjectPreparer:
    def __init__(self, *, curriculum_agent=None, curriculum_dir='data/curricula',
                 index_builder=None, document_loader=None, subjects=None):
        self.agent=curriculum_agent if curriculum_agent is not None else CurriculumAgent()
        self.directory=Path(curriculum_dir)
        self.index_builder=index_builder
        self.document_loader=document_loader
        self.subjects=subjects
        self.ready=set()
        self.lock=threading.RLock()

    def available_subjects(self):
        if self.subjects is not None:return list(self.subjects)
        from rag.config import discover_subjects
        return discover_subjects()

    def ensure_index(self, subject, *, rebuild=False):
        if not isinstance(subject,str) or not re.fullmatch('[a-z0-9][a-z0-9_-]*',subject) or subject not in self.available_subjects():
            raise SubjectPreparationError('Choose an existing subject ID from available_subjects()')
        with self.lock:
            if subject in self.ready and not rebuild:return
            try:
                builder=self.index_builder
                if builder is None:
                    from rag.final_pipeline import build_index
                    builder=build_index
                builder(subject,force_rebuild=rebuild)
            except Exception:
                raise SubjectPreparationError('Subject index could not be prepared; check source URLs/files and local model dependencies') from None
            self.ready.add(subject)

    def prepare(self, subject, *, version=None, rebuild_index=False, regenerate_curriculum=False):
        if not isinstance(subject,str) or not re.fullmatch('[a-z0-9][a-z0-9_-]*',subject) or subject not in self.available_subjects():
            raise SubjectPreparationError('Choose an existing subject ID from available_subjects()')
        if version is not None and (type(version) is not int or version<1):
            raise SubjectPreparationError('Curriculum version must be a positive integer')
        with self.lock:
            directory=self.directory/subject
            versions=[int(p.stem[1:]) for p in directory.glob('v*.json') if re.fullmatch(r'v[1-9][0-9]*',p.stem)]
            chosen=version or (max(versions,default=0)+(1 if regenerate_curriculum else 0)) or 1
            path=directory/f'v{chosen}.json'
            if regenerate_curriculum and path.exists():
                raise SubjectPreparationError('Existing curriculum versions are immutable; request a new version')
            cached=None
            if path.exists():
                try:cached=CurriculumAgent.load(path)
                except ValueError:
                    raise SubjectPreparationError('Saved curriculum is invalid; repair it or explicitly generate a new version') from None
                if cached.subject!=subject or cached.curriculum_id!=subject or cached.version!=chosen:
                    raise SubjectPreparationError('Saved curriculum identity does not match its subject/version path')
            self.ensure_index(subject,rebuild=rebuild_index)
            if cached is not None:return cached
            try:
                loader=self.document_loader
                if loader is None:
                    from rag.final_pipeline import get_documents
                    loader=get_documents
                documents=loader(subject)
            except Exception:
                raise SubjectPreparationError('Educational sources could not be loaded') from None
            if not isinstance(documents,list) or not documents:
                raise SubjectPreparationError('Subject needs at least one educational source')
            chunks=[];total=0
            for document in documents:
                if not isinstance(document,dict) or not isinstance(document.get('text'),str) or not document['text'].strip():
                    raise SubjectPreparationError('Source documents require nonempty text')
                try:ref=SourceRef(source=document.get('source'),locator=document.get('locator'))
                except ValueError:raise SubjectPreparationError('Source provenance is missing or invalid') from None
                text=document['text'];total+=len(text)
                if total>100000:
                    raise SubjectPreparationError('Curriculum sources exceed 100000 characters. Use a smaller focused subject or supply a separately reviewed curriculum version; no source text was silently omitted.')
                for offset in range(0,len(text),12000):
                    chunks.append({'text':text[offset:offset+12000],**ref.model_dump()})
                    if len(chunks)>100:raise SubjectPreparationError('Too many curriculum chunks; use a focused subject')
            try:
                curriculum=self.agent.build(subject=subject,chunks=chunks,curriculum_id=subject,version=chosen)
                if (curriculum.subject,curriculum.curriculum_id,curriculum.version)!=(subject,subject,chosen):
                    raise ValueError('wrong identity')
                CurriculumAgent.persist(curriculum,path)
                return curriculum
            except Exception:
                raise SubjectPreparationError('Curriculum generation or persistence failed; existing versions were preserved') from None
