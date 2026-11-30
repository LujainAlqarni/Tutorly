"""Whole-source coverage, bounded requests, checkpoint reuse and graph merging."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

from agents.contracts import Curriculum
from agents.curriculum_batches import BatchedCurriculumBuilder


class FixturePlanner:
    """Deterministic planning double; production uses OpenRouter semantic planning."""
    def __init__(self,agent):self.agent=agent;self.calls=[]

    def request(self,phase,payload,schema):
        from agents.curriculum_batches import normalized,identifier
        self.calls.append((phase,payload))
        if phase in ('outline','repair'):
            skills={}
            for topic in (payload.get('current_outline') or {}).get('topics',[]):
                for skill in topic['skills']:skills[skill['id']]=skill
            for concept in payload['concepts']:
                sid=identifier('skill',normalized(concept['name']))
                skills.setdefault(sid,dict(id=sid,name=concept['name'],ability=concept['ability'],prerequisites=[]))
            # Carry source-local prerequisite relationships for graph regression tests.
            for draft in self.agent.drafts:
                for topic in draft.topics:
                    local={s.id:identifier('skill',normalized(s.name)) for s in topic.skills}
                    for skill in topic.skills:
                        if local[skill.id] in skills:
                            skills[local[skill.id]]['prerequisites']=sorted(set(skills[local[skill.id]]['prerequisites']) | {local[p] for p in skill.prerequisites})
            return schema.model_validate(dict(topics=[dict(id='topic_basics',name='Basics',skills=list(skills.values()))]))
        if phase in ('mapping','mapping_focus'):
            skills=[s for t in payload['outline']['topics'] for s in t['skills'] if not payload.get('focus_skill_ids') or s['id'] in payload['focus_skill_ids']]
            return schema.model_validate(dict(assignments=[dict(skill_id=s['id'],objective='Explain '+s['name'],chunk=c['chunk'],passage=0) for c in payload['sources'] for s in skills],
                decisions=[dict(chunk=c['chunk'],scope='mapped',reason='Fixture source') for c in payload['sources']],proposals=[]))
        if phase=='objectives':
            return schema.model_validate(dict(skills=[dict(skill_id=s['skill_id'],objectives=s['candidates'][:payload['course_policy']['max_objectives_per_skill']]) for s in payload['skills']]))
        return schema.model_validate(dict(appropriate_scope=True,assessable_skills=True,coherent_prerequisites=True,distinct_skills=True,issues=[]))


class DraftAgent:
    def __init__(self):
        self.calls = []
        self.fail_at = None
        self.drafts=[]
        self.planner=FixturePlanner(self)

    def build(self, **kwargs):
        self.calls.append(kwargs)
        if self.fail_at == len(self.calls):
            raise RuntimeError('provider unavailable')
        refs = list({(c['source'], c.get('locator')) for c in kwargs['chunks']})
        result=Curriculum.model_validate({
            'curriculum_id': kwargs['curriculum_id'], 'subject': kwargs['subject'], 'version': 1,
            'topics': [{'id': 'topic', 'name': 'Basics', 'sources': [dict(source=s, locator=l) for s,l in refs],
                        'skills': [{'id': 'skill', 'name': 'Variables', 'prerequisites': [],
                                    'sources': [dict(source=s, locator=l) for s,l in refs],
                                    'objectives': [{'id': 'objective', 'text': 'Explain variables'}]}]}]})
        self.drafts.append(result)
        return result


class BatchTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(); self.addCleanup(temp.cleanup)
        self.path = Path(temp.name)
        self.agent = DraftAgent()
        self.builder = BatchedCurriculumBuilder(self.agent, checkpoint_dir=self.path,
                                                batch_chars=12000, request_bytes=64000, workers=1)

    def build(self, docs, **kwargs):
        return self.builder.build(subject='python', documents=docs, version=2, **kwargs)

    def test_large_collection_all_text_processed_and_duplicates_merged(self):
        text = ''.join(f'Variable example number {i}.\n' for i in range(12000))
        result = self.build([{'text':text, 'source':'book'}])
        chunks = [c for call in self.agent.calls for c in call['chunks']]
        self.assertEqual(''.join(c['text'] for c in chunks), text)
        self.assertGreater(len(self.agent.calls), 1)
        self.assertTrue(all(sum(len(c['text']) for c in call['chunks']) <= 12000 for call in self.agent.calls))
        self.assertEqual(result.version, 2)
        self.assertEqual(len(result.topics[0].skills), 1)

    def test_resume_completed_batches_without_repeating_calls(self):
        docs = [{'text':'a'*12000+'b'*12000+'c'*12000, 'source':'book'}]
        self.agent.fail_at = 2
        with self.assertRaises(RuntimeError): self.build(docs)
        first = self.agent.calls[0]['chunks']
        self.agent.fail_at = None
        self.build(docs)
        self.assertEqual(sum(c['chunks']==first for c in self.agent.calls), 1)
        calls = len(self.agent.calls)
        self.build(docs)
        self.assertEqual(len(self.agent.calls), calls)

    def test_unknown_source_or_missing_source_coverage_fails(self):
        original = self.agent.build
        def bad(**kwargs):
            draft=original(**kwargs)
            draft.topics[0].sources[0].source='invented'
            return draft
        self.agent.build=bad
        with self.assertRaises(ValueError):self.build([{'text':'abc','source':'book'}])

    def test_unicode_budget_and_progress(self):
        updates=[]
        self.build([{'text':'متغيرات '*4000,'source':'كتاب'}], progress=updates.append)
        for call in self.agent.calls:
            self.assertLessEqual(len(json.dumps(call,ensure_ascii=False).encode()),64000)
        self.assertTrue(updates[-1]['completed_batches']==updates[-1]['total_batches'])

    def test_changed_source_reuses_unchanged_batches(self):
        self.build([{'text':'x'*12000,'source':'one'},{'text':'y'*12000,'source':'two'}])
        calls=len(self.agent.calls)
        self.build([{'text':'x'*12000,'source':'one'},{'text':'z'*12000,'source':'two'}])
        self.assertEqual(len(self.agent.calls),calls+1)

    def test_global_prerequisites_remap_and_cycles_are_rejected(self):
        original=self.agent.build
        def draft(**kwargs):
            result=original(**kwargs)
            first=result.topics[0].skills[0]
            first.name='Alpha';first.id='a'
            second=first.model_copy(deep=True)
            second.id='b';second.name='Beta';second.objectives[0].id='b_objective'
            if kwargs['chunks'][0]['source']=='one':second.prerequisites=['a']
            else:first.prerequisites=['b']
            result.topics[0].skills.append(second)
            return result
        self.agent.build=draft
        with self.assertRaises(ValueError):
            self.build([{'text':'x'*12000,'source':'one'},{'text':'y'*12000,'source':'two'}])

    def test_missing_source_coverage_is_rejected(self):
        original=self.agent.build
        def draft(**kwargs):
            result=original(**kwargs)
            result.topics[0].sources=result.topics[0].sources[:1]
            result.topics[0].skills[0].sources=result.topics[0].sources
            return result
        self.agent.build=draft
        with self.assertRaises(ValueError):self.build([{'text':'one','source':'one'},{'text':'two','source':'two'}])

    def test_large_graph_validation_does_not_use_python_recursion(self):
        from agents.curriculum_agent import CurriculumAgent
        refs=[{'source':'book'}]
        skills=[dict(id=f's{i}',name=f'Skill {i}',sources=refs,
                     objectives=[dict(id=f'o{i}',text=f'Objective {i}')],
                     prerequisites=[f's{i-1}'] if i else []) for i in range(1600)]
        result=Curriculum.model_validate(dict(curriculum_id='python',subject='python',version=1,
            topics=[dict(id='topic',name='Course',sources=refs,skills=skills)]))
        self.assertEqual(len(CurriculumAgent.ordered_skills(result)),1600)


if __name__=='__main__':unittest.main()
