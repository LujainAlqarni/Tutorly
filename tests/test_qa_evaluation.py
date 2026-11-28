import unittest
from evaluation.qa.metrics import rank_metrics, summarize
from evaluation.qa.offline_evaluation import evaluate
from evaluation.qa.corpus import load_benchmark

class EvaluationTests(unittest.TestCase):
    def test_first_rank(self):
        self.assertEqual(rank_metrics(['a','b','c'],['a']),dict(source_precision_at_k=1/3,source_recall_at_k=1,hit_at_k=1,mrr_at_k=1))
    def test_rank_and_recall(self):
        result=rank_metrics(['x','a','b'],['a','b','c'])
        self.assertEqual(result['source_recall_at_k'],2/3)
        self.assertEqual(result['mrr_at_k'],.5)
    def test_duplicate_units_not_double_counted(self):
        self.assertEqual(rank_metrics(['a','a','a'],['a'])['source_precision_at_k'],1/3)
    def test_no_retrieval(self):
        self.assertTrue(all(v==0 for v in rank_metrics([],['a']).values()))
    def test_cutoff(self):
        self.assertEqual(rank_metrics(['x','y','z','a'],['a'])['hit_at_k'],0)
    def test_invalid_gold(self):
        with self.assertRaises(ValueError): rank_metrics(['a'],[])
    def test_invalid_k(self):
        with self.assertRaises(ValueError): rank_metrics(['a'],['a'],0)
    def test_macro_mean(self):
        self.assertEqual(summarize([{'a':1},{'a':0}]),{'a':.5})
    def test_empty_summary(self):
        with self.assertRaises(ValueError): summarize([])
    def test_query_ids_unique(self):
        ids=[x['id'] for x in load_benchmark()['queries']]
        self.assertEqual(len(set(ids)),len(ids))
    def test_exhaustive_adaptation(self):
        result=evaluate()['adaptation']
        self.assertEqual((result['passed'],result['total']),(96,96))
    def test_exhaustive_grading(self):
        result=evaluate()['grading']
        self.assertEqual((result['passed'],result['total']),(16,16))
