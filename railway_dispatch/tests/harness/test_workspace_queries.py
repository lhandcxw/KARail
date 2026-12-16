"""Version/isolation contracts with explicitly constructed timetable fixtures."""
from datetime import date
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from types import SimpleNamespace

from harness.task_store import TaskConflict, TaskStore
from models.data_models import Train, Station
from railway_agent.adapters.skill_registry import SkillRegistry
from railway_agent.orchestration.effective_workspace import EffectiveWorkspace
from railway_agent.orchestration.workspace_queries import CommittedTimetableProvider, timetable_read_scope
from solver.rolling_horizon import ScheduleState


class WorkspaceQueryTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.store = TaskStore(self.root/'tasks.sqlite3')
        self.trains = [Train(train_id='fixture', schedule={'stops': [{
            'station_code': 'A', 'station_name': '甲', 'arrival_time': '08:00:00',
            'departure_time': '08:01:00', 'stop_duration': 60}]})]
        self.stations = [Station(station_code='A', station_name='甲')]
        self.provider = CommittedTimetableProvider(self.store, self.root,
            lambda: (self.trains, self.stations), service_date=lambda: date(2026, 11, 5))
        self.workspace = EffectiveWorkspace(self.store, self.root, self.trains, self.stations,
                                            service_date=date(2026, 11, 5))
        self.initial = self.workspace.initialize()
        self.registry = SkillRegistry(self.trains, self.stations, read_provider=self.provider)

    def commit_fixture(self):
        state = ScheduleState().to_dict()
        state['last_optimized_schedule'] = {'fixture': [{'station_code': 'A',
            'arrival_time': '08:05:00', 'departure_time': '08:07:00'}]}
        task_id = self.store.enqueue(owner='owner',session_id='session',workspace_id=self.workspace.id,
            request_key='fixture',request={'user_input':'fixture'})
        with self.workspace.guard() as guard:
            lease = self.store.claim_next(guard,'run')
            self.store.finish_run(guard,lease,'awaiting_confirmation',{'candidate_sha256':'fixture'})
            task = self.store.read('owner',task_id)
            return self.workspace.versions.commit_task(guard,owner='owner',task_id=task_id,
                expected_revision=task['revision'],candidate_sha256='fixture',payload=state,command_key='fixture')

    def query(self, name='query_timetable', **arguments):
        return self.registry.execute(name,arguments or {'train_id':'fixture'})

    def test_same_registry_reads_new_committed_version_and_keeps_baseline_objects(self):
        first = self.query()
        version = self.commit_fixture()
        second = self.query()
        self.assertEqual(first.delay_statistics['stops'][0]['arrival_time'],'08:00:00')
        self.assertEqual(second.delay_statistics['stops'][0]['arrival_time'],'08:05:00')
        self.assertEqual(second.delay_statistics['stops'][0]['stop_duration_seconds'],120)
        self.assertEqual(second.delay_statistics['timetable_type'],'effective')
        self.assertEqual(second.solver_metadata['read_provenance']['workspace_version'],version['version'])
        self.assertEqual(self.trains[0].schedule.stops[0].arrival_time,'08:00:00')

    def test_network_status_uses_same_version_without_global_cache(self):
        version = self.commit_fixture()
        result = self.query('network_status',query_type='train',train_id='fixture')
        self.assertTrue(result.success)
        self.assertEqual(result.delay_statistics['stops'][0]['arrival_time'],'08:05:00')
        self.assertEqual(result.solver_metadata['read_provenance']['workspace_version'],version['version'])
        self.assertFalse(result.solver_metadata['read_provenance']['live_telemetry'])

    def test_invalid_clocks_rejected_by_query_and_snapshot(self):
        from railway_agent.orchestration.workspace_queries import timetable_from_workspace

        self.commit_fixture()
        view = self.workspace.read()
        row = view['payload']['last_optimized_schedule']['fixture'][0]
        for schedule in (
            {'fixture': []}, {'fixture': [row, row]}, {'other': [row]},
            {'fixture': [dict(row, station_code='B')]},
            {'fixture': [dict(row, departure_time='08:04:00')]},
        ):
            with self.subTest(schedule=schedule), patch.object(self.workspace, 'read', return_value=view):
                view['payload']['last_optimized_schedule'] = schedule
                with self.assertRaises(ValueError):
                    timetable_from_workspace(view)
                with self.assertRaises(TaskConflict):
                    self.workspace.snapshot_builder(view['version'])
        self.assertEqual(self.workspace.baseline['trains'][0]['schedule']['stops'][0]['arrival_time'], '08:00:00')

    def test_l1_and_snapshot_keep_planned_dwell_while_queries_use_current_dwell(self):
        from railway_agent.orchestration.stage_assembly import _bind_inputs
        from railway_agent.orchestration.timetable_projection import effective_train_rows

        self.commit_fixture()
        view = self.workspace.read()
        layer1 = SimpleNamespace(for_timetable=lambda trains, stations: trains)
        rows, timetable, _ = _bind_inputs(layer1, view)
        self.assertEqual(rows, effective_train_rows(view))
        stop = rows[0]['schedule']['stops'][0]
        self.assertEqual((stop['arrival_time'], stop['stop_duration']), ('08:05:00', 60))
        self.assertEqual(timetable.trains[0].schedule.stops[0].stop_duration, 120)
        stop['arrival_time'] = '00:00:00'
        self.assertEqual(timetable.trains[0].schedule.stops[0].arrival_time, '08:05:00')
        self.assertEqual(view['baseline']['trains'][0]['schedule']['stops'][0]['arrival_time'], '08:00:00')

    def test_read_view_is_detached_and_reset_advances_version(self):
        old = self.provider()
        old.trains[0].schedule.stops[0].arrival_time = '00:00:00'
        self.assertEqual(self.provider().trains[0].schedule.stops[0].arrival_time,'08:00:00')
        version = self.commit_fixture()
        reset = self.workspace.reset('owner',expected_version=version['version'],command_key='reset')
        result = self.query()
        self.assertEqual(result.delay_statistics['stops'][0]['arrival_time'],'08:00:00')
        self.assertEqual(result.solver_metadata['read_provenance']['workspace_version'],reset['version'])

    def test_corrupt_payload_returns_error_instead_of_plan_fallback(self):
        self.commit_fixture()
        with self.store._db(write=True) as db:
            db.execute("UPDATE workspace_versions SET payload='{}' WHERE kind='confirmed'")
        result = self.query()
        self.assertFalse(result.success)
        self.assertFalse(result.delay_statistics)

    def test_pinned_domain_context_does_not_use_query_provider(self):
        def unavailable():
            raise AssertionError('Domain registry must keep its explicit input context')
        self.registry.read_provider = unavailable
        result = self.registry.execute('query_timetable',{'train_id':'fixture'},accident_card=object())
        self.assertTrue(result.success)
        self.assertNotIn('read_provenance',result.solver_metadata)

    def test_one_light_answer_keeps_one_version_and_next_answer_refreshes(self):
        with timetable_read_scope():
            first = self.query()
            self.commit_fixture()
            second = self.query('network_status',query_type='train',train_id='fixture')
        with timetable_read_scope():
            third = self.query()
        self.assertEqual(first.solver_metadata['read_provenance'],second.solver_metadata['read_provenance'])
        self.assertEqual(second.delay_statistics['stops'][0]['arrival_time'],'08:00:00')
        self.assertEqual(third.delay_statistics['stops'][0]['arrival_time'],'08:05:00')

    def test_bound_l2_reads_claimed_version_without_mutating_original_registry(self):
        from railway_agent.llm_workflow_engine import LLMWorkflowEngine
        from railway_agent.workflow.layer1_data_modeling import Layer1DataModeling
        from railway_agent.workflow.layer2_planner import Layer2Planner
        from models.workflow_models import AccidentCard
        engine = LLMWorkflowEngine.__new__(LLMWorkflowEngine)
        engine.trains_pydantic, engine.stations_pydantic = self.trains, self.stations
        engine.layer1 = Layer1DataModeling.__new__(Layer1DataModeling)
        engine.layer1._knowledge = None
        engine.layer2 = Layer2Planner(self.trains,self.stations)
        engine.layer3 = SimpleNamespace(execute=lambda **kwargs: {})
        engine.layer4 = SimpleNamespace(execute=lambda **kwargs: {})
        committed = self.commit_fixture()
        services = self.workspace.bind_services(engine,committed['version'])
        card = AccidentCard(fault_type='fixture',scene_category='突发故障',affected_train_ids=['fixture'])
        observed = {}
        def inspect_planner(planner,**kwargs):
            for name in ('query_timetable','network_status'):
                args = {'train_id':'fixture'}
                if name=='network_status':args['query_type']='train'
                observed[name] = planner._exec_awareness_tool(name,card,args)
            return {'planner_decision':{}}
        # Explicit inference substitute; real bound registries, SQLite and reads.
        with patch.object(Layer2Planner,'execute',new=inspect_planner):
            output = services.plan(accident_card=card)
        for result in observed.values():
            self.assertTrue(result['success'])
            self.assertEqual(result['data']['stops'][0]['arrival_time'],'08:05:00')
            self.assertEqual(result['read_provenance']['workspace_version'],committed['version'])
        original = engine.layer2._registry.execute('query_timetable',{'train_id':'fixture'})
        self.assertEqual(original.delay_statistics['stops'][0]['arrival_time'],'08:00:00')
        self.assertEqual(output['tool_evidence']['workspace_input']['workspace_version'],committed['version'])
