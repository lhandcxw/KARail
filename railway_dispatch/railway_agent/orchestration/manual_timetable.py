"""Human timetable validation on the actual snapshot; no generated or solver result stand-ins."""
import time
import uuid

from pydantic import BaseModel, ConfigDict

from harness.contracts import ExecutionIdentity, TaskConflict
from harness.proposal_store import ProposalStore
from .codec import encode_result, decode_result
from .candidate_records import candidate_digest, staged_candidate
from .execution_checkpoints import (MANUAL_CHECKPOINT, inspect_execution, locate_execution,
                                    open_sequential_workflow)
from .execution_scope import ExecutionContext,execution_scope,execution_stage


class HumanStop(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    station_code:str
    arrival_time:str
    departure_time:str


class HumanTimetable(BaseModel):
    model_config=ConfigDict(extra='forbid',strict=True)
    schedule:dict[str,list[HumanStop]]
    resource_orders:dict[str,list[str]]|None=None


class ManualTimetable:
    def __init__(self,workspace):
        self.workspace=workspace
        self.tasks=workspace.tasks
        self.proposals=ProposalStore(self.tasks)

    def open(self):
        return open_sequential_workflow(self.workspace.root, 'manual', callbacks={
            'snapshot': lambda state: state['request']['manual_source'],
            'L3': self._validate, 'L4': self._review,
        }, stage_scope=execution_stage)

    def candidate(self,task):
        return self.workspace.candidate(task)

    def source(self,task):
        checkpoint = locate_execution(self.workspace.root, task)
        state = inspect_execution(checkpoint).state
        if not state:
            raise TaskConflict('没有可验证的执行检查点，不能录入人工方案')
        if checkpoint.kind == 'manual':
            return state['outputs']['snapshot']
        if checkpoint.kind == 'rolling':
            source=state['outputs']['snapshot']
            source['objective']=decode_result('L3',state['outputs']['L3']).get('skill_execution_result',{}).get('solver_metadata',{}).get('objective','min_total_delay')
            return source
        outputs=state.get('outputs',{})
        if not outputs.get('L1') or not outputs.get('snapshot'):raise TaskConflict('缺少事故卡或网络快照，须先补全任务事实')
        card=decode_result('L1',outputs['L1'])['accident_card']
        snapshot=decode_result('snapshot',outputs['snapshot']).get('network_snapshot')
        if snapshot is None:raise TaskConflict('没有可验证网络快照，不能绕过快照录入人工方案')
        objective=decode_result('L2',outputs['L2']).get('planner_decision',{}).get('optimization_objective','min_total_delay') if outputs.get('L2') else 'min_total_delay'
        return {'card':card.model_dump(mode='json'),'snapshot':encode_result('snapshot',{'network_snapshot':snapshot}),'objective':objective}

    def template(self,task):
        self.source(task)
        if task['state']=='awaiting_confirmation':
            candidate=self.workspace.candidate(task)
            schedule=candidate['l3_result']['skill_execution_result']['optimized_schedule']
            orders=candidate['l3_result']['skill_execution_result'].get('solver_metadata',{}).get('resource_orders')
        else:
            view=self.workspace.read(task['workspace_version'])
            schedule=view['payload'].get('last_optimized_schedule') or {
                row['train_id']:row['schedule']['stops'] for row in view['baseline']['trains']}
            orders=None
        return {'schedule':{tid:[{key:row[key] for key in ('station_code','arrival_time','departure_time')}
            for row in rows] for tid,rows in schedule.items()},'resource_orders':orders}

    def _validate(self,state):
        from models.workflow_models import AccidentCard
        from railway_agent.workflow.layer3_scheduler import Layer3Scheduler
        from railway_agent.snapshot_scope import prepare_snapshot_scope
        from solver.base import BaseSolver
        from solver.contract import time_seconds
        from scheduler_comparison.metrics import objective_minutes
        from scheduler_comparison.timetable_metrics import summarize_schedule
        started=time.perf_counter()
        try:
            supplied=HumanTimetable.model_validate(state['request']['manual_proposal'])
            source=state['outputs']['snapshot'];card=AccidentCard.model_validate(source['card'])
            snapshot=decode_result('snapshot',source['snapshot'])['network_snapshot']
            injection=Layer3Scheduler()._build_delay_injection(card,{})
            objective=state['request'].get('optimization_objective','min_total_delay')
            scope=prepare_snapshot_scope(snapshot,injection,objective)
            spec=scope.problem_spec;checker=BaseSolver(scope.trains,scope.stations,problem_spec=spec)
            checker.build_initial_schedule(scope.injection,allow_compression=True)
            expected={train.train_id:train.schedule.stops for train in scope.trains}
            if set(supplied.schedule)!=set(expected):raise ValueError('人工方案须覆盖完整车次集合')
            schedule={}
            for tid,stops in supplied.schedule.items():
                if [row.station_code for row in stops]!=[row.station_code for row in expected[tid]]:
                    raise ValueError(tid+': 人工方案停站数量或站序不一致')
                schedule[tid]=[]
                for row,original in zip(stops,expected[tid]):
                    arrival,departure=time_seconds(row.arrival_time),time_seconds(row.departure_time)
                    schedule[tid].append({'station_code':row.station_code,'station_name':original.station_name,
                        'arrival_time':row.arrival_time,'departure_time':row.departure_time,
                        'original_arrival':original.arrival_time,'original_departure':original.departure_time,
                        'delay_seconds':max(0,departure-time_seconds(original.departure_time))})
            metrics=summarize_schedule(schedule)
            metadata=dict(spec.metadata(),resource_orders=supplied.resource_orders if supplied.resource_orders is not None else spec.orders(),
                injection_floors=[{'train_id':tid,'station_code':sc,'seconds':value} for (tid,sc),value in checker._initial_delays.items()],
                producer='human',optimality_proven=False,status='HUMAN_PROPOSAL',validation_time_seconds=time.perf_counter()-started)
            skill={'success':True,'optimized_schedule':schedule,'skill_name':'manual_timetable','solver_metadata':metadata,
                **objective_minutes(metrics),
                'avg_delay_minutes':metrics['avg_delay_seconds']/60,'affected_trains_count':metrics['affected_trains_count'],
                'computation_time':time.perf_counter()-started}
            return encode_result('L3',{'success':True,'skill_execution_result':skill,
                'solver_response':{'optimized_schedule':schedule},'snapshot_scope':scope.evidence,'producer':'human'})
        except Exception as error:
            return encode_result('L3',{'success':False,'producer':'human','skill_execution_result':{
                'success':False,'optimized_schedule':{},'error':str(error),'skill_name':'manual_timetable'},'solver_response':{}})

    @staticmethod
    def _review(state):
        from railway_agent.workflow.layer4_evaluation import Layer4Evaluation
        l3=decode_result('L3',state['outputs']['L3'])
        result=Layer4Evaluation().execute(l3['skill_execution_result'],l3['solver_response'],
            enable_rag=False,generate_explanation=False)
        result['natural_language_plan']='方案来源：人工提交的完整时刻表。以下为后端约束验证及策略准入结果。\n'+result.get('natural_language_plan','')
        result['producer']='human'
        return encode_result('L4',result)

    def submit(self,owner,task_id,*,expected_revision,command_key,proposal):
        if not isinstance(command_key,str) or not command_key.strip():raise ValueError('人工方案须提供幂等命令标识')
        with self.workspace.guard() as guard:
            task=self.tasks.read(owner,task_id)
            prior=self.proposals.read(owner,task_id,command_key)
            if prior:
                if prior['request']['manual_proposal']!=proposal:raise TaskConflict('人工方案命令标识已用于其他内容')
                if prior['state']!='validating':return {'proposal_id':prior['id'],'state':prior['state'],'summary':prior['summary'],'task':task}
                identity=ExecutionIdentity(**prior['identity']);request=prior['request']
                if task['revision']!=prior['base_revision'] or expected_revision!=prior['base_revision']:
                    raise TaskConflict('待恢复人工方案的任务或核对修订号已变化')
            else:
                identity=ExecutionIdentity('manual_'+uuid.uuid4().hex,task_id,str(int(task['input_version'])+1),task['workspace_version'])
                source=self.source(task)
                request={'user_input':task['request']['user_input'],'manual_proposal':proposal,'manual_source':source,
                         'optimization_objective':task['request'].get('optimization_objective') or source.get('objective','min_total_delay')}
                self.proposals.begin(guard,owner=owner,task_id=task_id,expected_revision=expected_revision,
                    command_key=command_key,identity=identity,request=request)
            with self.open() as runtime:
                context=ExecutionContext(identity,self.workspace.id,'manual_proposal')
                def stopped():
                    current=self.tasks.read(owner,task_id)
                    return (current['state'] not in ('needs_manual','awaiting_confirmation')
                            or current['revision']!=task['revision'] or current['run_id']!=task['run_id']
                            or current['workspace_version']!=task['workspace_version'])
                def record(kind,event):
                    self.proposals.record_event(guard,owner=owner,task_id=task_id,proposal_id=identity.run_id,
                        kind=kind,payload=event)
                try:
                    with execution_scope(context,record,stopped,seconds=3600):
                        view=runtime.inspect(identity)
                        if not view.state:view=runtime.start(identity,request)
                        elif not view.interrupts and not view.execution_done:view=runtime.resume(identity)
                        candidate=staged_candidate(view.state)
                        l4=candidate['l4_result']
                        admitted=(l4.get('validation_result') or {}).get('is_valid') is True and l4.get('policy_decision',{}).get('decision')=='accept'
                        summary={'validation_result':l4.get('validation_result'),'policy_decision':l4.get('policy_decision'),
                            'checkpoint':MANUAL_CHECKPOINT,'workflow_contract':view.state['workflow_contract'],
                            'producer':'human','candidate_sha256':candidate_digest(candidate) if admitted else None}
                except TimeoutError as error:
                    summary={'checkpoint':MANUAL_CHECKPOINT,'producer':'human',
                        'execution_status':'canceled_or_timed_out','reason':str(error)}
                    self.proposals.cancel(guard,owner=owner,task_id=task_id,proposal_id=identity.run_id,summary=summary)
                    return {'proposal_id':identity.run_id,'state':'canceled','summary':summary,'task':self.tasks.read(owner,task_id)}
                if not admitted:
                    if view.interrupts:runtime.resume(identity,review={'action':'continue','disposition':'rejected'})
                    self.proposals.reject(guard,owner=owner,task_id=task_id,proposal_id=identity.run_id,summary=summary)
                else:
                    try:self.proposals.adopt(guard,owner=owner,task_id=task_id,command_key=command_key,
                        identity=identity,request=request,summary=summary)
                    except TaskConflict as error:
                        summary['adoption_error']=str(error)
                        self.proposals.cancel(guard,owner=owner,task_id=task_id,proposal_id=identity.run_id,summary=summary)
                        return {'proposal_id':identity.run_id,'state':'canceled','summary':summary,'task':self.tasks.read(owner,task_id)}
            return {'proposal_id':identity.run_id,'state':'accepted' if admitted else 'rejected',
                    'summary':summary,'task':self.tasks.read(owner,task_id)}
