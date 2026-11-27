"""History migrations, scoped chat, execution lifecycle and concurrency."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock

from database.connection import SCHEMA, get_connection, init_db
from database.history import HistoryRepository
from database.shared_store import SharedDatabaseStore
from orchestration import LearningOrchestrator, OrchestrationError
from orchestration.adapters import OpenRouterVerifier, OpenRouterWriter
from orchestration.tracing import ExecutionHistory
from agents.openrouter_client import OpenRouterClient
from agents.question_writer import QuestionBatch
from tests.test_orchestration import Writer, Retriever, SemanticClient, curriculum


class HistoryRegressions(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory();self.addCleanup(temporary.cleanup)
        self.path = Path(temporary.name)/'history.db'
        self.repo = HistoryRepository(self.path)
        with get_connection(self.path) as conn:
            self.student = conn.execute("INSERT INTO students(name) VALUES('A')").lastrowid
            self.other = conn.execute("INSERT INTO students(name) VALUES('B')").lastrowid
        self.conv = self.repo.create_conversation(self.student,'Python')

    def orchestrator(self, **kwargs):
        arguments = dict(store=SharedDatabaseStore(self.path), writer=Writer(), retriever=Retriever(),
                         verifier=OpenRouterVerifier(SemanticClient()), history=ExecutionHistory(self.repo, model='test-model'))
        arguments.update(kwargs)
        return LearningOrchestrator(**arguments)

    def session(self, student=None):
        return self.orchestrator().start_session(str(student or self.student),'python',curriculum=curriculum()).session_id

    def test_migrate_original_schema_preserves_data(self):
        path=self.path.parent/'legacy.db'
        with sqlite3.connect(path) as conn:
            conn.executescript(SCHEMA.split('CREATE TABLE IF NOT EXISTS orchestration_sessions')[0])
            conn.execute("INSERT INTO students(name) VALUES('Legacy')")
        init_db(path);init_db(path)
        with get_connection(path) as conn:
            tables=conn.execute("SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'").fetchall()
            self.assertEqual(len(tables),16)
            self.assertEqual(conn.execute('SELECT name FROM students').fetchone()[0],'Legacy')

    def test_conversation_owner_and_missing_student(self):
        self.assertIsNone(self.repo.get_conversation(self.other,self.conv))
        self.assertEqual(self.repo.list_conversations(self.other),[])
        self.assertEqual(self.repo.list_messages(self.other,self.conv),[])
        with self.assertRaises(ValueError):self.repo.add_message(self.other,self.conv,'user','No')
        with self.assertRaises(sqlite3.IntegrityError):self.repo.create_conversation(999,'Missing')
        with self.assertRaises(ValueError):self.repo.create_conversation(True,'Invalid ID')

    def test_migrate_existing_chat_preserves_messages_and_adds_turn_columns(self):
        path=self.path.parent/'legacy-chat.db'
        with sqlite3.connect(path) as conn:
            conn.executescript(SCHEMA.split('CREATE TABLE IF NOT EXISTS conversation_memory(')[0])
            conn.execute("INSERT INTO students(student_id,name) VALUES(1,'Legacy chat learner')")
            conn.execute("INSERT INTO conversations(conversation_id,student_id,title) VALUES('old-chat',1,'Python')")
            conn.execute("INSERT INTO messages(message_id,conversation_id,sequence,role,content) VALUES('old-message','old-chat',1,'user','Preserve my example')")
        init_db(path);init_db(path)
        with get_connection(path) as conn:
            row=conn.execute("SELECT * FROM messages WHERE message_id='old-message'").fetchone()
            self.assertEqual(row['content'],'Preserve my example')
            self.assertEqual(row['turn_state'],'complete')
            self.assertIsNone(row['reply_to_id'])

    def test_linked_conversation_and_run_ownership(self):
        sid=self.session();other_sid=self.session(self.other)
        with self.assertRaises(ValueError):self.repo.create_conversation(self.other,'No',orchestration_session_id=sid)
        linked=self.repo.create_conversation(self.student,'Linked',orchestration_session_id=sid)
        run=self.repo.start_run(component='tutor',operation='respond',conversation_id=linked)
        self.assertEqual(self.repo.get_run(run)['session_id'],sid)
        with self.assertRaises(ValueError):self.repo.start_run(component='tutor',operation='respond',conversation_id=linked,session_id=other_sid)
        with self.assertRaises(ValueError):self.repo.start_run(component='tutor',operation='respond',conversation_id=self.conv,session_id=other_sid)

    def test_message_sequence_pagination_and_dedupe(self):
        for i in range(6):self.repo.add_message(self.student,self.conv,'user',f'Message {i}',client_message_id=f'm{i}')
        page=self.repo.list_messages(self.student,self.conv,limit=2,after_sequence=2)
        self.assertEqual([m['sequence'] for m in page],[3,4])
        self.assertEqual(len(self.repo.list_messages(self.student,self.conv,before_sequence=3)),2)
        original=self.repo.add_message(self.student,self.conv,'user','Message 0',client_message_id='m0')
        self.assertEqual(original['sequence'],1)
        with self.assertRaises(ValueError):self.repo.add_message(self.student,self.conv,'assistant','Changed',client_message_id='m0')
        self.assertEqual(len(self.repo.list_messages(self.student,self.conv)),6)

    def test_invalid_chat_values(self):
        for title in ['',None,'x'*257]:
            with self.assertRaises(ValueError):self.repo.create_conversation(self.student,title)
        for role,content in [('invalid','x'),('user',' '),('user',None),('user','x'*32769)]:
            with self.assertRaises(ValueError):self.repo.add_message(self.student,self.conv,role,content)
        with self.assertRaises(ValueError):self.repo.list_messages(self.student,self.conv,limit=0)
        with self.assertRaises(ValueError):self.repo.list_messages(self.student,self.conv,after_sequence=-1)

    def test_concurrent_message_append(self):
        with ThreadPoolExecutor(5) as pool:
            rows=list(pool.map(lambda i:self.repo.add_message(self.student,self.conv,'user',f'M{i}'),range(15)))
        self.assertEqual(sorted(r['sequence'] for r in rows),list(range(1,16)))
        self.assertEqual(len(self.repo.list_messages(self.student,self.conv)),15)

    def test_run_and_tool_terminal_idempotency(self):
        run=self.repo.start_run(component='tutor',operation='respond',metadata={'topic':'python'})
        call=self.repo.start_tool_call(run,'lookup',metadata={'count':1})
        with self.assertRaises(ValueError):self.repo.finish_run(run)
        finished=self.repo.finish_tool_call(call,status='failed',error_code='LOOKUP_FAILED')
        self.assertEqual(self.repo.finish_tool_call(call,status='failed'),finished)
        self.assertEqual(finished['metadata'],{'count':1})
        with self.assertRaises(ValueError):self.repo.finish_tool_call(call,status='succeeded')
        result=self.repo.finish_run(run,input_tokens=10,output_tokens=4,cost=0.01)
        self.assertEqual(result['metadata'],{'topic':'python'})
        self.assertGreaterEqual(result['duration_ms'],0)
        self.assertEqual(self.repo.finish_run(run),result)
        with self.assertRaises(ValueError):self.repo.finish_run(run,input_tokens=11)
        with self.assertRaises(ValueError):self.repo.start_tool_call(run,'late')
        self.assertEqual(len(self.repo.list_tool_calls(run)),1)

    def test_concurrent_message_retry_idempotent(self):
        with ThreadPoolExecutor(4) as pool:
            rows=list(pool.map(lambda _: self.repo.add_message(self.student, self.conv, 'user', 'Same turn', client_message_id='retry-1'), range(8)))
        self.assertEqual(len({r['message_id'] for r in rows}), 1)
        self.assertEqual(len(self.repo.list_messages(self.student, self.conv)), 1)

    def test_concurrent_terminal_transition_has_one_winner(self):
        run=self.repo.start_run(component='tutor', operation='respond')
        def finish(status):
            try:
                self.repo.finish_run(run, status=status)
                return status
            except ValueError:
                return None
        with ThreadPoolExecutor(2) as pool:
            outcomes=list(pool.map(finish, ['succeeded','failed']))
        winners=[x for x in outcomes if x is not None]
        self.assertEqual(len(winners), 1)
        self.assertEqual(self.repo.get_run(run)['status'], winners[0])

    def test_parent_and_message_linkage(self):
        sid=self.session();sid2=self.session(self.other)
        message=self.repo.add_message(self.student,self.conv,'user','Help')
        parent=self.repo.start_run(component='tutor',operation='respond',session_id=sid,conversation_id=self.conv)
        child=self.repo.start_run(component='retrieval',operation='find',parent_run_id=parent,message_id=message['message_id'])
        self.assertEqual(self.repo.get_run(child)['session_id'],sid)
        with self.assertRaises(ValueError):self.repo.start_run(component='x',operation='y',parent_run_id=parent,session_id=sid2)
        with self.assertRaises(ValueError):self.repo.start_run(component='x',operation='y',message_id=message['message_id'])
        self.repo.finish_run(child);self.repo.finish_run(parent)
        with self.assertRaises(ValueError):self.repo.start_run(component='x',operation='y',parent_run_id=parent)

    def test_metadata_limits_redaction_and_codes(self):
        run=self.repo.start_run(component='tutor',operation='respond',metadata={'nested':[{'authorization':'Bearer hidden','api_key':'hidden'}],'count':2})
        raw=json.dumps(self.repo.get_run(run)['metadata'])
        self.assertNotIn('hidden',raw)
        self.assertIn('[REDACTED]',raw)
        for metadata in [[],{'large':'x'*17000},{'bad':float('nan')},{'bad':object()}]:
            with self.assertRaises(ValueError):self.repo.start_run(component='tutor',operation='respond',metadata=metadata)
        with self.assertRaises(ValueError):self.repo.finish_run(run,error_code='raw secret exception')
        for kwargs in [dict(input_tokens=-1),dict(input_tokens=1.5),dict(output_tokens=True),dict(cost=float('inf')),dict(cost=-1)]:
            with self.assertRaises(ValueError):self.repo.finish_run(run,**kwargs)
        self.assertEqual(self.repo.get_run(run)['status'],'running')

    def test_current_orchestrator_logs_real_stages_and_replay(self):
        orch=self.orchestrator();sid=orch.start_session(str(self.student),'python',curriculum=curriculum()).session_id
        batch=orch.generate_batch(sid)
        answers={q.question_id:'A' for q in batch.questions}
        orch.submit_batch(sid,batch.batch_id,answers)
        rows=self.repo.list_runs(session_id=sid)
        components={r['component'] for r in rows}
        self.assertTrue({'orchestration','adaptation','retrieval','question_generation','verification','assessment'}<=components)
        self.assertTrue(all(r['status']=='succeeded' for r in rows))
        self.assertTrue(all(r['parent_run_id'] for r in rows if r['component']!='orchestration'))
        logged=json.dumps(rows)
        for forbidden in ['Variables store data.', 'correct_answer', 'evidence', 'test-secret']:
            self.assertNotIn(forbidden,logged)
        self.assertEqual(self.repo.list_tool_calls(rows[0]['run_id']),[])
        grade_count=sum(r['component']=='assessment' for r in rows)
        orch.submit_batch(sid,batch.batch_id,answers)
        self.assertEqual(sum(r['component']=='assessment' for r in self.repo.list_runs(session_id=sid)),grade_count)

    def test_failed_stage_records_symbolic_error(self):
        retriever=Mock();retriever.retrieve.side_effect=RuntimeError('secret provider payload')
        orch=self.orchestrator(retriever=retriever);sid=self.session()
        with self.assertRaises(OrchestrationError):orch.generate_batch(sid)
        rows=self.repo.list_runs(session_id=sid)
        self.assertEqual([r['status'] for r in rows if r['component']=='retrieval'],['failed'])
        self.assertNotIn('secret provider payload',json.dumps(rows))

    def test_logging_failure_does_not_change_learning(self):
        repository=Mock();repository.start_run.side_effect=RuntimeError('history unavailable')
        orch=self.orchestrator(history=ExecutionHistory(repository));sid=self.session()
        batch=orch.generate_batch(sid)
        result=orch.submit_batch(sid,batch.batch_id,{q.question_id:'A' for q in batch.questions})
        self.assertEqual(result.correct,5)

    def test_provider_usage_attached_to_generation_span(self):
        fake_batch=QuestionBatch.model_validate({'questions':Writer().generate()})
        response=Mock(status_code=200)
        response.json.return_value={'choices':[{'finish_reason':'stop','message':{'content':fake_batch.model_dump_json()}}],
                                    'usage':{'prompt_tokens':123,'completion_tokens':45,'cost':0.001}}
        history=ExecutionHistory(self.repo,model='test-model')
        client=OpenRouterClient(model='test-model',api_key='test-secret',transport=Mock(return_value=response),usage_observer=history.record_usage)
        orch=self.orchestrator(history=history,writer=OpenRouterWriter(client));sid=self.session()
        orch.generate_batch(sid)
        row=next(r for r in self.repo.list_runs(session_id=sid) if r['component']=='question_generation')
        self.assertEqual((row['input_tokens'],row['output_tokens'],row['cost']),(123,45,0.001))
        self.assertNotIn('test-secret',json.dumps(row))


if __name__=='__main__':unittest.main()
