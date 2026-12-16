"""Actual operating data, FCFS, independent validator, PolicyEngine and SQLite."""
from copy import deepcopy
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from harness.task_store import TaskStore,TaskConflict
from models.data_loader import get_trains_pydantic,get_stations_pydantic
from railway_agent.orchestration.effective_workspace import EffectiveWorkspace
from railway_agent.orchestration.manual_timetable import ManualTimetable


class ManualTimetableTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name);self.store=TaskStore(self.root/'tasks.sqlite3')
        self.trains,self.stations=get_trains_pydantic(),get_stations_pydantic()
        self.workspace=EffectiveWorkspace(self.store,self.root,self.trains,self.stations)
        self.initial=self.workspace.initialize();self.stop=self.trains[0].schedule.stops[0]
        self.task=self.workspace.submit_rolling('owner',{'train_id':self.trains[0].train_id,
            'station_code':self.stop.station_code,'time':self.stop.arrival_time,'delay_minutes':5,'solver':'fcfs'},request_key='first')
        self.workflow=ManualTimetable(self.workspace);self.template=self.workflow.template(self.task)

    def submit(self,key='manual',**changes):
        values=dict(expected_revision=self.task['revision'],command_key=key,proposal=self.template)
        values.update(changes)
        return self.workflow.submit('owner',self.task['id'],**values)

    def test_valid_human_timetable_requires_confirmation_and_rechecks_before_commit(self):
        result=self.submit();task=result['task']
        self.assertEqual(result['state'],'accepted')
        self.assertEqual(task['input_version'],'2')
        self.assertEqual(self.workspace.read()['version'],self.initial['version'])
        self.assertEqual(self.submit()['proposal_id'],result['proposal_id'])
        candidate = self.workspace.candidate(task)
        self.assertEqual(candidate['l3_result']['producer'], 'human')
        skill = candidate['l3_result']['skill_execution_result']
        from scheduler_comparison.timetable_metrics import summarize_schedule
        summary = summarize_schedule(skill['optimized_schedule'])
        for metric in ('total_delay', 'max_delay', 'avg_delay', 'fixed_population_avg_max_delay'):
            self.assertAlmostEqual(skill[metric + '_minutes'], summary[metric + '_seconds'] / 60)
        committed=self.workspace.confirm('owner',task['id'],expected_revision=task['revision'],
            candidate_sha256=task['summary']['candidate_sha256'],command_key='confirm')
        self.assertTrue(committed['checkpoint_acknowledged'])
        with self.workflow.open() as runtime:self.assertTrue(runtime.inspect(self.workspace.identity(task)).execution_done)

    def test_invalid_hard_constraint_preserves_original_candidate(self):
        invalid=deepcopy(self.template)
        invalid['schedule'][self.trains[0].train_id][0].update(arrival_time=self.stop.arrival_time,departure_time=self.stop.departure_time)
        result=self.submit(proposal=invalid)
        self.assertEqual(result['state'],'rejected')
        self.assertFalse(result['summary']['validation_result']['is_valid'])
        self.assertEqual(self.store.read('owner',self.task['id'])['run_id'],self.task['run_id'])
        self.assertEqual(self.workspace.read()['version'],self.initial['version'])

    def test_partial_or_forged_original_clock_input_is_not_admitted(self):
        for index,proposal in enumerate(({'schedule':{}},deepcopy(self.template))):
            if index:proposal['schedule'][self.trains[0].train_id][0]['original_departure']='00:00:00'
            result=self.submit(key='invalid-'+str(index),proposal=proposal)
            self.assertEqual(result['state'],'rejected')
        self.assertEqual(self.store.read('owner',self.task['id'])['revision'],self.task['revision'])

    def test_owner_revision_and_command_identity_are_enforced(self):
        with self.assertRaises(KeyError):self.workflow.submit('stranger',self.task['id'],expected_revision=0,command_key='x',proposal=self.template)
        with self.assertRaises(TaskConflict):self.submit(expected_revision=0)
        self.submit()
        with self.assertRaises(TaskConflict):self.submit(proposal={'schedule':{}})

    def test_manual_command_can_resume_original_proposal_after_sqlite_interruption(self):
        import sqlite3
        from railway_agent.orchestration.dispatch_service import DispatchService

        service = DispatchService(self.store, self.root, lambda: (self.trains, self.stations), None, None)
        self.addCleanup(service.close)
        payload = {'expected_revision': self.task['revision'], 'proposal': self.template}
        command = service.commands.submit('owner', self.task['id'], 'sqlite-interruption', 'manual', payload)
        with patch.object(ManualTimetable, '_validate', side_effect=sqlite3.OperationalError('controlled manual L3 outage')):
            interrupted = service.commands.run_next()
        self.assertEqual(interrupted['state'], 'interrupted')
        proposal = self.workflow.proposals.read('owner', self.task['id'], 'sqlite-interruption')
        self.assertEqual(proposal['state'], 'validating')
        service.commands.retry('owner', command['id'], command_revision=interrupted['revision'],
                               task_revision=self.task['revision'])
        resumed = service.commands.run_next()
        self.assertEqual(resumed['state'], 'completed')
        self.assertEqual(resumed['result']['proposal']['proposal_id'], proposal['id'])
        self.assertEqual(resumed['result']['proposal']['state'], 'accepted')
        self.assertEqual(self.workspace.read()['version'], self.initial['version'])

    def test_explicit_stop_during_validation_prevents_adoption(self):
        adopt=self.workflow.proposals.adopt
        def stop_then_adopt(*args,**kwargs):
            self.store.request_stop('owner',self.task['id'])
            return adopt(*args,**kwargs)
        # Controlled concurrent command; validator and actual task store unchanged.
        with patch.object(self.workflow.proposals,'adopt',side_effect=stop_then_adopt):result=self.submit()
        self.assertEqual(result['state'],'canceled')
        self.assertEqual(self.store.read('owner',self.task['id'])['state'],'terminated')
        self.assertEqual(self.workspace.read()['version'],self.initial['version'])

    def test_stop_after_actual_manual_validation_prevents_next_stage(self):
        validate=self.workflow._validate;review=self.workflow._review;reviews=[]
        def validate_then_stop(state):
            result=validate(state)
            self.store.request_stop('owner',self.task['id'])
            return result
        def record_review(state):
            reviews.append(True)
            return review(state)
        with patch.object(self.workflow,'_validate',side_effect=validate_then_stop),patch.object(self.workflow,'_review',side_effect=record_review):
            result=self.submit()
        self.assertEqual(result['state'],'canceled')
        self.assertEqual(reviews,[],'L4 ran after durable stop was already recorded')
        self.assertEqual(self.workspace.read()['version'],self.initial['version'])

    def test_rolling_and_manual_stages_record_distinct_execution_context(self):
        rolling=[row for row in self.store.events('owner',self.task['id']) if row['kind']=='stage']
        self.assertEqual([(r['payload']['stage'],r['payload']['status']) for r in rolling],
            [(name,status) for name in ('snapshot','L3','L4') for status in ('running','completed')])
        result=self.submit()
        manual=[row for row in self.store.events('owner',self.task['id'])
                if row['kind']=='stage' and row['run_id']==result['proposal_id']]
        self.assertEqual(len(manual),6)
        self.assertTrue(all(row['payload']['execution_context']['scope']=='manual_proposal' for row in manual))
        self.assertTrue(all(row['payload']['execution_context']['identity']['run_id']==result['proposal_id'] for row in manual))
        self.assertNotEqual(rolling[0]['run_id'],manual[0]['run_id'])

    def test_canceled_parent_budget_keeps_original_manual_candidate(self):
        import threading
        from railway_agent.request_budget import request_scope
        canceled=threading.Event();canceled.set()
        with request_scope(60,cancel_event=canceled):result=self.submit(key='already-canceled')
        self.assertEqual(result['state'],'canceled')
        self.assertEqual(result['summary']['execution_status'],'canceled_or_timed_out')
        current=self.store.read('owner',self.task['id'])
        self.assertEqual(current['run_id'],self.task['run_id'])
        self.assertEqual(current['state'],'awaiting_confirmation')
        self.assertEqual(self.workspace.read()['version'],self.initial['version'])

    def test_control_outage_command_resumes_same_proposal_only_after_explicit_retry(self):
        import sqlite3,threading
        from railway_agent.orchestration.dispatch_service import DispatchService
        from railway_agent.orchestration import manual_timetable
        service=DispatchService(self.store,self.root,lambda:(self.trains,self.stations),None,lambda *a:True)
        self.addCleanup(service.close)
        command=service.commands.submit('owner',self.task['id'],'control-outage','manual',{
            'expected_revision':self.task['revision'],'proposal':self.template})
        native_scope=manual_timetable.execution_scope;validate=ManualTimetable._validate;failed=threading.Event()
        def actual_then_outage(instance,state):
            result=validate(instance,state);failed.set();return result
        def scope_with_fault(context,writer,check_stop,*,seconds):
            def source():
                if failed.is_set():raise sqlite3.OperationalError('controlled monitor source outage')
                return check_stop()
            return native_scope(context,writer,source,seconds=seconds)
        with patch.object(ManualTimetable,'_validate',actual_then_outage),patch.object(manual_timetable,'execution_scope',scope_with_fault):
            interrupted=service.commands.run_next()
        self.assertEqual(interrupted['state'],'interrupted')
        self.assertTrue(interrupted['result']['retry_required'])
        prior=self.workflow.proposals.read('owner',self.task['id'],'control-outage')
        self.assertEqual(prior['state'],'validating')
        with self.workflow.open() as runtime:
            from harness.contracts import ExecutionIdentity
            before=runtime.inspect(ExecutionIdentity(**prior['identity'])).state['outputs']['snapshot']
        self.assertEqual(self.store.read('owner',self.task['id'])['run_id'],self.task['run_id'])
        self.assertIsNone(service.commands.run_next(),'interruption was automatically retried')
        service.commands.retry('owner',command['id'],command_revision=interrupted['revision'],task_revision=self.task['revision'])
        completed=service.commands.run_next()
        self.assertEqual(completed['state'],'completed')
        self.assertEqual(completed['result']['proposal']['proposal_id'],prior['id'])
        self.assertEqual(completed['result']['proposal']['state'],'accepted')
        with self.workflow.open() as runtime:
            after=runtime.inspect(ExecutionIdentity(**prior['identity'])).state['outputs']['snapshot']
        self.assertEqual(before,after)

    def test_manual_takeover_after_actual_solver_dependency_failure(self):
        from scheduler_comparison.scheduler_interface import SchedulerRegistry
        self.store.request_stop('owner',self.task['id'])
        # Explicit dependency outage; the actual L3/L4 failure path is unchanged.
        with patch.object(SchedulerRegistry,'create',side_effect=RuntimeError('controlled solver dependency outage')):
            failed=self.workspace.submit_rolling('owner',{'train_id':self.trains[0].train_id,
                'station_code':self.stop.station_code,'time':self.stop.arrival_time,'delay_minutes':5,'solver':'fcfs'},request_key='failed-auto')
        self.assertEqual(failed['state'],'needs_manual')
        result=self.workflow.submit('owner',failed['id'],expected_revision=failed['revision'],command_key='takeover',proposal=self.template)
        self.assertEqual(result['state'],'accepted')
        self.assertTrue(result['summary']['validation_result']['is_valid'])
        self.assertEqual(self.workspace.read()['version'],self.initial['version'])

    def test_interrupted_manual_validation_requires_same_explicit_command_to_resume(self):
        with patch.object(self.workflow,'_validate',side_effect=RuntimeError('controlled validation infrastructure outage')):
            with self.assertRaisesRegex(RuntimeError,'controlled validation'):
                self.submit()
        self.assertEqual(self.store.read('owner',self.task['id'])['run_id'],self.task['run_id'])
        attempts=self.workflow.proposals.list('owner',self.task['id'])
        self.assertEqual(attempts[0]['state'],'validating')
        reopened=ManualTimetable(self.workspace)
        result=reopened.submit('owner',self.task['id'],expected_revision=self.task['revision'],command_key='manual',proposal=self.template)
        self.assertEqual(result['state'],'accepted')
