"""Persistent preparation, restart, refresh, publication failure and OS locking."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock, patch

from agents.curriculum_batches import atomic_json
from orchestration.preparation import SubjectPreparer, SubjectPreparationError
from tests.test_curriculum_batches import DraftAgent


class PreparationTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.agent=DraftAgent()
        self.loader=Mock(return_value=[{'text':'Variables store data.','source':'book'}])
        def build(subject, *, documents, store_dir, force_rebuild):
            store_dir.mkdir(parents=True,exist_ok=True)
            atomic_json(store_dir/'fixture.json',documents)
        self.index=Mock(side_effect=build)
        self.preparer=self.fresh()

    def fresh(self, **changes):
        args=dict(curriculum_agent=self.agent,curriculum_dir=self.root/'curricula',
                  index_builder=self.index,document_loader=self.loader,subjects=['python'])
        args.update(changes)
        return SubjectPreparer(**args)

    def test_unprepared_load_never_downloads_or_calls_models(self):
        with self.assertRaises(SubjectPreparationError) as error:self.preparer.load('python')
        self.assertEqual(error.exception.code,'SUBJECT_NOT_PREPARED')
        self.loader.assert_not_called();self.index.assert_not_called()
        self.assertFalse(self.agent.calls)

    def test_build_persistent_reuse_and_runtime_offline(self):
        first=self.preparer.prepare('python')
        calls=len(self.agent.calls)
        self.loader.side_effect=AssertionError('No source download on restart')
        self.index.side_effect=AssertionError('No index build on restart')
        restarted=self.fresh()
        self.assertEqual(restarted.load('python').curriculum,first)
        self.assertEqual(restarted.prepare('python'),first)
        self.assertEqual(restarted.ensure_index('python'),self.preparer.load('python').index_dir)
        self.assertEqual(len(self.agent.calls),calls)
        self.assertEqual(restarted.status('python')['state'],'ready')

    def test_large_collection_and_coverage_manifest(self):
        text=''.join(f'Variable {i} stores a value.\n' for i in range(10000))
        self.loader.return_value=[{'text':text,'source':'book'}]
        self.preparer.prepare('python')
        bundle=self.preparer.load('python')
        manifest=json.loads((bundle.index_dir.parent/'manifest.json').read_text())
        self.assertEqual(manifest['source_characters'],len(text))
        self.assertGreater(len(self.agent.calls),1)
        indexed=self.index.call_args.kwargs['documents']
        self.assertEqual(indexed[0]['text'],text)

    def test_failed_batch_resumes_frozen_sources_after_restart(self):
        self.loader.return_value=[{'text':'a'*24000+'b'*24000,'source':'book'}]
        self.agent.fail_at=2
        with self.assertRaises(SubjectPreparationError):self.preparer.prepare('python')
        self.assertEqual(self.preparer.status('python')['state'],'failed')
        self.index.assert_not_called()
        first=self.agent.calls[0]['chunks']
        self.agent.fail_at=None
        self.loader.side_effect=AssertionError('Resume must use frozen sources')
        self.fresh().prepare('python')
        self.assertEqual(sum(call['chunks']==first for call in self.agent.calls),1)
        self.assertEqual(self.fresh().load('python').curriculum.version,1)

    def test_refresh_unchanged_does_not_call_model_or_reembed(self):
        one=self.preparer.prepare('python')
        calls=len(self.agent.calls)
        self.assertEqual(self.preparer.prepare('python',refresh=True),one)
        self.assertEqual(self.index.call_count,1)
        self.assertEqual(len(self.agent.calls),calls)
        self.assertEqual(self.loader.call_count,2)

    def test_refresh_new_version_keeps_old_index_immutable(self):
        self.preparer.prepare('python')
        old=self.preparer.load('python')
        original=(old.index_dir/'fixture.json').read_bytes()
        self.loader.return_value=[{'text':'A changed source.','source':'book'}]
        new=self.preparer.prepare('python',refresh=True)
        self.assertEqual(new.version,2)
        self.assertNotEqual(self.preparer.load('python').artifact_id,old.artifact_id)
        self.assertEqual((old.index_dir/'fixture.json').read_bytes(),original)
        self.assertEqual(self.fresh().load('python',version=1).artifact_id,old.artifact_id)

    def test_failed_refresh_old_ready_version_still_available(self):
        one=self.preparer.prepare('python')
        self.loader.return_value=[{'text':'Changed educational text.','source':'book'}]
        self.agent.fail_at=len(self.agent.calls)+1
        with self.assertRaises(SubjectPreparationError):self.preparer.prepare('python',refresh=True)
        self.assertEqual(self.fresh().load('python').curriculum,one)
        self.assertEqual(self.preparer.status('python')['active_version'],1)

    def test_index_failure_reuses_completed_curriculum(self):
        build=self.index.side_effect
        self.index.side_effect=RuntimeError('private error')
        with self.assertRaises(SubjectPreparationError) as error:self.preparer.prepare('python')
        self.assertNotIn('private',str(error.exception))
        count=len(self.agent.calls)
        self.index.side_effect=build
        self.fresh().prepare('python')
        self.assertEqual(len(self.agent.calls),count)

    def test_forced_regeneration_copies_existing_index(self):
        self.preparer.prepare('python')
        calls=len(self.agent.calls)
        self.assertEqual(self.preparer.prepare('python',regenerate_curriculum=True).version,2)
        self.assertGreater(len(self.agent.calls),calls)
        self.assertEqual(self.index.call_count,1)
        with self.assertRaises(SubjectPreparationError):self.preparer.prepare('python',version=1,regenerate_curriculum=True)

    def test_forced_reindex_publishes_new_version_only(self):
        self.preparer.prepare('python')
        old=self.preparer.load('python')
        self.preparer.prepare('python',rebuild_index=True)
        self.assertEqual(self.index.call_count,2)
        self.assertEqual(self.preparer.load('python').curriculum.version,2)
        self.assertTrue(old.index_dir.is_dir())

    def test_policy_change_requires_explicit_refresh_and_keeps_previous_version(self):
        first=self.preparer.prepare('python')
        old=self.preparer.load('python')
        changed=self.fresh(curriculum_policy=dict(scope='Practical introductory variables'))
        self.assertEqual(changed.prepare('python'),first)
        self.assertEqual(changed.prepare('python',refresh=True).version,2)
        self.assertEqual(changed.load('python',version=1).artifact_id,old.artifact_id)
        self.assertEqual(self.index.call_count,1)
        quality=json.loads((changed.load('python').index_dir.parent/'curriculum_quality.json').read_text())
        self.assertEqual(quality['policy']['scope'],'Practical introductory variables')
        self.assertEqual(changed.status('python')['curriculum_summary']['skills'],1)

    def test_tampered_quality_receipt_cannot_be_loaded(self):
        self.preparer.prepare('python')
        path=self.preparer.load('python').index_dir.parent/'curriculum_quality.json'
        path.write_text('{}')
        with self.assertRaises(SubjectPreparationError):self.fresh().load('python')

    def test_legacy_prepared_version_without_quality_report_remains_readable(self):
        self.preparer.prepare('python')
        bundle=self.preparer.load('python')
        path=bundle.index_dir.parent/'manifest.json'
        manifest=json.loads(path.read_text())
        manifest['settings']['curriculum']['schema']=1
        manifest.pop('curriculum_quality_sha256')
        atomic_json(path,manifest)
        (bundle.index_dir.parent/'curriculum_quality.json').unlink()
        self.assertEqual(self.fresh().load('python').artifact_id,bundle.artifact_id)

    def test_failed_quality_review_never_replaces_active_curriculum(self):
        self.preparer.prepare('python')
        old=self.preparer.load('python')
        original=self.agent.planner.request
        def reject(phase,payload,schema):
            value=original(phase,payload,schema)
            if phase=='review':value.distinct_skills=False;value.issues=['Duplicate abilities']
            return value
        self.agent.planner.request=reject
        with self.assertRaises(SubjectPreparationError):
            self.preparer.prepare('python',regenerate_curriculum=True)
        self.assertEqual(self.fresh().load('python').artifact_id,old.artifact_id)
        self.assertEqual(self.preparer.status('python')['state'],'failed')

    def test_corrupt_artifacts_fail_without_source_or_model_fallback(self):
        self.preparer.prepare('python')
        bundle=self.preparer.load('python')
        (bundle.index_dir/'fixture.json').write_text('corrupted')
        calls=len(self.agent.calls)
        with self.assertRaises(SubjectPreparationError) as error:self.fresh().load('python')
        self.assertEqual(error.exception.code,'PREPARED_ARTIFACT_INVALID')
        self.assertEqual(len(self.agent.calls),calls)
        self.assertEqual(self.loader.call_count,1)

    def test_thread_concurrent_prepare_does_not_duplicate_work(self):
        entered=Event();release=Event()
        original=self.index.side_effect
        def blocked(*args,**kwargs):
            entered.set()
            if not release.wait(5):raise RuntimeError('test timeout')
            return original(*args,**kwargs)
        self.index.side_effect=blocked
        with ThreadPoolExecutor(1) as pool:
            pending=pool.submit(self.preparer.prepare,'python')
            try:
                self.assertTrue(entered.wait(5))
                with self.assertRaises(SubjectPreparationError) as error:self.fresh().prepare('python')
                self.assertEqual(error.exception.code,'PREPARATION_IN_PROGRESS')
                self.assertEqual(self.fresh().status('python')['state'],'preparing')
            finally:release.set()
            pending.result(timeout=5)
        self.assertEqual(self.index.call_count,1)

    def test_os_lock_blocks_another_process_and_crash_is_resumable(self):
        root=self.preparer._root('python');root.mkdir(parents=True)
        script="import fcntl,sys; f=open(sys.argv[1],'a+b'); fcntl.flock(f,fcntl.LOCK_EX); print('locked',flush=True); sys.stdin.readline()"
        child=subprocess.Popen([sys.executable,'-c',script,str(root/'prepare.lock')],stdin=subprocess.PIPE,stdout=subprocess.PIPE,text=True)
        try:
            self.assertEqual(child.stdout.readline().strip(),'locked')
            atomic_json(root/'status.json',{'state':'preparing'})
            self.assertEqual(self.fresh().status('python')['state'],'preparing')
            with self.assertRaises(SubjectPreparationError):self.preparer.prepare('python')
        finally:child.communicate('\n',timeout=5)
        self.assertEqual(self.fresh().status('python')['error_code'],'PREPARATION_INTERRUPTED')
        self.preparer.prepare('python')
        self.assertEqual(self.fresh().load('python').curriculum.version,1)

    def test_publication_failure_keeps_previous_active(self):
        self.preparer.prepare('python')
        old=self.preparer.load('python')
        original=atomic_json
        def fail(path,value):
            if Path(path).name=='active.json':raise OSError('disk')
            return original(path,value)
        self.loader.return_value=[{'text':'Changed content','source':'book'}]
        with patch('orchestration.preparation.atomic_json',side_effect=fail):
            with self.assertRaises(SubjectPreparationError):self.preparer.prepare('python',refresh=True)
        self.assertEqual(self.fresh().load('python').artifact_id,old.artifact_id)
        self.preparer.prepare('python',refresh=True)
        self.assertEqual(self.fresh().load('python').curriculum.version,2)

    def test_bad_inputs_before_network(self):
        for name in ['../python','unknown','Python','shared']:
            with self.assertRaises(SubjectPreparationError):self.preparer.prepare(name)
        for version in [0,True,'1']:
            with self.assertRaises(SubjectPreparationError):self.preparer.prepare('python',version=version)
        for docs in [[],[{'text':None,'source':'book'}],[{'text':'x','source':None}]]:
            self.loader.return_value=docs
            with self.assertRaises(SubjectPreparationError):self.preparer.prepare('python',restart=True)
        self.index.assert_not_called()

    def test_status_write_failure_after_commit_does_not_lose_ready_artifact(self):
        original=atomic_json
        def fail(path,value):
            if Path(path).name=='status.json' and value.get('state')=='ready':raise OSError('disk')
            return original(path,value)
        with patch('orchestration.preparation.atomic_json',side_effect=fail):
            result=self.preparer.prepare('python')
        self.assertEqual(result.version,1)
        self.assertEqual(self.fresh().status('python')['state'],'ready')
        self.assertEqual(self.fresh().prepare('python'),result)
        self.assertEqual(self.index.call_count,1)

    def test_killed_worker_resumes_completed_batch_in_new_process_state(self):
        script='''
import os,sys
os.environ["TUTORLY_PREPARATION_WORKERS"]="1"
from pathlib import Path
from orchestration.preparation import SubjectPreparer
from tests.test_curriculum_batches import DraftAgent
class Crash(DraftAgent):
    def build(self,**kwargs):
        if len(self.calls)==1:os._exit(17)
        return super().build(**kwargs)
SubjectPreparer(curriculum_agent=Crash(),curriculum_dir=Path(sys.argv[1])/'curricula',
    document_loader=lambda subject:[{'text':'a'*24000+'b'*24000,'source':'book'}],
    subjects=['python']).prepare('python')
'''
        child=subprocess.run([sys.executable,'-c',script,str(self.root)],capture_output=True,text=True,timeout=10)
        self.assertEqual(child.returncode,17,child.stderr)
        self.assertEqual(self.preparer.status('python')['error_code'],'PREPARATION_INTERRUPTED')
        cached=list((self.preparer.artifacts/'checkpoints').glob('*.json'))
        self.assertEqual(len(cached),1)
        stamp=cached[0].stat().st_mtime_ns
        self.loader.side_effect=AssertionError('Interrupted preparation must use its source snapshot')
        self.preparer.prepare('python')
        self.assertEqual(cached[0].stat().st_mtime_ns,stamp)
        self.loader.assert_not_called()

    def test_corrupt_index_can_be_repaired_explicitly_without_mutating_old_version(self):
        self.preparer.prepare('python')
        old=self.preparer.load('python')
        (old.index_dir/'fixture.json').write_text('broken')
        result=self.preparer.prepare('python',rebuild_index=True)
        self.assertEqual(result.version,2)
        self.assertEqual((old.index_dir/'fixture.json').read_text(),'broken')
        self.assertEqual(self.fresh().load('python').curriculum.version,2)


if __name__=='__main__':unittest.main()
