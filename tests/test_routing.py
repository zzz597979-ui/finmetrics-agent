"""Observe the distinction between a local rule miss and a request failure."""
import json
import unittest
from unittest.mock import patch

from agent import run
from course_v4 import BANK, execute, tables


class RoutingTests(unittest.TestCase):
    def test_no_api_on_local_rule(self):
        q = '斜率连续两期为 0.1、−0.2。求均值，若有自相关，按各期独立计算标准误有何风险？'
        with patch('agent.ask') as ask:
            for online in (True, False):
                answer = run(q, allowed=[], live=online)
                self.assertEqual(answer['routing']['path'], 'local_sequence')
                self.assertEqual(answer['model_attempts'], 0)
                self.assertIn('-0.05', answer['reply'])
            ask.assert_not_called()

    def test_no_match_depends_on_mode(self):
        q = '解释经济学中的条件期望。'
        with patch('agent.ask',return_value=(json.dumps({'text':'模拟回答'}),21)) as ask:
            local = run(q, allowed=[])
            self.assertEqual(local['model_attempts'], 0)
            self.assertIn('未调用模型', local['reply'])
            online = run(q, allowed=[], live=True)
            ask.assert_called_once()
            self.assertEqual(online['routing']['path'], 'model_text')
            self.assertEqual(online['model_calls'], 1)
            self.assertEqual(online['routing']['requests'][0]['outcome'], 'received')

    def test_request_failure_is_visible(self):
        with patch('agent.ask', side_effect=TimeoutError('test timeout')):
            item = run(BANK['Q17']['question'], allowed=[], live=True)
        self.assertEqual(item['model_attempts'], 1)
        self.assertEqual(item['model_calls'], 0)
        self.assertEqual(item['routing']['requests'], [
            {'phase':'plan','outcome':'failed','error_type':'TimeoutError'}])
        self.assertEqual(item['status'],'运行失败')

    def test_unique_is_also_returned_for_numeric_columns(self):
        paths = tables(allowed=['sales.csv'])
        spec = dict(file='sales.csv', op='describe', cols=['unit_price','product'])
        stats = execute(paths,spec)
        self.assertEqual(stats['unit_price']['unique'], 3)
        self.assertEqual(stats['product']['unique'], 3)
