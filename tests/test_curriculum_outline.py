"""Outline-first publication controls growth, evidence, resumability and review."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

from agents.curriculum_batches import BatchedCurriculumBuilder
from agents.curriculum_outline import CurriculumPolicy,CourseOutline,checked_outline,passages
from tests.test_curriculum_batches import DraftAgent,FixturePlanner


class OutlineTests(unittest.TestCase):
    def setUp(self):
        temp=TemporaryDirectory();self.addCleanup(temp.cleanup)
        self.path=Path(temp.name);self.agent=DraftAgent()
        self.docs=[dict(source='book',text='Lists store ordered values. Use for loops to iterate over list items.')]

    def builder(self,**kwargs):
        return BatchedCurriculumBuilder(self.agent,checkpoint_dir=self.path,**kwargs)

    def build(self,**kwargs):
        return self.builder(**kwargs).build(subject='python',documents=self.docs,version=1)

    def altered(self,phase,change):
        original=self.agent.planner.request
        def request(current,payload,schema):
            value=original(current,payload,schema)
            return change(value,payload) if current==phase else value
        self.agent.planner.request=request

    def test_1568_source_candidates_do_not_become_1568_course_skills(self):
        original=self.agent.build
        def inventory(**kwargs):
            draft=original(**kwargs);first=draft.topics[0].skills[0]
            index=len(self.agent.calls)
            draft.topics[0].skills=[]
            for i in range(32):
                node=first.model_copy(deep=True);node.id=f'candidate_{i}'
                node.name=f'Loop phrasing {index} variant {i}'
                node.objectives[0].id=f'objective_{i}'
                node.objectives[0].text='Iterate over a list using a for loop'
                draft.topics[0].skills.append(node)
            return draft
        self.agent.build=inventory
        original_request=self.agent.planner.request
        def planner(phase,payload,schema):
            if phase=='outline':return schema.model_validate(dict(topics=[dict(id='topic_loops',name='Control flow',skills=[dict(id='skill_for_loops',name='Use for loops',ability='Iterate over collections',prerequisites=[])])]))
            return original_request(phase,payload,schema)
        self.agent.planner.request=planner
        docs=[dict(source=f'book-{i}',text=f'For loop iteration example {i}.'.ljust(64)) for i in range(49)]
        builder=self.builder(batch_chars=64)
        curriculum=builder.build(subject='python',documents=docs,version=1)
        self.assertEqual(sum(len(d.topics[0].skills) for d in self.agent.drafts),1568)
        self.assertEqual(sum(len(t.skills) for t in curriculum.topics),1)
        self.assertEqual(len(curriculum.topics[0].skills[0].sources),49)
        self.assertEqual(len(builder.last_report['source_decisions']),49)

    def test_mapping_can_only_use_canonical_skill_ids(self):
        self.altered('mapping',lambda value,payload:value.model_copy(update={'assignments':[value.assignments[0].model_copy(update={'skill_id':'invented'})]}))
        with self.assertRaisesRegex(ValueError,'unknown skill'):self.build()

    def test_invalid_mapping_gets_one_bounded_correction_before_checkpointing(self):
        original=self.agent.planner.request;requests=[]
        def request(phase,payload,schema):
            value=original(phase,payload,schema)
            if phase=='mapping':
                requests.append(payload)
                if len(requests)==1:value.assignments[0].skill_id='unknown'
            return value
        self.agent.planner.request=request
        result=self.build()
        self.assertEqual(len(requests),2)
        self.assertIn('validation_feedback',requests[1])
        self.assertEqual(requests[1]['invalid_output']['assignments'][0]['skill_id'],'unknown')
        self.assertEqual(sum(len(t.skills) for t in result.topics),1)
        self.build()
        self.assertEqual(len(requests),2)

    def test_objectives_must_reference_an_existing_source_passage(self):
        self.altered('mapping',lambda value,payload:value.model_copy(update={'assignments':[value.assignments[0].model_copy(update={'passage':999})]}))
        with self.assertRaisesRegex(ValueError,'source passage'):self.build()

    def test_selected_passage_is_copied_verbatim_with_original_formatting(self):
        self.docs=[dict(source='book',text='Lists store\nordered values.')]
        builder=self.builder();builder.build(subject='python',documents=self.docs,version=1)
        quote=next(iter(builder.last_report['objective_evidence'].values()))[0]['evidence'][0]['quote']
        self.assertEqual(quote,self.docs[0]['text'])

    def test_numbered_passages_preserve_all_original_text(self):
        for text in ('متغيرات '*1500,'```python\nx = 1\n\n'+('    value = 1\n'*300)+'```','x'*5000):
            chunks=passages(text)
            self.assertEqual(''.join(chunks),text)
            self.assertTrue(all(0<len(chunk)<=480 for chunk in chunks))

    def test_each_source_chunk_requires_a_coverage_decision(self):
        self.altered('mapping',lambda value,payload:value.model_copy(update={'decisions':[]}))
        with self.assertRaises(ValueError):self.build()

    def test_semantically_duplicate_skills_fail_global_quality_review(self):
        def reject(value,payload):
            value.distinct_skills=False;value.issues=['Two skills assess the same ability.'];return value
        self.altered('review',reject)
        with self.assertRaisesRegex(ValueError,'quality review failed'):self.build()

    def test_size_policy_rejects_instead_of_slicing_an_outline(self):
        def expanded(value,payload):
            second=value.topics[0].skills[0].model_copy(deep=True)
            second.id='skill_other';second.name='Another skill'
            value.topics[0].skills.append(second);return value
        self.altered('outline',expanded)
        with self.assertRaisesRegex(ValueError,'size policy'):self.build(policy=dict(target_skills=1,max_skills=1))

    def test_objective_selector_cannot_invent_new_learning_content(self):
        self.altered('objectives',lambda value,payload:value.model_copy(update={'skills':[value.skills[0].model_copy(update={'objectives':['Invented objective']})]}))
        with self.assertRaisesRegex(ValueError,'invented'):self.build()

    def test_excess_objectives_are_consolidated_with_evidence_retained(self):
        self.altered('mapping',lambda value,payload:value.model_copy(update={'assignments':[value.assignments[0].model_copy(update={'objective':f'Objective {i}'}) for i in range(20)]}))
        builder=self.builder(policy=dict(max_objectives_per_skill=3))
        curriculum=builder.build(subject='python',documents=self.docs,version=1)
        self.assertEqual(len(curriculum.topics[0].skills[0].objectives),3)
        self.assertTrue(builder.last_report['objective_evidence'])

    def test_cached_stage_resume_and_policy_changes_invalidate_checkpoints(self):
        builder=self.builder();builder.build(subject='python',documents=self.docs,version=1)
        counts=(len(self.agent.calls),len(self.agent.planner.calls))
        self.build()
        self.assertEqual((len(self.agent.calls),len(self.agent.planner.calls)),counts)
        self.build(policy=dict(scope='Only variables'))
        self.assertGreater(len(self.agent.calls),counts[0])
        self.assertGreater(len(self.agent.planner.calls),counts[1])
        self.assertEqual(builder.signature()['schema'],2)

    def test_failed_mapping_resumes_without_repeating_inventory_or_outline(self):
        original=self.agent.planner.request
        def broken(phase,payload,schema):
            if phase=='mapping':raise RuntimeError('Provider unavailable')
            return original(phase,payload,schema)
        self.agent.planner.request=broken
        with self.assertRaises(RuntimeError):self.build()
        before=len(self.agent.calls)
        outlines=sum(p=='outline' for p,_ in self.agent.planner.calls)
        self.agent.planner.request=original
        self.build()
        self.assertEqual(len(self.agent.calls),before)
        self.assertEqual(sum(p=='outline' for p,_ in self.agent.planner.calls),outlines)

    def test_out_of_scope_material_is_reported_and_remains_in_original_sources(self):
        original=self.agent.planner.request
        self.docs.append(dict(source='advanced',text='An advanced specialist reference detail.'))
        def mapping(phase,payload,schema):
            value=original(phase,payload,schema)
            if phase=='mapping':
                outside={c['chunk'] for c in payload['sources'] if c['source']=='advanced'}
                value.assignments=[a for a in value.assignments if a.chunk not in outside]
                for decision in value.decisions:
                    if decision.chunk in outside:decision.scope='out_of_scope';decision.reason='Beyond course level'
            return value
        self.agent.planner.request=mapping
        builder=self.builder();curriculum=builder.build(subject='python',documents=self.docs,version=1)
        self.assertEqual(builder.last_report['source_decisions'][1]['scope'],'out_of_scope')
        self.assertEqual(self.docs[1]['text'],'An advanced specialist reference detail.')
        self.assertEqual([r.source for r in curriculum.topics[0].skills[0].sources],['book'])

    def test_unresolved_missing_skill_proposals_stop_publication(self):
        from agents.curriculum_outline import Proposal
        def propose(value,payload):
            value.proposals=[Proposal(name='Missing ability',ability='A required ability',chunk=0,passage=0)]
            return value
        self.altered('mapping',propose)
        with self.assertRaisesRegex(ValueError,'gaps remain'):self.build()

    def test_review_feedback_repairs_outline_before_mapping(self):
        original=self.agent.planner.request
        def request(phase,payload,schema):
            value=original(phase,payload,schema)
            if phase=='repair' and payload.get('review_feedback'):
                value.topics[0].skills[0].ability='A repaired distinct assessable ability'
            if phase=='review' and 'repaired' not in payload['outline']['topics'][0]['skills'][0]['ability']:
                value.distinct_skills=False;value.issues=['Consolidate overlap']
            return value
        self.agent.planner.request=request
        builder=self.builder();builder.build(subject='python',documents=self.docs,version=1)
        self.assertTrue(builder.last_report['review']['distinct_skills'])
        mapping=next(p for phase,p in self.agent.planner.calls if phase=='mapping')
        self.assertIn('repaired',mapping['outline']['topics'][0]['skills'][0]['ability'])

    def test_review_retry_resumes_latest_repair_with_prior_feedback(self):
        original=self.agent.planner.request;mode={'approve':False};repairs=[]
        self.agent.planner.instructions=lambda phase:phase+(' new review' if phase=='review' and mode['approve'] else '')
        def request(phase,payload,schema):
            value=original(phase,payload,schema)
            if phase=='repair':
                repairs.append(payload['review_history'])
                value.topics[0].skills[0].ability=f'Repaired ability {len(repairs)}'
            if phase=='review' and not mode['approve']:
                ability=payload['outline']['topics'][0]['skills'][0]['ability']
                value.distinct_skills=False;value.issues=['Improve '+ability]
            return value
        self.agent.planner.request=request
        with self.assertRaisesRegex(ValueError,'quality review failed'):self.build()
        self.assertEqual(len(repairs),3)
        self.assertEqual(len(repairs[-1]),3)
        first_issue=repairs[0][0]['issues'][0]
        self.assertTrue(any(first_issue in item['issues'] for item in repairs[-1]))
        source_calls=len(self.agent.calls)
        mode['approve']=True
        self.build()
        self.assertEqual(len(self.agent.calls),source_calls)
        mapping=next(payload for phase,payload in self.agent.planner.calls if phase=='mapping')
        self.assertEqual(mapping['outline']['topics'][0]['skills'][0]['ability'],'Repaired ability 3')

    def test_missing_skill_proposal_is_reviewed_and_all_sources_remapped(self):
        from agents.curriculum_outline import Proposal
        original=self.agent.planner.request;mapping_ids=[]
        def request(phase,payload,schema):
            value=original(phase,payload,schema)
            if phase=='mapping':
                ids={s['id'] for t in payload['outline']['topics'] for s in t['skills']};mapping_ids.append(ids)
                if len(ids)==1:value.proposals=[Proposal(name='Functions',ability='Define and call a function',chunk=0,passage=0)]
            return value
        self.agent.planner.request=request
        result=self.build()
        self.assertEqual([len(ids) for ids in mapping_ids],[1,2])
        self.assertEqual(sum(len(t.skills) for t in result.topics),2)

    def test_a_skill_without_mapped_evidence_cannot_be_published(self):
        original=self.agent.planner.request
        def supporting(phase,payload,schema):
            value=original(phase,payload,schema)
            if phase in ('mapping','mapping_focus'):
                value.assignments=[]
                for decision in value.decisions:decision.scope='supporting'
            return value
        self.agent.planner.request=supporting
        with self.assertRaisesRegex(ValueError,'without source-grounded'):self.build()

    def test_focused_pass_recovers_missing_evidence_without_expanding_outline(self):
        original=self.agent.planner.request
        def request(phase,payload,schema):
            value=original(phase,payload,schema)
            if phase=='outline':
                node=value.topics[0].skills[0].model_copy(deep=True)
                node.id='skill_functions';node.name='Functions';node.ability='Define and call a function'
                value.topics[0].skills.append(node)
            if phase=='mapping':value.assignments=[a for a in value.assignments if a.skill_id!='skill_functions']
            return value
        self.agent.planner.request=request
        builder=self.builder();result=builder.build(subject='python',documents=self.docs,version=1)
        self.assertEqual(sum(len(t.skills) for t in result.topics),2)
        self.assertEqual(builder.last_report['evidence_recovery_batches'],1)
        self.assertEqual(len(builder.last_report['source_decisions']),1)
        focus=next(p for phase,p in self.agent.planner.calls if phase=='mapping_focus')
        self.assertEqual(focus['focus_skill_ids'],['skill_functions'])

    def test_budgets_include_outline_schema_and_source_text(self):
        builder=self.builder(request_bytes=16000,batch_chars=12000)
        self.docs=[dict(source='book',text='متغيرات '*2500)]
        builder.build(subject='python',documents=self.docs,version=1)
        for phase,payload in self.agent.planner.calls:
            self.assertLessEqual(len(json.dumps(payload,ensure_ascii=False).encode()),16000)
        self.assertGreater(sum(phase=='mapping' for phase,_ in self.agent.planner.calls),1)

    def test_source_references_survive_removing_redundant_objective_wording(self):
        self.docs.append(dict(source='another-book',text='Another discussion of Python variables.'))
        def unique_objective(value,payload):
            for item in value.assignments:item.objective='Explain variables from '+payload['sources'][item.chunk]['source']
            return value
        self.altered('mapping',unique_objective)
        result=self.build(policy=dict(max_objectives_per_skill=1))
        skill=result.topics[0].skills[0]
        self.assertEqual(len(skill.objectives),1)
        self.assertEqual({r.source for r in skill.sources},{'book','another-book'})

    def test_instruction_change_invalidates_planning_but_reuses_source_inventory(self):
        self.agent.planner.instructions=lambda phase:'Initial '+phase
        self.build()
        before=len(self.agent.calls);outlines=sum(p=='outline' for p,_ in self.agent.planner.calls)
        self.agent.planner.instructions=lambda phase:'Revised outline' if phase=='outline' else 'Initial '+phase
        self.build()
        self.assertEqual(len(self.agent.calls),before)
        self.assertGreater(sum(p=='outline' for p,_ in self.agent.planner.calls),outlines)

    def test_duplicate_prerequisites_and_cycles_are_rejected(self):
        outline=dict(topics=[dict(id='topic',name='Topic',skills=[dict(id='skill',name='Skill',ability='Ability',prerequisites=['skill'])])])
        with self.assertRaises(ValueError):checked_outline(outline,CurriculumPolicy())

    def test_parallel_subject_builds_keep_quality_reports_isolated(self):
        builder=self.builder(batch_chars=64);barrier=Barrier(2)
        def build(subject,count):
            builder.build(subject=subject,documents=[dict(source=f'{subject}-{i}',text='Variables store values.'.ljust(64)) for i in range(count)],version=1)
            barrier.wait(timeout=3)
            return builder.last_report['subject'],builder.last_report['source_batches']
        with ThreadPoolExecutor(2) as pool:
            a=pool.submit(build,'python',2);b=pool.submit(build,'machine_learning',1)
            self.assertEqual(a.result(timeout=5),('python',2))
            self.assertEqual(b.result(timeout=5),('machine_learning',1))


if __name__=='__main__':unittest.main()
