"""Exhaustive deterministic policy evaluation and source inventory audit."""
import hashlib
import itertools
import json
from collections import defaultdict
from pathlib import Path
from .corpus import ROOT
from assessment.assessment import Difficulty, Question, grade_question, decide_difficulty


def evaluate():
    levels=list(Difficulty); cases=[]; grading=[]
    # Independent truth table: <=2 correct -> lower; 3 correct -> lower only
    # for suffix FF; 4/5 -> raise only for suffix TT. Other cases hold.
    for bits in itertools.product((False,True), repeat=5):
        n=sum(bits)
        direction=(-1 if n<=2 or (n==3 and bits[-2:]==(False,False)) else
                   1 if n>=4 and bits[-2:]==(True,True) else 0)
        for i,level in enumerate(levels):
            qs=[Question(str(j),'skill',level,'Question?',dict(zip('ABCD','1234')),'A',verified=True) for j in range(5)]
            attempts=[grade_question(q,'A' if b else 'B') for q,b in zip(qs,bits)]
            actual=decide_difficulty('skill',level,attempts)
            expected=levels[max(0,min(2,i+direction))]
            cases.append({'pattern':''.join('T' if b else 'F' for b in bits),'start':level.value,
                          'expected':expected.value,'actual':actual.next_difficulty.value,
                          'passed':actual.next_difficulty==expected and actual.accuracy==n/5})
    for key,selected in itertools.product('ABCD',repeat=2):
        q=Question('q','skill',Difficulty.EASY,'Question?',dict(zip('ABCD','1234')),key,verified=True)
        actual=grade_question(q,selected).correct
        grading.append({'key':key,'selected':selected,'expected':key==selected,'actual':actual,'passed':actual==(key==selected)})
    return {'adaptation':{'passed':sum(c['passed'] for c in cases),'total':len(cases),'cases':cases},
            'grading':{'passed':sum(c['passed'] for c in grading),'total':len(grading),'cases':grading}}


def audit_sources():
    rows=[]; hashes=defaultdict(list)
    for subject in sorted((ROOT/'data/sources').iterdir()):
        if not subject.is_dir(): continue
        urls=json.loads((subject/'urls.json').read_text()) if (subject/'urls.json').exists() else []
        files=[p for p in (subject/'files').rglob('*') if p.is_file()]
        rows.append({'subject':subject.name,'configured_urls':len(urls),'unique_urls':len(set(urls)),
                     'local_files':len(files)})
        for p in files:
            hashes[hashlib.sha256(p.read_bytes()).hexdigest()].append(str(p.relative_to(ROOT)))
    return {'inventory':rows,'identical_files':[{'sha256':h,'files':paths} for h,paths in hashes.items() if len(paths)>1]}

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser(); p.add_argument('--output',type=Path,required=True); args=p.parse_args()
    result={**evaluate(),'source_audit':audit_sources()}
    args.output.parent.mkdir(parents=True,exist_ok=True)
    args.output.write_text(json.dumps(result,indent=2),encoding='utf-8')
    print({k:{'passed':v['passed'],'total':v['total']} for k,v in result.items() if k!='source_audit'})
    print(result['source_audit'])
    if any(result[k]['passed']!=result[k]['total'] for k in ('adaptation','grading')): raise SystemExit(1)
