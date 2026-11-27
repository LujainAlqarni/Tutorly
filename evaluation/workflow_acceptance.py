"""Opt-in local full workflow/output check with real RAG and OpenRouter streaming."""
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch


def main():
    # Native macOS libraries use the verified safe default; never start parallel pools here.
    os.environ.setdefault('OMP_NUM_THREADS','1')
    from rag import final_pipeline as rag
    from agents.curriculum_agent import CurriculumAgent
    from orchestration.preparation import SubjectPreparer
    from orchestration.factory import build_workflow

    root=Path(__file__).resolve().parents[1]
    output=root/'output/local_workflow';output.mkdir(parents=True,exist_ok=True)
    with TemporaryDirectory() as temporary:
        temp=Path(temporary);sources=temp/'sources'
        for name in ['python','shared']:(sources/name/'files').mkdir(parents=True)
        (sources/'python/files/python_basics.txt').write_text((root/'data/sources/python/files/python_basics.txt').read_text())
        (sources/'python/urls.json').write_text(json.dumps(['https://docs.python.org/3.12/tutorial/datastructures.html']))
        (sources/'shared/urls.json').write_text('[]')
        with patch.multiple(rag,SOURCES_DIR=sources,SHARED_SOURCES_DIR=sources/'shared',STORES_DIR=temp/'indexes'):
            workflow=build_workflow(database=temp/'workflow.db')
            # Factual support alone cannot approve a question about an unseen example.
            probe=workflow.orchestrator.verifier.verify([{
                'question_id':'missing-example','question':"According to the example, what is the result of 'crabgrass' in basket?",
                'options':['True','False','An exception','None'],'correct_answer':'False',
                'explanation':'The example basket contains no crabgrass.',
                'evidence':"basket = {'apple', 'orange'}"}],
                context=[{'text':"basket = {'apple', 'orange'}\n'crabgrass' in basket returns False.",'source':'acceptance-fixture'}],
                subject='python',skill='Membership tests',objective='Evaluate membership tests',difficulty='easy')
            assert probe.decisions[0].status=='rejected',probe
            print('Missing learner-visible example correctly rejected',flush=True)
            workflow.preparer=SubjectPreparer(curriculum_agent=CurriculumAgent(workflow.orchestrator.writer.client),
                curriculum_dir=temp/'curricula',index_builder=rag.build_index,document_loader=rag.get_documents,subjects=['python'])
            workflow.orchestrator.retriever.preparer=workflow.preparer
            student=workflow.register_student('Acceptance learner')
            real_writer=workflow.orchestrator.writer
            class RecordingWriter:
                def generate(self, **kwargs):
                    print('Quiz target:',kwargs['skill'],kwargs['objective'],flush=True)
                    try:
                        questions=real_writer.generate(**kwargs)
                        from agents.evidence import source_quote
                        print('Writer batch size / quote matches:',len(questions),sum(source_quote(q['evidence'],kwargs['context']) is not None for q in questions),flush=True)
                        return questions
                    except Exception as error:
                        print('Writer issue:',type(error).__name__,str(error) if isinstance(error,ValueError) else 'provider failure',flush=True)
                        raise
            workflow.orchestrator.writer=RecordingWriter()
            real_verifier=workflow.orchestrator.verifier
            class RecordingVerifier:
                def verify(self,*args,**kwargs):
                    result=real_verifier.verify(*args,**kwargs)
                    print('Verification outcomes:',[(d.status,d.reasons) for d in result.decisions],flush=True)
                    return result
            workflow.orchestrator.verifier=RecordingVerifier()
            print('Preparing real index and curriculum',flush=True)
            workflow.prepare_subject('python')
            started=workflow.start(student,'python')
            quiz_events=list(workflow.stream_quiz(student,started.session_id))
            assert quiz_events[-1].type=='complete', quiz_events[-1]
            quiz=quiz_events[-1].reply
            assert 'correct_answer' not in quiz.model_dump_json()
            (output/'quiz.md').write_text(quiz.markdown)
            _,private=workflow.orchestrator.store.read(started.session_id)
            answers={}
            correct_positions=[]
            for i,q in enumerate(private['pending']['questions']):
                letters=dict(zip('ABCD',q['options']))
                correct_positions.append(next(k for k,v in letters.items() if v==q['correct_answer']))
                answers[q['question_id']]=next(k for k,v in letters.items() if (v==q['correct_answer'])==(i in (0,2,4)))
            assert set(correct_positions)==set('ABCD')
            print('Grading known three-correct/two-incorrect answer pattern',flush=True)
            result_events=list(workflow.stream_submit(student,started.session_id,quiz.batch.batch_id,answers))
            assert result_events[-1].type=='complete',result_events[-1]
            result=result_events[-1].reply
            assert result.result.correct==3 and '3/5 (60%)' in result.markdown
            assert 'Correct answer:' in result.markdown
            (output/'results.md').write_text(result.markdown)
            replay=workflow.submit(student,started.session_id,quiz.batch.batch_id,answers)
            assert replay.markdown==result.markdown
            before=workflow.orchestrator.store.read(started.session_id)[1]['progress']
            print('Streaming actual follow-up explanation content',flush=True)
            events=list(workflow.stream_chat(student,started.session_id,'Explain the difference between Python lists and tuples.',request_id='follow-up-1'))
            assert events[-1].type=='complete',events[-1]
            text=''.join(e.text or '' for e in events if e.type=='delta')
            assert text==events[-1].reply.markdown
            assert 'list' in text.lower() and 'tuple' in text.lower() and 'mutab' in text.lower()
            (output/'explanation.md').write_text(text)
            assert workflow.orchestrator.store.read(started.session_id)[1]['progress']==before
            report={'status':'passed','retrieval':'real scoped FAISS/BM25/RRF/Cross-Encoder',
                'model':real_writer.client.model,'reasoning':real_writer.client.reasoning,
                'quiz_questions':5,'known_correct':3,'graded_correct':result.result.correct,
                'expected_accuracy':0.6,'actual_accuracy':result.result.accuracy,
                'chat_delta_events':sum(e.type=='delta' for e in events),'stream_matches_final':True,
                'replay_matches':True,'chat_did_not_change_grade':True,
                'correct_answer_positions':correct_positions,
                'missing_example_rejected':True,
                'source_scope':'local Python basics plus official Python 3.12 datastructures page, not all production URLs'}
            (output/'report.json').write_text(json.dumps(report,indent=2)+'\n')
            print('Full local workflow acceptance passed. Markdown examples:',output,flush=True)


if __name__=='__main__':main()
