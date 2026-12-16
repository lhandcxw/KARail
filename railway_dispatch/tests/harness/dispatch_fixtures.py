"""Isolated dispatch graph and service state shared by the harness tests."""
from datetime import datetime
from pathlib import Path
import tempfile

from harness.contracts import ExecutionIdentity
from models.workflow_models import AccidentCard, EvaluationReport, NetworkSnapshot, RollbackFeedback
from railway_agent.llm_workflow_engine import LLMWorkflowEngine
from railway_agent.orchestration.dispatch_graph import open_dispatch_runtime
from railway_agent.orchestration.services import DispatchServices


class GraphFixture:
    def __init__(self, case):
        self.case = case
        self.temp = tempfile.TemporaryDirectory()
        case.addCleanup(self.temp.cleanup)
        self.database = Path(self.temp.name) / 'dispatch.sqlite3'
        self.identity = ExecutionIdentity('run-domain', 'task-domain', 'input-1', 'workspace-1')
        self.calls = []
        self.fail_stage = None
        self.rejections = 0
        self.incomplete = False
        self.invalid = False
        self.engine = LLMWorkflowEngine.__new__(LLMWorkflowEngine)

    def services(self):
        def incident(**kwargs):
            self.calls.append('L1')
            return {'accident_card': AccidentCard(fault_type='fixture', scene_category='突发故障',
                    start_time=datetime(2026, 11, 4, 8), is_complete=not self.incomplete,
                    affected_train_ids=['A'], expected_duration=2,
                    missing_fields=['location'] if self.incomplete else []),
                    'fact_evidence': {'fixture': True}}

        def snapshot(card, user_input):
            self.calls.append('snapshot')
            self.case.assertIsInstance(card, AccidentCard)
            return None, NetworkSnapshot(snapshot_time=card.start_time)

        def plan(**kwargs):
            self.calls.append('L2')
            self.case.assertIsInstance(kwargs['accident_card'], AccidentCard)
            if self.calls.count('L2') > 1:
                self.case.assertIsInstance(kwargs['previous_feedback'], dict)
            return {'planner_decision': {'optimization_objective': 'min_total_delay'}}

        def schedule(**kwargs):
            self.calls.append('L3')
            self.case.assertIsInstance(kwargs['accident_card'], AccidentCard)
            self.case.assertIsInstance(kwargs['network_snapshot'], NetworkSnapshot)
            if self.fail_stage == 'L3':
                raise RuntimeError('fixture L3 temporary failure')
            return {'success': True, 'skill_execution_result': {'success': True,
                    'total_delay_minutes': 2.0, 'max_delay_minutes': 2.0,
                    'optimized_schedule': {'A': [{'station_code': 'S0', 'arrival_time': '08:00', 'departure_time': '08:02'}]}},
                    'solver_response': {'success': True, 'metrics': {'total_delay_seconds': 120}}}

        def evaluate(**kwargs):
            self.calls.append('L4')
            if self.fail_stage == 'L4':
                raise RuntimeError('fixture L4 temporary failure')
            accepted = self.calls.count('L4') > self.rejections
            return {'evaluation_report': EvaluationReport(solution_id='fixture', is_feasible=accepted),
                    'rollback_feedback': RollbackFeedback(needs_rerun=not accepted,
                                                          failure_type='solver_error' if not accepted else ''),
                    'policy_decision': {'decision': 'accept' if accepted else 'reject'},
                    'validation_result': {'is_valid': accepted and not self.invalid},
                    'explanation_admitted': accepted}
        return DispatchServices(incident, snapshot, plan, schedule, evaluate,
                                self.engine._build_feedback_dict, self.engine._iter_policy_decision,
                                self.engine._iter_is_valid_feasible, self.engine._select_best_iteration)

    def open(self, *, max_attempts=3, services=None):
        return open_dispatch_runtime(self.database, services or self.services(), max_attempts=max_attempts)


class ServiceFixture:
    """Own the service, chat store and task database for one test."""

    def __init__(self, case):
        from harness.task_store import TaskStore
        from models.data_loader import get_trains_pydantic, get_stations_pydantic
        from railway_agent.orchestration.dispatch_service import DispatchService
        from web.conversation_store import ConversationStore

        temp_root = Path(__file__).resolve().parents[3] / '.tools' / 'harness-tmp'
        temp_root.mkdir(parents=True, exist_ok=True)
        temp = tempfile.TemporaryDirectory(dir=temp_root)
        case.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.store = TaskStore(self.root / 'tasks.sqlite3')
        self.chats = ConversationStore(self.root / 'chats.sqlite3')
        self.chat = self.chats.create('owner')
        self.service = DispatchService(
            self.store, self.root, lambda: (get_trains_pydantic(), get_stations_pydantic()),
            LLMWorkflowEngine, self.chats.owned)
        case.addCleanup(self.service.close)
        self.workspace = self.service.workspace()

    def enqueue(self):
        return self.store.enqueue(
            owner='owner', session_id=self.chat, workspace_id=self.workspace.id,
            request_key='first', request={'user_input': 'actual repository lifecycle inspection'})
