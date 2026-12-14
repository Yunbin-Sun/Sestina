from fractions import Fraction as F
from pathlib import Path
from collections import defaultdict
import json,csv,sys,os
from dataclasses import replace
from scipy.stats import beta
from history import D,TASKS,screen_sha256
from sample import verify
from tgvp.miniwob_env import Control,PointerControl,PageView,catalog_screen
from tgvp.template_planning import Template,RequiredSlot,understand_task
from tgvp import template_retrieval as tr

RULES={'Slot-only':(0,0,70),'original':(6,1,70),'optimized':(4,3,80)}
GOLD={TASKS[0]:'checkbox-select-and-submit',TASKS[2]:'adjust-spinner-and-submit'}

def library():
    lib=tr.load_library(D/'E2b_frozen.json')
    assert lib.sha256=='5ea2448b99f8db32338446b671e7408b3bb75bf0991d57322bf3b6e2c55f10b9'
    extra=[]
    for x in json.loads((D/'E2b_competitors.json').read_bytes()):
        t=Template(x['id'],'probe1',x['intent'],x['description'],
                   tuple(RequiredSlot(k,v) for k,v in x['slots'].items()),
                   tuple(x['capabilities']),x['output'],(),None,None)
        extra.append(tr.LibraryTemplate(t,(),''))
    large=replace(lib,templates=lib.templates+tuple(extra))
    assert len({t.template.id for t in large.templates})==12
    return lib,large

def metric(groups):
    if any(not g for g in groups):
        return ('NA',)*3
    tail=.025/sum(map(len,groups))
    est=lo=hi=0
    for g in groups:
        total=sum(map(len,g.values()))
        for obs in g.values():
            x,n=sum(obs),len(obs)
            weight=n/total/len(groups)
            est+=weight*x/n
            lo+=weight*(beta.ppf(tail,x,n-x+1) if x else 0)
            hi+=weight*(beta.ppf(1-tail,x+1,n-x) if x<n else 1)
    return est,lo,hi

def summarize(rows):
    for rule in RULES:
        for task in ['all']+TASKS:
            obs={k:defaultdict(list) for k in ['match','reject','false_admit','overall_reject','overall_wrong']}
            for r in rows:
                if r['rule']!=rule or task not in ['all',r['task']]:
                    continue
                t,g,a=r['task'],r['gold'],r['admitted']
                if g:
                    obs['match'][t].append(a==g)
                else:
                    obs['reject'][t].append(not a)
                    obs['false_admit'][t].append(bool(a))
                obs['overall_reject'][t].append(not a)
                obs['overall_wrong'][t].append(bool(a) and a!=g)
            for k in [*obs,'BA']:
                groups=[obs['match'],obs['reject']] if k=='BA' else [obs[k]]
                num,den=['/'.join(str(sum(fn(v) for v in g.values())) for g in groups) for fn in (sum,len)]
                est,l,u=metric(groups)
                yield dict(rule=rule,task=task,metric=k,numerator=num,denominator=den,estimate=est,lower=l,upper=u)

def save(p,rows):
    with p.open('x') as f:
        w=csv.DictWriter(f,fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

def run(sample,out,model_dir):
    verify(D/'FROZEN.sha256',D)
    verify(D/'ENGINE.sha256',Path('.'))
    verify(sample/'SAMPLE.sha256',sample)
    import torch
    torch.set_num_threads(1)
    lib,large=library()
    model=tr.MiniLMSemantic(model_dir,lib)
    texts=tuple(x.template.description for x in large.templates[3:])
    model.embeddings.update(zip(texts,model._embeddings(texts),strict=True))
    rows=[]
    feats=[]
    for x in json.loads((sample/'pages.json').read_bytes()):
        t,p=x['task'],x['page']
        page=PageView(0,p['instruction'],tuple(PointerControl(**(c|dict(center=tuple(c['center']))))
                       if 'center' in c else Control(**c) for c in p['controls']))
        assert screen_sha256(catalog_screen(t,page))==x['sha256']
        scores=tr.score_candidates(understand_task(page),large,model)
        key=dict(task=t,seed=x['seed'],gold=GOLD.get(t,''),intent=scores.intent)
        for s in scores.candidates:
            feats.append(dict(**key,id=s.template_id,S=str(s.semantic),C=str(s.slot),R=str(s.structure)))
        for rule,(w,alpha,tau) in RULES.items():
            pool=replace(scores,candidates=tuple(replace(s,base=(w*s.semantic+(10-w)*s.slot)/10) for s in scores.candidates))
            ranked=tr.rank_candidates(pool,F(alpha,10))
            a=tr.accepted_candidate(ranked,F(tau,100))
            c=ranked.candidates
            rows.append(dict(**key,rule=rule,top=c[0].template_id if c else '',score=float(c[0].total) if c else '',
                             tie=int(len(c)>1 and c[0].total==c[1].total),admitted=a.template_id if a else ''))
    out.mkdir()
    save(out/'features.csv',feats)
    save(out/'predictions.csv',rows)
    save(out/'metrics.csv',list(summarize(rows)))

if __name__=='__main__':
    os.environ.update(HF_HUB_OFFLINE='1',TRANSFORMERS_OFFLINE='1',TOKENIZERS_PARALLELISM='false')
    run(*map(Path,sys.argv[1:]))
