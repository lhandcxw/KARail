"""Bound templated input with actual tokenizer counts; never cut current facts."""
from copy import deepcopy
from contextlib import contextmanager
from contextvars import ContextVar

_HISTORY_BOUNDARY=ContextVar('karail_history_boundary',default=0)


@contextmanager
def history_boundary(index):
    token=_HISTORY_BOUNDARY.set(index)
    try:yield
    finally:_HISTORY_BOUNDARY.reset(token)


def current_history_boundary():return _HISTORY_BOUNDARY.get()


class ContextBudgetExceeded(ValueError):
    pass


def fit_context(messages,encode,*,total_limit,reserve_tokens,protected_from=0):
    if (isinstance(total_limit,bool) or not isinstance(total_limit,int) or total_limit<=0 or
            isinstance(reserve_tokens,bool) or not isinstance(reserve_tokens,int) or reserve_tokens<=0 or reserve_tokens>=total_limit):
        raise ContextBudgetExceeded('输入窗口与输出预留须为有效正整数，且输出预留小于窗口')
    if isinstance(protected_from,bool) or not isinstance(protected_from,int) or not 0<=protected_from<len(messages):
        raise ContextBudgetExceeded('须由调用方明确当前请求边界；默认全部消息受保护')
    original_boundary=protected_from
    selected=deepcopy(messages);removed=0;original=len(selected)
    while True:
        inputs,ids=encode(selected);count=int(ids.shape[-1])
        record={'contract_version':'karail_context_budget_v1','total_limit':total_limit,
            'reserve_tokens':reserve_tokens,'input_tokens':count,'original_messages':original,
            'selected_messages':len(selected),'removed_history_messages':removed,
            'protected_from_original':original_boundary,'selection':'explicit_history_prefix_complete_turns_only'}
        if count+reserve_tokens<=total_limit:return inputs,ids,record
        users=[index for index,message in enumerate(selected) if message.get('role')=='user']
        if len(users)<2 or users[1]>protected_from:
            raise ContextBudgetExceeded(f'当前事实与必需上下文需{count}输入token，输出预留{reserve_tokens}，超过窗口{total_limit}；未截断当前输入')
        first,second=users[:2]
        kept=[message for message in selected[first:second] if message.get('role') in ('system','developer')]
        count_removed=second-first-len(kept)
        removed+=count_removed;protected_from-=count_removed;selected=selected[:first]+kept+selected[second:]
