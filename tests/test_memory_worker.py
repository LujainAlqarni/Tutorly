"""Memory compression uses completed owned messages, resumable jobs and grounded updates."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

from agents.memory_extractor import MemoryUpdate, MemoryExtractor, SYSTEM
from database.connection import get_connection
from database.context_memory import ContextError, ContextRepository
from orchestration.context import ContextManager, PromptBudget
from unittest.mock import Mock
from orchestration.memory_worker import MemoryWorker
from tests.test_context_memory import ContextFixture


class Extractor:
    """Deterministic provider double for testing storage/selection, not LLM quality."""
    def __init__(self):self.calls=[]
    def update(self,payload,*,output_tokens):
        data=json.loads(payload);self.calls.append(data)
        summary=list(data['previous_summary']);items=[]
        for row in data['new_messages']:
            if row['role']!='user':continue
            quote=row['text'][:80]
            proof=dict(message_id=row['message_id'],quote=quote)
            summary.append(dict(kind='topic',text=quote,evidence=proof))
            if 'Use Arabic' in row['text'] or 'Use English' in row['text']:
                items.append(dict(key='language',action='remember',evidence=proof))
            if 'Forget my language preference' in row['text']:
                items.append(dict(key='language',action='forget',evidence=proof))
        return MemoryUpdate.model_validate(dict(summary=summary[-8:],items=items[-12:]))


class MemoryWorkerTests(ContextFixture,unittest.TestCase):
    def seed(self,count=24):
        for i in range(count):
            text='Use Arabic for explanations.' if i==1 else 'Use English instead.' if i==10 else f'Practice topic {i}'
            self.complete(f'chat:{i}',text,f'Explanation {i}')

    def test_summary_and_corrected_preference_survive_restart(self):
        self.seed()
        extractor=Extractor()
        result=MemoryWorker(self.repo,extractor).drain()
        self.assertEqual(result[-1]['state'],'succeeded')
        self.assertTrue(extractor.calls)
        restarted=ContextRepository(self.path)
        packet=ContextManager(restarted).build(self.student,self.cid,self.sid,'Explain this',[dict(text='Source material',source='book')])
        payload=json.loads(packet.user)
        self.assertTrue(payload['conversation_summary'])
        facts=payload['memory_items']
        self.assertEqual(len(facts),1)
        self.assertEqual(facts[0]['quote'],'Use English instead.')
        with get_connection(self.path) as conn:
            history=conn.execute('SELECT active,value FROM conversation_memory_items WHERE conversation_id=? ORDER BY source_sequence',(self.cid,)).fetchall()
        self.assertEqual(sum(row['active'] for row in history),1)

    def test_short_conversation_queues_but_needs_no_compaction_model_call(self):
        self.complete()
        extractor=Extractor()
        self.assertEqual(MemoryWorker(self.repo,extractor).drain()[-1]['state'],'succeeded')
        self.assertFalse(extractor.calls)

    def test_worker_reads_latest_checkpoint_without_repeating_provider_input(self):
        self.seed()
        extractor=Extractor()
        self.assertEqual(MemoryWorker(self.repo,extractor).run_once()['state'],'succeeded')
        self.assertEqual(len(extractor.calls),1)
        for payload in extractor.calls:
            self.assertTrue(PromptBudget().fits(SYSTEM,json.dumps(payload,ensure_ascii=False,separators=(',',':')),MemoryUpdate))

    def test_extractor_passes_bounded_output_to_provider(self):
        client=Mock()
        MemoryExtractor(client).update('{"new_messages":[]}',output_tokens=1234)
        self.assertEqual(client.complete.call_args.kwargs['max_tokens'],1234)
        self.assertIs(client.complete.call_args.kwargs['schema'],MemoryUpdate)

    def test_later_correction_keeps_superseded_history(self):
        self.complete('chat:arabic','Use Arabic for explanations.','Understood')
        for i in range(8):self.complete(f'chat:before{i}',f'Practice {i}','Answer')
        MemoryWorker(self.repo,Extractor()).drain()
        self.assertEqual(self.repo.current_items(self.cid)[0]['value'],'Use Arabic for explanations.')
        self.complete('chat:english','Use English instead.','Understood')
        for i in range(8):self.complete(f'chat:after{i}',f'Practice {i}','Answer')
        MemoryWorker(self.repo,Extractor()).drain()
        with get_connection(self.path) as conn:
            rows=conn.execute('SELECT * FROM conversation_memory_items WHERE conversation_id=? ORDER BY source_sequence',(self.cid,)).fetchall()
        self.assertEqual([r['active'] for r in rows],[0,1])
        self.assertEqual(rows[1]['supersedes_id'],rows[0]['item_id'])
        self.assertEqual(rows[1]['value'],'Use English instead.')

    def test_invented_quote_is_rejected_without_publishing_memory(self):
        self.seed()
        class Bad:
            def update(self,payload,**kwargs):
                row=json.loads(payload)['new_messages'][0]
                return dict(summary=[dict(kind='topic',text='Made up',evidence=dict(
                    message_id=row['message_id'],quote='This quote was never said'))],items=[])
        result=MemoryWorker(self.repo,Bad()).run_once()
        self.assertEqual(result['error_code'],'MEMORY_EVIDENCE_INVALID')
        self.assertEqual(self.repo.snapshot(self.student,self.cid,self.sid,'Question')['memory_revision'],0)

    def test_checkpoint_resumes_in_a_fresh_python_process(self):
        for i in range(20):self.complete(f'chat:{i}',f'Example {i} '+('x'*3900),'y'*4000)
        self.assertEqual(MemoryWorker(self.repo,Extractor(),max_chunks=1).run_once()['state'],'checkpointed')
        before=json.loads(self.repo.jobs(self.student,self.cid)[0]['checkpoint_json'])
        program='''
import sys
from database.context_memory import ContextRepository
from orchestration.memory_worker import MemoryWorker
from tests.test_memory_worker import Extractor
repo=ContextRepository(sys.argv[1],clock=lambda:1000.0)
result=MemoryWorker(repo,Extractor(),max_chunks=1).drain(max_jobs=50)
assert result[-1]['state']=='succeeded',result
'''
        subprocess.run([sys.executable,'-c',program,str(self.path)],check=True,capture_output=True,text=True)
        snapshot=self.repo.snapshot(self.student,self.cid,self.sid,'Question')
        self.assertGreater(snapshot['through_sequence'],before['cursor_sequence'])
        self.assertEqual(self.repo.jobs(self.student,self.cid)[0]['attempts'],1)

    def test_failed_provider_does_not_change_memory_or_transcript(self):
        self.seed()
        count=len(self.workflow.history.list_messages(self.student,self.cid))
        class Broken:
            def update(self,*args,**kwargs):raise RuntimeError('api-key-private')
        result=MemoryWorker(self.repo,Broken()).run_once()
        self.assertEqual(result['state'],'retry_pending')
        self.assertNotIn('private',json.dumps(result))
        snapshot=self.repo.snapshot(self.student,self.cid,self.sid,'Explain')
        self.assertEqual(snapshot['memory_revision'],0)
        self.assertEqual(len(self.workflow.history.list_messages(self.student,self.cid)),count)
        self.clock[0]+=3
        self.assertEqual(MemoryWorker(self.repo,Extractor()).drain()[-1]['state'],'succeeded')

    def test_repeated_failures_stop_after_bounded_retries(self):
        self.seed()
        class Broken:
            def update(self,*args,**kwargs):raise RuntimeError('provider unavailable')
        worker=MemoryWorker(self.repo,Broken())
        for expected in ('retry_pending','retry_pending','failed'):
            self.assertEqual(worker.run_once()['state'],expected)
            self.clock[0]+=61
        self.assertIsNone(worker.run_once())
        self.assertEqual(self.repo.jobs(self.student,self.cid)[0]['attempts'],3)

    def test_ungrounded_or_assistant_preference_is_rejected(self):
        self.seed()
        class Bad:
            def update(self,payload,**kwargs):
                data=json.loads(payload)
                row=next(r for r in data['new_messages'] if r['role']=='assistant')
                return MemoryUpdate.model_validate(dict(summary=[],items=[dict(key='language',action='remember',
                    evidence=dict(message_id=row['message_id'],quote=row['text'][:30]))]))
        result=MemoryWorker(self.repo,Bad()).run_once()
        self.assertEqual(result['error_code'],'MEMORY_EVIDENCE_INVALID')
        self.assertFalse(self.repo.current_items(self.cid))

    def test_interrupted_turn_is_never_a_memory_fact(self):
        turn=self.begin('chat:failed','Use Arabic secret_aborted')
        self.repo.abort_turn(self.student,self.cid,turn['token'])
        for i in range(18):self.complete(f'chat:{i}',f'Practice {i}','Answer')
        extractor=Extractor();MemoryWorker(self.repo,extractor).drain()
        self.assertNotIn('secret_aborted',json.dumps(extractor.calls))

    def test_worker_checkpoints_long_input_and_does_not_exhaust_retries_on_progress(self):
        for i in range(20):self.complete(f'chat:{i}',f'Example {i} '+('x'*3900),'y'*4000)
        extractor=Extractor()
        outcomes=MemoryWorker(self.repo,extractor,max_chunks=1).drain(max_jobs=50)
        self.assertEqual(outcomes[-1]['state'],'succeeded')
        self.assertGreater(len(extractor.calls),3)
        self.assertEqual(self.repo.jobs(self.student,self.cid)[0]['attempts'],1)

    def test_ctrl_c_releases_job_and_resume_preserves_checkpoint(self):
        self.seed()
        class Interrupted:
            def update(self,*args,**kwargs):raise KeyboardInterrupt()
        with self.assertRaises(KeyboardInterrupt):MemoryWorker(self.repo,Interrupted()).run_once()
        self.assertEqual(self.repo.jobs(self.student,self.cid)[0]['state'],'pending')
        self.assertEqual(MemoryWorker(self.repo,Extractor()).drain()[-1]['state'],'succeeded')

    def test_forget_preference_does_not_resurrect_old_value(self):
        self.seed()
        MemoryWorker(self.repo,Extractor()).drain()
        self.complete('chat:forget','Forget my language preference.','Understood')
        for i in range(10):self.complete(f'chat:after{i}',f'New topic {i}','A response')
        MemoryWorker(self.repo,Extractor()).drain()
        self.assertEqual(self.repo.current_items(self.cid),[])


if __name__=='__main__':unittest.main()
