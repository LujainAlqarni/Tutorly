"""Session ownership and transcript operations for the local workflow interface."""
from uuid import uuid4
from .connection import get_connection
from .history import HistoryRepository
from .context_memory import enqueue_memory_job
from .auth import AuthError, check_password_rules, hash_password, verify_password


def _clean_name(name):
    if not isinstance(name, str) or not name.strip() or len(name) > 256:
        raise AuthError('Enter your name')
    return name.strip()


class WorkflowRepository:
    def __init__(self, path):
        self.path = path
        self.history = HistoryRepository(path)

    def student(self, name):
        if not isinstance(name,str) or not name.strip() or len(name)>256:
            raise ValueError('A student name is required')
        with get_connection(self.path) as conn:
            conn.execute('BEGIN IMMEDIATE')
            row=conn.execute('SELECT student_id FROM students WHERE lower(name)=lower(?) ORDER BY student_id',(name.strip(),)).fetchone()
            return row[0] if row else conn.execute('INSERT INTO students(name) VALUES(?)',(name.strip(),)).lastrowid

    def _find_student(self, conn, name):
        return conn.execute('SELECT student_id, password_hash FROM students WHERE lower(name)=lower(?) '
                            'ORDER BY student_id', (name,)).fetchone()

    def sign_up(self, name, password):
        """Create an account. An existing learner without a password is claimed (keeps all their data).

        Returns (student_id, claimed)."""
        name = _clean_name(name)
        check_password_rules(password)
        password_hash = hash_password(password)
        with get_connection(self.path) as conn:
            conn.execute('BEGIN IMMEDIATE')
            row = self._find_student(conn, name)
            if row is None:
                return conn.execute('INSERT INTO students(name, password_hash) VALUES(?,?)',
                                    (name, password_hash)).lastrowid, False
            if row['password_hash']:
                raise AuthError('That name is already taken. Sign in, or choose another name.')
            conn.execute('UPDATE students SET password_hash=? WHERE student_id=?', (password_hash, row['student_id']))
            return row['student_id'], True

    def sign_in(self, name, password):
        """Check a name and password. A learner from before passwords sets theirs on first sign-in.

        Returns (student_id, claimed)."""
        name = _clean_name(name)
        if not isinstance(password, str) or not password:
            raise AuthError('Enter your password')
        with get_connection(self.path) as conn:
            row = self._find_student(conn, name)
        if row is None:
            raise AuthError('Wrong name or password')
        if not row['password_hash']:
            return self.sign_up(name, password)
        if not verify_password(password, row['password_hash']):
            raise AuthError('Wrong name or password')
        return row['student_id'], False

    def require_student(self, student_id):
        if type(student_id) is not int or student_id<1:
            raise ValueError('Student not found')
        with get_connection(self.path) as conn:
            if not conn.execute('SELECT 1 FROM students WHERE student_id=?',(student_id,)).fetchone():
                raise ValueError('Student not found')

    def conversation(self, student_id, session_id):
        if type(student_id) is not int or student_id<1 or not isinstance(session_id,str) or not session_id.strip():
            raise ValueError('An existing student and session ID are required')
        with get_connection(self.path) as conn:
            conn.execute('BEGIN IMMEDIATE')
            owner=conn.execute('SELECT student_id FROM orchestration_sessions WHERE id=?',(session_id,)).fetchone()
            if owner is None or owner[0]!=student_id:
                raise ValueError('Session not found for this student')
            row=conn.execute('SELECT conversation_id FROM conversations WHERE student_id=? AND orchestration_session_id=? ORDER BY created_at,conversation_id LIMIT 1',(student_id,session_id)).fetchone()
            if row:return row[0]
            cid=str(uuid4())
            conn.execute('INSERT INTO conversations(conversation_id,student_id,orchestration_session_id,title) VALUES(?,?,?,?)',(cid,student_id,session_id,'Learning conversation'))
            return cid

    def message(self, conversation_id, key):
        with get_connection(self.path) as conn:
            row=conn.execute('SELECT * FROM messages WHERE conversation_id=? AND client_message_id=?',(conversation_id,key)).fetchone()
            return dict(row) if row else None

    def claim(self, student_id, conversation_id, content, key):
        with get_connection(self.path) as conn:
            conn.execute('BEGIN IMMEDIATE')
            if not conn.execute('SELECT 1 FROM conversations WHERE conversation_id=? AND student_id=?',(conversation_id,student_id)).fetchone():
                raise ValueError('Conversation not found')
            row=conn.execute('SELECT * FROM messages WHERE conversation_id=? AND client_message_id=?',(conversation_id,key)).fetchone()
            if row:
                if row['content']!=content or row['role']!='user':raise ValueError('Request ID was reused with different content')
                return False
            sequence=conn.execute('SELECT COALESCE(MAX(sequence),0)+1 FROM messages WHERE conversation_id=?',(conversation_id,)).fetchone()[0]
            conn.execute('INSERT INTO messages(message_id,conversation_id,sequence,role,content,client_message_id) VALUES(?,?,?,?,?,?)',(str(uuid4()),conversation_id,sequence,'user',content,key))
            return True

    def recent(self, student_id, conversation_id, *, exclude_key=None):
        with get_connection(self.path) as conn:
            if not conn.execute('SELECT 1 FROM conversations WHERE conversation_id=? AND student_id=?', (conversation_id, student_id)).fetchone():
                raise ValueError('Conversation not found')
            rows=conn.execute("SELECT role,content,client_message_id FROM messages WHERE conversation_id=? AND role IN ('user','assistant') ORDER BY sequence DESC LIMIT 40", (conversation_id,)).fetchall()
        recent=[];size=0
        for row in rows:
            if row['client_message_id']==exclude_key:continue
            content=row['content']
            if len(content)>4000:content=content[:4000]+'\n[Earlier message shortened for context.]'
            if size+len(content)>12000:break
            recent.append({'role':row['role'],'content':content});size+=len(content)
            if len(recent)>=20:break
        return list(reversed(recent))

    def publish_pair(self, student_id, conversation_id, key, user, assistant):
        """Atomically publish one transcript exchange; a committed first response wins."""
        with get_connection(self.path) as conn:
            conn.execute('BEGIN IMMEDIATE')
            if not conn.execute('SELECT 1 FROM conversations WHERE conversation_id=? AND student_id=?',(conversation_id,student_id)).fetchone():
                raise ValueError('Conversation not found')
            for suffix,role,content in [(':u','user',user),(':a','assistant',assistant)]:
                if not isinstance(content,str) or not content.strip() or len(content)>32768:
                    raise ValueError('Transcript message exceeds storage bounds')
                old=conn.execute('SELECT role,content FROM messages WHERE conversation_id=? AND client_message_id=?',(conversation_id,key+suffix)).fetchone()
                if old:
                    if old['role']!=role or (role=='user' and old['content']!=content):
                        raise ValueError('Transcript request conflict')
                    if role=='assistant':return old['content']
                    continue
                seq=conn.execute('SELECT COALESCE(MAX(sequence),0)+1 FROM messages WHERE conversation_id=?',(conversation_id,)).fetchone()[0]
                parent=conn.execute('SELECT message_id FROM messages WHERE conversation_id=? AND client_message_id=?',
                                    (conversation_id,key+':u')).fetchone() if role=='assistant' else None
                conn.execute('INSERT INTO messages(message_id,conversation_id,sequence,role,content,client_message_id,reply_to_id) VALUES(?,?,?,?,?,?,?)',
                             (str(uuid4()),conversation_id,seq,role,content,key+suffix,parent[0] if parent else None))
                if role=='assistant':enqueue_memory_job(conn,conversation_id,seq)
            conn.execute('UPDATE conversations SET updated_at=CURRENT_TIMESTAMP WHERE conversation_id=?',(conversation_id,))
            return assistant
