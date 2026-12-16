from datetime import datetime, timezone
import threading
import unittest

from models.workflow_models import AccidentCard, EvaluationReport, NetworkSnapshot, RollbackFeedback
from railway_agent.orchestration.codec import decode_result, encode_result


class DomainCodecTests(unittest.TestCase):
    def test_domain_objects_restore_types_and_datetime(self):
        card = AccidentCard(fault_type='fixture', scene_category='突发故障',
                            start_time=datetime(2026, 11, 4, tzinfo=timezone.utc), is_complete=True)
        restored = decode_result('L1', encode_result('L1', {'accident_card': card, 'fact_evidence': {'source': 'fixture'}}))
        self.assertIsInstance(restored['accident_card'], AccidentCard)
        self.assertEqual(restored['accident_card'].start_time, card.start_time)
        snapshot = NetworkSnapshot(snapshot_time=card.start_time)
        result = decode_result('snapshot', encode_result('snapshot', {'network_snapshot': snapshot}))
        self.assertIsInstance(result['network_snapshot'], NetworkSnapshot)
        self.assertEqual(result['network_snapshot'], snapshot)

    def test_evaluation_and_feedback_restore_without_changing_minutes(self):
        result = {'evaluation_report': EvaluationReport(solution_id='fixture', is_feasible=False),
                  'rollback_feedback': RollbackFeedback(needs_rerun=True),
                  'validation_result': {'is_valid': False}, 'metric_minutes': 1.5}
        restored = decode_result('L4', encode_result('L4', result))
        self.assertEqual(restored, result)

    def test_version_stage_and_model_field_validation(self):
        record = encode_result('L1', {'accident_card': AccidentCard(fault_type='fixture', scene_category='突发故障')})
        with self.assertRaises(ValueError):
            decode_result('L2', record)
        record['codec_version'] = 'unknown'
        with self.assertRaises(ValueError):
            decode_result('L1', record)
        record = encode_result('L3', {'value': {}})
        record['models'] = ['value']
        with self.assertRaises(ValueError):
            decode_result('L3', record)

    def test_process_state_nonfinite_metrics_and_unknown_models_are_rejected(self):
        for value in (threading.Lock(), float('inf'), float('nan')):
            with self.subTest(type=type(value).__name__), self.assertRaises((TypeError, ValueError)):
                encode_result('L3', {'value': value})
        with self.assertRaises(TypeError):
            encode_result('L3', {'accident_card': AccidentCard(fault_type='fixture', scene_category='突发故障')})


if __name__ == '__main__':
    unittest.main()
