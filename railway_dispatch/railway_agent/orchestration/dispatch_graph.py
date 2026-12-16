"""Checkpointed L1–L4/ARDO execution ending at a durable human-action boundary.

No Web imports, case-library writes, timetable commits, or hidden full-workflow call.
The host remains responsible for task ownership, authorization and resource budgets.
"""
from contextlib import contextmanager
import logging

from langgraph.graph import END, START, StateGraph
from langgraph.types import interrupt, Command

from harness.contracts import StageState
from harness.runtime import StageRuntime, open_graph_runtime
from models.preprocess_models import CanonicalDispatchRequest
from models.workflow_models import AccidentCard, NetworkSnapshot

from railway_agent.workflow.dispatch_rules import (
    apply_requested_objective, assess_iteration, select_admitted_index, terminal_schedule_ready,
)

from .candidate_records import candidate_digest, decode_iteration, selected_candidate
from .codec import CODEC_VERSION, decode_result, encode_result
from .services import DispatchServices
from .execution_scope import execution_stage

logger = logging.getLogger(__name__)


class DispatchState(StageState):
    dispatch: dict


class DispatchRuntime(StageRuntime):
    def __init__(self, graph, contract, services):
        super().__init__(graph, contract)
        self._services = services

    def _config(self, identity):
        config = super()._config(identity)
        config['recursion_limit'] = max(25, self._contract['max_attempts'] * 4 + 10)
        return config

    def start(self, identity, request):
        if not isinstance(request, dict) or not isinstance(request.get('user_input'), str) or not request['user_input'].strip():
            raise ValueError('A non-empty dispatch user_input is required')
        allowed = {'user_input', 'enable_rag', 'optimization_objective', 'canonical_request', 'previous_accident_card','prior_user_inputs'}
        if set(request) - allowed:
            raise ValueError('Unknown dispatch input; runtime callbacks and budgets belong to the host execution scope')
        if not isinstance(request.get('enable_rag', True), bool):
            raise ValueError('enable_rag must be boolean')
        history=request.get('prior_user_inputs',[])
        if (not isinstance(history,list) or len(history)>64 or
                any(not isinstance(text,str) or not text.strip() or len(text)>8000 for text in history)):
            raise ValueError('prior_user_inputs须为至多64条非空原文，每条不超过8000字符')
        objective = request.get('optimization_objective')
        if objective is not None and objective not in ('min_total_delay', 'min_max_delay', 'min_avg_delay'):
            raise ValueError('Unsupported dispatch objective')
        return super().start(identity, request)

    def resume(self, identity, *, expected_next_stage=None, review=None):
        # Generic "continue" must not approve a candidate or bypass manual handling.
        view = self.inspect(identity)
        if view.interrupts:
            raise ValueError('Dispatch is waiting for an authorized business command; generic continue is not approval')
        if view.next_nodes and view.next_nodes != (expected_next_stage,):
            raise ValueError('Explicit expected_next_stage must match the inspected checkpoint before recovery')
        return super().resume(identity, review=review)

    def candidate(self, identity):
        """Read the selected admitted version, not merely the latest iteration."""
        state = self.inspect(identity).state
        candidate = selected_candidate(state)
        if not self._services.admitted(candidate):
            raise ValueError('Selected checkpoint candidate lacks admission evidence')
        return candidate

    def acknowledge_commit(self, identity, receipt):
        """Host supplies a verified durable workspace receipt; never approves here."""
        view = self.inspect(identity)
        if receipt.get('identity') != view.state.get('identity'):
            raise ValueError('Commit receipt identity mismatch')
        if view.execution_done:
            if (view.state.get('dispatch',{}).get('committed_version') != receipt.get('committed_version')
                    or candidate_digest(selected_candidate(view.state)) != receipt.get('candidate_sha256')):
                raise ValueError('Checkpoint already records another commit')
            return view
        if not view.interrupts:
            raise ValueError('Commit acknowledgment requires the candidate waiting boundary')
        self._graph.invoke(Command(resume={'action':'record_committed','receipt':receipt}),
                           self._config(identity),durability='sync')
        return self.inspect(identity)


class DispatchNodes:
    def __init__(self, services: DispatchServices, max_attempts: int, progress_callback=None):
        self.services = services
        self.max_attempts = max_attempts
        self.progress_callback = progress_callback

    @staticmethod
    def output(state, name):
        kind = {'terminal_L3': 'L3', 'terminal_L4': 'L4'}.get(name, name)
        return decode_result(kind, state['outputs'][name])

    def _progress(self, stage, status, state,**details):
        if self.progress_callback:
            try:
                self.progress_callback({'stage': stage, 'status': status,
                                        'attempt': len(state.get('dispatch', {}).get('history', [])) + 1,**details})
            except Exception:
                logger.warning('Dispatch progress subscriber failed', exc_info=True)

    def _call(self, state, name, function, **kwargs):
        with execution_stage(name,progress=lambda status,**details:self._progress(name,status,state,**details),
                             metadata={'attempt':len(state.get('dispatch',{}).get('history',[]))+1}):
            result = function(**kwargs)
            kind = {'terminal_L3': 'L3', 'terminal_L4': 'L4'}.get(name, name)
            record = encode_result(kind, result)
        outputs = dict(state['outputs'])
        if name == 'L2':
            # Old candidates stay in versioned history, not the current stage slots.
            outputs.pop('L3', None)
            outputs.pop('L4', None)
        outputs[name] = record
        return {'outputs': outputs}

    @staticmethod
    def _input(state):
        request = state['request']
        return request, request.get('enable_rag', True)

    def l1(self, state):
        request, rag = self._input(state)
        canonical = request.get('canonical_request')
        previous = request.get('previous_accident_card')
        def extract(**kwargs):
            # If cancellation occurred before L1 checkpointing, reconstruct prior
            # input versions separately. No concatenated text replaces user_input.
            context_count=0
            if kwargs.get('previous_accident_card') is None:
                for text in request.get('prior_user_inputs',[]):
                    prior=self.services.model_incident(user_input=text,enable_rag=rag,
                        canonical_request=None,previous_accident_card=kwargs.get('previous_accident_card'))
                    card=prior.get('accident_card')
                    if not isinstance(card,AccidentCard):raise ValueError('历史输入未产生可核对事故卡')
                    kwargs['previous_accident_card']=card
                    context_count+=1
            result=self.services.model_incident(**kwargs)
            if request.get('prior_user_inputs'):
                result=dict(result,input_context={'prior_versions':len(request['prior_user_inputs']),
                    'reconstructed_versions':context_count,'checkpoint_card_reused':previous is not None})
            return result
        return self._call(state, 'L1', extract,
                          user_input=request['user_input'], enable_rag=rag,
                          canonical_request=CanonicalDispatchRequest.model_validate(canonical) if canonical is not None else None,
                          previous_accident_card=AccidentCard.model_validate(previous) if previous is not None else None)

    def route_l1(self, state):
        card = self.output(state, 'L1').get('accident_card')
        if not isinstance(card, AccidentCard):
            raise ValueError('L1 must return an AccidentCard')
        return 'snapshot' if card.is_complete else 'missing_input'

    def missing_input(self, state):
        return {'dispatch': {'status': 'needs_input', 'history': [],
                             'missing_fields': self.output(state, 'L1')['accident_card'].missing_fields}}

    def snapshot(self, state):
        def build():
            try:
                canonical, snapshot = self.services.build_snapshot(
                    self.output(state, 'L1')['accident_card'], state['request']['user_input'])
                if not isinstance(snapshot, NetworkSnapshot):
                    raise ValueError('调度必须具有显式 NetworkSnapshot，不能以全量数据绕过快照')
                return {'canonical_request': canonical, 'network_snapshot': snapshot,
                        'mode': snapshot.solving_window.get('mode', 'snapshot')}
            except TimeoutError:
                raise
            except Exception as error:
                # Product construction already attempted its explicit full snapshot.
                # Without any valid snapshot, preserve evidence and wait for a person.
                return {'canonical_request': None, 'network_snapshot': None,
                        'mode': 'snapshot_unavailable', 'reason': str(error)}
        return self._call(state, 'snapshot', build)

    def route_snapshot(self, state):
        return 'L2' if self.output(state, 'snapshot')['network_snapshot'] is not None else 'snapshot_failed'

    def snapshot_failed(self, state):
        return {'dispatch': {'status': 'needs_manual', 'history': [], 'candidate_ref': None,
                             'failure_stage': 'snapshot', 'reason': self.output(state, 'snapshot').get('reason')}}

    def l2(self, state):
        request, rag = self._input(state)
        def plan(**kwargs):
            return apply_requested_objective(self.services.plan(**kwargs), request.get('optimization_objective'))

        return self._call(state, 'L2', plan,
                          accident_card=self.output(state, 'L1')['accident_card'],
                          network_snapshot=self.output(state, 'snapshot')['network_snapshot'],
                          previous_feedback=state.get('dispatch', {}).get('previous_feedback'), enable_rag=rag,
                          user_input=request['user_input'],
                          prior_user_inputs=request.get('prior_user_inputs'),
                          optimization_objective=request.get('optimization_objective'))

    def l3(self, state, *, terminal=False):
        _, rag = self._input(state)
        return self._call(state, 'terminal_L3' if terminal else 'L3', self.services.schedule,
                          accident_card=self.output(state, 'L1')['accident_card'],
                          network_snapshot=self.output(state, 'snapshot')['network_snapshot'],
                          planner_decision={} if terminal else self.output(state, 'L2').get('planner_decision', {}),
                          enable_rag=rag)

    def l4(self, state, *, terminal=False):
        _, rag = self._input(state)
        result = self.output(state, 'terminal_L3' if terminal else 'L3')
        return self._call(state, 'terminal_L4' if terminal else 'L4', self.services.evaluate,
                          skill_execution_result=result['skill_execution_result'],
                          solver_response=result.get('solver_response'), enable_rag=rag)

    def assess(self, state):
        control = dict(state.get('dispatch', {}))
        history = list(control.get('history', []))
        l4 = self.output(state, 'L4')
        diagnosis, replan = assess_iteration(
            l4, len(history), self.max_attempts, feedback=self.services.feedback)
        history.append({**{name: state['outputs'][name] for name in ('L2', 'L3', 'L4')},
                        'feedback': diagnosis})
        control.update(history=history, previous_feedback=diagnosis,
                       next_node='L2' if replan else 'select')
        return {'dispatch': control}

    def select(self, state):
        control = dict(state['dispatch'])
        plan = self.output(state, 'L2').get('planner_decision') or {}
        index = select_admitted_index(
            map(decode_iteration, control['history']),
            objective=plan.get('optimization_objective', 'min_total_delay'),
            admitted=self.services.admitted, choose_best=self.services.choose_best)
        if index is not None:
            control.update(status='awaiting_confirmation', candidate_ref={'kind': 'iteration', 'index': index},
                           final_source='accept', next_node='wait')
        else:
            control.update(status='terminal_fallback', next_node='terminal_L3')
        return {'dispatch': control}

    def route_terminal_l3(self, state):
        result = self.output(state, 'terminal_L3')
        return 'terminal_L4' if terminal_schedule_ready(result) else 'terminal_result'

    def terminal_result(self, state):
        control = dict(state['dispatch'])
        iteration = {'l3_result': self.output(state, 'terminal_L3'),
                     'l4_result': self.output(state, 'terminal_L4') if 'terminal_L4' in state['outputs'] else {}}
        if self.services.admitted(iteration):
            control.update(status='awaiting_confirmation', candidate_ref={'kind': 'terminal'},
                           final_source='terminal_fcfs_policy_accepted')
        else:
            control.update(status='needs_manual', candidate_ref=None, final_source='refused')
        return {'dispatch': control}

    @staticmethod
    def wait(state):
        command = interrupt({'kind': state['dispatch']['status'], 'identity': state['identity'],
                   'candidate_ref': state['dispatch'].get('candidate_ref'),
                   'missing_fields': state['dispatch'].get('missing_fields', [])})
        receipt = command.get('receipt',{}) if isinstance(command,dict) else {}
        if (isinstance(command,dict) and command.get('action')=='record_committed'
                and state['dispatch']['status']=='awaiting_confirmation'
                and receipt.get('identity')==state['identity']
                and isinstance(receipt.get('committed_version'),str) and receipt['committed_version'].startswith('wv_')):
            if candidate_digest(selected_candidate(state)) != receipt.get('candidate_sha256'):
                raise ValueError('Commit receipt candidate mismatch')
            return {'dispatch':dict(state['dispatch'],status='completed',committed_version=receipt['committed_version'])}
        raise ValueError('A business command handler is required to leave this dispatch boundary')


def build_dispatch_graph(services, checkpointer, *, max_attempts, progress_callback=None):
    nodes = DispatchNodes(services, max_attempts, progress_callback)
    graph = StateGraph(DispatchState)
    for name in ('l1', 'snapshot', 'snapshot_failed', 'l2', 'l3', 'l4', 'assess', 'select', 'missing_input', 'terminal_result', 'wait'):
        graph.add_node(name.upper() if name in ('l1', 'l2', 'l3', 'l4') else name, getattr(nodes, name))
    graph.add_node('terminal_L3', lambda state: nodes.l3(state, terminal=True))
    graph.add_node('terminal_L4', lambda state: nodes.l4(state, terminal=True))
    graph.add_edge(START, 'L1')
    graph.add_conditional_edges('L1', nodes.route_l1, {'snapshot': 'snapshot', 'missing_input': 'missing_input'})
    graph.add_edge('missing_input', 'wait')
    graph.add_conditional_edges('snapshot', nodes.route_snapshot, {'L2': 'L2', 'snapshot_failed': 'snapshot_failed'})
    graph.add_edge('snapshot_failed', 'wait')
    graph.add_edge('L2', 'L3')
    graph.add_edge('L3', 'L4')
    graph.add_edge('L4', 'assess')
    graph.add_conditional_edges('assess', lambda state: state['dispatch']['next_node'], {'L2': 'L2', 'select': 'select'})
    graph.add_conditional_edges('select', lambda state: state['dispatch']['next_node'], {'wait': 'wait', 'terminal_L3': 'terminal_L3'})
    graph.add_conditional_edges('terminal_L3', nodes.route_terminal_l3, {'terminal_L4': 'terminal_L4', 'terminal_result': 'terminal_result'})
    graph.add_edge('terminal_L4', 'terminal_result')
    graph.add_edge('terminal_result', 'wait')
    graph.add_edge('wait', END)
    return graph.compile(checkpointer=checkpointer)


@contextmanager
def open_dispatch_runtime(database, services, *, max_attempts=3, contract_version='karail_dispatch_graph_v4',
                          progress_callback=None, read_only=False):
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
        raise ValueError('max_attempts must be a positive integer')
    if not isinstance(contract_version, str) or not contract_version.strip():
        raise ValueError('A dispatch graph contract version is required')
    contract = {'version': contract_version, 'codec_version': CODEC_VERSION,
                'snapshot_contract': 'snapshot_boundary_v1',
                'snapshot_failure': 'explicit_full_snapshot_or_manual',
                'explanation_contract': 'l4_compact_summary_v1',
                'max_attempts': max_attempts, 'human_boundary': 'business_commands_only'}
    builder = lambda saver: build_dispatch_graph(services, saver, max_attempts=max_attempts,
                                                 progress_callback=progress_callback)
    runtime_type = lambda graph, configuration: DispatchRuntime(graph, configuration, services)
    with open_graph_runtime(database, builder, contract=contract, runtime_type=runtime_type, read_only=read_only) as runtime:
        yield runtime


def inspect_dispatch(database, identity, *, max_attempts=3, contract_version='karail_dispatch_graph_v4'):
    """Read the real graph state without constructing models/domain services."""
    from pathlib import Path
    from harness.contracts import RunView
    if not Path(database).is_file():
        return RunView({}, (), (), ())
    with open_dispatch_runtime(database, None, max_attempts=max_attempts,
                               contract_version=contract_version, read_only=True) as runtime:
        return runtime.inspect(identity)


def inspect_dispatch_evidence(database, identity):
    """Read recorded v4/v5 evidence only; never authorize resume or migration.

    Historical attempts retain their recorded contract, which can differ from
    the current manual candidate's contract. Execution still uses strict runtime
    contract checks. No graph invocation or domain service is constructed here.
    """
    from dataclasses import asdict
    from pathlib import Path
    from langgraph.checkpoint.sqlite import SqliteSaver
    from harness.contracts import portable_copy
    if not Path(database).is_file():
        return {}
    with SqliteSaver.from_conn_string(str(database)) as saver:
        graph = build_dispatch_graph(None, saver, max_attempts=1)
        state = portable_copy(graph.get_state({'configurable': {'thread_id': identity.run_id}}).values)
    if state and (state.get('identity') != asdict(identity) or
            state.get('workflow_contract', {}).get('version') not in ('karail_dispatch_graph_v4', 'karail_dispatch_graph_v5')):
        raise ValueError('历史执行身份或诊断契约不受支持；不能解释为当前任务结果')
    return state
