import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, main
from unittest.mock import Mock, patch

import requests
from pydantic import BaseModel

from agents.gemini_client import GeminiClient, GeminiError
from agents.model_client import build_model_client
from agents.openrouter_client import OpenRouterClient


class Answer(BaseModel):
    answer: str


def payload(text='hello', finish='STOP', **extra):
    return dict(candidates=[dict(content=dict(parts=[dict(text=text)]), finishReason=finish)], **extra)


def response(data=None, *, status=200, frames=None):
    result = Mock(status_code=status)
    result.json.return_value = data
    if status >= 400:
        result.raise_for_status.side_effect = requests.HTTPError('PRIVATE response')
    result.iter_lines.return_value = iter(['data: ' + json.dumps(frame) for frame in frames or []])
    return result


class SelectionTests(TestCase):
    def test_gemini_priority_and_blank_key_fallback(self):
        for key, expected in [('gemini-secret', GeminiClient), ('', OpenRouterClient), ('  ', OpenRouterClient)]:
            with self.subTest(key=bool(key.strip())), patch.dict(os.environ,
                    {'GEMINI_API_KEY': key, 'OPENROUTER_API_KEY': 'router-secret'}, clear=True):
                self.assertIsInstance(build_model_client(), expected)

    def test_no_keys_fail_at_request_without_network(self):
        with patch.dict(os.environ, {}, clear=True), patch('requests.post') as post:
            client = build_model_client()
            with self.assertRaisesRegex(RuntimeError, 'configured'):
                client.complete(system='s', user='u', schema=Answer)
            post.assert_not_called()

    def test_all_default_agents_and_standalone_use_shared_selection(self):
        from agents.curriculum_agent import CurriculumAgent
        from agents.verifier import VerificationAgent
        from agents.question_writer import get_provider
        from orchestration.adapters import OpenRouterWriter, OpenRouterVerifier
        from orchestration.factory import build_workflow
        with patch.dict(os.environ, {'GEMINI_API_KEY': 'gemini-secret', 'OPENROUTER_API_KEY': 'router-secret'}, clear=True):
            clients = [CurriculumAgent().client, VerificationAgent().client,
                       OpenRouterWriter().client, OpenRouterVerifier().agent.client, get_provider().client]
            with TemporaryDirectory() as root:
                workflow = build_workflow(database=Path(root)/'shared.db')
                shared = workflow.orchestrator.writer.client
                self.assertIsInstance(shared, GeminiClient)
                self.assertIs(workflow.preparer.agent.client, shared)
                self.assertIs(workflow.orchestrator.verifier.agent.client, shared)
                self.assertIs(workflow.orchestrator.tutor._provider, shared)
                self.assertIs(workflow.chat_tutor.client, shared)
                self.assertIs(workflow.memory_extractor.client, shared)
            self.assertTrue(all(isinstance(c, GeminiClient) for c in clients))

    def test_standalone_writer_returns_validated_json_for_both_providers(self):
        from agents.question_writer import get_provider
        for key, kind in [('secret', GeminiClient), ('', OpenRouterClient)]:
            with patch.dict(os.environ, {'GEMINI_API_KEY': key, 'OPENROUTER_API_KEY': 'router'}, clear=True):
                writer = get_provider()
                self.assertIsInstance(writer.client, kind)
                with patch.object(writer.client, 'complete', return_value=Answer(answer='ok')):
                    self.assertEqual(json.loads(writer.generate('s', 'u', Answer)), {'answer': 'ok'})


class GeminiTests(TestCase):
    def client(self, transport, **kwargs):
        return GeminiClient(api_key='test-secret', model='gemini-3.1-flash-lite',
                            transport=transport, sleep=lambda _: None, **kwargs)

    def complete(self, client):
        return client.complete(system='instruction', user='data', schema=Answer, max_tokens=12000)

    def test_schema_request_validation_and_usage(self):
        r = response(payload('{"answer":"ok"}', usageMetadata={'promptTokenCount': 11, 'candidatesTokenCount': 5}))
        transport = Mock(return_value=r); usage = Mock()
        self.assertEqual(self.complete(self.client(transport, usage_observer=usage)).answer, 'ok')
        url = transport.call_args.args[0]; kwargs = transport.call_args.kwargs
        self.assertNotIn('test-secret', url)
        self.assertEqual(kwargs['headers']['x-goog-api-key'], 'test-secret')
        self.assertEqual(kwargs['json']['generationConfig']['responseJsonSchema'], Answer.model_json_schema())
        self.assertEqual(kwargs['json']['generationConfig']['maxOutputTokens'], 12000)
        self.assertEqual(usage.call_args.args[0]['input_tokens'], 11)
        r.close.assert_called_once()

    def test_bad_structured_results_cannot_approve(self):
        for data in [payload('{"invalid":1}'), payload('{}', 'MAX_TOKENS'),
                     {'promptFeedback': {'blockReason': 'SAFETY'}}, payload('PRIVATE invalid JSON')]:
            with self.subTest(data=data):
                transport = Mock(return_value=response(data))
                with self.assertRaises(GeminiError) as error:
                    self.complete(self.client(transport))
                self.assertNotIn('PRIVATE', str(error.exception))
                self.assertEqual(transport.call_count, 1)

    def test_curriculum_and_semantic_verifier_through_gemini_adapter(self):
        from agents.curriculum_agent import CurriculumAgent
        from agents.verifier import VerificationAgent
        from tests.test_curriculum_validation_agents import curriculum, VerifierTests
        draft = curriculum()
        r = response(payload(draft.model_dump_json()))
        generated = CurriculumAgent(self.client(Mock(return_value=r))).build(
            subject='s', curriculum_id='x', chunks=[{'source': 'book', 'text': 'Exact quote.'}])
        self.assertEqual(generated, draft)
        review = {'reviews': [{'question_id': 'q1', 'supported': True, 'unambiguous': True,
                    'explanation_aligned': True, 'skill_aligned': True, 'reason': ''}]}
        for data, expected in [(payload(json.dumps(review)), 'approved'), (payload('{}'), 'error')]:
            with self.subTest(expected=expected):
                agent = VerificationAgent(self.client(Mock(return_value=response(data))))
                result = agent.verify([VerifierTests().q()], context='Exact quote.')
                self.assertEqual(result.decisions[0].status, expected)

    def test_provider_progress_uses_gemini_operations(self):
        from orchestration.contracts import StreamEvent
        from orchestration.progress import stream_execution
        client = self.client(Mock(return_value=response(payload('{"answer":"ok"}'))))
        def execute():
            self.complete(client)
            yield StreamEvent(type='status', stage='done')
        events = list(stream_execution(execute))
        updates = [e.progress for e in events if e.type == 'progress']
        self.assertEqual([e.operation for e in updates if e.status == 'started'],
                         ['gemini_complete', 'gemini_request'])
        self.assertTrue(all('test-secret' not in e.model_dump_json() for e in updates))

    def test_transient_retry_but_no_cross_provider_fallback(self):
        bad, good = response(status=429), response(payload('{"answer":"ok"}'))
        transport = Mock(side_effect=[bad, requests.Timeout('PRIVATE'), good])
        self.assertEqual(self.complete(self.client(transport)).answer, 'ok')
        self.assertEqual(transport.call_count, 3)
        self.assertTrue(all('generativelanguage.googleapis.com' in c.args[0] for c in transport.call_args_list))
        bad.close.assert_called_once(); good.close.assert_called_once()
        denied = Mock(return_value=response(status=401))
        with self.assertRaises(GeminiError):
            self.complete(self.client(denied))
        self.assertEqual(denied.call_count, 1)

    def test_real_stream_shape_excludes_thoughts_and_reports_usage(self):
        first = payload('Hello ', None)
        first['candidates'][0]['content']['parts'].insert(0, {'text': 'PRIVATE thoughts', 'thought': True})
        r = response(frames=[first, payload('world', usageMetadata={'candidatesTokenCount': 2})])
        transport = Mock(return_value=r); usage = Mock()
        self.assertEqual(list(self.client(transport, usage_observer=usage).stream_text(system='s', user='u')), ['Hello ', 'world'])
        self.assertIn('streamGenerateContent?alt=sse', transport.call_args.args[0])
        self.assertTrue(transport.call_args.kwargs['stream'])
        self.assertEqual(usage.call_count, 1); r.close.assert_called_once()

    def test_partial_blocked_and_empty_streams_fail_and_close(self):
        for frames in [[payload('partial', None)], [payload('', 'SAFETY')], [], [payload('x'*30001)]]:
            with self.subTest(size=len(frames)):
                r = response(frames=frames); transport = Mock(return_value=r)
                with self.assertRaises(GeminiError):
                    list(self.client(transport).stream_text(system='s', user='u'))
                self.assertEqual(transport.call_count, 1); r.close.assert_called_once()

    def test_closing_stream_closes_http_and_does_not_report_success(self):
        r = response(frames=[payload('partial', None), payload('end')]); usage = Mock()
        events = self.client(Mock(return_value=r), usage_observer=usage).stream_text(system='s', user='u')
        self.assertEqual(next(events), 'partial'); events.close()
        r.close.assert_called_once(); usage.assert_not_called()

    def test_timeout_and_output_limits(self):
        for timeout in [0, float('inf'), -1]:
            with self.assertRaises(ValueError):
                self.client(Mock(), timeout=timeout)
        for count in [True, 0, 65537]:
            with self.assertRaises(ValueError):
                list(self.client(Mock()).stream_text(system='s', user='u', max_tokens=count))


if __name__ == '__main__':
    main()
