"""Authored contract probes against captured actual facts; no inference claims."""
import json
from pathlib import Path
import unittest

from railway_agent.workflow.l4_summary import parse_summary, compose_explanation


class L4SummaryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        fixtures = Path(__file__).resolve().parents[1] / 'fixtures'
        cls.context = json.loads((fixtures/'l4_actual_context_20261104.json').read_text(encoding='utf-8'))
        cls.actual = json.loads((fixtures/'l4_actual_summary_20261104.json').read_text(encoding='utf-8'))
        # Authored numeric-free current-contract sample, not a captured model run.
        cls.valid = {'overview': '候选方案通过本次项目程序验证，仍需人工复核并确认。',
                     'review_points': ['复核基准口径与边界条件', '展示明细不替代完整结构化时刻表']}

    def test_reject_metric_relabel_publication_and_reversed_constraint_claims(self):
        # Authored adversarial drafts against captured real facts, not model runs.
        for text in ('项目准点率52%。', '方案已确认提交并发布，可执行现场调度。',
                     '计划无需人工确认即可执行。', '尚未通过项目硬约束验证，需重新求解。'):
            with self.subTest(text=text):
                result, checked = compose_explanation({'overview': text, 'review_points': []}, self.context)
                self.assertFalse(checked['passed'], checked)
                self.assertEqual(result['response_type'], 'grounded_fallback')
                self.assertNotIn(text, result['natural_language_plan'])

    def test_legacy_numeric_summary_is_rejected_without_changing_fixture(self):
        result, checked = compose_explanation(self.actual, self.context)
        self.assertFalse(checked['passed'])
        self.assertEqual(result['response_type'], 'grounded_fallback')
        self.assertIn('定量信息', '\n'.join(checked['issues']))

    def test_current_summary_composition_preserves_exact_program_details(self):
        result, checked = compose_explanation(self.valid, self.context)
        self.assertTrue(checked['passed'], checked)
        self.assertEqual(result['response_type'], 'grounded_summary')
        for train, rows in self.context['train_adjustments'].items():
            self.assertIn(train, result['natural_language_plan'])
            for row in rows:
                self.assertIn(row['adjusted_departure'], result['natural_language_plan'])

    def test_single_candidate_requires_no_multi_candidate_comparison(self):
        from copy import deepcopy
        context = deepcopy(self.context)
        context['has_comparison'] = False
        context['comparison_summary'] = [next(c for c in context['comparison_summary'] if c.get('is_best'))]
        context['comparison_differences'] = []
        result, checked = compose_explanation(self.valid, context)
        self.assertTrue(checked['passed'], checked)
        self.assertEqual(result['comparison_analysis'], '')

    def test_multi_candidate_comparison_still_requires_all_candidates(self):
        from railway_agent.workflow.l4_grounding import check_draft, render_facts
        draft = dict(render_facts(self.context), response_type='json', feasibility_score=1.0)
        draft['comparison_analysis'] = '仅说明本次选中候选。'
        checked = check_draft(draft, self.context)
        self.assertFalse(checked['passed'])
        self.assertTrue(any('比较遗漏候选' in issue for issue in checked['issues']))

    def test_global_summary_is_not_attributed_to_last_train(self):
        result, checked = compose_explanation(self.valid, self.context)
        self.assertTrue(checked['passed'], checked)
        self.assertLess(result['natural_language_plan'].index(self.valid['overview']),
                        result['natural_language_plan'].index('【具体调整】'))

    def test_distinct_average_definitions_are_labeled_without_recomputing(self):
        from copy import deepcopy
        from railway_agent.workflow.l4_grounding import render_facts
        context=deepcopy(self.context);context['avg_delay_minutes']=75
        context.setdefault('high_speed_metrics',{})['fixed_population_avg_max_delay_minutes']=9
        result=render_facts(context)
        self.assertNotIn('上游平均指标',result['natural_language_plan'])
        self.assertEqual(context['avg_delay_minutes'],75)
        self.assertIn('固定列车集合平均最大出发延误9分钟',result['natural_language_plan'])
        self.assertIn('包含零延误列车',result['natural_language_plan'])
        self.assertIn('不超过300秒',result['natural_language_plan'])

    def test_reject_duplicate_keys_and_incomplete_json(self):
        self.assertEqual(parse_summary('{"overview":"a","overview":"b","review_points":[]}'), {})
        self.assertEqual(parse_summary('{"overview":"truncated'), {})
        self.assertFalse(compose_explanation({}, self.context)[1]['passed'])
        self.assertFalse(compose_explanation(None, self.context)[1]['passed'])
        self.assertFalse(compose_explanation([], self.context)[1]['passed'])

    def test_review_points_receive_the_same_claim_checks(self):
        for text in ('无需人工确认', '准点率５２％', '平均延误五分钟',
                     '百分之五十准点', 'PolicyEngine拒绝本次方案', '未通过项目准入'):
            with self.subTest(text=text):
                result, checked = compose_explanation(dict(self.valid, review_points=[text]), self.context)
                self.assertFalse(checked['passed'], checked)
                self.assertEqual(result['response_type'], 'grounded_fallback')

    def test_negative_authority_notices_and_nonquantitative_chinese_are_allowed(self):
        for text in ('方案尚未发布，仍需人工确认。', '不得直接发布，不授权现场执行。',
                     '项目验证已通过，待人工确认。', '规则门已通过但仍需人工确认。',
                     '候选方案已通过 L4 程序规则验证，仍需人工复核。',
                     '候选方案通过L4程序规则验证，仍需人工复核。',
                     '基准口径需进一步复核，说明与完整时刻表一并审阅。'):
            with self.subTest(text=text):
                result, checked = compose_explanation(dict(self.valid, overview=text), self.context)
                self.assertTrue(checked['passed'], checked)
                self.assertEqual(result['response_type'], 'grounded_summary')

    def test_receipt_identifies_model_text_even_when_discarded(self):
        from hashlib import sha256
        draft = dict(self.valid, overview='项目准点率52%。')
        result, checked = compose_explanation(draft, self.context)
        expected = sha256((draft['overview']+'\n'+'\n'.join(draft['review_points'])).encode()).hexdigest()
        self.assertEqual(checked['model_draft_sha256'],expected)
        self.assertNotIn('52%',result['natural_language_plan'])

    def test_bad_clock_metric_and_causal_claim_are_rejected(self):
        for text in ('到达99:59:00', '总延误999999分钟', '事故造成全部延误', '全网最优',
                     '求解器兼容基准但基准不兼容', '基准图合法'):
            with self.subTest(text=text):
                result, checked = compose_explanation({'overview': text, 'review_points': []}, self.context)
                self.assertFalse(checked['passed'])
                self.assertEqual(result['response_type'], 'grounded_fallback')

    def test_type_length_and_unknown_field_constraints(self):
        for draft in ({'overview': 'a'*181, 'review_points': []},
                      {'overview': '复核', 'review_points': {}},
                      {'overview': '复核', 'review_points': ['  ']},
                      {'overview': '复核', 'review_points': [], 'score': 1}):
            self.assertFalse(compose_explanation(draft, self.context)[1]['passed'])


if __name__ == '__main__':
    unittest.main()
