"""Application recovery inspections over actual SQLite and OS ownership; no models."""
import unittest

from harness.task_store import TaskConflict
from models.data_loader import get_trains_pydantic,get_stations_pydantic
from railway_agent.llm_workflow_engine import LLMWorkflowEngine
from railway_agent.orchestration.dispatch_service import DispatchService
from railway_agent.orchestration.rolling_execution import RollingExecution
from tests.harness.dispatch_fixtures import ServiceFixture


class DispatchServiceTests(unittest.TestCase):
    def setUp(self):
        fixture = ServiceFixture(self)
        self.service, self.store, self.root = fixture.service, fixture.store, fixture.root
        self.chats, self.chat = fixture.chats, fixture.chat
        self.workspace = fixture.workspace
        self.enqueue = fixture.enqueue

    def test_explicit_current_workspace_cannot_cache_a_stale_configured_baseline(self):
        trains = get_trains_pydantic()
        service = DispatchService(self.store, self.root, lambda: (trains[1:], get_stations_pydantic()),
                                  LLMWorkflowEngine, self.chats.owned)
        self.addCleanup(service.close)
        with self.assertRaises(TaskConflict):
            service.workspace(self.workspace.id)
        with self.assertRaises(TaskConflict):
            service.workspace()

    def test_workbench_index_recovers_without_loading_full_task_views(self):
        from unittest.mock import patch

        task = self.enqueue()
        second = self.store.enqueue(owner='owner', session_id=self.chat, workspace_id=self.workspace.id,
                                    request_key='second', request={'user_input': 'second'})
        with self.workspace.guard() as guard:
            self.store.claim_next(guard, 'prior-executor')
        with patch.object(self.store, '_view', side_effect=AssertionError('loaded full task')):
            self.assertEqual(self.service.refresh('other', self.chat, ids_only=True), [])
            self.assertEqual(self.service.refresh('owner', 'unrelated', ids_only=True), [])
            self.assertEqual(self.service.refresh('owner', self.chat, ids_only=True),
                             [{'id': task}, {'id': second}])
        self.assertEqual(self.store.read('owner', task)['state'], 'recovery_pending')
        self.assertEqual(self.store.read('owner', second)['state'], 'queued')

    def test_refresh_quarantines_unowned_run_without_model_initialization(self):
        from unittest.mock import patch
        task=self.enqueue()
        with self.workspace.guard() as guard:self.store.claim_next(guard,'prior-executor')
        with patch.object(self.service, 'workspace', side_effect=AssertionError('task refresh opened timetable')):
            rows=self.service.refresh('owner',self.chat)
        self.assertEqual(rows[0]['state'],'recovery_pending')
        self.assertIsNone(self.service._engine)
        self.assertEqual(self.store.read('owner',task)['state'],'recovery_pending')

    def test_refresh_does_not_take_a_live_executor_position(self):
        task=self.enqueue()
        with self.workspace.guard() as guard:
            self.store.claim_next(guard,'live-executor')
            self.assertEqual(self.service.refresh('owner')[0]['state'],'running')
        self.assertEqual(self.store.read('owner',task)['state'],'running')

    def test_wrong_owner_and_invalid_resume_cannot_initialize_models(self):
        task=self.enqueue()
        with self.assertRaises(KeyError):self.service.activate('stranger',task)
        with self.assertRaises(TaskConflict):self.service.resume('owner',task,expected_revision=0,expected_next_stage='L1')
        self.assertIsNone(self.service._engine)

    def test_shutdown_rejects_command_admission_before_receipt_creation(self):
        from threading import Event,Thread
        stopped=Event();worker=Thread(target=stopped.wait);worker.start()
        self.service._thread=worker;self.service._shutdown.set();calls=[]
        try:
            with self.assertRaises(TaskConflict):self.service._schedule_command(lambda:calls.append('admitted'))
            self.assertEqual(calls,[])
        finally:
            stopped.set();worker.join();self.service._thread=None;self.service._shutdown.clear()

    def test_worker_start_failure_releases_command_for_explicit_retry(self):
        from unittest.mock import patch
        task=self.enqueue()
        with self.workspace.guard() as guard:self.store.claim_next(guard,'exited-before-start')
        self.service.refresh('owner');review=self.service.recovery('owner',task)
        with patch('threading.Thread.start',side_effect=RuntimeError('explicit start failure')):
            receipt=self.service.queue_command('owner',task,'resume',command_key='failed-start',
                expected_revision=review['revision'],expected_next_stage=review['expected_next_stage'])
        row=self.service.command_history('owner',task)[0]
        self.assertEqual(row['state'],'interrupted')
        self.assertEqual(receipt['id'],row['id']);self.assertEqual(receipt['state'],'interrupted')
        self.assertIsNone(self.service._thread)
        self.service.close()
        self.assertEqual(self.store.read('owner',task)['state'],'recovery_pending')

    def test_close_is_safe_after_thread_creation_failed(self):
        from unittest.mock import patch
        with patch('threading.Thread.start',side_effect=RuntimeError('explicit start failure')):
            with self.assertRaises(RuntimeError):self.service.start()
        self.service.close()
        self.assertIsNone(self.service._thread)

    def test_worker_constructor_failure_also_interrupts_pending_receipt(self):
        from unittest.mock import patch
        task=self.enqueue()
        with self.workspace.guard() as guard:self.store.claim_next(guard,'exited-before-start')
        self.service.refresh('owner');review=self.service.recovery('owner',task)
        with patch('threading.Thread',side_effect=RuntimeError('explicit constructor failure')):
            receipt=self.service.queue_command('owner',task,'resume',command_key='constructor-fail',
                expected_revision=review['revision'],expected_next_stage=review['expected_next_stage'])
        self.assertEqual(receipt['state'],'interrupted')
        self.service.close()

    def test_stop_cancels_unstarted_command_without_running_handler(self):
        task=self.enqueue()
        row=self.service.commands.submit('owner',task,'pending-stop','fixture',{'expected_revision':0})
        self.service.stop('owner',task)
        self.assertEqual(self.store.read('owner',task)['state'],'terminated')
        self.assertEqual(self.service.commands.store.read('owner',row['id'])['state'],'canceled')
        self.assertIsNone(self.service.commands.run_next())
        self.service.close()

    def test_http_stop_uses_application_command_cancellation(self):
        from flask import Flask,g
        from web.task_api import register_task_routes
        app=Flask(__name__)
        @app.before_request
        def owner_context():g.chat_owner='owner'
        register_task_routes(app, service_factory=lambda:self.service)
        task=self.enqueue()
        row=self.service.commands.submit('owner',task,'http-stop','fixture',{'expected_revision':0})
        response=app.test_client().post('/api/dispatch/tasks/'+task+'/stop',json={})
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.service.commands.store.read('owner',row['id'])['state'],'canceled')
        self.assertIsNone(self.service.commands.run_next())
        self.service.close()

    def test_rolling_http_stop_uses_same_command_cancellation(self):
        from flask import Flask,g
        from web.workspace_api import register_rolling_horizon_routes
        app=Flask(__name__)
        @app.before_request
        def owner_context():g.chat_owner='owner'
        register_rolling_horizon_routes(app, service_factory=lambda: self.service)
        task=self.enqueue()
        row=self.service.commands.submit('owner',task,'rolling-http-stop','fixture',{'expected_revision':0})
        response=app.test_client().post('/api/rolling_horizon/stop/'+task,json={})
        self.assertEqual(response.status_code,200)
        self.assertEqual(self.service.commands.store.read('owner',row['id'])['state'],'canceled')
        self.service.close()

    def test_backend_selects_first_stage_for_orphan_before_any_checkpoint(self):
        task=self.enqueue()
        with self.workspace.guard() as guard:self.store.claim_next(guard,'exited-before-start')
        self.service.refresh('owner')
        review=self.service.recovery('owner',task)
        self.assertTrue(review['resume_allowed'])
        self.assertEqual(review['expected_next_stage'],'L1')
        self.assertIsNone(self.service._engine)

        with self.assertRaises(TaskConflict):
            self.service.resume('owner',task,expected_revision=review['revision'],expected_next_stage='L3')
        self.assertIsNone(self.service._engine)

    def test_rolling_http_returns_while_actual_solver_waits_in_background(self):
        from flask import Flask,g
        from threading import Event,Thread,current_thread
        from unittest.mock import patch
        from web.workspace_api import register_rolling_horizon_routes
        app=Flask(__name__)
        @app.before_request
        def owner_context():g.chat_owner='owner'
        register_rolling_horizon_routes(app, service_factory=lambda: self.service)
        entered,release,returned=Event(),Event(),Event()
        responses=[];threads=[];original=RollingExecution._rolling_solve
        def gated(workspace,state):
            threads.append(current_thread().name);entered.set()
            if not release.wait(15):raise RuntimeError('test solver gate timeout')
            return original(workspace,state)
        train=self.workspace.baseline['trains'][0];stop=train['schedule']['stops'][0]
        payload={'train_id':train['train_id'],'station_code':stop['station_code'],
            'time':stop['arrival_time'],'delay_minutes':5,'request_key':'background-form'}
        def request():
            try:responses.append(app.test_client().post('/api/rolling_horizon/dispatch',json=payload))
            finally:returned.set()
        with patch.object(RollingExecution,'_rolling_solve',gated):
            caller=Thread(target=request,name='http-test-caller');caller.start()
            try:
                self.assertTrue(entered.wait(10))
                self.assertTrue(returned.wait(2),'HTTP receipt waited for the solver')
                self.assertEqual(responses[0].status_code,202)
                self.assertEqual(threads,['karail-dispatch-worker'])
            finally:
                release.set();caller.join(20);self.service.close(timeout=20)

    def test_rolling_stop_ack_survives_worker_start_failure(self):
        from flask import Flask,g
        from unittest.mock import patch
        from web.workspace_api import register_rolling_horizon_routes
        app=Flask(__name__)
        @app.before_request
        def owner_context():g.chat_owner='owner'
        register_rolling_horizon_routes(app, service_factory=lambda: self.service)
        task=self.enqueue()
        with patch('threading.Thread.start',side_effect=RuntimeError('test worker startup failure')):
            response=app.test_client().post('/api/rolling_horizon/stop/'+task,json={})
        self.assertEqual(self.store.read('owner',task)['state'],'terminated')
        self.assertEqual(response.status_code,200)
        self.assertFalse(response.json['background_ready'])
        self.service.close()

    def test_native_submission_keeps_durable_queue_receipt_on_start_failure(self):
        from unittest.mock import patch
        with patch('threading.Thread.start',side_effect=RuntimeError('test startup failure')):
            first=self.service.submit('owner',self.chat,'native-start-failure','实际调度输入')
            duplicate=self.service.submit('owner',self.chat,'native-start-failure','实际调度输入')
        self.assertEqual(first['id'],duplicate['id'])
        self.assertEqual(first['state'],'queued')
        self.assertEqual(first['summary']['execution_notice']['retry_action'],'activate')
        self.assertEqual(first['revision'],duplicate['revision'])
        events=self.store.events('owner',first['id'])
        self.assertEqual(sum(event['kind']=='worker_start_failed' for event in events),1)

    def test_cold_start_queue_requires_review_before_any_fifo_execution(self):
        from unittest.mock import patch
        train=self.workspace.baseline['trains'][0];stop=train['schedule']['stops'][0]
        task_id=RollingExecution(self.workspace).enqueue('owner',{'train_id':train['train_id'],'station_code':stop['station_code'],
            'time':stop['arrival_time'],'delay_minutes':5},request_key='pre-restart-queued')
        self.service.close()
        restarted=DispatchService(self.store,self.root,self.service.baseline_factory,LLMWorkflowEngine,self.chats.owned)
        self.addCleanup(restarted.close)
        self.assertTrue(restarted.run_once() is None,'Cold service started an old queued task without review')
        self.assertEqual(self.store.read('owner',task_id)['state'],'queued')
        review=restarted.queue_review('owner',task_id)
        self.assertTrue(review['approval_required'])
        with self.assertRaises(KeyError):restarted.queue_review('stranger',task_id)
        with self.assertRaises(TaskConflict):restarted.activate('owner',task_id)
        with self.assertRaises(TaskConflict):restarted.activate('owner',task_id,expected_revision=review['revision']+1)
        with self.assertRaises(TaskConflict):restarted.activate('owner',task_id,expected_revision=review['revision'])
        with self.assertRaises(TaskConflict):restarted.activate('owner',task_id,expected_revision=review['revision'],review_token='stale-service-token')
        with patch.object(restarted,'start',side_effect=RuntimeError('controlled start fault')):
            restarted.activate('owner',task_id,expected_revision=review['revision'],review_token=review['review_token'])
        self.assertFalse(restarted.describe_task(self.store.read('owner',task_id))['queue_review_required'])
        result=restarted.run_once()
        self.assertEqual(result['state'],'awaiting_confirmation')
        self.assertEqual(sum(e['kind']=='queue_start_reviewed' for e in self.store.events('owner',task_id)),1)

    def _rolling_cold_queue(self):
        train = self.workspace.baseline['trains'][0]
        stop = train['schedule']['stops'][0]
        data = {'train_id': train['train_id'], 'station_code': stop['station_code'],
                'time': stop['arrival_time'], 'delay_minutes': 5}
        tasks = [RollingExecution(self.workspace).enqueue('owner', data, request_key=key)
                 for key in ('reviewed-first', 'held-second')]
        restarted = DispatchService(self.store, self.root, self.service.baseline_factory,
                                    LLMWorkflowEngine, self.chats.owned)
        self.addCleanup(restarted.close)
        review = restarted.queue_review('owner', tasks[0])
        from unittest.mock import patch
        with patch.object(restarted, 'wake_background', return_value=True):
            restarted.activate('owner', tasks[0], expected_revision=review['revision'],
                               review_token=review['review_token'])
        return restarted, *tasks

    def test_disappearing_reviewed_head_cannot_claim_held_successor(self):
        from unittest.mock import patch
        restarted, first, second = self._rolling_cold_queue()

        def stop_before_claim(identifier):
            self.store.request_stop('owner', first)
            return self.workspace

        with patch.object(restarted, 'workspace', side_effect=stop_before_claim), \
                patch.object(RollingExecution, '_rolling_snapshot', side_effect=RuntimeError('unexpected claim')) as snapshot:
            self.assertIsNone(restarted.run_once())
        snapshot.assert_not_called()
        self.assertEqual(self.store.read('owner', second)['state'], 'queued')
        self.assertFalse(any(row['kind'] == 'run_started' for row in self.store.events('owner', second)))

    def test_terminated_rolling_run_returns_to_cold_queue_gate(self):
        from unittest.mock import patch
        restarted, first, second = self._rolling_cold_queue()

        def stop_during_solve(_state):
            self.store.request_stop('owner', first)
            raise RuntimeError('controlled interruption after stop')

        with patch.object(RollingExecution, '_rolling_solve', side_effect=stop_during_solve) as solve:
            self.assertEqual(restarted.run_once()['state'], 'terminated')
            self.assertIsNone(restarted.run_once())
        solve.assert_called_once()
        self.assertEqual(self.store.read('owner', second)['state'], 'queued')
        self.assertTrue(restarted.queue_review('owner', second)['approval_required'])

    def test_dispatch_initialization_and_stop_share_the_claimed_run(self):
        from unittest.mock import patch
        first = self.enqueue()
        second = self.store.enqueue(owner='owner', session_id=self.chat, workspace_id=self.workspace.id,
            request_key='next-dispatch', request={'user_input': '下一任务'})
        observed = []

        def fail_during_initialization():
            observed.append(self.store.read('owner', first)['state'])
            self.store.request_stop('owner', first)
            raise RuntimeError('controlled engine initialization failure')

        with patch.object(self.service, 'engine_factory', side_effect=fail_during_initialization):
            result = self.service.run_once()
        self.assertEqual(observed, ['running'])
        self.assertEqual((result['id'], result['state']), (first, 'terminated'))
        self.assertEqual(result['summary']['phase'], 'initialization')
        self.assertEqual(self.store.read('owner', second)['state'], 'queued')

    def test_committed_confirmation_ack_survives_next_worker_start_failure(self):
        from unittest.mock import patch
        train=self.workspace.baseline['trains'][0];stop=train['schedule']['stops'][0]
        task=self.workspace.submit_rolling('owner',{'train_id':train['train_id'],'station_code':stop['station_code'],
            'time':stop['arrival_time'],'delay_minutes':5},request_key='confirmed-before-start-failure')
        with patch.object(self.service,'start',side_effect=RuntimeError('test startup failure')):
            receipt=self.service.confirm('owner',task['id'],expected_revision=task['revision'],
                candidate_sha256=task['summary']['candidate_sha256'],command_key='confirm-before-start-failure')
        self.assertFalse(receipt['background_ready'])
        self.assertTrue(receipt['checkpoint_acknowledged'])
        self.assertEqual(self.workspace.read()['version'],receipt['version'])
        self.assertEqual(self.store.read('owner',task['id'])['state'],'completed')

    def test_committed_confirmation_survives_unavailable_ack_ledger(self):
        import sqlite3
        from unittest.mock import patch

        train = self.workspace.baseline['trains'][0]
        stop = train['schedule']['stops'][0]
        task = self.workspace.submit_rolling('owner', {'train_id': train['train_id'],
            'station_code': stop['station_code'], 'time': stop['arrival_time'], 'delay_minutes': 5},
            request_key='commit-with-deferred-ack')
        command = {'expected_revision': task['revision'], 'candidate_sha256': task['summary']['candidate_sha256'],
                   'command_key': 'commit-with-deferred-ack'}
        with patch.object(self.workspace.versions, 'record_checkpoint_ack',
                          side_effect=sqlite3.OperationalError('controlled receipt ledger outage')):
            first = self.service.confirm('owner', task['id'], **command)
        self.assertFalse(first['checkpoint_acknowledged'])
        self.assertEqual(self.store.read('owner', task['id'])['state'], 'completed')
        self.assertEqual(self.workspace.read()['version'], first['version'])
        self.assertTrue(self.service.execution('owner', task['id'])[2].execution_done)
        from flask import Flask, g
        from web.task_api import register_task_routes
        app = Flask(__name__)

        @app.before_request
        def owner_context():
            g.chat_owner = 'owner'

        register_task_routes(app, service_factory=lambda: self.service)
        client = app.test_client()
        path = f"/api/dispatch/tasks/{task['id']}/confirm"
        completed = self.store.read('owner', task['id'])
        stale = client.post(path, json={'action': 'sync_receipt', 'expected_revision': task['revision']})
        self.assertEqual(stale.status_code, 409)
        repaired = client.post(path, json={'action': 'sync_receipt', 'expected_revision': completed['revision']})
        self.assertEqual(repaired.status_code, 200)
        self.assertTrue(repaired.json['checkpoint_acknowledged'])
        self.assertEqual(repaired.json['workspace_version'], first['version'])
        self.assertEqual(len(self.service.memory_service().store.list('owner')), 1)

    def test_running_correction_retry_after_application_is_idempotent(self):
        task_id=self.enqueue()
        with self.workspace.guard() as guard:
            lease=self.store.claim_next(guard,'worker')
            task=self.store.read('owner',task_id)
            command=dict(expected_revision=task['revision'],user_input='时长改为8分钟',command_key='same-command')
            self.service.correct('owner',task_id,**command)
            self.store.finish_run(guard,lease,'recovery_pending',{'reason':'cooperative exit'})
        repeated=self.service.correct('owner',task_id,**command)
        self.assertEqual(repeated['input_version'],'2')
        self.assertEqual(len(self.store.inputs('owner',task_id)),2)
        self.assertEqual(self.enqueue(),task_id)

    def test_orphaned_pending_correction_is_reviewed_before_new_execution(self):
        task_id=self.enqueue()
        with self.workspace.guard() as guard:
            self.store.claim_next(guard,'prior-process')
            task=self.store.read('owner',task_id)
            self.service.correct('owner',task_id,expected_revision=task['revision'],user_input='时长改为8分钟',command_key='pending')
        self.service.refresh('owner')
        review=self.service.recovery('owner',task_id)
        self.assertEqual(review['expected_next_stage'],'apply_correction')
        self.assertTrue(review['resume_allowed'])
        self.assertEqual(review['pending_correction']['request']['user_input'],'时长改为8分钟')
        with self.assertRaises(TaskConflict):
            self.service.resume('owner',task_id,expected_revision=review['revision'],expected_next_stage='L1')
        self.assertIsNone(self.service._engine)

    def test_candidate_read_rejects_revision_change_during_snapshot(self):
        from unittest.mock import patch
        from railway_agent.orchestration import candidates
        train=self.workspace.baseline['trains'][0];stop=train['schedule']['stops'][0]
        task=self.workspace.submit_rolling('owner',{'train_id':train['train_id'],'station_code':stop['station_code'],
            'time':stop['arrival_time'],'delay_minutes':5,'solver':'fcfs'},request_key='candidate')
        candidate=candidates.checkpoint_candidate
        def concurrent_stop(root,current):
            result=candidate(root,current)
            self.store.request_stop('owner',task['id'])
            return result
        with patch.object(candidates,'checkpoint_candidate',side_effect=concurrent_stop):
            with self.assertRaisesRegex(TaskConflict,'读取候选期间'):
                self.service.candidate_record('owner',task['id'])

    def test_actual_confirmation_archives_compact_metrics(self):
        train=self.workspace.baseline['trains'][0];stop=train['schedule']['stops'][0]
        task=self.workspace.submit_rolling('owner',{'train_id':train['train_id'],'station_code':stop['station_code'],
            'time':stop['arrival_time'],'delay_minutes':5,'solver':'fcfs'},request_key='memory')
        self.workspace.confirm('owner',task['id'],expected_revision=task['revision'],
            candidate_sha256=task['summary']['candidate_sha256'],command_key='confirm-memory')
        episode=self.service.memory_service().store.list('owner')[0]
        self.assertTrue(all(not isinstance(value,(dict,list)) for value in episode['record']['facts']['metrics'].values()))
        self.assertIn('includes_baseline_model_adjustments_not_incident_attribution',episode['content'])
        self.assertLess(len(episode['content']),1200)
        self.assertEqual(self.service.used_memory('owner',task['id'])['status'],'not_recorded')

    def test_duplicate_confirmation_reads_receipt_while_next_task_owns_workspace(self):
        train=self.workspace.baseline['trains'][0];stop=train['schedule']['stops'][0]
        task=self.workspace.submit_rolling('owner',{'train_id':train['train_id'],'station_code':stop['station_code'],
            'time':stop['arrival_time'],'delay_minutes':5,'solver':'fcfs'},request_key='first-confirm')
        command=dict(expected_revision=task['revision'],candidate_sha256=task['summary']['candidate_sha256'],command_key='same-confirm')
        committed=self.workspace.confirm('owner',task['id'],**command)
        next_id=self.store.enqueue(owner='owner',session_id=self.chat,workspace_id=self.workspace.id,
            request_key='next',request={'user_input':'下一次扰动'})
        with self.workspace.guard() as guard:
            lease=self.store.claim_next(guard,'next-worker')
            self.assertEqual(lease.identity.task_id,next_id)
            repeated=self.workspace.confirm('owner',task['id'],**command)
            self.assertEqual(repeated['version'],committed['version'])
            self.assertTrue(repeated['checkpoint_acknowledged'])
            with self.assertRaises(TaskConflict):self.workspace.confirm('owner',task['id'],**dict(command,command_key='different-command'))

    def test_delayed_recovery_approval_is_rechecked_after_execution_lock(self):
        from unittest.mock import patch
        task_id=self.enqueue()
        with self.workspace.guard() as guard:
            lease=self.store.claim_next(guard,'old-worker')
            self.store.finish_run(guard,lease,'recovery_pending',{})
        review=self.service.recovery('owner',task_id)
        store,workspace=self.store,self.workspace
        class InterveningRecovery:
            def __enter__(self):
                with workspace.guard() as guard:
                    next_lease=store.resume_lease(guard,'owner',task_id,'intervening-worker',expected_revision=store.read('owner',task_id)['revision'])
                    store.finish_run(guard,next_lease,'recovery_pending',{'reason':'another attempt failed'})
            def __exit__(self,*args):return False
        self.service._execution_lock=InterveningRecovery()
        with patch.object(self.service,'_executor',side_effect=AssertionError('stale approval reached model initialization')):
            with self.assertRaises(TaskConflict):self.service.resume('owner',task_id,
                expected_revision=review['revision'],expected_next_stage=review['expected_next_stage'])
