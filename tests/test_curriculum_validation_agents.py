import tempfile, unittest
from pathlib import Path
from agents.contracts import *
from agents.curriculum_agent import CurriculumAgent, CurriculumError
from agents.verifier import VerificationAgent

class Fake:
 def __init__(self,out=None,err=None): self.out=out;self.err=err;self.calls=0
 def complete(self,**kw):
  self.calls+=1
  if self.err: raise self.err
  return self.out

def curriculum(prereq=[]):
 return Curriculum(curriculum_id='x',version=1,subject='s',topics=[Topic(id='t',name='T',sources=[SourceRef(source='book')],skills=[Skill(id='a',name='A',sources=[SourceRef(source='book')],objectives=[LearningObjective(id='o',text='O')]),Skill(id='b',name='B',sources=[SourceRef(source='book')],objectives=[LearningObjective(id='o2',text='O2')],prerequisites=prereq)])])

class CurriculumTests(unittest.TestCase):
 def test_dag_and_persist(self):
  c=curriculum(['a']); CurriculumAgent.validate(c); self.assertEqual([x.id for x in CurriculumAgent.ordered_skills(c)],['a','b'])
  with tempfile.TemporaryDirectory() as d:
   p=Path(d)/'nested'/'c.json'; CurriculumAgent.persist(c,p); self.assertTrue(p.exists()); self.assertEqual(Curriculum.model_validate_json(p.read_text()).version,1)
 def test_cycle_and_unknown(self):
  c=curriculum(['b'])
  with self.assertRaises(CurriculumError): CurriculumAgent.validate(c)
  c=curriculum(['absent'])
  with self.assertRaises(CurriculumError): CurriculumAgent.validate(c)
 def test_id_uniqueness(self):
  c=curriculum(); c.topics[0].skills[1].objectives[0].id='o'
  with self.assertRaises(CurriculumError): CurriculumAgent.validate(c)

class VerifierTests(unittest.TestCase):
 def q(self,**kw):
  d=dict(question_id='q1',subject='s',skill_name='k',question_type='MCQ',question='Q?',options=['A','B','C','D'],correct_answer='A',explanation='because',evidence='Exact quote.')
  d.update(kw);return d
 def test_semantic_approve_and_reject(self):
  yes=ReviewBatch(reviews=[ReviewItem(question_id='q1',supported=True,unambiguous=True,explanation_aligned=True,skill_aligned=True,reason='')])
  a=VerificationAgent(Fake(yes)).verify([self.q()],context='Exact quote.')
  self.assertEqual(a.decisions[0].status,'approved')
  no=ReviewBatch(reviews=[ReviewItem(question_id='q1',supported=False,unambiguous=True,explanation_aligned=True,skill_aligned=True,reason='unsupported')])
  a=VerificationAgent(Fake(no)).verify([self.q()],context='Exact quote.');self.assertEqual(a.decisions[0].status,'rejected')
 def test_quote_punctuation_and_bad_options(self):
  a=VerificationAgent(Fake()).verify([self.q(evidence='exact quote.')],context='Exact quote.')
  self.assertEqual(a.decisions[0].status,'rejected')
  a=VerificationAgent(Fake()).verify([self.q(options=['A','A','C','D'])],context='Exact quote.')
  self.assertEqual(a.decisions[0].status,'rejected')
 def test_error_partial_and_missing_metadata(self):
  a=VerificationAgent(Fake(err=RuntimeError())).verify([self.q()],context='Exact quote.')
  self.assertEqual(a.decisions[0].status,'error')
  partial=ReviewBatch(reviews=[])
  a=VerificationAgent(Fake(partial)).verify([self.q()],context='Exact quote.')
  self.assertEqual(a.decisions[0].status,'error')
  a=VerificationAgent(Fake()).verify([self.q(skill_name=None)],context='Exact quote.')
  self.assertEqual(a.decisions[0].status,'rejected')

if __name__=='__main__': unittest.main()
