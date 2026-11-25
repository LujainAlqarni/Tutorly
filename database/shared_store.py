"""Atomic persistence of orchestration snapshots and the team's relational reports."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3

from agents.curriculum_agent import CurriculumAgent
from agents.contracts import Curriculum
from database.connection import init_db
from database.queries import update_mastery


class SharedDatabaseStore:
    def __init__(self, path):
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        init_db(self.path)
        with closing(self._connect()) as connection:
            connection.executescript('''
                CREATE TABLE IF NOT EXISTS orchestration_sessions(
                    id TEXT PRIMARY KEY, version INTEGER NOT NULL, data TEXT NOT NULL,
                    student_id INTEGER NOT NULL REFERENCES students(student_id), curriculum_version INTEGER NOT NULL);
                CREATE TABLE IF NOT EXISTS orchestration_question_map(
                    private_id TEXT PRIMARY KEY, canonical_id TEXT NOT NULL REFERENCES questions(question_id));
                CREATE TABLE IF NOT EXISTS orchestration_skill_map(
                    curriculum_id TEXT NOT NULL, version INTEGER NOT NULL, skill_key TEXT NOT NULL,
                    canonical_id INTEGER NOT NULL REFERENCES skills(skill_id),
                    PRIMARY KEY(curriculum_id,version,skill_key));
            ''')

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=30, isolation_level=None)
        connection.row_factory = sqlite3.Row
        connection.execute('PRAGMA foreign_keys=ON')
        return connection

    @staticmethod
    def _student(connection, label):
        if label.isdigit():
            row = connection.execute('SELECT student_id FROM students WHERE student_id=?', (int(label),)).fetchone()
            if row is None:
                raise ValueError('numeric student ID does not exist')
            return row[0]
        row = connection.execute('SELECT student_id FROM students WHERE lower(name)=lower(?) ORDER BY student_id', (label,)).fetchone()
        return row[0] if row else connection.execute('INSERT INTO students(name) VALUES(?)', (label,)).lastrowid

    @staticmethod
    def _skill(connection, data, key):
        curriculum = data['curriculum']
        skill = next(s for t in curriculum['topics'] for s in t['skills'] if s['id'] == key)
        connection.execute('INSERT OR IGNORE INTO skills(subject,skill_name,learning_objective) VALUES(?,?,?)',
                           (curriculum['subject'], skill['name'], skill['objectives'][0]['text']))
        canonical = connection.execute('SELECT skill_id FROM skills WHERE subject=? AND skill_name=?',
                                       (curriculum['subject'], skill['name'])).fetchone()[0]
        connection.execute('INSERT OR IGNORE INTO orchestration_skill_map VALUES(?,?,?,?)',
                           (curriculum['curriculum_id'], curriculum['version'], key, canonical))
        mapped = connection.execute('SELECT canonical_id FROM orchestration_skill_map WHERE curriculum_id=? AND version=? AND skill_key=?',
                                    (curriculum['curriculum_id'], curriculum['version'], key)).fetchone()[0]
        if mapped != canonical:
            raise ValueError('curriculum version mapping changed; increment its version')
        return canonical

    def create(self, sid, data):
        data = json.loads(json.dumps(data))
        with closing(self._connect()) as connection:
            try:
                connection.execute('BEGIN IMMEDIATE')
                student = self._student(connection, data['student_id'])
                mapping = {}
                curriculum = Curriculum.model_validate(data['curriculum'])
                for skill in CurriculumAgent.ordered_skills(curriculum):
                    mapping[self._skill(connection, data, skill.id)] = skill.id
                # Resume known subject performance when starting a new learning session.
                attempts, difficulties = [], {}
                for canonical, key in mapping.items():
                    rows = connection.execute('''SELECT a.attempt_id,a.question_id,a.student_answer,a.is_correct,
                        q.difficulty,q.correct_answer,q.options FROM attempts a JOIN questions q USING(question_id)
                        WHERE a.student_id=? AND q.skill_id=? ORDER BY a.attempt_id''', (student, canonical)).fetchall()
                    for row in rows:
                        options = json.loads(row['options'])
                        if len(options) != 4 or row['student_answer'] not in options or row['correct_answer'] not in options:
                            continue  # Legacy True/False or incompatible records cannot enter MCQ policy state.
                        attempts.append({'order': row['attempt_id'], 'question_id': row['question_id'], 'skill_id': key,
                            'difficulty': row['difficulty'], 'selected_option': 'ABCD'[options.index(row['student_answer'])],
                            'correct_option': 'ABCD'[options.index(row['correct_answer'])], 'correct': bool(row['is_correct'])})
                    progress = connection.execute('SELECT current_difficulty FROM skill_progress WHERE student_id=? AND skill_id=?',
                                                  (student, canonical)).fetchone()
                    if progress:
                        difficulties[key] = progress[0]
                attempts.sort(key=lambda a: a['order'])
                for attempt in attempts:
                    del attempt['order']
                data['progress'] = {'attempts': attempts, 'difficulty_by_skill': difficulties}
                connection.execute('INSERT INTO orchestration_sessions VALUES(?,?,?,?,?)',
                                   (sid, 0, json.dumps(data), student, curriculum.version))
                connection.commit()
            except Exception:
                connection.rollback()
                raise

    def read(self, sid):
        with closing(self._connect()) as connection:
            row = connection.execute('SELECT version,data FROM orchestration_sessions WHERE id=?', (sid,)).fetchone()
        if row is None:
            raise KeyError(sid)
        return row['version'], json.loads(row['data'])

    def canonical_question_id(self, private_id):
        """Resolve an orchestrator UUID for legacy database question queries."""
        with closing(self._connect()) as connection:
            row = connection.execute('SELECT canonical_id FROM orchestration_question_map WHERE private_id=?',
                                     (private_id,)).fetchone()
        return row[0] if row else None

    def canonical_skill_id(self, curriculum_id, version, skill_key):
        """Resolve a versioned curriculum key for legacy reporting queries."""
        with closing(self._connect()) as connection:
            row = connection.execute('SELECT canonical_id FROM orchestration_skill_map WHERE curriculum_id=? AND version=? AND skill_key=?',
                                     (curriculum_id, version, skill_key)).fetchone()
        return row[0] if row else None

    def cas(self, sid, version, data):
        with closing(self._connect()) as connection:
            try:
                connection.execute('BEGIN IMMEDIATE')
                old = connection.execute('SELECT * FROM orchestration_sessions WHERE id=? AND version=?', (sid, version)).fetchone()
                if old is None:
                    connection.rollback()
                    return False
                previous = json.loads(old['data'])
                if data['curriculum'] != previous['curriculum'] or data['student_id'] != previous['student_id']:
                    raise ValueError('session identity and curriculum are immutable')
                if data.get('pending') and not previous.get('pending'):
                    batch = data['pending']
                    self._questions(connection, batch, self._skill(connection, data, batch['skill_id']))
                for bid, completed in data.get('completed', {}).items():
                    if bid not in previous.get('completed', {}):
                        batch = previous.get('pending')
                        if not batch or batch['batch_id'] != bid:
                            raise ValueError('completion must refer to the saved pending batch')
                        skill = self._skill(connection, data, batch['skill_id'])
                        qmap = self._questions(connection, batch, skill)
                        self._round(connection, old['student_id'], skill, batch, completed, qmap)
                connection.execute('UPDATE orchestration_sessions SET version=?,data=? WHERE id=?',
                                   (version+1, json.dumps(data), sid))
                connection.commit()
                return True
            except Exception:
                connection.rollback()
                raise

    @staticmethod
    def _questions(connection, batch, skill):
        mapping = {}
        for question in batch['questions']:
            old = connection.execute('SELECT * FROM questions WHERE skill_id=? AND difficulty=? AND question_text=?',
                                     (skill, batch['difficulty'], question['question'])).fetchone()
            if old:
                if (old['question_type'] != 'MCQ' or old['correct_answer'] != question['correct_answer'] or
                    old['explanation'] != question['explanation'] or json.loads(old['options']) != question['options'] or
                    old['evidence'] != question['evidence']):
                    raise ValueError('canonical question content mismatch')
                canonical = old['question_id']
                connection.execute("UPDATE questions SET status='approved', rejection_reason=NULL WHERE question_id=?", (canonical,))
            else:
                canonical = question['question_id']
                connection.execute('''INSERT INTO questions(question_id,skill_id,difficulty,question_type,question_text,
                    options,correct_answer,explanation,evidence,source,status) VALUES(?,?,?,?,?,?,?,?,?,?,?)''',
                    (canonical, skill, batch['difficulty'], 'MCQ', question['question'], json.dumps(question['options'], ensure_ascii=False),
                     question['correct_answer'], question['explanation'], question['evidence'], json.dumps(question['sources']), 'approved'))
            connection.execute('INSERT OR IGNORE INTO orchestration_question_map VALUES(?,?)', (question['question_id'], canonical))
            mapping[question['question_id']] = canonical
        return mapping

    @staticmethod
    def _round(connection, student, skill, batch, completed, qmap):
        round_id = connection.execute('INSERT INTO sessions(student_id,skill_id,difficulty) VALUES(?,?,?)',
                                      (student, skill, batch['difficulty'])).lastrowid
        score = 0
        for question in batch['questions']:
            answer = completed['answers'][question['question_id']]
            text = question['options']['ABCD'.index(answer)]
            correct = text == question['correct_answer']
            score += correct
            connection.execute('INSERT INTO attempts(student_id,question_id,student_answer,is_correct,session_id) VALUES(?,?,?,?,?)',
                               (student, qmap[question['question_id']], text, int(correct), round_id))
        if completed['result']['correct'] != score or completed['result']['total'] != 5:
            raise ValueError('assessment summary inconsistent with saved answer key')
        prior = connection.execute('SELECT COUNT(*) FROM attempts a JOIN questions q USING(question_id) WHERE a.student_id=? AND q.skill_id=? AND (a.session_id IS NULL OR a.session_id<>?)',
                                   (student, skill, round_id)).fetchone()[0]
        old = connection.execute('SELECT mastery,rounds FROM skill_progress WHERE student_id=? AND skill_id=?', (student, skill)).fetchone()
        mastery = update_mastery(old['mastery'] if old else 0, score, 5, batch['difficulty'], prior == 0)
        connection.execute('''INSERT INTO skill_progress(student_id,skill_id,current_difficulty,mastery,rounds) VALUES(?,?,?,?,?)
            ON CONFLICT(student_id,skill_id) DO UPDATE SET current_difficulty=excluded.current_difficulty,
            mastery=excluded.mastery,rounds=excluded.rounds,updated_at=CURRENT_TIMESTAMP''',
            (student, skill, completed['result']['updated_skill_difficulty'], mastery, (old['rounds'] if old else 0)+1))
        connection.execute('UPDATE sessions SET finished_at=CURRENT_TIMESTAMP,score=?,total=5 WHERE session_id=?', (score, round_id))
