"""Ownership-scoped chat and bounded execution records, separate from grading."""
from datetime import datetime, timezone
import json
import math
import re
import uuid

from database.connection import get_connection, init_db

MAX_METADATA = 16_384
MAX_MESSAGE = 32_768
_SECRET = re.compile(r'(api.?key|authorization|password|access.?token|secret|credential|token)', re.I)
_TERMINAL = {'succeeded', 'failed', 'rejected'}


def _now():
    return datetime.now(timezone.utc).isoformat()


def _text(value, label, maximum=256):
    if not isinstance(value, str) or not value.strip() or len(value) > maximum:
        raise ValueError(f'{label} must be nonempty text within {maximum} characters')
    return value.strip()


def _student_id(value):
    if type(value) is not int or value < 1:
        raise ValueError('student_id must be a positive integer')


def _page(limit, offset=0):
    if type(limit) is not int or not 1 <= limit <= 500 or type(offset) is not int or offset < 0:
        raise ValueError('limit must be 1..500 and offset nonnegative integers')


def _metadata(value):
    if value is None:
        value = {}
    if not isinstance(value, dict):
        raise ValueError('metadata must be a JSON object')

    def clean(obj, depth=0):
        if depth > 20:
            raise ValueError('metadata exceeds maximum nesting')
        if isinstance(obj, dict):
            if any(not isinstance(k, str) for k in obj):
                raise ValueError('metadata keys must be strings')
            return {k: '[REDACTED]' if _SECRET.search(k) else clean(v, depth+1) for k, v in obj.items()}
        if isinstance(obj, (list, tuple)):
            return [clean(v, depth+1) for v in obj]
        if obj is None or type(obj) in (str, int, bool) or (type(obj) is float and math.isfinite(obj)):
            return obj
        raise ValueError('metadata must contain finite JSON values')

    encoded = json.dumps(clean(value), ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    if len(encoded.encode('utf-8')) > MAX_METADATA:
        raise ValueError('metadata exceeds 16 KiB')
    return encoded


def _row(row):
    if row is None:
        return None
    result = dict(row)
    if 'metadata' in result:
        result['metadata'] = json.loads(result['metadata'])
    return result


def _code(value):
    if value is not None and (not isinstance(value, str) or not re.fullmatch('[A-Z][A-Z0-9_]{0,63}', value)):
        raise ValueError('error_code must be a symbolic uppercase code, not an exception message')


class HistoryRepository:
    def __init__(self, path):
        self.path = path
        init_db(path)

    def create_conversation(self, student_id, title, *, orchestration_session_id=None):
        _student_id(student_id)
        title = _text(title, 'title')
        cid, now = str(uuid.uuid4()), _now()
        with get_connection(self.path) as connection:
            if orchestration_session_id is not None:
                session = connection.execute('SELECT student_id FROM orchestration_sessions WHERE id=?', (orchestration_session_id,)).fetchone()
                if session is None or session[0] != student_id:
                    raise ValueError('session owner mismatch')
            connection.execute('INSERT INTO conversations(conversation_id,student_id,orchestration_session_id,title,created_at,updated_at) VALUES(?,?,?,?,?,?)',
                               (cid, student_id, orchestration_session_id, title, now, now))
        return cid

    def get_conversation(self, student_id, conversation_id):
        _student_id(student_id)
        with get_connection(self.path) as connection:
            return _row(connection.execute('SELECT * FROM conversations WHERE student_id=? AND conversation_id=?', (student_id, conversation_id)).fetchone())

    def list_conversations(self, student_id, *, limit=100, offset=0):
        _student_id(student_id)
        _page(limit, offset)
        with get_connection(self.path) as connection:
            return [_row(row) for row in connection.execute('SELECT * FROM conversations WHERE student_id=? ORDER BY updated_at DESC,conversation_id LIMIT ? OFFSET ?', (student_id, limit, offset))]

    def add_message(self, student_id, conversation_id, role, content, *, client_message_id=None):
        _student_id(student_id)
        if role not in ('user', 'assistant', 'system', 'tool'):
            raise ValueError('invalid message role')
        _text(content, 'content', MAX_MESSAGE)  # Preserve original content rather than trimming code.
        if client_message_id is not None:
            client_message_id = _text(client_message_id, 'client_message_id', 128)
        mid, now = str(uuid.uuid4()), _now()
        with get_connection(self.path) as connection:
            connection.execute('BEGIN IMMEDIATE')
            conversation = connection.execute('SELECT 1 FROM conversations WHERE student_id=? AND conversation_id=?', (student_id, conversation_id)).fetchone()
            if conversation is None:
                raise ValueError('conversation not found')
            if client_message_id is not None:
                old = connection.execute('SELECT * FROM messages WHERE conversation_id=? AND client_message_id=?', (conversation_id, client_message_id)).fetchone()
                if old:
                    if old['role'] != role or old['content'] != content:
                        raise ValueError('client message ID conflict')
                    return _row(old)
            sequence = connection.execute('SELECT COALESCE(MAX(sequence),0)+1 FROM messages WHERE conversation_id=?', (conversation_id,)).fetchone()[0]
            connection.execute('INSERT INTO messages(message_id,conversation_id,sequence,role,content,client_message_id,created_at) VALUES(?,?,?,?,?,?,?)',
                               (mid, conversation_id, sequence, role, content, client_message_id, now))
            connection.execute('UPDATE conversations SET updated_at=? WHERE conversation_id=?', (now, conversation_id))
            return _row(connection.execute('SELECT * FROM messages WHERE message_id=?', (mid,)).fetchone())

    def list_messages(self, student_id, conversation_id, *, limit=100, after_sequence=0, before_sequence=None):
        _student_id(student_id)
        _page(limit)
        if type(after_sequence) is not int or after_sequence < 0 or (before_sequence is not None and (type(before_sequence) is not int or before_sequence < 1)):
            raise ValueError('invalid message sequence cursor')
        with get_connection(self.path) as connection:
            if not connection.execute('SELECT 1 FROM conversations WHERE student_id=? AND conversation_id=?', (student_id, conversation_id)).fetchone():
                return []
            query = 'SELECT * FROM messages WHERE conversation_id=? AND sequence>?'
            values = [conversation_id, after_sequence]
            if before_sequence is not None:
                query += ' AND sequence<?'
                values.append(before_sequence)
            return [_row(row) for row in connection.execute(query+' ORDER BY sequence LIMIT ?', [*values, limit])]

    def start_run(self, *, component, operation, session_id=None, batch_id=None, parent_run_id=None,
                  model=None, conversation_id=None, message_id=None, metadata=None):
        component, operation = _text(component, 'component'), _text(operation, 'operation')
        if model is not None:
            model = _text(model, 'model')
        meta = _metadata(metadata)
        rid, now = str(uuid.uuid4()), _now()
        with get_connection(self.path) as connection:
            connection.execute('BEGIN IMMEDIATE')
            if parent_run_id is not None:
                parent = connection.execute('SELECT session_id,status,conversation_id FROM agent_runs WHERE run_id=?', (parent_run_id,)).fetchone()
                if parent is None or parent['status'] != 'running':
                    raise ValueError('parent run must exist and be running')
                if session_id is None:
                    session_id = parent['session_id']
                if parent['session_id'] != session_id:
                    raise ValueError('parent session mismatch')
                if conversation_id is None:
                    conversation_id = parent['conversation_id']
                if parent['conversation_id'] is not None and parent['conversation_id'] != conversation_id:
                    raise ValueError('parent conversation mismatch')
            conversation = None
            if conversation_id is not None:
                conversation = connection.execute('SELECT * FROM conversations WHERE conversation_id=?', (conversation_id,)).fetchone()
                if conversation is None:
                    raise ValueError('conversation not found')
                linked = conversation['orchestration_session_id']
                if session_id is None:
                    session_id = linked
                if linked is not None and linked != session_id:
                    raise ValueError('conversation session mismatch')
            if session_id is not None:
                session = connection.execute('SELECT student_id FROM orchestration_sessions WHERE id=?', (session_id,)).fetchone()
                if session is None:
                    raise ValueError('session not found')
                if conversation is not None and session[0] != conversation['student_id']:
                    raise ValueError('conversation owner mismatch')
            if message_id is not None:
                message = connection.execute('SELECT conversation_id FROM messages WHERE message_id=?', (message_id,)).fetchone()
                if message is None or message[0] != conversation_id:
                    raise ValueError('message conversation mismatch')
            connection.execute('''INSERT INTO agent_runs(run_id,session_id,parent_run_id,conversation_id,message_id,
                batch_id,component,operation,model,status,metadata,started_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?)''',
                (rid, session_id, parent_run_id, conversation_id, message_id, batch_id, component, operation, model, 'running', meta, now))
        return rid

    def finish_run(self, run_id, *, status='succeeded', error_code=None, metadata=None, input_tokens=None, output_tokens=None, cost=None):
        for value in (input_tokens, output_tokens):
            if value is not None and (type(value) is not int or value < 0):
                raise ValueError('token counts must be nonnegative integers')
        if cost is not None and (type(cost) not in (int, float) or not math.isfinite(cost) or cost < 0):
            raise ValueError('cost must be finite and nonnegative')
        return self._finish('agent_runs', 'run_id', run_id, status, error_code, metadata,
                            {'input_tokens': input_tokens, 'output_tokens': output_tokens, 'cost': cost})

    def _finish(self, table, key, identifier, status, error_code, metadata, measurements=None):
        if not isinstance(status, str) or status not in _TERMINAL:
            raise ValueError('invalid terminal status')
        _code(error_code)
        encoded = _metadata(metadata) if metadata is not None else None
        with get_connection(self.path) as connection:
            connection.execute('BEGIN IMMEDIATE')
            row = connection.execute(f'SELECT * FROM {table} WHERE {key}=?', (identifier,)).fetchone()
            if row is None:
                raise KeyError(identifier)
            changes = {'status': status, 'error_code': error_code if error_code is not None else row['error_code'], 'metadata': encoded or row['metadata']}
            for field, value in (measurements or {}).items():
                changes[field] = row[field] if value is None else value
            if table == 'agent_runs' and metadata is not None and 'provider_attempts' in metadata:
                attempts = metadata['provider_attempts']
                if type(attempts) is not int or not 1 <= attempts <= 6:
                    raise ValueError('provider_attempts must be an integer in 1..6')
                changes['attempts'] = attempts
            if row['status'] != 'running':
                if any(row[field] != value for field, value in changes.items()):
                    raise ValueError('terminal state conflict')
                return _row(row)
            if table == 'agent_runs':
                active_child = connection.execute("SELECT 1 FROM agent_runs WHERE parent_run_id=? AND status='running' UNION ALL SELECT 1 FROM tool_calls WHERE agent_run_id=? AND status='running' LIMIT 1", (identifier, identifier)).fetchone()
                if active_child:
                    raise ValueError('finish child runs and tool calls before their parent')
            started = datetime.fromisoformat(row['started_at'].replace('Z', '+00:00'))
            if started.tzinfo is None:
                started = started.replace(tzinfo=timezone.utc)
            changes['finished_at'] = _now()
            changes['duration_ms'] = max(0, int((datetime.now(timezone.utc)-started).total_seconds()*1000))
            columns = ','.join(f'{field}=?' for field in changes)
            connection.execute(f'UPDATE {table} SET {columns} WHERE {key}=? AND status=\'running\'', [*changes.values(), identifier])
            return _row(connection.execute(f'SELECT * FROM {table} WHERE {key}=?', (identifier,)).fetchone())

    def get_run(self, run_id):
        with get_connection(self.path) as connection:
            return _row(connection.execute('SELECT * FROM agent_runs WHERE run_id=?', (run_id,)).fetchone())

    def list_runs(self, *, session_id=None, parent_run_id=None, limit=100):
        _page(limit)
        query, values = 'SELECT * FROM agent_runs WHERE 1=1', []
        for field, value in [('session_id', session_id), ('parent_run_id', parent_run_id)]:
            if value is not None:
                query += f' AND {field}=?'
                values.append(value)
        with get_connection(self.path) as connection:
            return [_row(row) for row in connection.execute(query+' ORDER BY started_at,run_id LIMIT ?', [*values, limit])]

    def start_tool_call(self, run_id, name, *, metadata=None):
        name, meta = _text(name, 'tool name'), _metadata(metadata)
        call = str(uuid.uuid4())
        with get_connection(self.path) as connection:
            connection.execute('BEGIN IMMEDIATE')
            parent = connection.execute('SELECT status FROM agent_runs WHERE run_id=?', (run_id,)).fetchone()
            if parent is None or parent[0] != 'running':
                raise ValueError('tool call requires a running agent run')
            connection.execute('INSERT INTO tool_calls(call_id,agent_run_id,name,status,metadata,started_at) VALUES(?,?,?,?,?,?)',
                               (call, run_id, name, 'running', meta, _now()))
        return call

    def finish_tool_call(self, call_id, *, status='succeeded', error_code=None, metadata=None):
        return self._finish('tool_calls', 'call_id', call_id, status, error_code, metadata)

    def list_tool_calls(self, run_id):
        with get_connection(self.path) as connection:
            return [_row(row) for row in connection.execute('SELECT * FROM tool_calls WHERE agent_run_id=? ORDER BY started_at,call_id', (run_id,))]
