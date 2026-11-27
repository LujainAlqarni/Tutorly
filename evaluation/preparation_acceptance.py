"""Opt-in billable large-source acceptance with durable preparation and restart.

The default directory is isolated from production prepared subjects. Repeating the
command reuses it; an interrupted run resumes its frozen sources/checkpoints.
"""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from unittest.mock import patch


def main():
    os.environ.setdefault('OMP_NUM_THREADS','1')
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--directory',default='data/preparation_acceptance')
    args=parser.parse_args()
    root=Path(args.directory).resolve()
    from agents.curriculum_agent import CurriculumAgent
    from orchestration.factory import build_workflow
    from orchestration.preparation import SubjectPreparer
    from rag import final_pipeline as rag
    from rag.loader import load_web_page

    workflow=build_workflow(database=root/'shared.db')
    real=CurriculumAgent(workflow.orchestrator.writer.client)
    calls={'curriculum':0,'index':0,'downloads':0}
    class Observe:
        client=real.client
        def build(self,**kwargs):
            calls['curriculum']+=1
            print('Curriculum model batch',calls['curriculum'],sum(len(c['text']) for c in kwargs['chunks']),'characters',flush=True)
            return real.build(**kwargs)
    urls=[f'https://docs.python.org/3.12/tutorial/{page}.html' for page in
          ['controlflow','classes','datastructures','inputoutput','errors','stdlib']]
    def documents(subject):
        calls['downloads']+=1
        docs=[load_web_page(url) for url in urls]
        count=sum(len(d['text']) for d in docs)
        print('Real full source text:',count,'characters',flush=True)
        assert count>100000,'Acceptance needs source text beyond the former subject cap'
        return docs
    def index(*args,**kwargs):
        calls['index']+=1
        return rag.build_index(*args,**kwargs)
    def preparer():
        return SubjectPreparer(curriculum_agent=Observe(),curriculum_dir=root/'curricula',
            artifact_dir=root/'prepared',document_loader=documents,index_builder=index,subjects=['python'])
    prep=preparer()
    workflow.preparer=prep
    workflow.orchestrator.retriever.preparer=prep
    workflow.prepare_subject('python')
    bundle=prep.load('python')
    manifest=json.loads((bundle.index_dir.parent/'manifest.json').read_text())
    assert manifest['source_characters']>100000
    assert prep.status('python')['completed_batches']>1
    student=workflow.register_student('Large source acceptance learner')
    started=workflow.start(student,'python')
    # A genuinely fresh process must start/resume without loading RAG or opening a socket.
    script='''
import json,sys
from pathlib import Path
from unittest.mock import patch
from orchestration.factory import build_workflow
from orchestration.preparation import SubjectPreparer
root=Path(sys.argv[1]);student=int(sys.argv[2]);sid=sys.argv[3]
prep=SubjectPreparer(curriculum_dir=root/'curricula',artifact_dir=root/'prepared',subjects=['python'])
with patch('socket.socket.connect',side_effect=AssertionError('No network on startup')):
    w=build_workflow(database=root/'shared.db',preparer=prep)
    previous=w.resume(student,sid)
    current=w.start(student,'python')
    assert previous.session_id==sid
    assert 'rag.final_pipeline' not in sys.modules
    print('offline-restart-ok')
'''
    child=subprocess.run([sys.executable,'-c',script,str(root),str(student),started.session_id],
                         capture_output=True,text=True,timeout=30)
    assert child.returncode==0,child.stderr
    assert 'offline-restart-ok' in child.stdout
    before=dict(calls)
    # In-process reload also must not re-fetch, re-embed or call curriculum models.
    with patch.object(prep,'_documents',side_effect=AssertionError('No refresh at runtime')):
        assert prep.prepare('python')==bundle.curriculum
        workflow.resume(student,started.session_id)
    assert calls==before
    print('Large-source preparation and offline fresh-process restart passed',flush=True)
    # Real retrieval and streamed tutoring must use the pinned prepared index.
    _,record=workflow.orchestrator._read(started.session_id)
    retrieved=workflow.orchestrator.retrieve_context(record,'Python lists and tuples')
    assert retrieved and all(c['source'] in urls for c in retrieved)
    events=list(workflow.stream_chat(student,started.session_id,'Explain Python lists versus tuples.',request_id=started.session_id))
    assert events[-1].type=='complete',events[-1]
    assert ''.join(e.text or '' for e in events if e.type=='delta')==events[-1].reply.markdown
    progress=[e.progress for e in events if e.type=='progress']
    assert progress
    assert [p.sequence for p in progress]==list(range(1,len(progress)+1))
    for operation in ('retrieve_chat_context','assemble_context','openrouter_stream','complete_turn'):
        assert [(p.status) for p in progress if p.operation==operation]==['started','succeeded']
    provider_started=next(i for i,e in enumerate(events) if e.type=='progress' and e.progress.operation=='openrouter_stream' and e.progress.status=='started')
    provider_done=next(i for i,e in enumerate(events) if e.type=='progress' and e.progress.operation=='openrouter_stream' and e.progress.status=='succeeded')
    assert all(provider_started<i<provider_done for i,e in enumerate(events) if e.type=='delta')
    output=Path('output/preparation_acceptance');output.mkdir(parents=True,exist_ok=True)
    report=dict(status='passed',source_characters=manifest['source_characters'],source_count=len(urls),
        curriculum_batches=prep.status('python')['total_batches'],fresh_process_offline_restart=True,
        persisted_artifact_id=bundle.artifact_id,model=real.client.model,reasoning=real.client.reasoning,
        pinned_real_retrieval=True,stream_matches_saved=True,chat_deltas=sum(e.type=='delta' for e in events),calls_this_run=calls,
        progress_events=len(progress),progress_order_verified=True,provider_deltas_between_start_and_finish=True)
    (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
    (output/'explanation.md').write_text(events[-1].reply.markdown+'\n')
    (output/'progress.json').write_text(json.dumps([p.model_dump(mode='json') for p in progress],indent=2)+'\n')
    print(json.dumps(report,indent=2),flush=True)


if __name__=='__main__':main()
