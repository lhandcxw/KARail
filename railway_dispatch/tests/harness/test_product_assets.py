"""Product asset boundaries and versioned reference checks; no model loading."""
from pathlib import Path
import json
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from config import LLMConfig
from railway_agent.grounding.incident_card import apply_grounding
from railway_agent.grounding.repository import REFERENCE_ROOT, load_grounding_knowledge
from railway_agent.rag.domain_qa import VerifiedQARetriever


class ProductAssetTests(unittest.TestCase):
    def test_timetable_queries_and_candidate_records_are_independent_of_execution(self):
        script = '''
import sys
from railway_agent.orchestration import candidate_records, workspace_queries
forbidden = {
    'railway_agent.orchestration.effective_workspace',
    'railway_agent.orchestration.stage_assembly',
    'railway_agent.orchestration.dispatch_graph',
    'railway_agent.orchestration.execution_checkpoints',
    'railway_agent.workflow.layer2_planner',
    'solver.rolling_horizon',
}
assert not forbidden.intersection(sys.modules), forbidden.intersection(sys.modules)
from railway_agent.orchestration import candidates
for name in ('candidate_digest', 'public_candidate', 'selected_candidate', 'staged_candidate'):
    assert getattr(candidates, name) is getattr(candidate_records, name)
'''
        result = subprocess.run([sys.executable, '-X', 'utf8', '-B', '-c', script],
                                cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_product_import_boundaries(self):
        from scripts.audit_architecture import boundary_rule, inventory

        self.assertIsNotNone(boundary_rule('harness.graph', 'solver.base'))
        self.assertIsNotNone(boundary_rule('scheduler_comparison.scheduler_interface', 'railway_agent.agents'))
        self.assertIsNotNone(boundary_rule('railway_agent.agents', 'web.app'))
        self.assertIsNotNone(boundary_rule('models.data_loader', 'scripts.audit_architecture'))
        self.assertIsNone(boundary_rule('web.task_api', 'railway_agent.orchestration.dispatch_service'))
        self.assertIsNotNone(boundary_rule('web.task_api', 'harness.task_store'))
        self.assertIsNotNone(boundary_rule('harness.command_store', 'harness.task_store'))
        self.assertIsNone(boundary_rule('railway_agent.orchestration.task_storage', 'harness.task_store'))
        self.assertIsNotNone(boundary_rule('rules.ttr_validator', 'solver.problem'))
        self.assertIsNotNone(boundary_rule('solver.base', 'scheduler_comparison.metrics'))
        self.assertIsNotNone(boundary_rule('solver.fcfs_scheduler', 'solver.rolling_horizon.scheduler'))
        self.assertIsNotNone(boundary_rule('models.data_loader', 'solver.problem'))
        self.assertIsNone(boundary_rule('solver.rolling_horizon.scheduler', 'scheduler_comparison.metrics'))
        report = inventory()
        self.assertEqual(report['layer_boundary_violations'], [])
        self.assertEqual(report['product_dependency_cycles'], [])
        self.assertIn('solver.rolling_horizon.scheduler', report['modules']['solver.rolling_horizon']['imports'])

    def test_only_report_strongly_connected_product_modules(self):
        from scripts.audit_architecture import product_dependency_cycles

        edges = [('a', 'b'), ('b', 'a'), ('a', 'c'), ('c', 'd'), ('d', 'e'), ('e', 'c'),
                 ('f', 'g'), ('f', 'h'), ('g', 'i'), ('h', 'i'),
                 ('i', 'tests.fixture'), ('tests.fixture', 'f'), ('i', 'scripts.audit'), ('scripts.audit', 'f')]
        self.assertEqual(product_dependency_cycles(reversed(edges)), [['a', 'b'], ['c', 'd', 'e']])

    def test_strict_architecture_command_rejects_cycle_inside_one_layer(self):
        from scripts import audit_architecture

        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            (root / 'config.py').write_text('', encoding='utf-8')
            (root / 'solver').mkdir()
            (root / 'solver/a.py').write_text('from .b import run', encoding='utf-8')
            (root / 'solver/b.py').write_text('def run(): import solver.a', encoding='utf-8')
            output = root / 'audit.json'
            with patch.object(audit_architecture, 'ROOT', root), patch('builtins.print'), \
                    patch.object(sys, 'argv', ['audit_architecture', '--strict', '--output', str(output)]):
                with self.assertRaises(SystemExit) as result:
                    audit_architecture.main()
            self.assertEqual(result.exception.code, 1)
            report = json.loads(output.read_text(encoding='utf-8'))
            self.assertEqual(report['layer_boundary_violations'], [])
            self.assertEqual(report['product_dependency_cycles'], [['solver.a', 'solver.b']])

    def test_solver_contract_is_lazy_and_legacy_exports_are_identical(self):
        script = '''
import sys
import solver.contract
assert {n for n in sys.modules if n.startswith('solver.')} == {'solver.contract'}
import solver.rolling_horizon as rolling
from solver.rolling_horizon import ScheduleState
assert {n for n in sys.modules if n.startswith('solver.rolling_horizon.')} == {
    'solver.rolling_horizon._core', 'solver.rolling_horizon.state',
}
from solver.rolling_horizon import *
assert len(rolling.__all__) == 9
for name in rolling.__all__:
    assert getattr(rolling, name) is globals()[name]
    assert name in dir(rolling)
assert rolling.RollingHorizonScheduler is rolling.scheduler.RollingHorizonScheduler
from solver import *
assert len(solver.__all__) == 12
for name in solver.__all__:
    assert getattr(solver, name) is globals()[name]
from solver import hierarchical_scheduler as current
from railway_agent import hierarchical_scheduler as compatible
for name in ('HierarchicalResult', 'HierarchicalScheduler', 'SolverMode', 'create_hierarchical_solver'):
    assert getattr(current, name) is getattr(compatible, name)
'''
        result = subprocess.run([sys.executable, '-X', 'utf8', '-B', '-c', script],
                                cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_rolling_exports_from_workspace_root(self):
        script = '''
from railway_dispatch.solver.rolling_horizon import *
from railway_dispatch.solver.rolling_horizon.scheduler import RollingHorizonScheduler as implementation
assert RollingHorizonScheduler is implementation
'''
        result = subprocess.run([sys.executable, '-X', 'utf8', '-B', '-c', script],
                                cwd=Path(__file__).resolve().parents[3], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_grounding_track_counts_match_current_operating_data(self):
        data = Path(__file__).resolve().parents[2] / 'data'
        knowledge = load_grounding_knowledge()
        loaded = {'stations.json': knowledge.stations, 'station_alias.json': knowledge.aliases}
        for filename, identity in (('stations.json', 'station_code'),
                                   ('station_alias.json', 'station_idx')):
            current = json.loads((data / filename).read_text(encoding='utf-8-sig'))
            reference = json.loads((REFERENCE_ROOT / filename).read_text(encoding='utf-8-sig'))
            by_id = {item[identity]: item for item in current}
            for item in reference:
                with self.subTest(file=filename, identity=item[identity]):
                    self.assertEqual(item['track_count'], by_id[item[identity]]['track_count'])
            for item in loaded[filename]:
                self.assertEqual(item['track_count'], by_id[item[identity]]['track_count'])

    def test_leaf_import_does_not_load_complete_orchestration(self):
        script = '''
import sys
import railway_agent
from railway_agent.grounding.incident_card import apply_grounding
assert "railway_agent.agents" not in sys.modules
assert "railway_agent.llm_workflow_engine" not in sys.modules
assert callable(apply_grounding)
assert len(railway_agent.__all__)==26
from railway_agent import LLMAgent, create_workflow_engine, SkillRegistry
assert callable(create_workflow_engine)
assert LLMAgent.__module__=="railway_agent.agents"
assert SkillRegistry.__module__=="railway_agent.adapters.skill_registry"
'''
        result = subprocess.run([sys.executable, '-X', 'utf8', '-B', '-c', script],
                                cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_workflow_leaf_import_keeps_stage_exports_lazy(self):
        script = '''
import sys
from importlib import import_module
import railway_agent
import railway_agent.workflow as workflow
from railway_agent.workflow.l4_summary_contract import validate_summary

exports = {
    'Layer1DataModeling': 'layer1_data_modeling',
    'Layer2Planner': 'layer2_planner',
    'Layer3Scheduler': 'layer3_scheduler',
    'Layer4Evaluation': 'layer4_evaluation',
    'IntentRouter': 'intent_router',
}
prefix = workflow.__name__ + '.'
loaded = {name for name in sys.modules if name.startswith(prefix)}
assert loaded == {prefix + 'l4_summary_contract'}, loaded
assert callable(validate_summary)
assert workflow.__all__ == list(exports)
assert set(exports) <= set(dir(workflow))
namespace = {}
exec('from railway_agent.workflow import *', namespace)
for name, module in exports.items():
    implementation = getattr(import_module(prefix + module), name)
    assert namespace[name] is implementation is getattr(workflow, name)
    if name in railway_agent.__all__:
        assert getattr(railway_agent, name) is implementation
'''
        result = subprocess.run([sys.executable, '-X', 'utf8', '-B', '-c', script],
                                cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_product_heavy_binds_native_stages_without_importing_legacy_engine(self):
        script = '''
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from unittest.mock import patch
from config import DispatchEnvConfig
from railway_agent.workflow import Layer1DataModeling
from railway_agent.workflow.dispatch_rules import build_feedback
from web.dispatch_service import get_dispatch_service

with TemporaryDirectory() as directory, patch.object(Layer1DataModeling, '_init_finetuned_model'), \\
        patch('railway_agent.workflow.layer1_data_modeling.DispatcherOperationGuideRetriever'):
    DispatchEnvConfig._load_config()['harness']['state_dir'] = str(Path(directory))
    service = get_dispatch_service()
    workspace = service.workspace()
    task_id = service.store.enqueue(owner='owner', session_id='test', workspace_id=workspace.id,
        request_key='assembly', request={'user_input': 'stage binding fixture'})
    executor = service._executor(workspace)
    with workspace.guard() as guard:
        lease = service.store.claim_next(guard, 'assembly-check')
        assert lease.identity.task_id == task_id
        services = executor.service_factory(lease)
        assert services.feedback is build_feedback
        assert 'railway_agent.llm_workflow_engine' not in sys.modules
    service.close()
'''
        result = subprocess.run([sys.executable, '-X', 'utf8', '-B', '-c', script],
                                cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_deployment_adapters_match_the_recorded_weights(self):
        import hashlib
        product = Path(__file__).resolve().parents[2]
        manifest = json.loads((product / 'docs/architecture/model_asset_manifest.json').read_text(encoding='utf-8'))
        paths = {'l1': LLMConfig.LOCAL_LORA_ADAPTER_PATH, 'domain_qa': LLMConfig.DOMAIN_QA_ADAPTER_PATH}
        for adapter in manifest['adapters']:
            root = product.parent / adapter['runtime_path']
            self.assertEqual(root.resolve(), Path(paths[adapter['role']]).resolve())
            for member in adapter['members']:
                with self.subTest(role=adapter['role'], member=member['path']):
                    self.assertEqual(hashlib.sha256((root / member['path']).read_bytes()).hexdigest(), member['sha256'])

    def test_qa_corpus_is_inside_product_and_validates(self):
        product = Path(__file__).resolve().parents[2]
        self.assertTrue(Path(LLMConfig.DOMAIN_QA_CORPUS_PATH).resolve().is_relative_to(product / 'knowledge'))
        retriever = VerifiedQARetriever(LLMConfig.DOMAIN_QA_CORPUS_PATH,
                                        LLMConfig.DOMAIN_QA_CORPUS_MANIFEST_SHA256)
        self.assertGreater(len(retriever.sources), 0)
        self.assertGreater(len(retriever.units), 0)
        manifest = json.loads((retriever.path / 'manifest.json').read_text(encoding='utf-8'))
        self.assertEqual({item['path'] for item in manifest['members']},
                         {'sources.snapshot.jsonl', 'evidence_units.jsonl'})

    def test_l1_uses_product_reference_without_initializing_a_model(self):
        from railway_agent.workflow.layer1_data_modeling import Layer1DataModeling
        with patch.object(Layer1DataModeling, '_init_finetuned_model'), \
                patch('railway_agent.workflow.layer1_data_modeling.DispatcherOperationGuideRetriever'):
            layer = Layer1DataModeling()
        self.assertTrue(layer._knowledge_adapter_available)
        self.assertEqual(len(layer._knowledge.registry), 147)
        self.assertEqual(len(layer._knowledge.station_by_code), 13)

    def test_l1_reference_rejects_modified_member(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for item in REFERENCE_ROOT.iterdir():
                if item.is_file():
                    (root / item.name).write_bytes(item.read_bytes())
            (root / 'stations.json').write_text('[]', encoding='utf-8')
            with self.assertRaisesRegex(ValueError, 'hash mismatch'):
                load_grounding_knowledge(root)

    def test_explicit_station_grounding(self):
        knowledge = load_grounding_knowledge()
        train = knowledge.trains[0]
        stop = train['schedule']['stops'][0]
        raw = {'affected_train_ids': [train['train_id']], 'location_type': 'station',
               'station_name': knowledge.name_by_code[stop['station_code']],
               'scene_category': '突发故障', 'fault_type': '信号设备故障',
               'expected_duration': 20, 'missing_fields': [], 'ambiguity_flags': []}
        grounded, trace = apply_grounding(raw, stop['arrival_time'], knowledge)
        self.assertEqual(grounded['station_code'], stop['station_code'])
        self.assertTrue(trace['scope_valid'])
        self.assertTrue(trace['topology_valid'])
        self.assertNotIn('location_code', raw)

    def test_product_http_entries_keep_native_routes_and_retire_direct_execution(self):
        script = '''
import tempfile
from pathlib import Path
from config import DispatchEnvConfig
with tempfile.TemporaryDirectory() as directory:
    values=DispatchEnvConfig._load_config()
    values['harness']['state_dir']=directory
    values['app']['chat_store_path']=str(Path(directory)/'chats.sqlite3')
    import web.app as backend
    client=backend.app.test_client()
    paths=['/api/dispatch','/api/agent_chat_with_comparison','/api/scheduler_comparison',
           '/api/preprocess_debug','/api/workflow/start','/api/workflow/next',
           '/api/workflow/continue','/api/workflow/reset']
    for path in paths:
        response=client.post(path,json={})
        assert response.status_code==404,(path,response.status_code)
        assert 'X-KARail-Operation-ID' not in response.headers
    assert client.get('/api/workflow/status').status_code==404
    page=client.get('/').get_data(as_text=True)
    assert 'comparison_tab' not in page and 'workflow_tab' not in page
    assert 'rolling_horizon_tab' in page and 'chatMessages' in page
    assert client.post('/api/agent_chat',json={'prompt':''}).status_code==200
    assert client.get('/api/dispatch/tasks').get_json()['tasks']==[]
    assert backend.llm_agent is None
'''
        result = subprocess.run([sys.executable, '-X', 'utf8', '-B', '-c', script],
                                cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, (result.stdout or '') + (result.stderr or ''))

    def test_product_initialization_does_not_access_experiment_folder(self):
        script = '''
import os,sys
def audit(event,args):
    if event == "open" and args and isinstance(args[0],(str,bytes,os.PathLike)):
        parts=os.fsdecode(args[0]).replace("\\\\","/").split("/")
        if "experiments" in parts: raise AssertionError("Product accessed experiment: "+str(args[0]))
sys.addaudithook(audit)
from unittest.mock import patch
from railway_agent.workflow.layer1_data_modeling import Layer1DataModeling
with patch.object(Layer1DataModeling,"_init_finetuned_model"), patch("railway_agent.workflow.layer1_data_modeling.DispatcherOperationGuideRetriever"):
    layer=Layer1DataModeling()
assert layer._knowledge_adapter_available
assert not any("experiments" in entry.replace("\\\\","/").split("/") for entry in sys.path)
'''
        result = subprocess.run([sys.executable, '-X', 'utf8', '-B', '-c', script],
                                cwd=Path(__file__).resolve().parents[2], capture_output=True, text=True, encoding='utf-8')
        self.assertEqual(result.returncode, 0, result.stderr)


if __name__ == '__main__':
    unittest.main()
