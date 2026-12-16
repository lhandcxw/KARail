"""Task-owned tool audit, retaining invocation identity independently of model IDs."""


def summarize_tool_events(events):
    calls={}
    for event in events:
        payload=event['payload'];identifier=payload.get('call_id')
        if not isinstance(identifier,str):continue
        key=payload.get('execution_id') or (event['run_id'],identifier)
        row=calls.setdefault(key,{'run_id':event['run_id'],'start':None,'end':None})
        row['start' if payload.get('status')=='running' else 'end']=payload
    rows=[]
    for row in calls.values():
        record=row['end'] or row['start'];fields=('execution_id','call_id','tool','stage','actor','access',
            'status','error_code','error','result_reason','outcome','cache_hit','source_call_id','seconds',
            'arguments','arguments_unavailable','result_contract','result_sha256','event_version','reference_qualification','execution_context')
        rows.append({**{field:record.get(field) for field in fields},'run_id':row['run_id'],
                     'has_start':row['start'] is not None,'has_terminal':row['end'] is not None})
    return {'coverage':'recorded_task_tool_events_only','recorded_calls':len(rows),
        'unfinished_calls':sum(not row['has_terminal'] for row in rows),
        'failed_calls':sum(row['status']=='failed' for row in rows),
        'canceled_or_timed_out_calls':sum(row['status']=='canceled_or_timed_out' for row in rows),
        'cache_hits':sum(row['cache_hit'] is True for row in rows),'calls':rows}
