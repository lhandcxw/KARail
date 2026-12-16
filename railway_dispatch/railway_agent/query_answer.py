"""结构化项目查询的事实展示，不生成未在工具数据中出现的站点属性。"""


def _reference_line(tool_result):
    provenance = tool_result.get('read_provenance') or {}
    if provenance.get('reference_basis') == 'committed_workspace':
        return (f"数据依据：已确认有效运行图 {provenance['workspace_id']}／{provenance['workspace_version']}；"
                '不代表现场实时状态。本次查询未生成调度方案。')
    return '数据依据：本次工具返回的运行图快照；不代表现场实时状态。本次查询未生成调度方案。'


def render_train_timetable(tool_result):
    """处理两种工具的完整列车时刻数据；其他数据结构继续使用原有路径。"""
    if tool_result.get('tool') not in ('get_train_status', 'query_timetable') or tool_result.get('success') is not True:
        return None
    data = tool_result.get('data')
    if not isinstance(data, dict) or not isinstance(data.get('train_id'), str):
        return None
    stops = data.get('stops')
    if not isinstance(stops, list) or not stops:
        return None
    lines = [f"{data['train_id']} · 运行时刻查询"]
    for index, stop in enumerate(stops, 1):
        if not isinstance(stop, dict):
            return None
        name = stop.get('station_name') or stop.get('station_code')
        arrival = stop.get('arrival_time')
        departure = stop.get('departure_time')
        if not all(isinstance(value, str) and value for value in (name, arrival, departure)):
            return None
        label = ('停站标记：是' if stop.get('is_stopped') is True else
                 '停站标记：否' if stop.get('is_stopped') is False else '停站标记待确认')
        lines.append(f"{index}. {name}：{arrival} 到达，{departure} 出发（{label}）")
    lines.append(_reference_line(tool_result))
    return '\n'.join(lines)


def render_station_timetable(tool_result):
    """展示已成功返回的车站运行图记录；显式标注截断，不推演实时状态。"""
    if tool_result.get('tool') not in ('network_status', 'query_timetable') or tool_result.get('success') is not True:
        return None
    data = tool_result.get('data')
    if not isinstance(data, dict) or not isinstance(data.get('station_code'), str):
        return None
    trains = data.get('trains')
    total = data.get('total_trains')
    if not isinstance(trains, list) or not trains or not isinstance(total, int) or total < len(trains):
        return None
    lines = [f"{data.get('station_name') or data['station_code']}（{data['station_code']}）· 车站运行图查询",
             f"运行图记录：{total}列；本次展示：{len(trains)}列。"]
    for index, train in enumerate(trains, 1):
        if not isinstance(train, dict):
            return None
        values = [train.get(key) for key in ('train_id', 'arrival_time', 'departure_time')]
        if not all(isinstance(value, str) and value for value in values):
            return None
        lines.append(f"{index}. {values[0]}：{values[1]} 到达，{values[2]} 出发")
    if len(trains) < total:
        lines.append('本次工具返回部分记录；完整车次可在列车目录中查看。')
    lines.append(_reference_line(tool_result))
    return '\n'.join(lines)
