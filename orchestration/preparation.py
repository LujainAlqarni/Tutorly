"""Explicit, resumable subject preparation and read-only artifact loading."""
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
import hashlib
import json
from pathlib import Path
import re
import shutil
from uuid import uuid4

from agents.curriculum_agent import CurriculumAgent
from agents.curriculum_batches import BatchedCurriculumBuilder, atomic_json, digest
from agents.contracts import SourceRef


class SubjectPreparationError(ValueError):
    def __init__(self, message, code='PREPARATION_FAILED'):
        super().__init__(message)
        self.code = code


@dataclass(frozen=True)
class PreparedSubject:
    artifact_id: str
    curriculum: object
    index_dir: Path


def _read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def _hash_file(path):
    value = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            value.update(block)
    return value.hexdigest()


def _now():
    return datetime.now(timezone.utc).isoformat()


class SubjectPreparer:
    def __init__(self, *, curriculum_agent=None, curriculum_dir=None, artifact_dir=None,
                 index_builder=None, document_loader=None, subjects=None,
                 batch_chars=24000, request_bytes=96000, curriculum_policy=None):
        from rag.config import DATA_DIR
        self.agent = curriculum_agent if curriculum_agent is not None else CurriculumAgent()
        self.directory = Path(curriculum_dir) if curriculum_dir is not None else DATA_DIR/'curricula'
        self.artifacts = Path(artifact_dir) if artifact_dir is not None else self.directory.parent/'prepared_subjects'
        self.index_builder = index_builder
        self.document_loader = document_loader
        self.subjects = subjects
        self.builder = BatchedCurriculumBuilder(self.agent, checkpoint_dir=self.artifacts/'checkpoints',
                                                batch_chars=batch_chars, request_bytes=request_bytes,policy=curriculum_policy)
        self._verified = {}
        if curriculum_dir is None and artifact_dir is None and subjects is None:
            from .sample_subjects import install_samples
            install_samples(self.artifacts, self.directory)

    def available_subjects(self):
        if self.subjects is not None:
            return list(self.subjects)
        from rag.config import discover_subjects
        saved = [p.name for p in self.artifacts.iterdir() if p.is_dir() and (p/'active.json').exists()] if self.artifacts.exists() else []
        return sorted(set(discover_subjects()) | set(saved))

    def _root(self, subject):
        if not isinstance(subject,str) or not re.fullmatch('[a-z0-9][a-z0-9_-]*',subject) or subject not in self.available_subjects():
            raise SubjectPreparationError('Choose an existing subject ID from available_subjects()', 'INVALID_SUBJECT')
        return self.artifacts/subject

    @staticmethod
    def _version(version):
        if version is not None and (type(version) is not int or version<1):
            raise SubjectPreparationError('Curriculum version must be a positive integer', 'INVALID_VERSION')

    @contextmanager
    def _exclusive(self, root):
        import fcntl
        root.mkdir(parents=True, exist_ok=True)
        with (root/'prepare.lock').open('a+b') as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX|fcntl.LOCK_NB)
            except BlockingIOError:
                raise SubjectPreparationError('Subject preparation is already running', 'PREPARATION_IN_PROGRESS') from None
            try:
                yield
            finally:
                fcntl.flock(lock, fcntl.LOCK_UN)

    def status(self, subject):
        root = self._root(subject)
        result = _read(root/'status.json') if (root/'status.json').exists() else {'state':'not_prepared'}
        if result['state']=='preparing':
            try:
                with self._exclusive(root):
                    active=self.load(subject) if (root/'active.json').exists() else None
                    if active and active.artifact_id==(result.get('pending') or {}).get('artifact_id'):
                        result=dict(result,state='ready',phase='ready',pending=None,
                                    active_version=active.curriculum.version)
                    else:
                        result = dict(result,state='failed',error_code='PREPARATION_INTERRUPTED')
            except SubjectPreparationError as error:
                if error.code!='PREPARATION_IN_PROGRESS':
                    raise
        return result

    def load(self, subject, *, version=None):
        """Load published data without source downloads, indexing or LLM calls."""
        self._version(version)
        root = self._root(subject)
        pointer = root/'active.json' if version is None else root/'versions'/f'v{version}.json'
        if not pointer.exists():
            raise SubjectPreparationError('Subject is not prepared; run explicit subject preparation first', 'SUBJECT_NOT_PREPARED')
        try:
            saved = _read(pointer)
            result = self.artifact(subject,saved['artifact_id'])
            if saved['version']!=result.curriculum.version or (version is not None and version!=saved['version']):
                raise ValueError('version mismatch')
            return result
        except SubjectPreparationError:
            raise
        except Exception:
            raise SubjectPreparationError('Published subject pointer is invalid', 'PREPARED_ARTIFACT_INVALID') from None

    def artifact(self, subject, artifact_id):
        root = self._root(subject)
        if not isinstance(artifact_id,str) or not re.fullmatch('[a-f0-9]{32}',artifact_id):
            raise SubjectPreparationError('Invalid prepared artifact ID', 'PREPARED_ARTIFACT_INVALID')
        path = root/'snapshots'/artifact_id
        try:
            manifest = _read(path/'manifest.json')
            if manifest['state']!='ready' or manifest['artifact_id']!=artifact_id or manifest['subject']!=subject:
                raise ValueError('artifact identity mismatch')
            curriculum = CurriculumAgent.load(path/'curriculum.json')
            if (curriculum.subject,curriculum.curriculum_id,curriculum.version)!=(subject,subject,manifest['version']):
                raise ValueError('curriculum identity mismatch')
            if _hash_file(path/'curriculum.json')!=manifest['curriculum_sha256']:
                raise ValueError('curriculum fingerprint mismatch')
            if manifest['settings']['curriculum'].get('schema',1)>=2 and not manifest.get('curriculum_quality_sha256'):
                raise ValueError('Outline-first curriculum has no publication quality receipt')
            if manifest.get('curriculum_quality_sha256') and _hash_file(path/'curriculum_quality.json')!=manifest['curriculum_quality_sha256']:
                raise ValueError('Curriculum quality report fingerprint mismatch')
            rag_manifest=path/'index'/'manifest.json'
            if rag_manifest.exists() and _read(rag_manifest).get('_index_config')!=manifest['settings']['index']:
                raise ValueError('Prepared index configuration differs from its artifact')
            entries = manifest['index_files']
            if not isinstance(entries,dict) or not entries:
                raise ValueError('empty index')
            stamps=[]
            for name,info in entries.items():
                relative=Path(name)
                if relative.is_absolute() or '..' in relative.parts:
                    raise ValueError('unsafe index path')
                file=path/'index'/relative
                stat=file.stat()
                if file.is_symlink() or stat.st_size!=info['size']:
                    raise ValueError('index size mismatch')
                stamps.append((name,stat.st_size,stat.st_mtime_ns))
            key=(str(path),digest(manifest),tuple(stamps))
            if key not in self._verified:
                for name,info in entries.items():
                    if _hash_file(path/'index'/name)!=info['sha256']:
                        raise ValueError('index fingerprint mismatch')
                self._verified[key]=True
            return PreparedSubject(artifact_id,curriculum,path/'index')
        except Exception:
            raise SubjectPreparationError('Prepared artifact is missing or corrupt; preparation is required', 'PREPARED_ARTIFACT_INVALID') from None

    def ensure_index(self, subject, *, artifact_id=None, rebuild=False):
        if rebuild:
            self.prepare(subject,refresh=True,rebuild_index=True)
        bundle=self.artifact(subject,artifact_id) if artifact_id is not None else self.load(subject)
        return bundle.index_dir

    def _documents(self, subject):
        loader=self.document_loader
        if loader is None:
            from rag.final_pipeline import get_documents
            loader=get_documents
        docs=loader(subject)
        if not isinstance(docs,list) or not docs:
            raise ValueError('Subject has no educational sources')
        result={}
        for doc in docs:
            if not isinstance(doc,dict) or not isinstance(doc.get('text'),str) or not doc['text'].strip():
                raise ValueError('Source text must be nonempty')
            ref=SourceRef(source=doc.get('source'),locator=doc.get('locator')).model_dump()
            source_id=doc.get('source_id') or digest(ref)
            if not isinstance(source_id,str) or not source_id.strip():
                raise ValueError('Source ID must be a string')
            current=dict(ref,text=doc['text'],source_id=source_id)
            if source_id in result and result[source_id]!=current:
                raise ValueError('Duplicate source ID has conflicting text')
            result[source_id]=current
        return [result[key] for key in sorted(result)]

    def prepare(self, subject, *, version=None, refresh=False, rebuild_index=False,
                regenerate_curriculum=False, restart=False):
        """Explicit administration; retry resumes the frozen failed job.

        Default successful repeats are read-only. refresh checks source changes;
        restart re-fetches sources, retaining valid batch checkpoints.
        """
        self._version(version)
        root=self._root(subject)
        intent=dict(version=version,refresh=refresh,rebuild_index=rebuild_index,
                    regenerate_curriculum=regenerate_curriculum)
        from rag.config import index_config_signature
        settings=dict(index=index_config_signature(),curriculum=self.builder.signature())
        with self._exclusive(root):
            active=None
            if (root/'active.json').exists():
                try:
                    active=self.load(subject)
                except SubjectPreparationError:
                    if not (refresh or rebuild_index or regenerate_curriculum):
                        raise
            previous=_read(root/'status.json') if (root/'status.json').exists() else {}
            pending=previous.get('pending')
            if active and pending and pending['artifact_id']==active.artifact_id:
                atomic_json(root/'status.json',dict(previous,state='ready',phase='ready',pending=None,
                                                  active_version=active.curriculum.version))
                previous=_read(root/'status.json')
                pending=None
            resume=(not restart and pending and previous.get('state') in ('failed','preparing')
                    and pending['intent']==intent and pending['settings']==settings)
            if not resume and not (refresh or rebuild_index or regenerate_curriculum):
                if version is not None and (root/'versions'/f'v{version}.json').exists():
                    return self.load(subject,version=version).curriculum
                if version is None and active is not None:
                    return active.curriculum
            if not resume:
                versions=[int(p.stem[1:]) for p in (root/'versions').glob('v*.json') if re.fullmatch('v[1-9][0-9]*',p.stem)]
                versions += [int(p.stem[1:]) for p in (self.directory/subject).glob('v*.json') if re.fullmatch('v[1-9][0-9]*',p.stem)]
                chosen=version or max(versions,default=0)+1
                if (root/'versions'/f'v{chosen}.json').exists():
                    raise SubjectPreparationError('Prepared versions are immutable; choose a new version', 'VERSION_EXISTS')
                pending=dict(artifact_id=uuid4().hex,version=chosen,intent=intent,settings=settings)
            job=root/'snapshots'/pending['artifact_id']
            job.mkdir(parents=True,exist_ok=True)
            state=dict(state='preparing',pending=pending,phase='sources',updated_at=_now(),
                       active_version=active.curriculum.version if active else None)
            if resume:
                state.update({key:previous[key] for key in ('completed_batches','total_batches') if key in previous})
            def record(**changes):
                state.update(changes,updated_at=_now())
                atomic_json(root/'status.json',state)
            record()
            try:
                sources=job/'sources.json'
                if not sources.exists():
                    atomic_json(sources,self._documents(subject))
                documents=_read(sources)
                source_hash=digest(documents)
                if pending.get('source_fingerprint',source_hash)!=source_hash:
                    raise ValueError('Frozen source snapshot was changed')
                pending['source_fingerprint']=source_hash
                record(pending=pending)
                old=_read(root/'snapshots'/active.artifact_id/'manifest.json') if active else None
                unchanged=old and old['source_fingerprint']==source_hash and old['settings']==settings
                if unchanged and not (rebuild_index or regenerate_curriculum or version is not None):
                    count=old.get('curriculum_batches',previous.get('total_batches',0))
                    record(state='ready',phase='ready',pending=None,active_version=active.curriculum.version,
                           completed_batches=count,total_batches=count)
                    return active.curriculum
                record(phase='curriculum')
                curriculum_path=job/'curriculum.json'
                if curriculum_path.exists():
                    curriculum=CurriculumAgent.load(curriculum_path)
                else:
                    curriculum=self.builder.build(subject=subject,documents=documents,version=pending['version'],
                        cache_namespace=pending['artifact_id'] if regenerate_curriculum else None,
                        progress=lambda update:record(**update))
                    atomic_json(job/'curriculum_quality.json',self.builder.last_report)
                    CurriculumAgent.persist(curriculum,curriculum_path)
                if (curriculum.subject,curriculum.curriculum_id,curriculum.version)!=(subject,subject,pending['version']):
                    raise ValueError('Curriculum identity mismatch')
                quality=_read(job/'curriculum_quality.json')
                if (quality['pipeline']!='outline_first_v2' or quality['policy']!=self.builder.policy.model_dump()
                        or (quality['subject'],quality['version'])!=(subject,curriculum.version)):
                    raise ValueError('Curriculum quality receipt differs from preparation policy')
                record(curriculum_summary={key:quality[key] for key in ('pipeline','skills','topics','objectives','size_signal')})
                record(phase='index')
                index_dir=job/'index'
                receipt=job/'index_receipt.json'
                if not receipt.exists():
                    if index_dir.exists():
                        shutil.rmtree(index_dir)
                    reuse=old and old['source_fingerprint']==source_hash and old['settings']['index']==settings['index'] and not rebuild_index
                    if reuse:
                        shutil.copytree(active.index_dir,index_dir)
                    else:
                        builder=self.index_builder
                        if builder is None:
                            from rag.final_pipeline import build_index
                            builder=build_index
                        builder(subject,documents=documents,store_dir=index_dir,force_rebuild=True)
                    inventory={str(p.relative_to(index_dir)):dict(size=p.stat().st_size,sha256=_hash_file(p))
                               for p in sorted(index_dir.rglob('*')) if p.is_file()}
                    if not inventory:
                        raise ValueError('Index builder did not persist any files')
                    atomic_json(receipt,inventory)
                inventory=_read(receipt)
                record(phase='publication')
                manifest=dict(schema_version=1,state='ready',subject=subject,artifact_id=pending['artifact_id'],
                    version=curriculum.version,source_fingerprint=source_hash,source_count=len(documents),
                    source_characters=sum(len(d['text']) for d in documents),settings=settings,
                    curriculum_batches=state.get('total_batches',0),
                    curriculum_sha256=_hash_file(curriculum_path),index_files=inventory)
                quality_path=job/'curriculum_quality.json'
                if quality_path.exists():
                    quality=_read(quality_path)
                    manifest['curriculum_quality_sha256']=_hash_file(quality_path)
                    manifest['curriculum_summary']={key:quality[key] for key in ('pipeline','skills','topics','objectives','size_signal')}
                atomic_json(job/'manifest.json',manifest)
                self.artifact(subject,pending['artifact_id'])
                pointer=dict(artifact_id=pending['artifact_id'],version=curriculum.version)
                version_path=root/'versions'/f'v{curriculum.version}.json'
                if version_path.exists() and _read(version_path)!=pointer:
                    raise ValueError('Version already published')
                atomic_json(version_path,pointer)
                self.directory.joinpath(subject).mkdir(parents=True,exist_ok=True)
                exported=self.directory/subject/f'v{curriculum.version}.json'
                if not exported.exists():
                    CurriculumAgent.persist(curriculum,exported)
                elif CurriculumAgent.load(exported)!=curriculum:
                    raise ValueError('Exported version conflicts with immutable snapshot')
                atomic_json(root/'active.json',pointer)
                try:
                    record(state='ready',phase='ready',pending=None,active_version=curriculum.version)
                except OSError:
                    pass  # The active pointer is the durable commit, status is recoverable.
                return curriculum
            except BaseException as error:
                code = 'PREPARATION_INTERRUPTED' if not isinstance(error,Exception) else {
                    'sources':'SOURCE_LOAD_FAILED','curriculum':'CURRICULUM_BUILD_FAILED',
                    'index':'INDEX_BUILD_FAILED','publication':'PUBLICATION_FAILED'}[state['phase']]
                try:
                    record(state='failed',error_code=code)
                except OSError:
                    pass  # Disk failure must not expose an unsanitized provider exception.
                if not isinstance(error,Exception):
                    raise
                raise SubjectPreparationError(f'Subject preparation failed during {state["phase"]}; completed batches and the previous ready version were preserved',code) from None
