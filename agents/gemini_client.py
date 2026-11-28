"""Gemini REST adapter for validated structured output and real text streaming."""
import json
import math
import os
import re
import time

import requests


class GeminiError(RuntimeError):
    """Sanitized error: never includes remote payloads or credentials."""


class GeminiClient:
    def __init__(self, *, api_key=None, model=None, timeout=None, transport=None,
                 retries=2, sleep=time.sleep, usage_observer=None):
        self.api_key = (os.getenv('GEMINI_API_KEY') or '') if api_key is None else api_key
        self.model = (os.getenv('GEMINI_MODEL') or 'gemini-3.1-flash-lite') if model is None else model
        self.timeout = float(os.getenv('GEMINI_TIMEOUT', '45') if timeout is None else timeout)
        if not math.isfinite(self.timeout) or self.timeout <= 0 or type(retries) is not int or not 0 <= retries <= 5:
            raise ValueError('Invalid Gemini timeout or retry count')
        self.reasoning = None  # Gemini uses its model defaults, not OpenRouter reasoning settings.
        self.transport = transport if transport is not None else requests.post
        self.retries = retries
        self.sleep = sleep
        self.usage_observer = usage_observer

    def _body(self, system, user, max_tokens):
        if not self.api_key.strip() or not re.fullmatch(r'[A-Za-z0-9_.-]+', self.model):
            raise GeminiError('Gemini model and API key must be configured')
        if max_tokens is not None and (type(max_tokens) is not int or not 1 <= max_tokens <= 65536):
            raise ValueError('max_tokens must be an integer in 1..65536')
        body = {'systemInstruction': {'parts': [{'text': system}]},
                'contents': [{'role': 'user', 'parts': [{'text': user}]}],
                'generationConfig': {'candidateCount': 1}}
        if max_tokens is not None:
            body['generationConfig']['maxOutputTokens'] = max_tokens
        return body

    def _post(self, body, *, stream=False):
        method = 'streamGenerateContent?alt=sse' if stream else 'generateContent'
        return self.transport(f'https://generativelanguage.googleapis.com/v1beta/models/{self.model}:{method}',
            headers={'x-goog-api-key': self.api_key.strip(), 'Content-Type': 'application/json'},
            json=body, timeout=self.timeout, stream=stream)

    @staticmethod
    def _parts(payload, *, streaming=False):
        if payload.get('error') or payload.get('promptFeedback', {}).get('blockReason'):
            raise ValueError('Blocked or failed response')
        candidates = payload.get('candidates', [])
        if not candidates and streaming and payload.get('usageMetadata'):
            return '', None
        if len(candidates) != 1:
            raise ValueError('Expected one candidate')
        candidate = candidates[0]
        finish = candidate.get('finishReason')
        if (finish is not None and finish != 'STOP') or (not streaming and finish != 'STOP'):
            raise ValueError('Incomplete or blocked response')
        text = ''
        for part in candidate.get('content', {}).get('parts', []):
            if part.get('thought'):
                continue
            if 'text' in part:
                if not isinstance(part['text'], str):
                    raise ValueError('Invalid text')
                text += part['text']
            else:
                raise ValueError('Unexpected non-text output')
        return text, finish

    def _usage(self, usage, attempts):
        if self.usage_observer is not None:
            try:
                self.usage_observer({'input_tokens': usage.get('promptTokenCount'),
                    'output_tokens': usage.get('candidatesTokenCount'), 'cost': None,
                    'request_attempts': attempts})
            except Exception:
                pass

    def complete(self, *, system, user, schema, max_tokens=None):
        from orchestration.progress import progress_step
        body = self._body(system, user, max_tokens)
        body['generationConfig'].update(responseMimeType='application/json',
                                        responseJsonSchema=schema.model_json_schema())
        with progress_step('provider', 'gemini_complete'):
            for attempt in range(self.retries + 1):
                response = None
                try:
                    with progress_step('provider', 'gemini_request', attempt=attempt + 1) as step:
                        response = self._post(body)
                        if response.status_code >= 400:
                            step['status'] = 'failed'
                    if response.status_code in {408, 429, 500, 502, 503, 504} and attempt < self.retries:
                        self.sleep(min(.25 * 2 ** attempt, 1))
                        continue
                    response.raise_for_status()
                    payload = response.json()
                    text, _ = self._parts(payload)
                    result = schema.model_validate_json(text)
                    self._usage(payload.get('usageMetadata') or {}, attempt + 1)
                    return result
                except (requests.Timeout, requests.ConnectionError):
                    if attempt < self.retries:
                        self.sleep(min(.25 * 2 ** attempt, 1))
                        continue
                    raise GeminiError('Gemini connection failed') from None
                except Exception:
                    raise GeminiError('Gemini request or structured response failed') from None
                finally:
                    if response is not None:
                        response.close()

    def stream_text(self, *, system, user, max_tokens=8192):
        """Reject partial/blocked streams; close HTTP response on cancellation."""
        from orchestration.progress import progress_step
        body = self._body(system, user, max_tokens)
        response = None
        stopped, characters, usage = False, 0, {}
        with progress_step('provider', 'gemini_stream'):
            try:
                response = self._post(body, stream=True)
                response.raise_for_status()
                response.encoding = 'utf-8'
                for line in response.iter_lines(decode_unicode=True):
                    if isinstance(line, bytes):
                        line = line.decode('utf-8')
                    if not line or not line.startswith('data:'):
                        continue
                    payload = json.loads(line[5:].strip())
                    text, finish = self._parts(payload, streaming=True)
                    if isinstance(payload.get('usageMetadata'), dict):
                        usage = payload['usageMetadata']
                    if text:
                        if stopped:
                            raise ValueError('Content after stop')
                        characters += len(text)
                        if characters > 30000:
                            raise ValueError('Stream exceeds content bound')
                        yield text
                    stopped = stopped or finish == 'STOP'
                if not stopped or not characters:
                    raise ValueError('Empty or truncated stream')
                self._usage(usage, 1)
            except Exception:
                raise GeminiError('Gemini streaming response failed') from None
            finally:
                if response is not None:
                    response.close()
