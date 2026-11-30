import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock, patch

from orchestration.preparation import SubjectPreparer, SubjectPreparationError
from orchestration.preparation_jobs import start_preparation, preparation_status
from tests.test_curriculum_batches import DraftAgent


class PreparationJobTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.root=Path(temp.name)
        self.prep=SubjectPreparer(curriculum_agent=DraftAgent(),curriculum_dir=self.root/'curricula',
                                 artifact_dir=self.root/'prepared',subjects=['python'])
        self.env=patch.dict(os.environ,{'OPENROUTER_API_KEY':'test-key'},clear=True)
        self.env.start();self.addCleanup(self.env.stop)

    def job(self,state):
        root=self.prep._root('python');root.mkdir(parents=True,exist_ok=True)
        (root/'browser-job.json').write_text(json.dumps({'state':state,'error_code':'PREPARATION_START_FAILED'}))

    def test_missing_key_and_unknown_subject_do_not_launch(self):
        with patch('subprocess.Popen') as launch:
            with patch.dict(os.environ,{},clear=True),self.assertRaisesRegex(ValueError,'API key'):
                start_preparation(self.prep,'python')
            with self.assertRaises(SubjectPreparationError):start_preparation(self.prep,'../../bad')
            launch.assert_not_called()

    def test_real_child_retains_lock_and_blocks_duplicate_after_parent_returns(self):
        real=subprocess.Popen;children=[]
        def launch(command,**kwargs):
            fd=int(command[-1]);kwargs['stdout']=subprocess.PIPE;kwargs['stdin']=subprocess.PIPE
            child=real([sys.executable,'-c',f'import os,sys;os.fstat({fd});print("locked",flush=True);sys.stdin.read()'],**kwargs)
            children.append(child)
            self.assertEqual(child.stdout.readline(),b'locked\n')
            return child
        try:
            with patch('subprocess.Popen',side_effect=launch) as mocked:
                self.assertEqual(start_preparation(self.prep,'python'),'queued')
                self.assertEqual(preparation_status(self.prep,'python')['state'],'queued')
                self.assertEqual(start_preparation(self.prep,'python'),'running')
                self.assertEqual(mocked.call_count,1)
                self.assertNotIn('test-key',str(mocked.call_args))
            children[0].stdin.close();children[0].wait(timeout=5)
            self.assertEqual(preparation_status(self.prep,'python')['error_code'],'PREPARATION_INTERRUPTED')
        finally:
            for child in children:
                if child.poll() is None:child.terminate();child.wait(timeout=5)
                if child.stdout:child.stdout.close()

    def test_existing_cli_job_and_ready_subject_are_not_relaunched(self):
        for state,result in [('preparing','running'),('ready','ready')]:
            with patch.object(self.prep,'status',return_value={'state':state}),patch('subprocess.Popen') as launch:
                self.assertEqual(start_preparation(self.prep,'python'),result);launch.assert_not_called()

    def test_spawn_failure_is_sanitized_and_retryable(self):
        with patch('subprocess.Popen',side_effect=OSError('PRIVATE PAYLOAD')):
            with self.assertRaisesRegex(ValueError,'could not start') as error:
                start_preparation(self.prep,'python')
            self.assertNotIn('PRIVATE',str(error.exception))
        self.assertEqual(preparation_status(self.prep,'python')['error_code'],'PREPARATION_START_FAILED')
        with patch('subprocess.Popen') as launch:
            self.assertEqual(start_preparation(self.prep,'python'),'queued');launch.assert_called_once()

    def test_real_preparation_progress_and_interruption(self):
        with patch.object(self.prep,'status',return_value={'state':'preparing','phase':'curriculum','curriculum_stage':'mapping','completed_batches':2,'total_batches':4}):
            self.assertEqual(preparation_status(self.prep,'python')['curriculum_stage'],'mapping')
        self.job('running')
        self.assertEqual(preparation_status(self.prep,'python')['error_code'],'PREPARATION_INTERRUPTED')
        with patch.object(self.prep,'status',return_value={'state':'ready'}):
            self.assertEqual(preparation_status(self.prep,'python')['state'],'ready')

    def test_runner_records_success_or_sanitized_failure(self):
        from orchestration.preparation_jobs import main
        for failure in (False,True):
            fd=os.open(self.root/'runner-lock',os.O_CREAT|os.O_RDWR)
            fake=Mock();fake._root.return_value=self.root
            if failure:fake.prepare.side_effect=SubjectPreparationError('PRIVATE','CURRICULUM_BUILD_FAILED')
            argv=['runner','python','--config','{}','--lock-fd',str(fd)]
            with patch('sys.argv',argv),patch('orchestration.preparation.SubjectPreparer',return_value=fake):
                main()
            saved=json.loads((self.root/'browser-job.json').read_text())
            self.assertEqual(saved['state'],'failed' if failure else 'succeeded')
            self.assertNotIn('PRIVATE',json.dumps(saved))
            fake.prepare.assert_called_once_with('python')


class PreparationUITests(unittest.TestCase):
    def test_missing_key_error_survives_automatic_refresh(self):
        try:
            import streamlit as st
            from streamlit.testing.v1 import AppTest
        except ImportError:
            self.skipTest('Streamlit is optional in the isolated agent CI environment')
        from orchestration.factory import build_workflow
        with TemporaryDirectory() as root, patch.dict(os.environ,{},clear=True):
            prep=SubjectPreparer(curriculum_agent=DraftAgent(),curriculum_dir=Path(root)/'curricula',
                                 artifact_dir=Path(root)/'prepared',subjects=['python'])
            workflow=build_workflow(database=Path(root)/'test.db',preparer=prep)
            student=workflow.register_student('Button tester')
            st.cache_resource.clear()
            with patch('orchestration.factory.build_workflow',return_value=workflow):
                app=AppTest.from_file(str(Path(__file__).resolve().parents[1]/'app.py'))
                app.session_state['student_id']=student
                app.session_state['student_name']='Button tester'
                app.run()
                self.assertFalse(app.exception)
                next(b for b in app.button if b.label=='Prepare subject').click().run()
                self.assertFalse(app.exception)
                self.assertIn('API key',app.error[0].value)
                app.run()
                self.assertIn('API key',app.error[0].value)
                marker=prep._root('python')/'active.json'
                marker.write_text('{}')
                app.run()
                self.assertFalse(app.exception)
                self.assertTrue(any(b.label=='Start learning' for b in app.button))
                self.assertFalse(any(b.label=='Prepare subject' for b in app.button))
            st.cache_resource.clear()


if __name__=='__main__':unittest.main()
