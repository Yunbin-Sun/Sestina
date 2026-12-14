from collections import Counter
from itertools import combinations
import unittest
from statistics import fmean
from panels import rare, cell, views
from common import read, group
from validation import exact
from tgvp.projection import entropy
from tgvp.fences import strip_fence

class StatisticalChecks(unittest.TestCase):
    def test_hypergeometric_against_enumeration(self):
        classes='aaaabbccd'
        for m in range(2,len(classes)+1):
            self.assertAlmostEqual(rare(tuple(Counter(classes).values()),m),
                                   fmean(entropy(v) for v in combinations(classes,m)))
    def test_singleton_penalty(self):
        data=[dict(repeat=i,lenient='A' if i<5 else '',failed=str(int(i>2))) for i in range(1,6)]
        result=cell(data,'lenient')
        self.assertEqual((result['n'],result['m'],result['conditional']),(4,2,0))
        self.assertAlmostEqual(result['exec'],entropy('aabcd'))
    def test_exact_flip(self):
        self.assertEqual(exact({'a':-1,'b':-1,'c':0}),.5)
        self.assertEqual(exact({'a':0}),1)
    def test_reuse(self):
        v=views(read('slots'))
        self.assertEqual(len(group(v['all36'],'model','arm','task','repeat')),len(v['all36']))
        self.assertFalse(any(r['task'].startswith('search') for r in v['all30']))
    def test_fence_only(self):
        raw='```json\n{ "a": 1, "a":2 }\n```'
        self.assertEqual(strip_fence(raw),raw[8:-4])
        self.assertEqual(strip_fence(raw+' extra'),raw+' extra')
