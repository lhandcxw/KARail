"""Aggregate recorded model events; missing counts remain unknown."""
def summarize_model_events(events):
    calls={}
    for event in events:
        payload=event['payload'];identifier=payload.get('call_id')
        if not isinstance(identifier,str):continue
        entry=calls.setdefault(identifier,{'run_id':event['run_id'],'start':None,'end':None})
        entry['start' if payload.get('status')=='running' else 'end']=payload
    rows=[]
    for identifier,entry in calls.items():
        record=entry['end'] or entry['start'] or {}
        rows.append({'call_id':identifier,'run_id':entry['run_id'],'route':record.get('route'),
            'stage':record.get('stage'),
            'execution_context':record.get('execution_context'),
            'status':record.get('status'),'input_tokens':record.get('input_tokens'),
            'output_tokens':record.get('output_tokens'), 'generation_seconds':record.get('generation_seconds'),
            'max_new_tokens':record.get('max_new_tokens'),'context_budget':record.get('context_budget')})
    def known_sum(key):return sum(row[key] for row in rows if isinstance(row.get(key),(int,float)))
    return {'coverage':'recorded_task_events_only','recorded_calls':len(rows),
        'unfinished_calls':sum(row['status']=='running' for row in rows),
        'known_input_tokens':known_sum('input_tokens'),'known_output_tokens':known_sum('output_tokens'),
        'calls_with_unknown_output_tokens':sum(row['output_tokens'] is None for row in rows),
        'known_generation_seconds':known_sum('generation_seconds'),
        'estimated_cost':None,'cost_basis':'local_execution_no_price_configuration','calls':rows}
