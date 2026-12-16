"""Read-only inventory of effective product assets; never infer deletion safety."""
import argparse
import json
from pathlib import Path

from config import AppConfig, DispatchEnvConfig, LLMConfig


PRODUCT = Path(__file__).resolve().parents[1]
WORKSPACE = PRODUCT.parent


def inventory():
    assets = []
    def add(name, role, path, *, required=True, rebuildable=False):
        path = Path(path).resolve() if path else None
        assets.append({'name': name, 'role': role, 'path': str(path) if path else None,
                       'required': required, 'exists': path.exists() if path else False,
                       'rebuildable': rebuildable})
    add('base_model', 'inference_weights', LLMConfig.LOCAL_BASE_MODEL_PATH,
        required=LLMConfig.PROVIDER == 'local')
    add('l1_adapter', 'inference_weights', LLMConfig.LOCAL_LORA_ADAPTER_PATH,
        required=LLMConfig.PROVIDER == 'local' and LLMConfig.L1_EXTRACTION_MODE == 'finetuned')
    add('domain_qa_adapter', 'inference_weights', LLMConfig.DOMAIN_QA_ADAPTER_PATH,
        required=LLMConfig.DOMAIN_QA_ENABLED)
    add('embedding_model', 'retrieval_weights', LLMConfig.LOCAL_EMBED_MODEL_PATH)
    add('domain_qa_evidence', 'verified_runtime_knowledge', LLMConfig.DOMAIN_QA_CORPUS_PATH,
        required=LLMConfig.DOMAIN_QA_ENABLED)
    for name in ('plan_timetable.csv', 'stations.json', 'station_alias.json', 'train_id_mapping.csv'):
        add(name, 'operating_reference', PRODUCT / 'data' / name)
    add('l1_grounding_snapshot', 'frozen_grounding_reference', PRODUCT / 'data/grounding/l1_reference_v1')
    for category in ('operations', 'l1_foundation', 'l3_strategy', 'rules', 'reference', 'l4_cases'):
        add(category, 'runtime_knowledge', PRODUCT / 'knowledge' / category)
    add('portfolio_v2', 'runtime_solver_selection_data', PRODUCT / 'knowledge/portfolio/published/v2')
    add('embedding_indexes', 'derived_retrieval_index', PRODUCT / 'knowledge/indexes/embeddings',
        required=False, rebuildable=True)
    store = Path(DispatchEnvConfig.get('app.chat_store_path', 'data/chat_history.sqlite3'))
    add('chat_history', 'durable_user_state', store if store.is_absolute() else PRODUCT / store,
        required=False)
    state = Path(DispatchEnvConfig.get('harness.state_dir', 'data/harness'))
    state = state if state.is_absolute() else PRODUCT / state
    add('harness_task_state', 'durable_task_and_event_state', state/'tasks.sqlite3', required=False)
    add('harness_checkpoints', 'durable_execution_checkpoints', state/'checkpoints.sqlite3', required=False)
    add('rolling_checkpoints', 'durable_rolling_execution_checkpoints', state/'rolling_checkpoints.sqlite3', required=False)
    add('manual_checkpoints', 'durable_manual_timetable_checkpoints', state/'manual_checkpoints.sqlite3', required=False)
    add('service_observations', 'durable_service_observation_state', state/'service_observations.sqlite3', required=False)
    add('tls_certificate', 'deployment_identity', AppConfig.SSL_CERT_PATH, required=False)
    add('tls_private_key', 'deployment_identity', AppConfig.SSL_KEY_PATH, required=False)
    # These are effective configuration roots, not a scan of every historical file.
    historical_roots = (WORKSPACE / 'datasets', WORKSPACE / 'output', PRODUCT / 'experiments')
    for asset in assets:
        path = Path(asset['path']) if asset['path'] else None
        asset['in_historical_directory'] = bool(path and any(path.is_relative_to(root) for root in historical_roots))
    return assets


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path)
    parser.add_argument('--strict', action='store_true', help='Fail for a missing required asset root')
    args = parser.parse_args()
    assets = inventory()
    report = {'schema_version': 'karail_asset_inventory_v1', 'assets': assets,
              'missing_required': [a['name'] for a in assets if a['required'] and not a['exists']],
              'historical_runtime_roots': [a['name'] for a in assets if a['in_historical_directory']],
              'scope': 'Existence and effective roots only; hash checks are separate. No deletion authorization.'}
    body = json.dumps(report, ensure_ascii=False, indent=2) + '\n'
    if args.output:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(body, encoding='utf-8')
    else:
        print(body, end='')
    if args.strict and report['missing_required']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
