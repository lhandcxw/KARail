"""Static module ownership inventory, excluding experiments and historical copies.

Missing inbound imports are candidates for review, never evidence of dead code:
CLI entry points, dynamic loading and external consumers require separate checks.
"""
import argparse
import ast
from collections import Counter, defaultdict
import hashlib
from importlib.util import resolve_name
import json
from pathlib import Path
import re


ROOT = Path(__file__).resolve().parents[1]
SOURCE_ROOTS = ('harness', 'models', 'railway_agent', 'rules', 'scheduler_comparison',
                'solver', 'visualization', 'web', 'scripts', 'tests')
MAINTENANCE = {'scripts', 'tests'}


def product_dependency_cycles(edges):
    """Return deterministic strongly connected groups, excluding maintenance imports."""
    import networkx as nx

    graph = nx.DiGraph()
    graph.add_edges_from((source, target) for source, target in edges
                         if source.partition('.')[0] not in MAINTENANCE
                         and target.partition('.')[0] not in MAINTENANCE)
    return sorted(sorted(group) for group in nx.strongly_connected_components(graph) if len(group) > 1)


def boundary_rule(source, target):
    """Check direct imports, including lazily imported modules inside functions."""
    origin = source.partition('.')[0]
    dependency = target.partition('.')[0]
    if origin in MAINTENANCE:
        return None
    if source == 'rules.ttr_validator':
        return 'independent_validator_must_not_import_product'
    if source.startswith('solver.') and not source.startswith('solver.rolling_horizon'):
        if dependency == 'scheduler_comparison' or target.startswith('solver.rolling_horizon'):
            return 'solver_core_must_not_import_scheduling_adapters'
    # Product code constructs the concrete store at the application boundary.
    # Other consumers use the public conflict type or receive a store instance.
    if target == 'harness.task_store' and source != 'railway_agent.orchestration.task_storage':
        return 'task_store_must_be_injected'
    if origin == dependency:
        return None
    if dependency in MAINTENANCE:
        return 'runtime_must_not_import_maintenance_code'
    if origin in {'models', 'config'} and dependency != 'config':
        return 'data_contracts_must_not_depend_on_runtime_layers'
    if origin == 'harness':
        return 'generic_harness_must_not_import_product'
    if dependency == 'web':
        return 'domain_must_not_import_http_adapter'
    if origin in {'solver', 'rules', 'models', 'scheduler_comparison'} and dependency in {'railway_agent', 'harness'}:
        return 'scheduling_core_must_not_import_orchestration'
    return None


def inventory():
    modules, duplicates, long_functions, edges = {}, defaultdict(list), [], set()
    files = [ROOT / 'config.py'] + [p for name in SOURCE_ROOTS for p in (ROOT / name).rglob('*.py')
                                   if '__pycache__' not in p.parts]
    for path in sorted(files):
        relative = path.relative_to(ROOT)
        module = '.'.join(relative.with_suffix('').parts)
        is_package = module.endswith('.__init__')
        if is_package:
            module = module[:-9]
        text = path.read_text(encoding='utf-8-sig')
        tree = ast.parse(text, filename=str(relative))
        modules[module] = {'file': relative.as_posix(), 'lines': len(text.splitlines()), 'imports': []}
        if text.strip():
            duplicates[hashlib.sha256(path.read_bytes()).hexdigest()].append(relative.as_posix())
        package = module if is_package else module.rpartition('.')[0]
        for node in ast.walk(tree):
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)) and node.end_lineno - node.lineno + 1 >= 80:
                long_functions.append({'file': relative.as_posix(), 'name': node.name,
                                       'line': node.lineno, 'lines': node.end_lineno - node.lineno + 1})
            if isinstance(node, ast.Import):
                modules[module]['imports'].extend(item.name for item in node.names)
            elif isinstance(node, ast.ImportFrom):
                base = node.module or ''
                if node.level:
                    parts = package.split('.') if package else []
                    parts = parts[:len(parts) - node.level + 1]
                    base = '.'.join(parts + ([base] if base else []))
                modules[module]['imports'].append(base)
                modules[module]['imports'].extend(base + '.' + item.name for item in node.names)
        # Include known lazy facade exports without importing application modules.
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == '_EXPORTS' for t in node.targets):
                exports = ast.literal_eval(node.value)
                modules[module]['imports'].extend(resolve_name(target, package) for target in exports.values())
    for name, entry in modules.items():
        entry['imports'] = sorted({item for item in entry['imports'] if item in modules and item != name})
        edges.update((name, target) for target in entry['imports'])
    incoming = Counter(target for source, target in edges)
    boundaries = []
    for source, target in sorted(edges):
        rule = boundary_rule(source, target)
        if rule:
            boundaries.append({'file': modules[source]['file'], 'module': source, 'target': target, 'rule': rule})
    js_duplicates = []
    for path in (ROOT / 'web/static').glob('*.js'):
        counts = Counter(re.findall(r'^(?:async\s+)?function\s+(\w+)\s*\(', path.read_text(encoding='utf-8'), re.M))
        js_duplicates.extend({'file': path.relative_to(ROOT).as_posix(), 'function': name, 'definitions': count}
                             for name, count in counts.items() if count > 1)
    return {'schema_version': 'karail_static_architecture_v1', 'module_count': len(modules),
            'local_import_edge_count': len(edges), 'modules': modules,
            'layer_boundary_violations': boundaries,
            'product_dependency_cycles': product_dependency_cycles(edges),
            'identical_nonempty_python_files': [group for group in duplicates.values() if len(group) > 1],
            'no_static_inbound_candidates': sorted(name for name in modules if not incoming[name]),
            'long_functions': sorted(long_functions, key=lambda item: (-item['lines'], item['file'])),
            'duplicate_global_js_functions': js_duplicates,
            'limitations': 'Static candidates only; no automatic deletion. Experiments, docs snapshots, weights and data not scanned.'}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, required=True)
    parser.add_argument('--strict', action='store_true', help='Fail on reverse dependencies or product cycles')
    args = parser.parse_args()
    report = inventory()
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({key: report[key] for key in ('module_count', 'local_import_edge_count',
                                                  'identical_nonempty_python_files', 'duplicate_global_js_functions',
                                                  'layer_boundary_violations', 'product_dependency_cycles')}))
    if args.strict and (report['layer_boundary_violations'] or report['product_dependency_cycles']):
        raise SystemExit(1)


if __name__ == '__main__':
    main()
