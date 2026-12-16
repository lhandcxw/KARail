"""Program-derived confirmed experience; generated rationale is not archived as fact."""
import json


def confirmed_episode(task,candidate):
    from scheduler_comparison.timetable_metrics import summarize_schedule
    from .candidate_records import candidate_digest
    from harness.contracts import TaskConflict
    if candidate_digest(candidate)!=task['summary'].get('candidate_sha256'):
        raise TaskConflict('经验候选与已核对摘要不一致')
    l4=candidate['l4_result']
    if (l4.get('validation_result') or {}).get('is_valid') is not True or l4.get('policy_decision',{}).get('decision')!='accept':
        raise TaskConflict('未准入候选不能作为已确认经验')
    card=candidate['accident_card'].model_dump(mode='json')
    skill=candidate['l3_result']['skill_execution_result'];metadata=skill.get('solver_metadata') or {}
    summary=summarize_schedule(skill['optimized_schedule'])
    metric_keys=('metric_contract_version','total_trains','affected_trains_count','total_delay_seconds',
                 'max_delay_seconds','fixed_population_avg_max_delay_seconds')
    facts={'scene_category':card['scene_category'],'fault_type':card['fault_type'],
        'location_code':card.get('location_code'),'affected_train_ids':card.get('affected_train_ids'),
        'event_time':card.get('start_time'),'incident_total_duration_minutes':card.get('expected_duration'),
        'objective':metadata.get('objective') or task['request'].get('optimization_objective'),
        'producer':candidate['l3_result'].get('producer','solver'),'method':skill.get('skill_name'),
        'metrics':{key:summary[key] for key in metric_keys},
        'metric_basis':'positive_departure_delay_from_original_timetable',
        'metric_interpretation':'includes_baseline_model_adjustments_not_incident_attribution',
        'model_scope':'MACROSCOPIC_RESEARCH_MODEL'}
    return {'contract_version':'karail_confirmed_memory_v1','candidate_sha256':task['summary']['candidate_sha256'],
        'workspace_id':task['workspace_id'],'input_version':task['input_version'],
        'constraint_profile_fingerprint':metadata.get('constraint_profile_fingerprint'),
        'advisory_only':True,'current_incident_fact_authority':False,
        'facts':facts,'content':json.dumps(facts,ensure_ascii=False,sort_keys=True)}
