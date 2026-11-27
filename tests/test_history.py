import tempfile, unittest
from pathlib import Path
from database.connection import init_db, get_connection
from database.history import HistoryRepository

class HistoryTests(unittest.TestCase):
 def setUp(self):
  self.tmp=tempfile.TemporaryDirectory(); self.db=Path(self.tmp.name)/'db.sqlite'; init_db(self.db)
  with get_connection(self.db) as c:
   self.a=c.execute("INSERT INTO students(name) VALUES('A')").lastrowid
   self.b=c.execute("INSERT INTO students(name) VALUES('B')").lastrowid
  self.r=HistoryRepository(self.db)
 def tearDown(self): self.tmp.cleanup()
 def test_chat_and_run(self):
  cid=self.r.create_conversation(self.a,'Topic'); m=self.r.add_message(self.a,cid,'user','Hi',client_message_id='x')
  self.assertEqual(self.r.add_message(self.a,cid,'user','Hi',client_message_id='x')['message_id'],m['message_id'])
  self.assertIsNone(self.r.get_conversation(self.b,cid)); self.assertEqual(len(self.r.list_messages(self.a,cid)),1)
  rid=self.r.start_run(component='tutor',operation='reply',conversation_id=cid,message_id=m['message_id'])
  self.assertEqual(self.r.finish_run(rid)['status'],'succeeded')
  self.assertEqual(self.r.finish_run(rid)['status'],'succeeded')
  with self.assertRaises(ValueError): self.r.finish_run(rid,status='failed')
 def test_schema_and_constraints(self):
  init_db(self.db)
  with get_connection(self.db) as c:
   names={x[0] for x in c.execute("select name from sqlite_master where type='table' and name not like 'sqlite_%'")}
  self.assertEqual(len(names),13)
  cid=self.r.create_conversation(self.a,'Topic')
  with self.assertRaises(ValueError): self.r.add_message(self.b,cid,'user','bad')
  rid=self.r.start_run(component='t',operation='op',metadata={'api_key':'hidden','ok':1})
  self.assertEqual(self.r.get_run(rid)['metadata']['api_key'],'[REDACTED]')
  with self.assertRaises(ValueError): self.r.finish_run(rid,input_tokens=-1)
