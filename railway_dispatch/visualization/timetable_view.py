"""运行图只读数据契约：保留秒值及求解窗口，不补造缺失时刻。"""
import re
from models.data_loader import load_stations, load_min_running_time, get_data_path


def time_seconds(value):
    """跨日显式使用24:xx；不将午夜自动推断为次日。"""
    if not isinstance(value, str) or not re.fullmatch(r'\d{1,3}:[0-5]\d(?::[0-5]\d)?', value):
        raise ValueError('时刻须为HH:MM或HH:MM:SS，跨日使用24:xx等连续小时')
    parts = [int(part) for part in value.split(':')]
    return parts[0] * 3600 + parts[1] * 60 + (parts[2] if len(parts) == 3 else 0)


def build_timetable_view(original, adjusted):
    """轴位置为项目站序；现有站点源无里程，不用于推导区间速度。"""
    if not isinstance(original, dict) or not original or not isinstance(adjusted, dict) or not adjusted:
        raise ValueError('请提供非空的原始与调整后时刻表')
    if len(original) > 1000 or len(adjusted) > 1000:
        raise ValueError('单次运行图最多接收1000列')
    stations = [{'code':s['station_code'], 'name':s['station_name'], 'position':i}
                for i, s in enumerate(load_stations())]
    intervals = load_min_running_time() if get_data_path('min_running_time_matrix.csv').is_file() else []
    proportional = (len(intervals) == len(stations)-1 and
                    all(isinstance(value, (int, float)) and not isinstance(value, bool)
                        and 0 < value < float('inf') for value in intervals))
    cumulative = 0
    for index, station in enumerate(stations):
        if index and proportional: cumulative += intervals[index-1]
        station['running_time_position'] = cumulative if proportional else None
        station['min_run_minutes_from_previous'] = intervals[index-1] if index and proportional else None
    by_code = {s['code']:s for s in stations}
    all_times = []

    def normalize(schedule):
        result = {}
        for train_id, stops in schedule.items():
            if not isinstance(train_id, str) or not train_id.strip() or len(train_id) > 80:
                raise ValueError('车次标识无效')
            if not isinstance(stops, list) or not stops or len(stops) > len(stations):
                raise ValueError(f'{train_id}的节点列表为空或超出当前区段')
            events = []; seen = set(); previous = -1
            for stop in stops:
                if not isinstance(stop, dict):
                    raise ValueError(f'{train_id}的节点记录无效')
                code = stop.get('station_code')
                if not isinstance(code, str) or code not in by_code or code in seen:
                    raise ValueError(f'{train_id}存在未知或重复节点')
                seen.add(code)
                arrival = time_seconds(stop.get('arrival_time'))
                departure = time_seconds(stop.get('departure_time'))
                if departure < arrival or arrival < previous:
                    raise ValueError(f'{train_id}时刻倒序；跨日请使用24:xx，不能直接回到00:xx')
                previous = departure
                events.append({'station_code':code, 'station_name':by_code[code]['name'],
                               'position':by_code[code]['position'],
                               'arrival_time':stop['arrival_time'], 'departure_time':stop['departure_time'],
                               'arrival_seconds':arrival, 'departure_seconds':departure})
                all_times.extend((arrival, departure))
            result[train_id] = events
        return result

    original = normalize(original); adjusted = normalize(adjusted)
    records = []; changed = []; directions = {'station_order_forward':0, 'station_order_reverse':0, 'mixed':0, 'unknown':0}
    for train_id in sorted(original.keys() | adjusted.keys()):
        before = original.get(train_id, []); after = adjusted.get(train_id, [])
        old = {s['station_code']:s for s in before}
        new = {s['station_code']:s for s in after}
        deltas = []
        for station in stations:
            code = station['code']; a = old.get(code); b = new.get(code)
            if a or b:
                deltas.append({'station_code':code, 'station_name':station['name'],
                               'original':a, 'adjusted':b,
                               'arrival_delta_seconds':b['arrival_seconds']-a['arrival_seconds'] if a and b else None,
                               'departure_delta_seconds':b['departure_seconds']-a['departure_seconds'] if a and b else None})
        timing_changed = any(d['arrival_delta_seconds'] not in (None, 0) or
                             d['departure_delta_seconds'] not in (None, 0) for d in deltas)
        coverage = ('not_returned' if not after else 'added' if not before else
                    'full' if old.keys() == new.keys() else 'partial')
        if timing_changed: changed.append(train_id)
        route = before or after
        differences = [b['position']-a['position'] for a,b in zip(route, route[1:])]
        direction = ('unknown' if not differences else 'station_order_forward' if all(d>0 for d in differences)
                     else 'station_order_reverse' if all(d<0 for d in differences) else 'mixed')
        directions[direction] += 1
        records.append({'train_id':train_id, 'original':before, 'adjusted':after,
                        'changed':timing_changed, 'coverage':coverage, 'deltas':deltas, 'direction':direction})
    return {'contract_version':'karail.timetable-view.v1', 'spatial_axis':'station_order',
            'spatial_note':'纵轴按项目站序等距排列，非里程比例；线段斜率不代表实测速度。',
            'time_note':'时间精度保留至秒；24:xx表示次日。',
            'running_time_axis_available':proportional,
            'running_time_axis_note':'比例依据项目区间最小运行时分，不是里程或运营方已认证标尺。',
            'running_time_axis_source':'data/min_running_time_matrix.csv' if proportional else None,
            'direction_counts':directions,
            'stations':stations, 'trains':records, 'changed_train_ids':changed,
            'time_range_seconds':[max(0, min(all_times)-600), max(all_times)+600],
            'original_count':len(original), 'adjusted_count':len(adjusted),
            'partial_count':sum(r['coverage']=='partial' for r in records),
            'not_returned_count':sum(r['coverage']=='not_returned' for r in records),
            'source':'provided_plan_and_solver_output',
            'coverage_note':'调整图仅含求解器返回的节点；未返回时刻保留为空，不按原图补造。'}
