"""Program projection contracts; generated text is an explicit input fixture."""
import unittest
from railway_agent.workflow.planning_presentation import project_planning_explanation


class PlanningPresentationTests(unittest.TestCase):
    def fixture(self):
        return {'planner_decision':{'recommended_solvers':[{'solver':'fcfs'}],
            'optimization_objective':'min_total_delay','solver_scope':{'fixture':True},
            'agent_reasoning':'Oracle在1-3分钟分桶内胜率最高，已验证可行',
            'objective_reasoning':'未经核对的原文说明','fallback_plan':'生成的后备说明'},
            'tool_evidence':{'actual_record':'fixture'}}

    def test_generated_claims_are_archived_but_not_projected_as_plan_facts(self):
        raw = self.fixture()
        projected = project_planning_explanation(raw)
        self.assertFalse(projected['planning_explanation']['generated_claims_admitted'])
        self.assertEqual(projected['planning_explanation']['generated_text']['agent_reasoning'],raw['planner_decision']['agent_reasoning'])
        self.assertNotIn('Oracle',projected['planner_decision']['agent_reasoning'])
        self.assertIn('fcfs',projected['planner_decision']['agent_reasoning'])
        self.assertIn('最小化列车总延误',projected['planner_decision']['agent_reasoning'])
        self.assertEqual(projected['tool_evidence'],raw['tool_evidence'])
        self.assertIn('Oracle',raw['planner_decision']['agent_reasoning'])

    def test_explicit_objective_and_solver_decision_are_preserved(self):
        raw = self.fixture()
        raw['planner_decision']['optimization_objective']='min_max_delay'
        projected = project_planning_explanation(raw,explicit_objective='min_max_delay')
        self.assertEqual(projected['planner_decision']['recommended_solvers'],raw['planner_decision']['recommended_solvers'])
        self.assertEqual(projected['planner_decision']['optimization_objective'],'min_max_delay')
        self.assertEqual(projected['planner_decision']['objective_reasoning'],'调用方明确指定优化目标')
