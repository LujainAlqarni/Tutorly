import sqlite3
import tempfile
from contextlib import closing
import unittest
from pathlib import Path

from database.auth import AuthError, hash_password, verify_password
from database.workflow import WorkflowRepository


class PasswordHashTests(unittest.TestCase):
    def test_hash_is_salted_and_verifies(self):
        first, second = hash_password('correct horse'), hash_password('correct horse')
        self.assertNotEqual(first, second)
        self.assertNotIn('correct horse', first)
        self.assertTrue(verify_password('correct horse', first))
        self.assertFalse(verify_password('wrong horse!', first))

    def test_malformed_hash_never_verifies(self):
        for stored in ('', 'plain', 'md5$1$a$b', None, 'pbkdf2_sha256$x$y$z'):
            self.assertFalse(verify_password('anything', stored))

    def test_short_password_rejected(self):
        with self.assertRaises(AuthError):
            hash_password('short')


class AccountTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.path = Path(self.temp.name) / 'tutorly.db'
        self.repo = WorkflowRepository(self.path)

    def tearDown(self):
        self.temp.cleanup()

    def stored_hash(self, student_id):
        with closing(sqlite3.connect(self.path)) as conn:  # closed explicitly so Windows can delete the temp DB
            return conn.execute('SELECT password_hash FROM students WHERE student_id=?', (student_id,)).fetchone()[0]

    def test_sign_up_then_sign_in(self):
        student_id, claimed = self.repo.sign_up('Tala', 'secret-pass')
        self.assertFalse(claimed)
        self.assertEqual(self.repo.sign_in('tala', 'secret-pass'), (student_id, False))  # names are case-insensitive
        self.assertNotIn('secret-pass', self.stored_hash(student_id))

    def test_wrong_password_and_unknown_name_give_same_message(self):
        self.repo.sign_up('Tala', 'secret-pass')
        with self.assertRaises(AuthError) as wrong:
            self.repo.sign_in('Tala', 'not-the-pass')
        with self.assertRaises(AuthError) as unknown:
            self.repo.sign_in('Nobody', 'secret-pass')
        self.assertEqual(str(wrong.exception), str(unknown.exception))

    def test_taken_name_cannot_be_registered_again(self):
        self.repo.sign_up('Tala', 'secret-pass')
        with self.assertRaises(AuthError):
            self.repo.sign_up('TALA', 'another-pass')
        self.assertEqual(self.repo.sign_in('Tala', 'secret-pass')[1], False)

    def test_learner_from_before_passwords_claims_account_and_keeps_id(self):
        legacy_id = self.repo.student('Demo Learner')  # old name-only registration
        self.assertIsNone(self.stored_hash(legacy_id))
        self.assertEqual(self.repo.sign_in('Demo Learner', 'new-password'), (legacy_id, True))
        # From now on the password is required.
        self.assertEqual(self.repo.sign_in('Demo Learner', 'new-password'), (legacy_id, False))
        with self.assertRaises(AuthError):
            self.repo.sign_in('Demo Learner', 'other-password')

    def test_claim_still_enforces_password_rules(self):
        legacy_id = self.repo.student('Old Learner')
        with self.assertRaises(AuthError):
            self.repo.sign_in('Old Learner', 'short')
        self.assertIsNone(self.stored_hash(legacy_id))

    def test_missing_name_or_password(self):
        for name, password in (('', 'secret-pass'), ('Tala', ''), ('   ', 'secret-pass')):
            with self.assertRaises(AuthError):
                self.repo.sign_in(name, password)


if __name__ == '__main__':
    unittest.main()
