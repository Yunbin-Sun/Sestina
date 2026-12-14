import hashlib, json, os, sys
from dataclasses import asdict
from pathlib import Path
from history import TASKS, D, family, screen_sha256
from tgvp.miniwob_env import MiniWoBSession, catalog_screen

def verify(manifest,root):
    for line in manifest.read_text().splitlines():
        h,p=line.split('  ',1)
        assert hashlib.sha256((root/p).read_bytes()).hexdigest()==h,p

def take(out):
    verify(D/'FROZEN.sha256',D)
    verify(D/'ENGINE.sha256',Path('.'))
    old=json.loads((D/'history.json').read_bytes())['starts']
    used={(t,s) for t,s,h,p in old}
    seen={(family(t),h) for t,s,h,p in old if h}
    space={}
    for n in range(-10,10):
        h=screen_sha256(dict(instruction=f'Select {n} with the spinner and hit Submit.',
                             content=dict(value=0,controls=['up','down'],button='Submit')))
        space[n]=[h,next(s for t,s,b,p in old if t=='use-spinner' and b==h and 'prescreen' in p)]
    out.mkdir()
    (out/'spinner.json').write_text(json.dumps(space,indent=2)+'\n')
    pages=[]
    with (out/'screening.jsonl').open('x') as log:
        for i,t in enumerate(TASKS):
            session=MiniWoBSession(t,data_mode='test')
            n=0
            try:
                print(t,session.versions,flush=True)
                for offset in range(50 if t=='use-spinner' else 1000):
                    s=1412000+1000*i+offset
                    r=dict(task=t,seed=s)
                    if (t,s) in used:
                        r['status']='seed_overlap'
                    else:
                        page=session.reset(s)
                        h=screen_sha256(catalog_screen(t,page))
                        r['sha256']=h
                        if (family(t),h) in seen:
                            r['status']='screen_overlap'
                        elif h!=screen_sha256(catalog_screen(t,session.reset(s))):
                            r['status']='unstable'
                        else:
                            seen.add((family(t),h))
                            used.add((t,s))
                            r['status']='retained'
                            pages.append(dict(**r,page=asdict(page),versions=session.versions))
                            n+=1
                    print(json.dumps(r),file=log,flush=True)
                    if n==(25 if i<2 else 50):
                        break
            finally:
                session.close()
            print(n,flush=True)
    (out/'pages.json').write_text(json.dumps(pages,ensure_ascii=False,indent=1)+'\n')
    (out/'SAMPLE.sha256').write_text(''.join(hashlib.sha256(p.read_bytes()).hexdigest()+'  '+p.name+'\n' for p in sorted(out.iterdir())))

if __name__=='__main__':
    os.environ.update(SE_OFFLINE='true',SE_AVOID_STATS='true')
    take(Path(sys.argv[1]))
