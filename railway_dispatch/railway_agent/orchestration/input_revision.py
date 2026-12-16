"""Build versioned human input without rewriting any original utterance."""
UNCHANGED = object()
OBJECTIVES = (None,'min_total_delay','min_max_delay','min_avg_delay')


def revised_request(task, user_input, *, objective=UNCHANGED):
    if not isinstance(user_input,str) or not user_input.strip() or len(user_input)>8000:
        raise ValueError('纠正原文须为非空字符串且不超过8000字符')
    old = task['request']
    selected = old.get('optimization_objective') if objective is UNCHANGED else objective
    if selected not in OBJECTIVES:raise ValueError('不支持的优化目标')
    history = list(old.get('prior_user_inputs',[]))+[old['user_input']]
    if len(history)>64:raise ValueError('输入版本上下文超过首版64条上限，须核对并登记新的完整任务')
    request = {'user_input':user_input,'enable_rag':old.get('enable_rag',True),'prior_user_inputs':history}
    if selected is not None:request['optimization_objective']=selected
    return request
