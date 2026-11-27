"""Injectable OpenRouter structured-output client with bounded transient retries."""
import math
import os
import time

from dotenv import load_dotenv
from pydantic import BaseModel
import requests

load_dotenv()


class OpenRouterError(RuntimeError):
    """Sanitized provider/configuration failure; contains no remote payloads."""


def _strict_schema(schema):
    """OpenAI-compatible strict schema: all object fields required, extras forbidden."""
    if isinstance(schema, dict):
        schema = {k: _strict_schema(v) for k, v in schema.items() if k != 'default'}
        if schema.get('type') == 'object':
            schema['additionalProperties'] = False
            schema['required'] = list(schema.get('properties', {}))
    elif isinstance(schema, list):
        schema = [_strict_schema(v) for v in schema]
    return schema


class OpenRouterClient:
    def __init__(self, model=None, api_key=None, timeout=None, reasoning=None,
                 transport=None, retries=2, sleep=time.sleep, base_url=None, usage_observer=None):
        self.usage_observer = usage_observer
        self.model = os.getenv('OPENROUTER_MODEL') if model is None else model
        self.api_key = os.getenv('OPENROUTER_API_KEY') if api_key is None else api_key
        self.timeout = float(os.getenv('OPENROUTER_TIMEOUT', '45') if timeout is None else timeout)
        if not math.isfinite(self.timeout) or self.timeout <= 0 or type(retries) is not int or not 0 <= retries <= 5:
            raise ValueError('timeout must be positive and finite; retries must be an integer in 0..5')
        self.reasoning = os.getenv('OPENROUTER_REASONING_EFFORT') if reasoning is None else reasoning
        self.transport = transport if transport is not None else requests.post
        self.retries = retries
        self.sleep = sleep
        self.base_url = (base_url or os.getenv('OPENROUTER_BASE_URL', 'https://openrouter.ai/api/v1')).rstrip('/')

    def complete(self, *, system: str, user: str, schema: type[BaseModel], max_tokens=None):
        from orchestration.progress import progress_step
        with progress_step('provider','openrouter_complete'):
            return self._complete(system=system,user=user,schema=schema,max_tokens=max_tokens)

    def _complete(self, *, system, user, schema, max_tokens=None):
        from orchestration.progress import progress_step
        if not self.model or not self.api_key or not self.model.strip() or not self.api_key.strip():
            raise OpenRouterError('OpenRouter model and API key must be configured')
        body = {
            'model': self.model,
            'messages': [{'role': 'system', 'content': system}, {'role': 'user', 'content': user}],
            'response_format': {'type': 'json_schema', 'json_schema': {
                'name': schema.__name__.lower(), 'strict': True,
                'schema': _strict_schema(schema.model_json_schema())}},
            'provider': {'require_parameters': True},
        }
        if self.reasoning:
            body['reasoning'] = {'effort': self.reasoning}
        if max_tokens is not None:
            if type(max_tokens) is not int or not 1<=max_tokens<=65536:
                raise ValueError('max_tokens must be an integer in 1..65536')
            body['max_tokens']=max_tokens
        transient = {408, 429, 500, 502, 503, 504}
        for attempt in range(self.retries + 1):
            try:
                with progress_step('provider','openrouter_request',attempt=attempt+1) as step:
                    response = self.transport(
                        self.base_url + '/chat/completions',
                        headers={'Authorization': f'Bearer {self.api_key}', 'Content-Type': 'application/json'},
                        json=body, timeout=self.timeout)
                    if type(response.status_code) is int and response.status_code>=400:
                        step['status']='failed'
            except (requests.Timeout, requests.ConnectionError):
                if attempt < self.retries:
                    self.sleep(min(0.25 * 2 ** attempt, 1))
                    continue
                raise OpenRouterError('OpenRouter connection failed') from None
            except Exception:
                raise OpenRouterError('OpenRouter transport failed') from None
            if response.status_code in transient and attempt < self.retries:
                self.sleep(min(0.25 * 2 ** attempt, 1))
                continue
            try:
                response.raise_for_status()
                payload = response.json()
                if payload.get('error'):
                    raise ValueError('provider error')
                choice = payload['choices'][0]
                message = choice['message']
                if choice.get('finish_reason') != 'stop' or message.get('refusal'):
                    raise ValueError('incomplete or refused response')
                content = message['content']
                if not isinstance(content, str) or not content.strip():
                    raise ValueError('empty response')
                result = schema.model_validate_json(content)
                if self.usage_observer is not None:
                    try:
                        usage = payload.get('usage')
                        usage = usage if isinstance(usage, dict) else {}
                        self.usage_observer({'input_tokens': usage.get('prompt_tokens'),
                            'output_tokens': usage.get('completion_tokens'), 'cost': usage.get('cost'),
                            'request_attempts': attempt+1})
                    except Exception:
                        pass
                return result
            except Exception:
                raise OpenRouterError('OpenRouter request or structured response failed') from None
        raise OpenRouterError('OpenRouter request failed')

    def stream_text(self, *, system: str, user: str, max_tokens=8192):
        """Yield actual content deltas and report provider progress when observed."""
        from orchestration.progress import progress_step
        with progress_step('provider','openrouter_stream'):
            yield from self._stream_text(system=system,user=user,max_tokens=max_tokens)

    def _stream_text(self, *, system, user, max_tokens=8192):
        """Yield actual content deltas from OpenRouter SSE, never reasoning deltas.

        A partial stream is not retried or accepted as a completed response.
        Closing the iterator closes the HTTP response.
        """
        import json
        if type(max_tokens) is not int or not 1<=max_tokens<=65536:
            raise ValueError('max_tokens must be an integer in 1..65536')
        if not self.model or not self.api_key:
            raise OpenRouterError('OpenRouter model and API key must be configured')
        body = {'model': self.model, 'messages': [{'role':'system','content':system},
                {'role':'user','content':user}], 'stream':True, 'stream_options':{'include_usage':True},
                'max_tokens':max_tokens}
        if self.reasoning:
            body['reasoning'] = {'effort':self.reasoning}
        response = None
        stopped, done, usage, characters = False, False, {}, 0
        try:
            response = self.transport(self.base_url+'/chat/completions',
                headers={'Authorization':f'Bearer {self.api_key}','Content-Type':'application/json'},
                json=body, timeout=self.timeout, stream=True)
            response.raise_for_status()
            response.encoding = 'utf-8'
            for line in response.iter_lines(decode_unicode=True):
                if isinstance(line, bytes):
                    line = line.decode('utf-8')
                if not line or line.startswith(':'):
                    continue
                if not line.startswith('data:'):
                    continue
                data = line[5:].strip()
                if data == '[DONE]':
                    done = True
                    break
                payload = json.loads(data)
                if payload.get('error'):
                    raise ValueError('stream error')
                if isinstance(payload.get('usage'), dict):
                    usage = payload['usage']
                for choice in payload.get('choices', []):
                    reason = choice.get('finish_reason')
                    if reason is not None:
                        if reason != 'stop':
                            raise ValueError('incomplete stream')
                    delta = choice.get('delta') or {}
                    if delta.get('refusal'):
                        raise ValueError('refused stream')
                    text = delta.get('content')
                    if text:
                        if not isinstance(text, str) or stopped:
                            raise ValueError('invalid content delta')
                        characters += len(text)
                        if characters > 30000:
                            raise ValueError('stream exceeds content bound')
                        yield text
                    if reason == 'stop':
                        stopped = True
            if not done or not stopped or not characters:
                raise ValueError('truncated stream')
            if self.usage_observer is not None:
                try:
                    self.usage_observer({'input_tokens':usage.get('prompt_tokens'),
                        'output_tokens':usage.get('completion_tokens'),'cost':usage.get('cost'),'request_attempts':1})
                except Exception:
                    pass
        except Exception:
            raise OpenRouterError('OpenRouter streaming response failed') from None
        finally:
            if response is not None:
                response.close()
