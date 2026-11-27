"""Durable memory worker: python -m orchestration.memory_worker --database PATH --watch."""
from contextlib import nullcontext
import json
import re

from agents.memory_extractor import MemoryUpdate, SYSTEM
from database.context_memory import ContextError, ContextRepository
from .context import PromptBudget


class MemoryWorker:
    def __init__(self, repository, extractor, *, budget=None, history=None, max_chunks=4):
        if type(max_chunks) is not int or not 1<=max_chunks<=100:
            raise ValueError('max_chunks must be in 1..100')
        self.repository=repository;self.extractor=extractor
        self.budget=budget or PromptBudget();self.history=history;self.max_chunks=max_chunks

    @staticmethod
    def _model_point(point):
        return {k:point[k] for k in ('kind','text','evidence')}

    @staticmethod
    def _model_item(item):
        return {k:item[k] for k in ('key','action','evidence')}

    def _initial(self, job, data):
        if data['checkpoint']:
            return data['checkpoint']
        items=[dict(key=r['memory_key'],action='remember',source_sequence=r['source_sequence'],
                    evidence=dict(message_id=r['source_message_id'],quote=r['value']))
               for r in self.repository.current_items(job['conversation_id'])]
        return dict(base_revision=data['memory']['revision'],cursor_sequence=data['memory']['through_sequence'],
                    cursor_offset=0,summary=json.loads(data['memory']['summary_json']),items=items)

    def _payload(self, checkpoint, rows):
        payload=dict(previous_summary=[self._model_point(p) for p in checkpoint['summary']],
                     remembered_items=[self._model_item(i) for i in checkpoint['items']],new_messages=[])
        def encoded():return json.dumps(payload,ensure_ascii=False,separators=(',',':'))
        # Derived summaries can be compressed further without deleting original history.
        while not self.budget.fits(SYSTEM,encoded(),MemoryUpdate) and payload['previous_summary']:
            payload['previous_summary'].pop(0)
        if not self.budget.fits(SYSTEM,encoded(),MemoryUpdate):
            raise ContextError('MEMORY_INPUT_TOO_LARGE','Memory policy cannot fit required structured input')
        cursor=checkpoint['cursor_sequence'];offset=checkpoint['cursor_offset']
        for row in rows:
            start=offset if row['sequence']==cursor else 0
            while start<len(row['content']):
                count=min(4000,len(row['content'])-start)
                while count:
                    fragment=dict(message_id=row['message_id'],sequence=row['sequence'],role=row['role'],
                                  text=row['content'][start:start+count],offset=start)
                    payload['new_messages'].append(fragment)
                    if self.budget.fits(SYSTEM,encoded(),MemoryUpdate):break
                    payload['new_messages'].pop();count//=2
                if not count:
                    if not payload['new_messages']:
                        raise ContextError('MEMORY_INPUT_TOO_LARGE','Memory policy cannot fit a message fragment')
                    return payload,cursor,offset
                start+=count
                cursor=row['sequence'];offset=start if start<len(row['content']) else 0
                if len(payload['new_messages'])>=100:return payload,cursor,offset
        return payload,cursor,offset

    def _validate(self, job, output, payload, checkpoint):
        update=MemoryUpdate.model_validate(output.model_dump() if hasattr(output,'model_dump') else output)
        allowed={}
        for point in payload['previous_summary']+payload['remembered_items']:
            proof=point['evidence'];allowed.setdefault(proof['message_id'],[]).append(proof['quote'])
        fragments={}
        for row in payload['new_messages']:
            parts=fragments.setdefault(row['message_id'],[])
            if parts and parts[-1][0]+len(parts[-1][1])==row['offset']:
                parts[-1]=(parts[-1][0],parts[-1][1]+row['text'])
            else:parts.append((row['offset'],row['text']))
        for message_id,parts in fragments.items():
            allowed.setdefault(message_id,[]).extend(text for _,text in parts)
        def validate(value, user_only=False):
            result=value.model_dump();proof=result['evidence']
            if not any(proof['quote'] in text for text in allowed.get(proof['message_id'],[])):
                raise ContextError('MEMORY_EVIDENCE_INVALID','Memory quote was not present in supplied input')
            source=self.repository.evidence(job['conversation_id'],proof['message_id'])
            if not source or proof['quote'] not in source['content'] or (user_only and source['role']!='user'):
                raise ContextError('MEMORY_EVIDENCE_INVALID','Memory source is not an owned completed message')
            result['source_sequence']=source['sequence']
            return result
        summary=[validate(point) for point in update.summary]
        summary.sort(key=lambda point:point['source_sequence'])
        while len(json.dumps(summary,ensure_ascii=False).encode())>6000:
            summary.pop(0)
        folded={item['key']:item for item in checkpoint['items']}
        for item in update.items:
            result=validate(item,True);old=folded.get(result['key'])
            if old and old['source_sequence']==result['source_sequence'] and old['action']!=result['action']:
                raise ContextError('MEMORY_EVIDENCE_INVALID','Contradictory actions for one source statement')
            if not old or result['source_sequence']>=old['source_sequence']:
                folded[result['key']]=result
        return summary,list(folded.values())

    def run_once(self):
        job=self.repository.claim_job()
        if job is None:return None
        scope=self.history.span('memory','compact_conversation',metadata={'memory_job_id':job['job_id'],
            'conversation_id':job['conversation_id']}) if self.history else nullcontext()
        checkpoint=None
        try:
            with scope:
                for _ in range(self.max_chunks):
                    data=self.repository.job_data(job,recent_turns=self.budget.policy.recent_turns)
                    checkpoint=self._initial(job,data)
                    if not data['rows']:
                        through=max(data['memory']['through_sequence'],data['cutoff'])
                        self.repository.commit_job(job,through=through,summary=checkpoint['summary'],
                                                   items=checkpoint['items'] if through>data['memory']['through_sequence'] else [])
                        return dict(job_id=job['job_id'],state='succeeded')
                    payload,cursor,offset=self._payload(checkpoint,data['rows'])
                    self.repository.checkpoint(job,checkpoint)  # Renew/fence before a bounded provider call.
                    output=self.extractor.update(json.dumps(payload,ensure_ascii=False,separators=(',',':')),
                                                 output_tokens=self.budget.policy.output_tokens)
                    summary,items=self._validate(job,output,payload,checkpoint)
                    checkpoint=dict(checkpoint,cursor_sequence=cursor,cursor_offset=offset,summary=summary,items=items)
                    self.repository.checkpoint(job,checkpoint)
                self.repository.checkpoint(job,checkpoint,release=True)
                return dict(job_id=job['job_id'],state='checkpointed')
        except BaseException as error:
            if not isinstance(error,Exception):
                try:self.repository.checkpoint(job,checkpoint or json.loads(job['checkpoint_json']),release=True)
                except Exception:pass
                raise
            code=error.code if isinstance(error,ContextError) else 'MEMORY_UPDATE_FAILED'
            if not re.fullmatch('[A-Z][A-Z0-9_]{0,63}',code):code='MEMORY_UPDATE_FAILED'
            try:
                state=self.repository.fail_job(job,code)
            except ContextError:
                state='stale'  # A newer worker owns the lease; never overwrite it.
            return dict(job_id=job['job_id'],state='retry_pending' if state=='pending' else state,error_code=code)

    def drain(self, *, max_jobs=10):
        if type(max_jobs) is not int or not 1<=max_jobs<=1000:
            raise ValueError('max_jobs must be in 1..1000')
        results=[]
        for _ in range(max_jobs):
            result=self.run_once()
            if result is None:break
            results.append(result)
        return results


def main():
    import argparse
    import time
    from agents.memory_extractor import MemoryExtractor
    from agents.openrouter_client import OpenRouterClient
    from database.connection import DB_PATH
    from database.history import HistoryRepository
    from .tracing import ExecutionHistory
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--database',default=str(DB_PATH))
    parser.add_argument('--watch',action='store_true',help='Run continuously; process-owned leases recover interrupted work')
    parser.add_argument('--max-jobs',type=int,default=10)
    args=parser.parse_args()
    client=OpenRouterClient()
    history=ExecutionHistory(HistoryRepository(args.database),model=client.model)
    client.usage_observer=history.record_usage
    worker=MemoryWorker(ContextRepository(args.database),MemoryExtractor(client),history=history)
    try:
        while True:
            results=worker.drain(max_jobs=args.max_jobs)
            for result in results:print(json.dumps(result),flush=True)
            if not args.watch:break
            if not results:time.sleep(2)
    except KeyboardInterrupt:
        return


if __name__=='__main__':main()
