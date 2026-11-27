"""SSE wire behavior; no network or credentials required."""
import json
import unittest
from unittest.mock import Mock
from agents.openrouter_client import OpenRouterClient, OpenRouterError


def event(content=None,finish=None,**extra):
    return 'data: '+json.dumps({'choices':[{'delta': {'content':content} if content else {},'finish_reason':finish}],**extra})


class StreamingTests(unittest.TestCase):
    def client(self, lines):
        response=Mock();response.iter_lines.return_value=iter(lines)
        transport=Mock(return_value=response)
        usage=Mock()
        return OpenRouterClient(model='model',api_key='test-secret',transport=transport,usage_observer=usage),response,transport,usage

    def test_real_delta_order_and_usage(self):
        client,response,transport,usage=self.client([':keepalive',event('## Hello'),event(' world'),event(finish='stop',usage={'prompt_tokens':12,'completion_tokens':3,'cost':0.01}),'data: [DONE]'])
        stream=client.stream_text(system='safe',user='question',max_tokens=1234)
        self.assertEqual(next(stream),'## Hello')
        self.assertEqual(next(stream),' world')
        self.assertEqual(list(stream),[])
        self.assertTrue(transport.call_args.kwargs['stream'])
        self.assertEqual(transport.call_args.kwargs['json']['max_tokens'],1234)
        self.assertEqual(usage.call_args.args[0]['input_tokens'],12)
        response.close.assert_called_once()

    def test_final_content_with_stop_and_unicode(self):
        client,response,_,_=self.client([event('مرحبا',finish='stop'),'data: [DONE]'])
        self.assertEqual(list(client.stream_text(system='safe',user='q')),['مرحبا'])
        self.assertEqual(response.encoding,'utf-8')

    def test_truncated_refused_and_bad_json_fail(self):
        for lines in [[event('partial')],[event('partial'),event(finish='length'),'data: [DONE]'],['data: bad-json'],['data: [DONE]']]:
            client,response,_,_=self.client(lines)
            with self.assertRaises(OpenRouterError):list(client.stream_text(system='safe',user='question'))
            response.close.assert_called_once()

    def test_reasoning_not_exposed(self):
        lines=['data: '+json.dumps({'choices':[{'delta':{'reasoning':'private chain'},'finish_reason':None}]}),event('Answer'),event(finish='stop'),'data: [DONE]']
        client,_,_,_=self.client(lines)
        self.assertEqual(list(client.stream_text(system='safe',user='q')),['Answer'])

    def test_close_stream_closes_connection_no_retry(self):
        client,response,transport,_=self.client([event('first'),event('second'),event(finish='stop'),'data: [DONE]'])
        stream=client.stream_text(system='safe',user='q');next(stream);stream.close()
        response.close.assert_called_once();self.assertEqual(transport.call_count,1)


if __name__=='__main__':unittest.main()
