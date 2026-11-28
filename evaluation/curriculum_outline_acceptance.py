"""Opt-in billable outline-first generation using saved official Python sources."""
import argparse
import json
from pathlib import Path
from collections import Counter


def main():
    from agents.curriculum_agent import CurriculumAgent
    from agents.curriculum_batches import BatchedCurriculumBuilder,atomic_json
    from agents.curriculum_outline import CurriculumPolicy
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sources',default='data/preparation_acceptance/prepared/python/snapshots/749bff82b36e414ba77105c311015ffe/sources.json')
    parser.add_argument('--directory',default='data/curriculum_outline_acceptance')
    args=parser.parse_args()
    documents=json.loads(Path(args.sources).read_text())
    root=Path(args.directory);root.mkdir(parents=True,exist_ok=True)
    agent=CurriculumAgent()
    policy=CurriculumPolicy(target_skills=24,max_skills=40,scope='Practical Python fundamentals through intermediate programming: control flow, functions, collections, classes, exceptions, files and useful standard-library tasks. Avoid specialist implementation internals and separate skills for individual API methods.')
    builder=BatchedCurriculumBuilder(agent,checkpoint_dir=root/'checkpoints',policy=policy)
    curriculum=builder.build(subject='python',documents=documents,version=2,
        progress=lambda update:print(json.dumps(update),flush=True))
    skills=[s for t in curriculum.topics for s in t.skills]
    assert len(skills)<=40
    assert all(len(s.objectives)<=policy.max_objectives_per_skill for s in skills)
    assert len({s.id for s in skills})==len(skills)
    CurriculumAgent.validate(curriculum)
    source_refs={(d['source'],d.get('locator')) for d in documents}
    assert all((r.source,r.locator) in source_refs for s in skills for r in s.sources)
    assert all(all(any(e['quote'] in d['text'] for d in documents if d['source']==e['source'] and d.get('locator')==e.get('locator')) for e in item['evidence'])
               for values in builder.last_report['objective_evidence'].values() for item in values)
    from orchestration import LearningOrchestrator, MemoryStore
    from orchestration.adapters import ExistingAssessment
    core=LearningOrchestrator(store=MemoryStore(),retriever=None,writer=None,verifier=None)
    sid=core.start_session('outline-acceptance','python',curriculum=curriculum).session_id
    _,record=core._read(sid)
    selected,_=ExistingAssessment().select(record.progress,record.curriculum)
    assert selected in {skill.id for skill in skills}
    atomic_json(root/'curriculum.json',curriculum.model_dump(mode='json'))
    atomic_json(root/'quality.json',builder.last_report)
    report=dict(status='passed',model=agent.client.model,reasoning=agent.client.reasoning,
        source_documents=len(documents),source_characters=sum(len(d['text']) for d in documents),
        topics=len(curriculum.topics),skills=len(skills),objectives=sum(len(s.objectives) for s in skills),
        policy=policy.model_dump(),coverage=dict(Counter(d['scope'] for d in builder.last_report['source_decisions'])),
        semantic_review=builder.last_report['review'],source_evidence_verified=True,
        orchestrator_load_and_skill_selection=True,
        topic_breakdown=[dict(topic=t.name,skills=[s.name for s in t.skills]) for t in curriculum.topics])
    output=Path('output/curriculum_outline_acceptance');output.mkdir(parents=True,exist_ok=True)
    atomic_json(output/'report.json',report)
    print(json.dumps(report,indent=2),flush=True)


if __name__=='__main__':main()
