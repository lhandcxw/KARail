"""Versioned, allowlisted domain result serialization; no pickle or dynamic imports."""
from datetime import date, datetime
from enum import Enum
import math

from pydantic import BaseModel

from models.preprocess_models import CanonicalDispatchRequest
from models.workflow_models import (AccidentCard, EvaluationReport, NetworkSnapshot,
                                   RollbackFeedback, StructuredOutput)


MODEL_FIELDS = {
    'L1': {'accident_card': AccidentCard},
    'snapshot': {'network_snapshot': NetworkSnapshot, 'canonical_request': CanonicalDispatchRequest},
    'L2': {}, 'L3': {},
    'L4': {'evaluation_report': EvaluationReport, 'rollback_feedback': RollbackFeedback,
           'structured_output': StructuredOutput},
}
CODEC_VERSION = 'karail_domain_stage_v1'


def _json_data(value):
    if isinstance(value, Enum):
        return _json_data(value.value)
    if value is None or isinstance(value, (str, bool, int)):
        return value
    if isinstance(value, float):
        if not math.isfinite(value):
            raise ValueError('Non-finite domain data cannot be checkpointed')
        return value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, dict):
        if any(not isinstance(key, str) for key in value):
            raise TypeError('Domain dictionary keys must be strings')
        return {key: _json_data(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_data(item) for item in value]
    raise TypeError(f'Unsupported domain checkpoint value: {type(value).__name__}')


def encode_result(stage: str, result: dict) -> dict:
    if stage not in MODEL_FIELDS or not isinstance(result, dict):
        raise ValueError('A known stage and dictionary result are required')
    if any(not isinstance(key, str) for key in result):
        raise TypeError('Domain result keys must be strings')
    fields = MODEL_FIELDS[stage]
    payload, models = {}, []
    for key, value in result.items():
        if isinstance(value, BaseModel):
            expected = fields.get(key)
            if expected is None or type(value) is not expected:
                raise TypeError(f'Unexpected domain model at {stage}.{key}')
            payload[key] = _json_data(value.model_dump(mode='json'))
            models.append(key)
        else:
            payload[key] = _json_data(value)
    return {'codec_version': CODEC_VERSION, 'stage': stage, 'payload': payload, 'models': models}


def decode_result(stage: str, record: dict) -> dict:
    if stage not in MODEL_FIELDS or not isinstance(record, dict):
        raise ValueError('Unknown domain stage')
    if record.get('codec_version') != CODEC_VERSION or record.get('stage') != stage:
        raise ValueError('Domain stage codec version or stage mismatch')
    payload, models = record.get('payload'), record.get('models')
    if not isinstance(payload, dict) or not isinstance(models, list):
        raise ValueError('Invalid domain result envelope')
    if any(not isinstance(key, str) or key not in MODEL_FIELDS[stage] or key not in payload for key in models):
        raise ValueError('Checkpoint model field is not allowlisted')
    if len(models) != len(set(models)):
        raise ValueError('Duplicate checkpoint model field')
    result = _json_data(payload)
    for key in models:
        result[key] = MODEL_FIELDS[stage][key].model_validate(result[key])
    return result
