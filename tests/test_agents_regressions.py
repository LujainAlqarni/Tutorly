"""Offline contract, failure-mode and transport regression tests."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch

import requests
from pydantic import BaseModel, ValidationError

from agents.contracts import Curriculum, ReviewBatch, ReviewItem
from agents.curriculum_agent import CurriculumAgent, CurriculumError
from agents.openrouter_client import OpenRouterClient, OpenRouterError
from agents.verifier import VerificationAgent, VerificationInputError
from tests.test_curriculum_validation_agents import Fake, curriculum


def question(**changes):
    data = dict(question_id='q1', subject='s', skill_name='k', difficulty='easy',
                question_type='MCQ', question='What is stored?', options=['A', 'B', 'C', 'D'],
                correct_answer='A', explanation='The source supports A.', evidence='A stores a value.')
    data.update(changes)
    return data


def review(qid='q1', **changes):
    data = dict(question_id=qid, supported=True, unambiguous=True,
                explanation_aligned=True, skill_aligned=True, reason='supported')
    data.update(changes)
    return ReviewItem(**data)


class RecordingClient:
    def __init__(self, transform=None):
        self.calls = []
        self.transform = transform

    def complete(self, **kwargs):
        self.calls.append(kwargs)
        payload = json.loads(kwargs['user'])
        result = {'reviews': [review(q['question_id']).model_dump() for q in payload['questions']]}
        return self.transform(result) if self.transform else ReviewBatch.model_validate(result)


class CurriculumRegressions(unittest.TestCase):
    def build(self, output=None, **changes):
        args = dict(subject='s', curriculum_id='x', chunks=[{'text': 'A value is stored.', 'source': 'book'}])
        args.update(changes)
        return CurriculumAgent(Fake(output if output is not None else curriculum())).build(**args)

    def test_valid_build(self):
        self.assertEqual(self.build().curriculum_id, 'x')

    def test_request_metadata_must_match(self):
        for field, value in [('subject', 'wrong'), ('version', 2), ('curriculum_id', 'wrong')]:
            with self.subTest(field=field):
                c = curriculum()
                setattr(c, field, value)
                with self.assertRaises(CurriculumError): self.build(c)

    def test_source_and_locator_must_exist(self):
        for level in ['topic', 'skill']:
            for field, value in [('source', 'invented'), ('locator', 'invented-page')]:
                with self.subTest(level=level, field=field):
                    c = curriculum()
                    node = c.topics[0] if level == 'topic' else c.topics[0].skills[0]
                    setattr(node.sources[0], field, value)
                    with self.assertRaises(CurriculumError): self.build(c)

    def test_bad_source_inputs(self):
        for chunks in [[], [None], [{'text': None}], [{'text': 'x', 'source': None}],
                       [{'text': ' ', 'source': 'book'}], [{'text': 'x'*12001, 'source': 'book'}],
                       [{'text': 'x'*11000, 'source': 'book'}]*10,
                       [{'text': 'x', 'source': 'book'}]*101]:
            with self.subTest(kind=str(type(chunks))):
                with self.assertRaises(CurriculumError): self.build(chunks=chunks)

    def test_bad_request_values(self):
        for changes in [dict(subject=' '), dict(subject=None), dict(version=True), dict(version=0), dict(curriculum_id=' ')]:
            with self.subTest(changes=changes):
                with self.assertRaises(CurriculumError): self.build(**changes)

    def test_multi_node_cycle_and_order_validation(self):
        c = curriculum(['a'])
        c.topics[0].skills[0].prerequisites = ['b']
        with self.assertRaises(CurriculumError): CurriculumAgent.ordered_skills(c)

    def test_mutated_contract_is_revalidated(self):
        c = curriculum()
        c.topics[0].skills[0].name = ''
        with self.assertRaises(CurriculumError): CurriculumAgent.validate(c)

    def test_order_independent_of_input_list_order(self):
        c = curriculum(['a'])
        c.topics[0].skills.reverse()
        self.assertEqual([s.id for s in CurriculumAgent.ordered_skills(c)], ['a', 'b'])

    def test_load_and_explicit_overwrite(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'v1.json'
            CurriculumAgent.persist(curriculum(), path)
            self.assertEqual(CurriculumAgent.load(path).curriculum_id, 'x')
            with self.assertRaises(CurriculumError): CurriculumAgent.persist(curriculum(), path)
            c = curriculum(); c.version = 2
            CurriculumAgent.persist(c, path, overwrite=True)
            self.assertEqual(CurriculumAgent.load(path).version, 2)
            self.assertEqual(len(list(Path(directory).iterdir())), 1)

    def test_failed_publish_preserves_file_and_cleans_temp(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'v1.json'
            CurriculumAgent.persist(curriculum(), path)
            original = path.read_bytes()
            with patch('agents.curriculum_agent.os.replace', side_effect=OSError('disk')):
                with self.assertRaises(OSError): CurriculumAgent.persist(curriculum(), path, overwrite=True)
            self.assertEqual(path.read_bytes(), original)
            self.assertEqual(len(list(Path(directory).iterdir())), 1)

    def test_corrupt_missing_and_cyclic_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory)/'file.json'
            for text in ['not json', curriculum(['b']).model_dump_json()]:
                path.write_text(text)
                with self.assertRaises(CurriculumError): CurriculumAgent.load(path)
            path.unlink()
            with self.assertRaises(CurriculumError): CurriculumAgent.load(path)


class VerificationRegressions(unittest.TestCase):
    def setUp(self):
        self.client = RecordingClient()
        self.agent = VerificationAgent(self.client)
        self.context = [{'text': 'A stores a value.', 'source': 'book', 'locator': 'page 1'}]

    def verify(self, questions=None, **kwargs):
        return self.agent.verify([question()] if questions is None else questions,
                                 context=kwargs.pop('context', self.context), **kwargs)

    def test_source_reference_preserved(self):
        decision = self.verify().decisions[0]
        self.assertEqual(decision.status, 'approved')
        self.assertEqual(decision.sources[0].locator, 'page 1')

    def test_mixed_batch_reviews_only_valid_candidates(self):
        result = self.verify([question(), question(question_id='q2', question='Other?', evidence='invented')])
        self.assertEqual([d.status for d in result.decisions], ['approved', 'rejected'])
        sent = json.loads(self.client.calls[0]['user'])['questions']
        self.assertEqual([q['question_id'] for q in sent], ['q1'])

    def test_duplicate_ids_all_rejected(self):
        result = self.verify([question(), question(question='Other?')])
        self.assertTrue(all('duplicate question_id' in d.reasons for d in result.decisions))
        self.assertFalse(self.client.calls)

    def test_duplicate_prompts_all_rejected(self):
        result = self.verify([question(), question(question_id='q2')])
        self.assertTrue(all(d.status == 'rejected' for d in result.decisions))

    def test_assigned_id_never_overridden(self):
        q = question(); del q['question_id']
        self.assertEqual(self.verify([q]).decisions[0].question_id, 'q_001')
        q['question_id'] = None
        self.assertEqual(self.verify([q]).decisions[0].status, 'rejected')

    def test_bad_options_answer_and_metadata(self):
        for change in [dict(options={'A':'A'}), dict(options=['A',' A ','C','D']), dict(options=[None]*4),
                       dict(options=['A','B']), dict(correct_answer='Z'), dict(evidence='a stores a value.'),
                       dict(explanation=''), dict(difficulty='extreme'), dict(subject=None)]:
            with self.subTest(change=change):
                self.assertEqual(self.verify([question(**change)]).decisions[0].status, 'rejected')
        self.assertFalse(self.client.calls)

    def test_explicit_metadata_conflict(self):
        self.assertEqual(self.verify(subject='other').decisions[0].status, 'rejected')
        with self.assertRaises(VerificationInputError): self.verify({'questions':[question()], 'subject':'s'}, subject='other')

    def test_malformed_item_is_rejected_without_crash(self):
        self.assertEqual(self.verify([None]).decisions[0].status, 'rejected')

    def test_invalid_batch_and_context_rejected_before_api(self):
        for batch in [[], None, 'text']:
            with self.subTest(batch=batch):
                with self.assertRaises(VerificationInputError): self.agent.verify(batch, context=self.context)
        for context in [None, '', [], [{'text':'x', 'source':None}], 'x'*30001]:
            with self.subTest(context_type=type(context)):
                with self.assertRaises(VerificationInputError): self.verify(context=context)
        self.assertFalse(self.client.calls)

    def test_quote_cannot_span_chunks_or_match_source_label(self):
        for ctx in [[{'text':'A stores ', 'source':'a'}, {'text':'a value.', 'source':'b'}],
                    [{'text':'Other text', 'source':'A stores a value.'}]]:
            self.assertEqual(self.verify(context=ctx).decisions[0].status, 'rejected')

    def test_technical_punctuation_preserved(self):
        self.assertEqual(self.verify([question(evidence='x == 1')], context='x = 1').decisions[0].status, 'rejected')

    def test_true_false_and_writer_shaped_object(self):
        class WriterQuestion(BaseModel):
            question: str
            options: list[str]
            correct_answer: str
            explanation: str
            evidence: str
        class WriterBatch(BaseModel):
            questions: list[WriterQuestion]
        q = question(options=['True','False'], correct_answer='True')
        obj = WriterBatch(questions=[WriterQuestion(**{k:q[k] for k in WriterQuestion.model_fields})])
        result = self.verify(obj, subject='s', skill_name='k', question_type='TRUE_FALSE')
        self.assertEqual(result.decisions[0].status, 'approved')

    def test_each_semantic_check_can_reject(self):
        for flag in ['supported','unambiguous','explanation_aligned','skill_aligned']:
            client = RecordingClient(lambda _: ReviewBatch(reviews=[review(**{flag:False})]))
            result = VerificationAgent(client).verify([question()], context=self.context)
            self.assertEqual(result.decisions[0].status, 'rejected')

    def test_bad_partial_duplicate_foreign_and_loose_reviews_fail_closed(self):
        bad_results = [{'reviews':[]}, {'reviews':[review('wrong').model_dump()]},
                       {'reviews':[review().model_dump()]*2},
                       {'reviews':[review().model_dump() | {'supported':'true'}]}, None]
        for bad in bad_results:
            with self.subTest(result=bad):
                self.agent = VerificationAgent(Fake(bad))
                self.assertEqual(self.verify().decisions[0].status, 'error')

    def test_provider_failure_fails_closed(self):
        self.agent = VerificationAgent(Fake(err=RuntimeError('upstream')))
        self.assertEqual(self.verify().decisions[0].status, 'error')


class ProviderRegressions(unittest.TestCase):
    def response(self, payload=None, status=200):
        response = Mock(status_code=status)
        response.json.return_value = payload if payload is not None else {
            'choices':[{'finish_reason':'stop', 'message':{'content':json.dumps({'reviews':[]})}}]}
        if status >= 400:
            response.raise_for_status.side_effect = requests.HTTPError('sensitive', response=response)
        return response

    def client(self, transport, **kwargs):
        return OpenRouterClient(model='openai/gpt-6-luna', api_key='test-secret', reasoning='high',
                                transport=transport, sleep=lambda _: None, **kwargs)

    def call(self, client):
        return client.complete(system='review', user='data', schema=ReviewBatch)

    def test_valid_transport_and_strict_schema(self):
        transport = Mock(return_value=self.response())
        self.assertEqual(self.call(self.client(transport)).reviews, [])
        body = transport.call_args.kwargs['json']
        self.assertEqual(body['reasoning'], {'effort':'high'})
        self.assertEqual(body['model'], 'openai/gpt-6-luna')
        schema = body['response_format']['json_schema']['schema']
        self.assertFalse(schema['additionalProperties'])
        self.assertEqual(set(schema['required']), set(schema['properties']))

    def test_schema_defaults_become_required(self):
        transport = Mock(return_value=self.response({'choices':[{'finish_reason':'stop','message':{'content':curriculum().model_dump_json()}}]}))
        self.client(transport).complete(system='x',user='y',schema=Curriculum)
        schema = transport.call_args.kwargs['json']['response_format']['json_schema']['schema']
        ref = schema['$defs']['SourceRef']
        self.assertIn('locator', ref['required'])
        self.assertNotIn('default', ref['properties']['locator'])

    def test_transient_status_and_connections_retry(self):
        for first in [self.response(status=429), self.response(status=503), requests.Timeout(), requests.ConnectionError()]:
            transport = Mock(side_effect=[first, self.response()])
            self.call(self.client(transport))
            self.assertEqual(transport.call_count, 2)

    def test_auth_error_does_not_retry_or_leak(self):
        transport = Mock(return_value=self.response(status=401))
        with self.assertRaises(OpenRouterError) as error: self.call(self.client(transport))
        self.assertNotIn('sensitive', str(error.exception))
        self.assertNotIn('test-secret', str(error.exception))
        self.assertEqual(transport.call_count, 1)

    def test_retry_bound(self):
        transport = Mock(side_effect=requests.Timeout('test-secret'))
        with self.assertRaises(OpenRouterError): self.call(self.client(transport, retries=2))
        self.assertEqual(transport.call_count, 3)

    def test_incomplete_refused_or_malformed_response_not_retried(self):
        payloads = [{}, {'error':{'message':'test-secret'}}, {'choices':[]},
                    {'choices':[{'finish_reason':'length','message':{'content':'{}'}}]},
                    {'choices':[{'finish_reason':'stop','message':{'content':'{}','refusal':'no'}}]},
                    {'choices':[{'finish_reason':'stop','message':{'content':'invalid json'}}]},
                    {'choices':[{'finish_reason':'stop','message':{'content':None}}]}]
        for payload in payloads:
            with self.subTest(payload=payload):
                transport = Mock(return_value=self.response(payload))
                with self.assertRaises(OpenRouterError): self.call(self.client(transport))
                self.assertEqual(transport.call_count, 1)

    def test_missing_config_never_calls_transport(self):
        transport = Mock()
        for kwargs in [dict(model='', api_key='x'), dict(model='x',api_key='')]:
            with self.assertRaises(OpenRouterError):
                self.call(OpenRouterClient(transport=transport, **kwargs))
        transport.assert_not_called()

    def test_invalid_timeout_retry_config(self):
        for kwargs in [dict(timeout=0),dict(timeout=float('nan')),dict(timeout=float('inf')),
                       dict(retries=-1),dict(retries=6),dict(retries=True)]:
            with self.assertRaises(ValueError): OpenRouterClient(**kwargs)


if __name__ == '__main__':
    unittest.main()
