"""Student-scoped context snapshots, fenced turns and durable compaction jobs."""
import json
import re
import time
from uuid import uuid4

from .connection import get_connection, init_db

SLOTS = {'language':'preference', 'explanation_style':'preference', 'example_style':'preference',
         'learning_goal':'goal', 'misconception':'misconception', 'open_question':'open_question'}


class ContextError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def _owner(connection, student, cid):
    if type(student) is not int or student < 1:
        raise ContextError('NOT_FOUND', 'Conversation not found')
    row = connection.execute('SELECT * FROM conversations WHERE conversation_id=? AND student_id=?', (cid,student)).fetchone()
    if row is None:
        raise ContextError('NOT_FOUND', 'Conversation not found')
    return row


def _memory(connection, cid):
    connection.execute('INSERT OR IGNORE INTO conversation_memory(conversation_id) VALUES(?)',(cid,))
    return connection.execute('SELECT * FROM conversation_memory WHERE conversation_id=?',(cid,)).fetchone()


def enqueue_memory_job(connection, cid, target):
    """Called in the SAME transaction as a completed transcript exchange."""
    memory = _memory(connection,cid)
    if target <= memory['through_sequence']:
        return
    if connection.execute('SELECT 1 FROM conversation_memory_jobs WHERE conversation_id=? AND target_sequence=?',(cid,target)).fetchone():
        return
    pending=connection.execute("SELECT job_id FROM conversation_memory_jobs WHERE conversation_id=? AND state='pending' AND started_at IS NULL ORDER BY target_sequence DESC LIMIT 1",(cid,)).fetchone()
    if pending:
        connection.execute('UPDATE conversation_memory_jobs SET target_sequence=?,updated_at=CURRENT_TIMESTAMP WHERE job_id=?',(target,pending[0]))
    else:
        connection.execute("INSERT INTO conversation_memory_jobs(job_id,conversation_id,target_sequence,state) VALUES(?,?,?,'pending')",(str(uuid4()),cid,target))


def complete_rows(connection, cid, *, after=0, through=2**63-1, limit=100, descending=False):
    # Old pre-migration chat user rows without a completed assistant are excluded.
    order='DESC' if descending else 'ASC'
    query=f'''SELECT m.* FROM messages m WHERE m.conversation_id=? AND m.sequence>? AND m.sequence<=?
        AND m.role IN ('user','assistant') AND m.turn_state='complete'
        AND (m.role!='user' OR m.client_message_id IS NULL OR m.client_message_id NOT LIKE 'chat:%:u'
             OR EXISTS(SELECT 1 FROM messages a WHERE a.conversation_id=m.conversation_id
                 AND a.client_message_id=substr(m.client_message_id,1,length(m.client_message_id)-2)||':a'
                 AND a.turn_state='complete'))
        ORDER BY m.sequence {order} LIMIT ?'''
    return [dict(row) for row in connection.execute(query,(cid,after,through,limit))]


def turns(rows):
    result=[];current=[]
    for row in rows:
        if row['client_message_id']=='welcome':
            continue
        if row['role']=='user':
            if current:result.append(current)
            current=[row]
        elif current:
            current.append(row);result.append(current);current=[]
        else:
            result.append([row])
    if current:result.append(current)
    return result


def query_terms(text):
    stop={'the','and','that','this','what','when','where','which','with','from','have','about','please','explain',
          'was','were','our','earlier','again','does','did','you','your','can','could','would','for','are','not',
          'في','من','على','هذا','هذه','ماذا','كيف','الذي','التي','اشرح'}
    values={word.casefold() for word in re.findall(r'[^\W\d]\w{2,}',text,flags=re.UNICODE)}-stop
    return sorted(values,key=lambda word:(-len(word),word))[:8]


class ContextRepository:
    def __init__(self, path, *, clock=time.time, turn_seconds=300, job_seconds=300):
        if (type(turn_seconds) not in (int,float) or type(job_seconds) not in (int,float)
                or not 1 <= turn_seconds <= 3600 or not 1 <= job_seconds <= 3600):
            raise ValueError('Lease seconds must be in 1..3600')
        self.path=path;self.clock=clock;self.turn_seconds=turn_seconds;self.job_seconds=job_seconds
        init_db(path)

    def begin_turn(self, student, cid, key, content):
        if not isinstance(key,str) or not key or len(key)>120 or not isinstance(content,str) or not content.strip() or len(content)>8000:
            raise ContextError('INVALID_MESSAGE','Invalid turn content or request key')
        now=self.clock()
        with get_connection(self.path) as conn:
            conn.execute('BEGIN IMMEDIATE');_owner(conn,student,cid)
            memory=_memory(conn,cid)
            old=conn.execute('SELECT * FROM messages WHERE conversation_id=? AND client_message_id=?',(cid,key+':u')).fetchone()
            if old:
                if old['content']!=content:
                    raise ContextError('REQUEST_CONFLICT','Request ID already has different content')
                cached=conn.execute("SELECT content FROM messages WHERE conversation_id=? AND client_message_id=? AND turn_state='complete'",(cid,key+':a')).fetchone()
                if cached:return {'cached':cached[0],'token':None}
                raise ContextError('INCOMPLETE_TURN','This turn is running or interrupted; retry intentionally with a new request ID')
            if memory['active_turn_token'] and memory['turn_lease_until']>now:
                raise ContextError('TURN_IN_PROGRESS','Another answer is running in this conversation')
            if memory['active_request_key']:
                conn.execute("UPDATE messages SET turn_state='interrupted' WHERE conversation_id=? AND client_message_id=? AND turn_state='pending'",(cid,memory['active_request_key']+':u'))
            token=str(uuid4())
            conn.execute('UPDATE conversation_memory SET active_turn_token=?,active_request_key=?,turn_lease_until=? WHERE conversation_id=?',
                         (token,key,now+self.turn_seconds,cid))
            sequence=conn.execute('SELECT COALESCE(MAX(sequence),0)+1 FROM messages WHERE conversation_id=?',(cid,)).fetchone()[0]
            conn.execute("INSERT INTO messages(message_id,conversation_id,sequence,role,content,client_message_id,turn_state) VALUES(?,?,?,'user',?,?,'pending')",
                         (str(uuid4()),cid,sequence,content,key+':u'))
            return {'token':token,'cached':None,'sequence':sequence}

    def renew_turn(self, student, cid, token):
        with get_connection(self.path) as conn:
            _owner(conn,student,cid)
            result=conn.execute('UPDATE conversation_memory SET turn_lease_until=? WHERE conversation_id=? AND active_turn_token=? AND turn_lease_until>?',
                                (self.clock()+self.turn_seconds,cid,token,self.clock()))
            if result.rowcount!=1:raise ContextError('TURN_EXPIRED','Turn lease expired; partial answer is not completed')

    def complete_turn(self, student, cid, key, token, content, *, session_version=None):
        if not isinstance(content,str) or not content.strip() or len(content)>32768:
            raise ContextError('INVALID_ANSWER','Answer is empty or exceeds storage bounds')
        with get_connection(self.path) as conn:
            conn.execute('BEGIN IMMEDIATE');conversation=_owner(conn,student,cid)
            memory=_memory(conn,cid)
            if memory['active_turn_token']!=token or memory['active_request_key']!=key or memory['turn_lease_until']<=self.clock():
                raise ContextError('TURN_EXPIRED','Turn lease expired; partial answer is not completed')
            if session_version is not None:
                row=conn.execute('SELECT version FROM orchestration_sessions WHERE id=?',(conversation['orchestration_session_id'],)).fetchone()
                if row is None or row[0]!=session_version:
                    raise ContextError('SESSION_CHANGED','Learning state changed during the answer; retry with current state')
            user=conn.execute('SELECT message_id FROM messages WHERE conversation_id=? AND client_message_id=?',(cid,key+':u')).fetchone()
            sequence=conn.execute('SELECT COALESCE(MAX(sequence),0)+1 FROM messages WHERE conversation_id=?',(cid,)).fetchone()[0]
            conn.execute("INSERT INTO messages(message_id,conversation_id,sequence,role,content,client_message_id,turn_state,reply_to_id) VALUES(?,?,?,'assistant',?,?,'complete',?)",
                         (str(uuid4()),cid,sequence,content,key+':a',user[0]))
            conn.execute("UPDATE messages SET turn_state='complete' WHERE message_id=?",(user[0],))
            conn.execute('UPDATE conversation_memory SET active_turn_token=NULL,active_request_key=NULL,turn_lease_until=NULL WHERE conversation_id=?',(cid,))
            conn.execute('UPDATE conversations SET updated_at=CURRENT_TIMESTAMP WHERE conversation_id=?',(cid,))
            enqueue_memory_job(conn,cid,sequence)

    def abort_turn(self, student, cid, token):
        with get_connection(self.path) as conn:
            conn.execute('BEGIN IMMEDIATE');_owner(conn,student,cid)
            memory=_memory(conn,cid)
            if memory['active_turn_token']!=token:return
            conn.execute("UPDATE messages SET turn_state='interrupted' WHERE conversation_id=? AND client_message_id=? AND turn_state='pending'",(cid,memory['active_request_key']+':u'))
            conn.execute('UPDATE conversation_memory SET active_turn_token=NULL,active_request_key=NULL,turn_lease_until=NULL WHERE conversation_id=?',(cid,))

    def snapshot(self, student, cid, sid, question, *, recent_limit=6):
        with get_connection(self.path) as conn:
            conn.execute('BEGIN');conversation=_owner(conn,student,cid)
            if conversation['orchestration_session_id']!=sid:
                raise ContextError('NOT_FOUND','Learning session does not own this conversation')
            session=conn.execute('SELECT version,data FROM orchestration_sessions WHERE id=? AND student_id=?',(sid,student)).fetchone()
            if session is None:raise ContextError('NOT_FOUND','Learning session not found')
            memory=conn.execute('SELECT * FROM conversation_memory WHERE conversation_id=?',(cid,)).fetchone()
            memory=dict(memory) if memory else {'revision':0,'through_sequence':0,'summary_json':'[]'}
            recent=list(reversed(complete_rows(conn,cid,limit=80,descending=True)))
            recent_turns=turns(recent)
            recent_start=recent_turns[-recent_limit][0]['sequence'] if len(recent_turns)>recent_limit else 0
            terms=query_terms(question)
            candidates=[]
            if terms and recent_start:
                clauses=' OR '.join("m.content LIKE ? ESCAPE '\\'" for _ in terms)
                escaped=[word.replace('\\','\\\\').replace('%','\\%').replace('_','\\_') for word in terms]
                query=f'''SELECT m.* FROM messages m WHERE m.conversation_id=? AND m.sequence<? AND m.turn_state='complete'
                    AND m.role IN ('user','assistant') AND ({clauses})
                    AND (m.role!='user' OR m.client_message_id IS NULL OR m.client_message_id NOT LIKE 'chat:%:u'
                         OR EXISTS(SELECT 1 FROM messages a WHERE a.conversation_id=m.conversation_id
                             AND a.client_message_id=substr(m.client_message_id,1,length(m.client_message_id)-2)||':a'
                             AND a.turn_state='complete'))
                    ORDER BY m.sequence DESC LIMIT 100'''
                candidates=[dict(r) for r in conn.execute(query,[cid,recent_start,*['%'+word+'%' for word in escaped]])]
                candidates.sort(key=lambda r:(sum(len(w) for w in terms if w in r['content'].casefold()),r['sequence']),reverse=True)
            recalled=[];seen=set()
            for row in candidates[:8]:
                if row['role']=='assistant' and row['reply_to_id']:
                    user=conn.execute("SELECT * FROM messages WHERE message_id=? AND conversation_id=? AND turn_state='complete'",(row['reply_to_id'],cid)).fetchone()
                    if user and user['message_id'] not in seen:
                        recalled.append(dict(user));seen.add(user['message_id'])
                if row['message_id'] not in seen:
                    recalled.append(row);seen.add(row['message_id'])
                if row['role']=='user':
                    reply=conn.execute("SELECT * FROM messages WHERE conversation_id=? AND reply_to_id=? AND turn_state='complete' LIMIT 1",(cid,row['message_id'])).fetchone()
                    if reply and reply['message_id'] not in seen:
                        recalled.append(dict(reply));seen.add(reply['message_id'])
            items=[dict(r) for r in conn.execute('SELECT * FROM conversation_memory_items WHERE conversation_id=? AND active=1 ORDER BY source_sequence DESC',(cid,))]
            try:summary=json.loads(memory['summary_json'])
            except ValueError:summary=[]
            # Derived memory is usable only when its source still belongs to this chat.
            def grounded(evidence, user_only=False):
                if not isinstance(evidence,dict):return False
                row=conn.execute("SELECT role,content,sequence FROM messages WHERE conversation_id=? AND message_id=? AND turn_state='complete'",(cid,evidence.get('message_id'))).fetchone()
                quote=evidence.get('quote')
                return bool(row and (not user_only or row['role']=='user')
                            and isinstance(quote,str) and quote and quote in row['content'])
            summary=[point for point in summary if isinstance(point,dict) and grounded(point.get('evidence',{}))]
            items=[item for item in items if grounded({'message_id':item['source_message_id'],'quote':item['value']},True)]
            recalled_turns=turns(sorted(recalled,key=lambda r:r['sequence']))
            recalled_turns.sort(key=lambda group:(max(sum(len(w) for w in terms if w in row['content'].casefold())
                for row in group),group[-1]['sequence']),reverse=True)
            return dict(session=json.loads(session['data']),session_version=session['version'],memory_revision=memory['revision'],
                        through_sequence=memory['through_sequence'],summary=summary,items=items,
                        recent_turns=recent_turns,recall_turns=recalled_turns)

    def jobs(self, student, cid):
        with get_connection(self.path) as conn:
            _owner(conn,student,cid)
            return [dict(r) for r in conn.execute('SELECT * FROM conversation_memory_jobs WHERE conversation_id=? ORDER BY target_sequence',(cid,))]

    def claim_job(self, *, max_attempts=3):
        if type(max_attempts) is not int or not 1<=max_attempts<=10:
            raise ValueError('max_attempts must be in 1..10')
        now=self.clock()
        with get_connection(self.path) as conn:
            conn.execute('BEGIN IMMEDIATE')
            conn.execute("UPDATE conversation_memory_jobs SET state='failed',error_code='MEMORY_RETRIES_EXHAUSTED',lease_token=NULL WHERE attempts>=? AND (state='pending' OR (state='running' AND lease_until<=?))",(max_attempts,now))
            row=conn.execute('''SELECT j.* FROM conversation_memory_jobs j WHERE j.attempts<?
                AND ((j.state='pending' AND j.available_at<=?) OR (j.state='running' AND j.lease_until<=?))
                AND NOT EXISTS(SELECT 1 FROM conversation_memory_jobs old WHERE old.conversation_id=j.conversation_id
                    AND old.target_sequence<j.target_sequence AND old.state IN ('pending','running'))
                ORDER BY j.created_at,j.target_sequence LIMIT 1''',(max_attempts,now,now)).fetchone()
            if row is None:return None
            job=dict(row);memory=_memory(conn,job['conversation_id'])
            checkpoint=json.loads(job['checkpoint_json'])
            if checkpoint and checkpoint.get('base_revision')!=memory['revision']:
                checkpoint={}
            continuing=bool(job['state']=='pending' and job['started_at'] and job['error_code'] is None and checkpoint)
            attempts=job['attempts'] if continuing else job['attempts']+1
            token=str(uuid4())
            conn.execute("UPDATE conversation_memory_jobs SET state='running',attempts=?,lease_token=?,lease_until=?,expected_revision=?,checkpoint_json=?,started_at=COALESCE(started_at,CURRENT_TIMESTAMP),error_code=NULL,updated_at=CURRENT_TIMESTAMP WHERE job_id=?",
                         (attempts,token,now+self.job_seconds,memory['revision'],json.dumps(checkpoint),job['job_id']))
            return dict(conn.execute('SELECT * FROM conversation_memory_jobs WHERE job_id=?',(job['job_id'],)).fetchone())

    def _job(self, conn, job):
        row=conn.execute('SELECT * FROM conversation_memory_jobs WHERE job_id=?',(job['job_id'],)).fetchone()
        if (row is None or row['state']!='running' or row['lease_token']!=job['lease_token']
                or row['conversation_id']!=job['conversation_id'] or row['lease_until']<=self.clock()):
            raise ContextError('MEMORY_JOB_STALE','Memory job lease is no longer current')
        return row

    def checkpoint(self, job, value, *, release=False):
        encoded=json.dumps(value,ensure_ascii=False)
        if len(encoded.encode())>65536:raise ContextError('MEMORY_TOO_LARGE','Memory checkpoint exceeds bounds')
        with get_connection(self.path) as conn:
            conn.execute('BEGIN IMMEDIATE');self._job(conn,job)
            conn.execute('UPDATE conversation_memory_jobs SET checkpoint_json=?,state=?,lease_until=?,updated_at=CURRENT_TIMESTAMP WHERE job_id=?',
                         (encoded,'pending' if release else 'running',self.clock()+self.job_seconds,job['job_id']))

    def job_data(self, job, *, recent_turns=6):
        with get_connection(self.path) as conn:
            current=self._job(conn,job)
            cid=job['conversation_id'];memory=dict(_memory(conn,cid))
            conversation=conn.execute('SELECT student_id FROM conversations WHERE conversation_id=?',(cid,)).fetchone()
            groups=turns(list(reversed(complete_rows(conn,cid,through=job['target_sequence'],limit=recent_turns*4+8,descending=True))))
            cutoff=groups[-recent_turns][0]['sequence']-1 if len(groups)>recent_turns else 0
            checkpoint=json.loads(current['checkpoint_json'])
            cursor=checkpoint.get('cursor_sequence',memory['through_sequence'])
            offset=checkpoint.get('cursor_offset',0)
            rows=complete_rows(conn,cid,after=max(0,cursor-1) if offset else cursor,through=cutoff,limit=100)
            return dict(memory=memory,checkpoint=checkpoint,rows=rows,cutoff=cutoff,student_id=conversation[0])

    def current_items(self, cid):
        """Worker-only input; learner reads use the ownership-scoped snapshot."""
        with get_connection(self.path) as conn:
            return [dict(r) for r in conn.execute('SELECT * FROM conversation_memory_items WHERE conversation_id=? AND active=1',(cid,))]

    def evidence(self, cid, message_id):
        with get_connection(self.path) as conn:
            row=conn.execute("SELECT * FROM messages WHERE conversation_id=? AND message_id=? AND turn_state='complete'",(cid,message_id)).fetchone()
            return dict(row) if row else None

    def commit_job(self, job, *, through, summary, items):
        encoded=json.dumps(summary,ensure_ascii=False)
        if len(encoded.encode())>16384:raise ContextError('MEMORY_TOO_LARGE','Summary exceeds storage budget')
        with get_connection(self.path) as conn:
            conn.execute('BEGIN IMMEDIATE');current=self._job(conn,job)
            memory=_memory(conn,current['conversation_id']);cid=current['conversation_id']
            if memory['through_sequence']>=current['target_sequence']:
                conn.execute("UPDATE conversation_memory_jobs SET state='succeeded',lease_token=NULL,checkpoint_json='{}' WHERE job_id=?",(job['job_id'],))
                return
            if memory['revision']!=current['expected_revision'] or not memory['through_sequence']<=through<=current['target_sequence']:
                raise ContextError('MEMORY_REVISION_CONFLICT','Memory changed during compaction')
            def evidence(value, user_only=False):
                proof=value['evidence'];row=conn.execute("SELECT * FROM messages WHERE conversation_id=? AND message_id=? AND turn_state='complete'",(cid,proof['message_id'])).fetchone()
                if (row is None or not proof['quote'] or proof['quote'] not in row['content'] or row['sequence']>through
                        or (user_only and row['role']!='user')):
                    raise ContextError('MEMORY_EVIDENCE_INVALID','Memory evidence is not a completed source message')
                return row
            for point in summary:evidence(point)
            for item in items:
                if item['key'] not in SLOTS or item['action'] not in ('remember','forget'):
                    raise ContextError('MEMORY_EVIDENCE_INVALID','Invalid memory slot')
                row=evidence(item,True)
                old=conn.execute('SELECT * FROM conversation_memory_items WHERE conversation_id=? AND memory_key=? ORDER BY source_sequence DESC,created_at DESC LIMIT 1',(cid,item['key'])).fetchone()
                if old and old['source_sequence']>=row['sequence']:continue
                conn.execute('UPDATE conversation_memory_items SET active=0 WHERE conversation_id=? AND memory_key=?',(cid,item['key']))
                conn.execute('''INSERT INTO conversation_memory_items(item_id,conversation_id,kind,memory_key,value,source_message_id,source_sequence,active,action,supersedes_id)
                    VALUES(?,?,?,?,?,?,?,?,?,?)''',(str(uuid4()),cid,SLOTS[item['key']],item['key'],item['evidence']['quote'],
                        row['message_id'],row['sequence'],int(item['action']=='remember'),item['action'],old['item_id'] if old else None))
            changed=through!=memory['through_sequence'] or encoded!=memory['summary_json'] or bool(items)
            conn.execute('UPDATE conversation_memory SET revision=revision+?,through_sequence=?,summary_json=?,updated_at=CURRENT_TIMESTAMP WHERE conversation_id=?',
                         (int(changed),through,encoded,cid))
            conn.execute("UPDATE conversation_memory_jobs SET state='succeeded',lease_token=NULL,lease_until=NULL,checkpoint_json='{}',updated_at=CURRENT_TIMESTAMP WHERE job_id=?",(job['job_id'],))

    def fail_job(self, job, code='MEMORY_UPDATE_FAILED', *, max_attempts=3):
        if not isinstance(code,str) or not re.fullmatch('[A-Z][A-Z0-9_]{0,63}',code):
            code='MEMORY_UPDATE_FAILED'
        with get_connection(self.path) as conn:
            conn.execute('BEGIN IMMEDIATE');current=self._job(conn,job)
            state='failed' if current['attempts']>=max_attempts else 'pending'
            conn.execute('UPDATE conversation_memory_jobs SET state=?,lease_token=NULL,lease_until=NULL,error_code=?,available_at=?,updated_at=CURRENT_TIMESTAMP WHERE job_id=?',
                         (state,code,self.clock()+min(60,2**current['attempts']),job['job_id']))
            return state
