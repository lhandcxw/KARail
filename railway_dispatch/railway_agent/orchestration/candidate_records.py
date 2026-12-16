"""Encode, select and fingerprint candidates without opening a graph or checkpoint."""
from harness.workspace_store import digest
from railway_agent.workflow.dispatch_rules import checked_candidate_index
from .codec import decode_result, encode_result


def public_candidate(candidate):
    """Use the same allowlisted codecs for HTTP as for checkpoint writes."""
    payload={'identity':candidate['identity']}
    payload.update(encode_result('L1',{'accident_card':candidate['accident_card']})['payload'])
    payload.update(encode_result('snapshot',{'network_snapshot':candidate['network_snapshot']})['payload'])
    for stage in ('L2','L3','L4'):
        key=stage.lower()+'_result'
        if key in candidate:payload[key]=encode_result(stage,candidate[key])['payload']
    return payload


def candidate_digest(candidate):
    return digest({'identity': candidate['identity'],
        'schedule': candidate['l3_result']['skill_execution_result']['optimized_schedule'],
        'validation': candidate['l4_result']['validation_result'],
        'policy': candidate['l4_result']['policy_decision']})


def staged_candidate(state):
    """Decode the shared snapshot/L3/L4 output of rolling and manual graphs."""
    from models.workflow_models import AccidentCard

    outputs = state['outputs']
    source = outputs['snapshot']
    return {'identity': state['identity'],
            'accident_card': AccidentCard.model_validate(source['card']),
            'network_snapshot': decode_result('snapshot', source['snapshot'])['network_snapshot'],
            'l3_result': decode_result('L3', outputs['L3']),
            'l4_result': decode_result('L4', outputs['L4'])}


def decode_iteration(record):
    return {f'{stage.lower()}_result': decode_result(stage, record[stage]) for stage in ('L2', 'L3', 'L4')}


def selected_candidate(state):
    control = state.get('dispatch', {})
    if control.get('status') not in ('awaiting_confirmation','completed'):
        raise ValueError('No admitted candidate is waiting for confirmation')
    reference = control['candidate_ref']
    if reference['kind'] == 'iteration':
        history = control['history']
        index = checked_candidate_index(reference.get('index'), len(history))
        result = decode_iteration(history[index])
    elif reference['kind'] == 'terminal':
        result = {'l2_result': {}, 'l3_result': decode_result('L3', state['outputs']['terminal_L3']),
                  'l4_result': decode_result('L4', state['outputs']['terminal_L4'])}
    else:
        raise ValueError('Unknown candidate reference')
    return {'identity': state['identity'],
            'accident_card': decode_result('L1', state['outputs']['L1'])['accident_card'],
            'network_snapshot': decode_result('snapshot', state['outputs']['snapshot'])['network_snapshot'], **result}
