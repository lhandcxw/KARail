"""Auditable project metrics; no claim of an operator's certified KPI standard."""
import math
from config import DispatchEnvConfig
from solver.contract import time_seconds

METRIC_CONTRACT_VERSION = 'karail_timetable_metrics_20261009'
ARRIVAL_KPI_VERSION = 'karail_arrival_quality_20261009'


def finite_nonnegative(value, name):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value) or value < 0:
        raise ValueError(f'{name}须为非负有限数值')
    return value


def summarize_schedule(schedule, original_schedule=None):
    """Validate counters against clocks when supplied; never infer missing arrival delays.

    Counter-only schedules remain supported for legacy comparison callers. Their
    destination arrival metrics are unavailable, rather than substituted departures.
    Extended service-day clocks (e.g. 25:00) must be supplied across midnight.
    """
    if not isinstance(schedule, dict) or not schedule:
        raise ValueError('指标需要非空列车时刻表')
    if original_schedule is not None and (not isinstance(original_schedule, dict) or set(original_schedule) != set(schedule)):
        raise ValueError('基准与方案列车集合不一致')
    departures, arrivals, station_trains = {}, {}, {}
    names = {}
    for tid, rows in schedule.items():
        if not isinstance(tid, str) or not tid or not isinstance(rows, (list, tuple)) or not rows:
            raise ValueError('列车标识和站序不能为空')
        reference = original_schedule[tid] if original_schedule is not None else None
        if original_schedule is not None and (not isinstance(reference, (list, tuple)) or len(reference) != len(rows)):
            raise ValueError(f'{tid}: 基准站序不一致')
        seen, dep_values, arr_values = set(), [], []
        for idx, row in enumerate(rows):
            if not isinstance(row, dict) or not isinstance(row.get('station_code'), str) or not row['station_code'] or row['station_code'] in seen:
                raise ValueError(f'{tid}: 站码缺失或重复')
            sc = row['station_code']; seen.add(sc)
            ref = reference[idx] if reference is not None else None
            if reference is not None and (not isinstance(ref, dict) or ref.get('station_code') != sc):
                raise ValueError(f'{tid}: 基准站序不一致')
            values = {}
            for event in ('arrival', 'departure'):
                current = row.get(event + '_time')
                original = row.get('original_' + event)
                from_ref = ref.get('original_' + event, ref.get(event + '_time')) if ref is not None else None
                if original is not None and from_ref is not None and time_seconds(original) != time_seconds(from_ref):
                    raise ValueError(f'{tid}/{sc}: 原始{event}时刻与基准不一致')
                original = original if original is not None else from_ref
                if current is not None and original is not None:
                    values[event] = max(0, time_seconds(current) - time_seconds(original))
                else:
                    # Validate present clocks even if their counterpart is absent.
                    for clock in (current, original):
                        if clock is not None: time_seconds(clock)
                    values[event] = None
            if values['departure'] is None:
                delay = finite_nonnegative(row.get('delay_seconds'), f'{tid}/{sc}: delay_seconds')
            else:
                delay = values['departure']
                if 'delay_seconds' in row and finite_nonnegative(row['delay_seconds'], 'delay_seconds') != delay:
                    raise ValueError(f'{tid}/{sc}: 出发延误记录与到发时刻不一致')
            dep_values.append(delay); arr_values.append(values['arrival'])
            names[sc] = row.get('station_name') or sc
            if delay > 0: station_trains.setdefault(sc, set()).add(tid)
        departures[tid] = dep_values; arrivals[tid] = arr_values
    maxima = [max(v) for v in departures.values()]
    affected = sum(d > 0 for d in maxima)
    total = sum(sum(v) for v in departures.values())
    mean_max = sum(maxima) / len(maxima)
    legacy_avg = total / affected if affected else 0.0
    depth = max(sum(d > 0 for d in row) for row in departures.values())
    threshold = finite_nonnegative(DispatchEnvConfig.on_time_threshold_seconds(), '准点阈值')
    strict = finite_nonnegative(DispatchEnvConfig.expert_strict_punctuality_threshold(), '严格阈值')
    terminal = [row[-1] for row in arrivals.values()]
    terminal_available = all(d is not None for d in terminal)
    recovery_count = sum(row[-1] < next((d for d in row if d > 0), 0)
                         for row in departures.values() if any(d > 0 for d in row))
    busiest = min(station_trains, key=lambda sc: (-len(station_trains[sc]), sc)) if station_trains else None
    variance = sum((d - mean_max) ** 2 for d in maxima) / len(maxima)
    return {
        'metric_contract_version': METRIC_CONTRACT_VERSION,
        'population_train_ids': list(departures), 'total_trains': len(departures),
        'departure_delays_by_train': departures, 'arrival_delays_by_train': arrivals,
        'total_delay_seconds': total, 'max_delay_seconds': max(maxima),
        'avg_delay_seconds': legacy_avg, 'avg_delay_definition': 'total_departure_delay_per_affected_train',
        'fixed_population_avg_max_delay_seconds': mean_max,
        'affected_trains_count': affected, 'delay_variance': variance,
        'propagation_depth': depth,
        'propagation_coefficient': depth / (legacy_avg / 60) if legacy_avg else 0.0,
        'on_time_threshold_seconds': threshold, 'strict_threshold_seconds': strict,
        'on_time_operator': '<=',
        'on_time_rate': sum(d <= threshold for d in maxima) / len(maxima),
        'punctuality_strict': sum(d <= strict for d in maxima) / len(maxima),
        'terminal_on_time_rate': sum(d <= threshold for d in terminal) / len(terminal) if terminal_available else None,
        'terminal_arrival_available': terminal_available,
        'delay_recovery_rate': recovery_count / affected if affected else None,
        'recovery_train_count': recovery_count,
        'station_pressure_max': len(station_trains[busiest]) if busiest else 0,
        'station_pressure_max_name': names[busiest] if busiest else '-',
        'station_pressure_max_code': busiest,
        'delay_concentration_index': math.sqrt(variance) / mean_max if mean_max else 0.0,
    }


def dispatcher_metrics(original_schedule, optimized_schedule):
    """Compact display metrics. Missing/invalid input stays unavailable."""
    try:
        s = summarize_schedule(optimized_schedule, original_schedule)
    except (ValueError, TypeError, KeyError) as exc:
        return {'available': False, 'metric_contract_version': METRIC_CONTRACT_VERSION,
                'unavailable_reason': str(exc), **{k: None for k in (
                    'terminal_on_time_rate', 'delay_recovery_rate', 'station_pressure_max', 'adjustment_ratio')}}
    return _dispatcher_view(s)


def _dispatcher_view(s):
    # Reuse the same validated summary as the rest of the HTTP response.
    fields = ('terminal_on_time_rate', 'delay_recovery_rate', 'recovery_train_count',
              'station_pressure_max', 'station_pressure_max_name', 'station_pressure_max_code',
              'delay_concentration_index', 'total_trains', 'affected_trains_count',
              'on_time_threshold_seconds', 'on_time_operator', 'metric_contract_version')
    return {**{k: s[k] for k in fields}, 'available': True,
            'adjustment_ratio': s['affected_trains_count'] / s['total_trains'],
            'definitions': {
                'terminal_on_time_rate': '各列在建模区段最后节点的到达延误<=配置阈值；非全线路终到认证',
                'delay_recovery_rate': '受影响列车中末节点出发延误小于首次正出发延误的比例；无受影响列车为null',
                'station_pressure_max': '全方案同一节点出发延误>0的不同列车数最大值；不是同时占用或容量利用率',
            }}


def scoped_metric_payload(original_schedule, optimized_schedule, validation_result=None):
    """Project reference to the independently validated model's event population.

    Omitted trains remain unreturned, never zero-delay adjusted trains. The strict
    metric contract still checks every returned path and its original clocks.
    Callers must retain their separate solution admission checks.
    """
    if not isinstance(original_schedule, dict) or not isinstance(optimized_schedule, dict) or not optimized_schedule:
        raise ValueError('统计范围需要非空原图和返回方案')
    unknown = set(optimized_schedule) - set(original_schedule)
    if unknown:
        raise ValueError('返回方案包含原图之外的车次: ' + ', '.join(sorted(unknown)))
    reference = {tid: original_schedule[tid] for tid in optimized_schedule}
    validation = validation_result or {}
    scope = validation.get('model_scope') or {}
    partial = []
    if scope:
        if (validation.get('status') != 'checked' or validation.get('is_valid') is not True
                or not validation.get('constraint_profile_fingerprint')
                or scope.get('constraint_profile_fingerprint') != validation.get('constraint_profile_fingerprint')):
            raise ValueError('模型统计范围缺少相同指纹的独立验证')
        planned = scope.get('planned_events')
        if not isinstance(planned, list) or not planned:
            raise ValueError('模型统计范围缺少计划事件')
        declared = {}
        for row in planned:
            if not isinstance(row, list) or len(row) != 4 or (row[0], row[1]) in declared:
                raise ValueError('模型统计范围事件格式错误或重复')
            declared[(row[0], row[1])] = row[2:]
        returned = [(tid, row['station_code']) for tid, rows in optimized_schedule.items() for row in rows]
        if len(returned) != len(set(returned)) or set(returned) != set(declared):
            raise ValueError('返回节点与独立验证的模型事件集合不一致')
        reference = {}
        for tid, rows in optimized_schedule.items():
            projected = [r for r in original_schedule[tid] if (tid, r['station_code']) in declared]
            if len(projected) != len(rows):
                raise ValueError(f'{tid}: 模型节点缺少原图依据')
            for row in projected:
                expected = declared[(tid, row['station_code'])]
                clocks = [time_seconds(row.get('original_'+side, row.get(side+'_time'))) for side in ('arrival','departure')]
                if clocks != expected:
                    raise ValueError(f'{tid}: 模型计划时刻与原图不一致')
            reference[tid] = projected
            if len(projected) < len(original_schedule[tid]):
                partial.append(tid)
    payload = metric_payload(reference, optimized_schedule)
    omitted = sorted(set(original_schedule) - set(optimized_schedule))
    payload['metric_scope'] = {
        'basis': 'validated_model_events' if scope else 'returned_complete_train_paths',
        'population_train_ids': list(optimized_schedule),
        'reference_total_trains': len(original_schedule),
        'returned_train_count': len(optimized_schedule),
        'not_returned_train_count': len(omitted),
        'not_returned_train_ids': omitted,
        'partial_train_ids': partial,
        'partial_train_count': len(partial),
        'returned_event_count': sum(len(rows) for rows in optimized_schedule.values()),
        'not_returned_node_count': sum(len(original_schedule[tid])-len(reference[tid]) for tid in optimized_schedule),
        'note': '仅统计本次模型事件；未返回列车或节点不计为零延误或准点'}
    return payload


def metric_payload(original_schedule, optimized_schedule):
    """Shared HTTP/SSE view; incompatible upstream averages remain legacy fields."""
    s = summarize_schedule(optimized_schedule, original_schedule)
    return {
        'metric_contract_version': METRIC_CONTRACT_VERSION,
        'total_trains': s['total_trains'],
        'on_time_rate': s['on_time_rate'],
        'on_time_threshold_seconds': s['on_time_threshold_seconds'], 'on_time_operator': '<=',
        'delay_statistics': {
            'total_delay_minutes': s['total_delay_seconds'] / 60,
            'max_delay_minutes': s['max_delay_seconds'] / 60,
            'fixed_population_avg_max_delay_minutes': s['fixed_population_avg_max_delay_seconds'] / 60,
            'affected_trains_count': s['affected_trains_count'],
        },
        'dispatcher_metrics': _dispatcher_view(s),
        'operational_metrics': arrival_quality_metrics(s, original_schedule, optimized_schedule),
    }


def arrival_quality_metrics(summary, original_schedule, optimized_schedule):
    """One final modelled arrival per train; never substitute departure or missing data.

    This is an additional display contract, not a change to solver objectives.
    Punctuality uses the project's configured inclusive threshold.
    """
    terminal = [values[-1] for values in summary['arrival_delays_by_train'].values()]
    population = summary['total_trains']
    measured = sum(value is not None for value in terminal)
    available = measured == population
    threshold = summary['on_time_threshold_seconds']
    adjusted = 0
    comparable = True
    for train_id, rows in optimized_schedule.items():
        changed = False
        reference = original_schedule.get(train_id) if isinstance(original_schedule, dict) else None
        for index, row in enumerate(rows):
            for event in ('arrival', 'departure'):
                current = row.get(event + '_time')
                original = row.get('original_' + event)
                if original is None and reference is not None:
                    original = reference[index].get('original_' + event, reference[index].get(event + '_time'))
                if current is None or original is None:
                    comparable = False
                else:
                    changed = changed or time_seconds(current) != time_seconds(original)
        adjusted += int(changed)
    total = sum(terminal) if available else None
    return {
        'contract_version': ARRIVAL_KPI_VERSION,
        'measurement_point': 'last_modelled_arrival_per_train',
        'total_trains': population,
        'measured_trains': measured,
        'arrival_available': available,
        'on_time_threshold_seconds': threshold,
        'on_time_operator': '<=',
        'arrival_on_time_rate': sum(value <= threshold for value in terminal) / population if available else None,
        'total_arrival_delay_minutes': total / 60 if available else None,
        'avg_arrival_delay_minutes': total / (60 * population) if available else None,
        'max_arrival_delay_minutes': max(terminal) / 60 if available else None,
        'late_arrival_train_count': sum(value > threshold for value in terminal) if available else None,
        'adjusted_train_count': adjusted if comparable else None,
        'adjustment_comparison_available': comparable,
        'measurement_points': [
            {'train_id': train_id, 'station_code': rows[-1]['station_code'],
             'station_name': rows[-1].get('station_name') or rows[-1]['station_code']}
            for train_id, rows in optimized_schedule.items()
        ],
    }
