import json
import sys
from pathlib import Path

if __name__=='__main__':
    if len(sys.argv)!=3: raise SystemExit('Supply baseline and improved JSON paths')
    a,b=[json.loads(Path(p).read_text()) for p in sys.argv[1:]]
    if (a['profile'],b['profile'])!=('baseline','improved') or a['k']!=b['k'] or [(q['id'],q['query'],q['relevant']) for q in a['queries']]!=[(q['id'],q['query'],q['relevant']) for q in b['queries']]:
        raise SystemExit('Reports are not comparable')
    print('Metric                         Baseline    Improved    Delta')
    for key,x in a['macro'].items():
        y=b['macro'][key]; print(f'{key:30s} {x:9.3f} {y:11.3f} {y-x:+9.3f}')
    x,y=a['mean_warm_query_ms'],b['mean_warm_query_ms']; print(f'{"mean_warm_query_ms":30s} {x:9.3f} {y:11.3f} {y-x:+9.3f}')
