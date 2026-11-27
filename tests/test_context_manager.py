"""Long-chat recall, complete examples, strict budgets and authoritative assessment."""
import json
import unittest
from database.connection import get_connection
from database.context_memory import ContextError
from orchestration.context import ContextManager, ContextPolicy, PromptBudget, units
from tests.test_context_memory import ContextFixture
from tests.test_orchestration import curriculum


class ContextManagerTests(ContextFixture,unittest.TestCase):
    sources=[{'text':'Python lists are mutable. Tuples are immutable.','source':'book'}]

    def manager(self,policy=None):
        return ContextManager(self.repo,budget=PromptBudget(policy))

    def build(self,question='Explain lists',manager=None):
        return (manager or self.manager()).build(self.student,self.cid,self.sid,question,self.sources)

    def test_recall_original_old_example_beyond_recent_window(self):
        self.complete('chat:old','Our spacecraft fuel helper is orbit_total.','We named it orbit_total.')
        for i in range(25):self.complete(f'chat:{i}',f'Practice topic {i}',f'Discussed topic {i}')
        packet=self.build('What was the function in our spacecraft fuel example?')
        payload=json.loads(packet.user)
        self.assertTrue(any('orbit_total' in row['content'] for row in payload['older_excerpts']))
        self.assertTrue(all('orbit_total' not in r['content'] for group in payload['recent_turns'] for r in group))
        self.assertLessEqual(packet.audit['estimated_input_tokens'],32000)

    def test_budget_never_truncates_a_code_block_into_a_partial_example(self):
        block='```python\n'+('orbit_total = 1\n'*1000)+'```'
        # Direct complete historical rows can contain longer content than a new chat request.
        self.workflow.history.add_message(self.student,self.cid,'user','Look at this code')
        self.workflow.history.add_message(self.student,self.cid,'assistant',block)
        for i in range(2):self.complete(f'chat:{i}','Explain this','A short answer')
        policy=ContextPolicy(input_tokens=5000,output_tokens=1000,reasoning_reserve=500,window_tokens=8000)
        packet=self.build('What did that code do?',self.manager(policy))
        payload=json.loads(packet.user)
        text=json.dumps(payload,ensure_ascii=False)
        self.assertEqual(text.count('```')%2,0)
        self.assertNotIn('orbit_total = 1',text)  # Whole oversized fence was omitted, not sliced.
        self.assertLessEqual(packet.audit['estimated_input_tokens'],5000)
        self.assertTrue(payload['context_omissions'])
        self.assertEqual(self.workflow.history.list_messages(self.student,self.cid)[1]['content'],block)

    def test_protected_current_question_is_rejected_instead_of_truncated(self):
        policy=ContextPolicy(input_tokens=2500,output_tokens=500,reasoning_reserve=500,window_tokens=4000)
        with self.assertRaises(ContextError) as error:self.build('x'*7000,self.manager(policy))
        self.assertEqual(error.exception.code,'CONTEXT_INPUT_TOO_LARGE')

    def test_unclosed_and_tilde_fences_remain_whole(self):
        for fence in ('```','~~~'):
            block=fence+'python\na = 1\n\nb = 2\n'
            self.assertEqual(units('Introduction\n\n'+block),['Introduction',block.strip()])

    def test_recorded_grade_wins_over_claim_in_summary(self):
        batch=self.core.generate_batch(self.sid)
        answers={q.question_id:letter for q,letter in zip(batch.questions,'ABABA')}
        self.core.submit_batch(self.sid,batch.batch_id,answers)
        turn=self.complete('chat:claim','I think I scored 100 percent.','Let us check the record.')
        row=self.workflow.history.list_messages(self.student,self.cid)[0]
        summary=[dict(kind='topic',text='The learner claimed a score of 100 percent.',
                      evidence=dict(message_id=row['message_id'],quote=row['content']))]
        with get_connection(self.path) as conn:
            conn.execute('UPDATE conversation_memory SET summary_json=? WHERE conversation_id=?',(json.dumps(summary),self.cid))
        payload=json.loads(self.build('How did I do on the quiz?').user)
        self.assertEqual(payload['authoritative_learning_state']['last_graded_batch']['correct'],3)
        self.assertEqual(payload['authoritative_learning_state']['last_graded_batch']['accuracy'],0.6)
        self.assertIn('authoritative_learning_state',self.build().system)

    def test_foreign_chat_evidence_is_not_returned_even_if_memory_row_was_corrupted(self):
        foreign=self.workflow.history.create_conversation(self.other,'Other chat')
        private=self.workflow.history.add_message(self.other,foreign,'user','Private comet function secret_comet')
        self.complete()
        bad=[dict(kind='example',text='secret_comet',evidence=dict(message_id=private['message_id'],quote='secret_comet'))]
        with get_connection(self.path) as conn:
            conn.execute('UPDATE conversation_memory SET summary_json=? WHERE conversation_id=?',(json.dumps(bad),self.cid))
        packet=self.build('What was my comet function?')
        self.assertNotIn('secret_comet',packet.user)

    def test_pending_quiz_has_no_context_packet_or_answer_key(self):
        self.core.generate_batch(self.sid)
        with self.assertRaises(ContextError) as error:self.build()
        self.assertEqual(error.exception.code,'PENDING_QUIZ')

    def test_old_failed_user_request_is_excluded_from_recall(self):
        self.workflow.history.add_message(self.student,self.cid,'user','Unfinished spacecraft lost_rocket',client_message_id='chat:old:u')
        for i in range(10):self.complete(f'chat:{i}',f'Practice {i}','A complete response')
        self.assertNotIn('lost_rocket',self.build('What was my spacecraft example?').user)

    def test_two_chats_for_same_student_keep_memory_separate(self):
        second=self.core.start_session(str(self.student),'python',curriculum=curriculum()).session_id
        cid=self.workflow.conversation(self.student,second)
        turn=self.repo.begin_turn(self.student,cid,'chat:private','My spacecraft function is private_rocket.')
        self.repo.complete_turn(self.student,cid,'chat:private',turn['token'],'Understood')
        for i in range(10):self.complete(f'chat:{i}','Practice','Answer')
        self.assertNotIn('private_rocket',self.build('What was my spacecraft function?').user)

    def test_policy_reserves_output_and_reasoning_and_accepts_injected_counter(self):
        with self.assertRaises(ValueError):ContextPolicy(input_tokens=3000,output_tokens=3000,reasoning_reserve=1000,window_tokens=6000)
        class Counter:
            name='test_tokenizer'
            def count(self,text):return len(text)
        manager=ContextManager(self.repo,budget=PromptBudget(counter=Counter()))
        self.assertEqual(self.build(manager=manager).audit['counter'],'test_tokenizer')


if __name__=='__main__':unittest.main()
