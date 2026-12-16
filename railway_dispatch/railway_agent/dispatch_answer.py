"""Project workflow results into Agent replies without running solvers or updating sessions."""


def _unsuccessful_reply(workflow_result, incomplete_template):
    # 区分信息不完整与真正失败
    debug_trace = getattr(workflow_result, "debug_trace", None)
    if not isinstance(debug_trace, dict):
        debug_trace = {}
    missing_info = debug_trace.get("missing_info", [])
    if missing_info:
        # 优先使用LLM生成的自然语言追问，回退到模板消息
        clarification = debug_trace.get("clarification_question", "")
        chat_msg = clarification if clarification else incomplete_template.format(missing=", ".join(missing_info))
        return {
            "success": True,
            "mode": "incomplete",
            "needs_more_info": True,
            "missing_fields": missing_info,
            "ui_action": "render_chat",
            "chat_message": chat_msg,
            "accident_card": debug_trace.get("accident_card", {}),
            "knowledge_contexts": debug_trace.get("knowledge_contexts", {}),
            "fact_evidence": debug_trace.get("fact_evidence"),
            "message": workflow_result.message,
        }
    return {
        "success": False,
        "mode": "heavy",
        "message": f"工作流执行失败: {workflow_result.message}",
        "knowledge_contexts": debug_trace.get("knowledge_contexts", {}),
        "fact_evidence": debug_trace.get("fact_evidence"),
        # Preserve existing rejection evidence for the Web error path.
        # Missing records remain missing; this never grants admission.
        **{key: debug_trace[key] for key in
           ('policy_decision', 'validation_result', 'explanation_admitted',
            'explanation_validation', 'planner_tool_evidence') if key in debug_trace},
    }


def _reasoning(trace, accident_card_data, policy_decision):
    decision_value = "unknown"
    if isinstance(policy_decision, dict):
        decision_value = policy_decision.get("decision", "unknown")
    elif hasattr(policy_decision, "decision"):
        decision_value = str(policy_decision.decision)

    # 提取L2规划决策中的Agent选择原因
    planner_decision = trace.get("planner_decision", {})
    agent_reasoning = ""
    l2_recommended_solver = "unknown"
    if isinstance(planner_decision, dict):
        agent_reasoning = planner_decision.get("agent_reasoning", "")
        l2_recommended_solver = planner_decision.get("preferred_solver", "")
    # 兜底：如果L2未给出求解器推荐，尝试从L3实际使用的求解器获取
    if not l2_recommended_solver or l2_recommended_solver == "unknown":
        l3_trace = trace.get("solver_result", {})
        if isinstance(l3_trace, dict):
            l2_recommended_solver = l3_trace.get("scheduler_name",
                l3_trace.get("skill_name", "fcfs"))
        if not l2_recommended_solver:
            l2_recommended_solver = "fcfs"

    reasoning_parts = [
        f"【场景识别】{accident_card_data.get('scene_category', '未知')} - {accident_card_data.get('fault_type', '未知')}",
        f"【位置信息】{accident_card_data.get('location_name', '未知')} ({accident_card_data.get('location_code', '未知')})",
        f"【影响列车】{', '.join(accident_card_data.get('affected_train_ids', []))}",
        f"【L2求解器推荐】{l2_recommended_solver}",
        f"【选择理由】{agent_reasoning}",
        f"【L4评估结果】{decision_value}"
    ]
    return "\n".join(reasoning_parts), agent_reasoning


def _comparison(trace):
    if trace.get("comparison_results"):
        return trace["comparison_results"]
    skill = trace.get("solver_result")
    if isinstance(skill, dict):
        if skill.get("comparison_results"):
            return skill["comparison_results"]
        if skill.get("strategies_tested"):
            return {
                "strategies_tested": skill["strategies_tested"],
                "best_solver": skill.get("best_scheduler", ""),
                "comparison_summary": skill.get("comparison_summary", ""),
                "results": skill.get("results", []),
            }
    return trace.get("comparison_results")


def _solver_fields(workflow_result, skill):
    """Use L3 for the selected solver and schedule. L4 owns published metrics."""
    solver = workflow_result.solver_result
    metrics = {}
    schedule = {}
    name = "unknown"
    message = workflow_result.message
    if isinstance(skill, dict) and skill.get("success"):
        metrics["affected_trains"] = skill.get("affected_trains", [])
        seconds = solver.solving_time_seconds if solver else skill.get("solving_time_seconds", 0)
        metrics["computation_time"] = round(seconds, 2)
        schedule = (solver.schedule if solver and isinstance(solver.schedule, dict)
                    else skill.get("optimized_schedule", {}))
        name = skill.get("scheduler_name", skill.get("solver", skill.get("skill_name", "unknown")))
        if solver:
            message = solver.error_message or message
    elif solver and solver.success:
        metrics["computation_time"] = round(solver.solving_time_seconds, 2)
        schedule = solver.schedule if isinstance(solver.schedule, dict) else {}
        name = solver.solver_type
        message = solver.error_message or message
    if name == "unknown" and isinstance(skill, dict):
        name = skill.get("scheduler_name", skill.get("skill_name", "fcfs"))
    return name, schedule, metrics, message


def dispatch_answer(workflow_result, *, incomplete_template):
    if not workflow_result.success:
        return _unsuccessful_reply(workflow_result, incomplete_template)

    trace = workflow_result.debug_trace
    accident_card_data = trace.get("accident_card", {})
    policy_decision = trace.get("policy_decision", {})
    reasoning, agent_reasoning = _reasoning(trace, accident_card_data, policy_decision)
    selected_solver, optimized_schedule, dispatch_metrics, skill_message = _solver_fields(
        workflow_result, trace.get("solver_result", {}))
    # 提取评估报告中的指标
    eval_report = trace.get("evaluation_report", {})
    eval_grade = "N"
    if hasattr(eval_report, "evaluation_grade"):
        eval_grade = eval_report.evaluation_grade
    elif isinstance(eval_report, dict):
        eval_grade = eval_report.get("evaluation_grade", "N")

    report_dict = eval_report.model_dump(mode='json') if hasattr(eval_report, 'model_dump') else eval_report or {}
    # Publish L4's computed values; absent rates must not become 100%.
    for key in ('total_delay_minutes', 'max_delay_minutes', 'avg_delay_minutes',
                'affected_trains_count', 'on_time_rate'):
        dispatch_metrics[key] = report_dict.get(key)
    report_meta = report_dict.get('metadata') or {}
    dispatch_metrics['fixed_population_avg_max_delay_minutes'] = report_meta.get(
        'fixed_population_avg_max_delay_minutes')

    return {
        "success": True,
        "mode": "heavy",
        "message": skill_message or workflow_result.message,
        "reasoning": reasoning,
        "accident_card": accident_card_data,
        "evaluation_report": eval_report,
        "natural_language_plan": trace.get("natural_language_plan", ""),
        "comparison_analysis": report_dict.get('counterfactual_summary', ''),
        "policy_decision": policy_decision,
        "validation_result": report_meta.get('validation_result'),
        "explanation_admitted": report_meta.get('explanation_admitted', False),
        "explanation_validation": report_meta.get('explanation_validation'),
        "planner_tool_evidence": trace.get('planner_tool_evidence', {}),
        "llm_response_type": report_meta.get('llm_response_type'),
        "operations_guide": trace.get("dispatcher_operations", {}),
        "dispatch_metrics": dispatch_metrics,
        "recognized_scenario": accident_card_data.get("scene_category", "unknown") if isinstance(accident_card_data, dict) else getattr(accident_card_data, "scene_category", "unknown"),
        "selected_skill": "dispatch_solve_skill",
        "selected_solver": selected_solver,
        "delay_statistics": dispatch_metrics,
        "optimized_schedule": optimized_schedule,
        "comparison_results": _comparison(trace),
        "eval_grade": eval_grade,
        "agent_reasoning": agent_reasoning,
        "knowledge_contexts": trace.get("knowledge_contexts", {}),
        "fact_evidence": trace.get("fact_evidence"),
    }
