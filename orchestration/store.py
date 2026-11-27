"""Durable compare-and-swap state; network work never holds a transaction."""
from contextlib import closing
import json
from pathlib import Path
import sqlite3
import threading


class SQLiteStore:
    def __init__(self, path='data/sessions/tutorly.sqlite3'):
        if str(path) == ':memory:':
            raise ValueError('use MemoryStore for in-memory sessions')
        self.path = str(path)
        Path(self.path).parent.mkdir(parents=True, exist_ok=True)
        with closing(self._connect()) as connection:
            connection.execute('PRAGMA journal_mode=WAL')
            connection.execute('CREATE TABLE IF NOT EXISTS sessions(id TEXT PRIMARY KEY, version INTEGER NOT NULL, data TEXT NOT NULL)')

    def _connect(self):
        return sqlite3.connect(self.path, timeout=30, isolation_level=None)

    def create(self, sid, data):
        serialized = json.dumps(data)
        with closing(self._connect()) as connection:
            connection.execute('INSERT INTO sessions VALUES(?,?,?)', (sid, 0, serialized))

    def read(self, sid):
        with closing(self._connect()) as connection:
            row = connection.execute('SELECT version,data FROM sessions WHERE id=?', (sid,)).fetchone()
        if row is None:
            raise KeyError('session not found')
        return row[0], json.loads(row[1])

    def cas(self, sid, version, data):
        serialized = json.dumps(data)
        with closing(self._connect()) as connection:
            # A single conditional UPDATE is atomic even across processes.
            cursor = connection.execute('UPDATE sessions SET version=?,data=? WHERE id=? AND version=?',
                                        (version + 1, serialized, sid, version))
            return cursor.rowcount == 1


class MemoryStore:
    def __init__(self):
        self.rows = {}
        self.lock = threading.RLock()

    def create(self, sid, data):
        with self.lock:
            if sid in self.rows:
                raise ValueError('duplicate session')
            self.rows[sid] = (0, json.loads(json.dumps(data)))

    def read(self, sid):
        with self.lock:
            version, data = self.rows[sid]
            return version, json.loads(json.dumps(data))

    def cas(self, sid, version, data):
        with self.lock:
            if self.rows[sid][0] != version:
                return False
            self.rows[sid] = (version + 1, json.loads(json.dumps(data)))
            return True
