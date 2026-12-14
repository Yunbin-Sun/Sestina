"""Collect exclusion keys from registered starts, screening and native catalogues."""
import json, hashlib
from pathlib import Path
from tgvp.native_task_catalog import screen_sha256

D = Path(__file__).resolve().parent
TASKS = ['click-checkboxes-large','click-checkboxes-soft','use-spinner','read-table-2','search-engine']

def family(t):
    return 'click-checkboxes' if t.startswith('click-checkboxes') else t

def collect():
    sources = {}
    rows = set()
    def walk(obj, src):
        if isinstance(obj, list):
            for o in obj:
                walk(o,src)
        if not isinstance(obj,dict):
            return
        t = obj.get('task')
        if t in TASKS and isinstance(obj.get('seed'),int):
            h = obj.get('first_screen_sha256') or obj.get('screen_sha256')
            screen = obj.get('first_screen')
            if not h and isinstance(screen,dict) and 'instruction' in screen and 'content' in screen:
                h = screen_sha256(screen)
            rows.add((t,obj['seed'],h or '',src))
        for v in obj.values():
            if isinstance(v,(list,dict)):
                walk(v,src)
    files = set(Path('configs').glob('*.json'))
    files.update(Path('正式设计').glob('*.json'))
    files.add(Path('paper_polished/sestina/analysis/kbs_rev2/E2b_screens.json'))
    for pattern in ['**/instances.json','**/prescreen.json','**/development-starts.json',
                    '**/screening.json','**/candidate-screening.json','**/candidate-dispositions.json',
                    '**/verified-starts.json','**/development_exclusions.json']:
        files.update(Path('runs').glob(pattern))
    for p in sorted(files):
        b = p.read_bytes()
        n = len(rows)
        walk(json.loads(b),str(p))
        if len(rows)>n:
            sources[str(p)] = hashlib.sha256(b).hexdigest()
    assert len({h for t,s,h,p in rows if t=='use-spinner' and h and 'prescreen' in p}) == 20
    return dict(files=sources, starts=sorted(rows))

if __name__=='__main__':
    (D/'history.json').open('x').write(json.dumps(collect(),ensure_ascii=False,indent=1)+'\n')
