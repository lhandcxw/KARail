"""Project program-verifiable planning fields without admitting generated claims."""
from copy import deepcopy

OBJECTIVE_LABELS = {'min_total_delay': '最小化列车总延误',
                    'min_max_delay': '最小化最大延误',
                    'min_avg_delay': '最小化列车最大延误均值'}


def project_planning_explanation(output, *, explicit_objective=None):
    result = deepcopy(output)
    decision = result['planner_decision']
    generated = {key: decision.get(key,'') for key in (
        'agent_reasoning','objective_reasoning','fallback_plan')}
    names = [row['solver'] for row in decision['recommended_solvers']]
    objective = decision['optimization_objective']
    label = OBJECTIVE_LABELS[objective]
    decision['agent_reasoning'] = ('本轮推荐求解器：' + '、'.join(names) + '；目标：' + label +
        '。适用范围以本轮输入契约为准，实际执行与准入以L3、L4结果为准。')
    decision['objective_reasoning'] = ('调用方明确指定优化目标' if explicit_objective is not None else
                                       '本轮规划目标：'+label+'（'+objective+'）')
    decision['fallback_plan'] = '求解失败交由L4诊断；后续重规划或人工等待由调度图路由。'
    result['planning_explanation'] = {
        'source': 'program_template', 'generated_claims_admitted': False,
        'generated_text': generated, 'confidence_calibrated': False,
        'evidence_basis': ['planner_decision.recommended_solvers',
                           'planner_decision.optimization_objective','planner_decision.solver_scope']}
    return result
