# -*- coding: utf-8 -*-
"""
铁路调度系统 - Web后端 (Flask)
降低环境配置难度
"""
import os
import hashlib
import sys
import atexit
import signal
import time
from pathlib import Path

_startup_started = time.perf_counter()

# 确保可以从项目根目录导入模块
_current_dir = Path(__file__).resolve().parent
_project_root = _current_dir.parent
if str(_project_root) not in sys.path:
    sys.path.insert(0, str(_project_root))

from flask import Flask, render_template, request, jsonify, redirect, url_for
import logging
from threading import Lock
from datetime import datetime


from models.data_loader import get_trains_pydantic, get_stations_pydantic, get_station_codes, get_station_names, get_train_ids
from railway_agent.adapters.vllm_service import auto_start_vllm as _auto_start_vllm, cleanup_vllm as _cleanup_vllm
from config import AppConfig, LLMConfig, get_config_summary, validate_config
from web.http_utils import public_error as _public_error
# 配置日志
logging.basicConfig(level=getattr(logging, AppConfig.LOG_LEVEL.upper()), format='%(asctime)s - %(name)s - %(levelname)s - %(message)s')
logger = logging.getLogger(__name__)


# 导入运行图生成模块（经典铁路运行图风格：横轴时间，纵轴车站）
from visualization.simple_diagram import create_comparison_diagram

# 导入统一LLM驱动 Agent
from railway_agent import create_llm_agent


from web.speech import speech_to_text
from web.workspace_api import register_rolling_horizon_routes
from web.task_api import register_task_routes
from web.conversation_api import register_conversation_routes
from web.chat_api import register_chat_routes


app = Flask(__name__)
app.config['MAX_CONTENT_LENGTH'] = AppConfig.UPLOAD_MAX_BYTES
register_conversation_routes(app)
register_task_routes(app)
_cors_origins = AppConfig.CORS_ORIGINS
if isinstance(_cors_origins, str):
    _cors_origins = [origin.strip() for origin in _cors_origins.split(',') if origin.strip()]
if _cors_origins:
    from flask_cors import CORS
    CORS(app, origins=_cors_origins)
app.add_url_rule('/api/speech_to_text', view_func=speech_to_text, methods=['POST'])


@app.before_request
def validate_json_request():
    """在业务路由的异常捕获之前校验 JSON 和公共文本字段。"""
    if request.method != 'POST' or not request.path.startswith('/api/'):
        return None
    if request.endpoint in (None, 'speech_to_text'):
        return None
    if request.endpoint in ('rhs_reset', 'rhs_save_diagram') and not request.content_length:
        return None
    if not request.is_json:
        return jsonify(success=False, message="请求必须使用 application/json"), 415
    data = request.get_json(silent=True)
    if not isinstance(data, dict):
        return jsonify(success=False, message="请求体必须是 JSON 对象"), 400
    for key in ('prompt', 'user_input', 'additional_info', 'input', 'session_id'):
        if key in data and not isinstance(data[key], str):
            return jsonify(success=False, message=f"{key} 必须是字符串"), 400
        if key in data and len(data[key]) > (96 if key == 'session_id' else 8000):
            return jsonify(success=False, message=f"{key}超过长度限制"), 400
    if 'continue_layer' in data and not isinstance(data['continue_layer'], bool):
        return jsonify(success=False, message="continue_layer 必须是布尔值"), 400
    if 'snapshot_info' in data and not isinstance(data['snapshot_info'], dict):
        return jsonify(success=False, message="snapshot_info 必须是对象"), 400
    return None

# ── 最小化ping端点 (不依赖任何数据加载) ──
@app.route('/api/ping')
def ping():
    return '{"status":"pong","msg":"Flask is alive"}', 200, {'Content-Type': 'application/json'}

# ── 全局错误处理器 (返回JSON而非HTML, 便于前端诊断) ──
@app.errorhandler(404)
def err_404(e):
    return jsonify({"error": "404", "path": request.path, "tip": "检查URL是否正确"}), 404

@app.errorhandler(400)
def err_400(e):
    return jsonify(success=False, error="400", message="请求格式错误", detail="请求格式错误"), 400

@app.errorhandler(413)
def err_413(e):
    return jsonify(success=False, error="413", message="请求体超过大小限制", detail="请求体超过大小限制"), 413

@app.errorhandler(415)
def err_415(e):
    return jsonify(success=False, error="415", message="请求媒体类型不支持", detail="请求媒体类型不支持"), 415

@app.errorhandler(500)
def err_500(e):
    logger.exception("未处理的 Web 异常", exc_info=getattr(e, "original_exception", e))
    return jsonify({"error": "500", "detail": _public_error(e, "服务器内部错误")}), 500

def _load_dispatch_workspace():
    """加载计划运行图并记录阶段；中断保留KeyboardInterrupt原义。"""
    started = time.perf_counter()
    logger.info("[启动 1/3] 正在加载计划运行图；此阶段不加载推理模型")
    loaded_trains = get_trains_pydantic()
    logger.info("[启动 1/3] 已加载%d列、%d停站，耗时%.3f秒",
                len(loaded_trains), sum(len(t.schedule.stops) for t in loaded_trains),
                time.perf_counter() - started)
    loaded_stations = get_stations_pydantic()
    return (loaded_trains, loaded_stations, get_station_codes(),
            get_station_names(), get_train_ids(), time.perf_counter() - started)


try:
    all_trains, stations, station_codes, station_names, train_ids, _data_load_seconds = _load_dispatch_workspace()
except KeyboardInterrupt:
    if __name__ != '__main__':
        raise
    logger.warning("启动已收到中断并退出；不是运行图解析异常。重新运行 python app.py 可重新启动。")
    sys.exit(130)
trains = all_trains

logger.info("[启动 2/3] 正在核对运行数据与配置")

# 验证配置（失败时明确报错并终止）
validate_config()

# 设置环境变量（统一配置中心已定义，这里确保生效）
if LLMConfig.DASHSCOPE_API_KEY:
    os.environ['DASHSCOPE_API_KEY'] = LLMConfig.DASHSCOPE_API_KEY
os.environ['DASHSCOPE_MODEL'] = LLMConfig.DASHSCOPE_MODEL
os.environ['LLM_PROVIDER'] = LLMConfig.PROVIDER

# 导出常用配置
AGENT_MODE = AppConfig.AGENT_MODE

# 打印配置摘要
logger.info(get_config_summary())

# Agent实例
llm_agent = None
_agent_init_lock = Lock()


def get_agent():
    """懒加载当前 Web 应用的共享 Agent。"""
    global llm_agent

    if llm_agent is not None:
        return llm_agent

    with _agent_init_lock:
        if llm_agent is None:
            logger.info(f"初始化LLM驱动Agent，模式: {AGENT_MODE}")
            llm_agent = create_llm_agent(trains=trains, stations=stations)
            logger.info("调度对象初始化完成；推理权重按相关请求加载，此消息不表示模型已加载")
    app.extensions['chat_agent'] = llm_agent
    return llm_agent


def get_original_schedule():
    """获取原始时刻表"""
    schedule = {}
    for train in trains:
        stops = []
        if train.schedule and train.schedule.stops and isinstance(train.schedule.stops, (list, tuple)):
            for stop in train.schedule.stops:
                stops.append({
                    "station_code": stop.station_code,
                    "station_name": stop.station_name,
                    "arrival_time": stop.arrival_time,
                    "departure_time": stop.departure_time,
                    "original_arrival": stop.arrival_time,
                    "original_departure": stop.departure_time,
                    "delay_seconds": 0
                })
        schedule[train.train_id] = stops
    return schedule


@app.route('/')
def index():
    # 内容标识使已打开的浏览器在产品资源更新后请求新资源。
    asset_versions = {
        name: hashlib.sha256((Path(app.static_folder) / name).read_bytes()).hexdigest()[:16]
        for name in ('style.css', 'railway_workbench.css', 'main_unified.js', 'timetable_workspace.js', 'execution_evidence.js', 'memory_evidence.js', 'conversation_observations.js', 'rolling_workspace_controls.js','dispatch_tasks.js', 'favicon.svg')
    }
    return render_template(
        'index.html',
        asset_versions=asset_versions,
        product_name=AppConfig.PRODUCT_NAME,
        product_title=AppConfig.PRODUCT_TITLE,
        train_ids=train_ids,
        station_codes=station_codes,
        station_names=station_names,
        speech_server_configured=bool(LLMConfig.DASHSCOPE_API_KEY)
    )


@app.route('/v2')
def index_v2():
    """【统一】v2界面已合并到主入口，重定向到 /"""
    return redirect(url_for('index'))


@app.route('/api/diagnostics', methods=['GET'])
def diagnostics():
    """系统诊断端点 — 返回所有关键模块的状态"""
    diag = {
        'status': 'ok',
        'product_name': AppConfig.PRODUCT_NAME,
        'product_title': AppConfig.PRODUCT_TITLE,
        'timestamp': datetime.now().isoformat(),
        'python': sys.version,
        'flask_routes': len(list(app.url_map.iter_rules())),
        'static_folder': str(app.static_folder),
        'static_exists': os.path.isdir(app.static_folder) if app.static_folder else False,
    }
    # JS 文件状态
    js_path = os.path.join(app.static_folder, 'main_unified.js') if app.static_folder else ''
    diag['js_file'] = {
        'path': js_path,
        'exists': os.path.isfile(js_path) if js_path else False,
        'size_bytes': os.path.getsize(js_path) if js_path and os.path.isfile(js_path) else 0,
    }
    # HTML 模板状态
    tmpl = os.path.join(app.root_path, 'templates', 'index.html') if hasattr(app, 'root_path') else ''
    diag['html_template'] = {
        'path': tmpl,
        'exists': os.path.isfile(tmpl) if tmpl else False,
    }
    # Agent 状态
    diag['agent'] = {
        'initialized': llm_agent is not None,
    }
    # L2 planner 状态
    try:
        from railway_agent.workflow.layer2_planner import TOOLS as L2_TOOLS
        diag['l2_planner'] = {
            'tools_count': len(L2_TOOLS),
            'tool_names': [t['function']['name'] for t in L2_TOOLS],
        }
    except Exception as e:
        diag['l2_planner'] = {'error': _public_error(e)}
    # 数据状态
    diag['data'] = {
        'trains': len(trains),
        'stations': len(stations),
        'station_codes': station_codes,
    }
    return jsonify(diag)

@app.route('/api/health', methods=['GET'])
def health_check():
    """健康检查端点，供前端检测后端服务状态"""
    return jsonify({
        'status': 'ok',
        'product_name': AppConfig.PRODUCT_NAME,
        'product_title': AppConfig.PRODUCT_TITLE,
        'timestamp': datetime.now().isoformat(),
        'data_loaded': True,
        'trains_count': len(trains),
        'stations_count': len(stations),
        'data_load_seconds': round(_data_load_seconds, 3),
        'agent_initialized': llm_agent is not None,
        'inference_load_policy': 'on_demand',
    })


def _time_to_minutes(t):
    """将 'HH:MM' 转换为从 00:00 开始的分钟数"""
    try:
        h, m = map(int, t.split(':'))
        return h * 60 + m
    except Exception:
        return 0


def _get_train_position(train, current_minutes):
    """计算列车在当前时刻的位置状态"""
    stops = train.schedule.stops if train.schedule else []
    if not stops:
        return None

    first_arrival = _time_to_minutes(stops[0].arrival_time)
    if current_minutes < first_arrival - 30:
        return None

    last_departure = _time_to_minutes(stops[-1].departure_time)
    if current_minutes > last_departure + 30:
        return None

    for i, stop in enumerate(stops):
        arr = _time_to_minutes(stop.arrival_time)
        dep = _time_to_minutes(stop.departure_time)

        if arr <= current_minutes <= dep:
            return {
                'status': 'stopped',
                'station_code': stop.station_code,
                'station_name': stop.station_name,
                'progress': 0,
                'stop_index': i
            }

        if i < len(stops) - 1:
            next_stop = stops[i + 1]
            next_arr = _time_to_minutes(next_stop.arrival_time)
            if dep < current_minutes < next_arr:
                total = next_arr - dep
                elapsed = current_minutes - dep
                progress = elapsed / total if total > 0 else 0
                return {
                    'status': 'running',
                    'from_station': stop.station_code,
                    'to_station': next_stop.station_code,
                    'from_name': stop.station_name,
                    'to_name': next_stop.station_name,
                    'progress': round(progress, 3),
                    'stop_index': i
                }
    return None


@app.route('/api/line_status', methods=['GET'])
def line_status():
    """
    项目运行图计划快照及全天目录。
    在途位置按参考时刻插值，不代表物理位置监测。
    """
    try:
        now = datetime.now()
        current_minutes = now.hour * 60 + now.minute

        ref_time = request.args.get('time')
        if ref_time is not None:
            try:
                if len(ref_time) != 5 or ref_time[2] != ':' or not ref_time[:2].isdigit() or not ref_time[3:].isdigit():
                    raise ValueError('time format')
                h, m = map(int, ref_time.split(':'))
                if not (0 <= h <= 23 and 0 <= m <= 59):
                    raise ValueError('time range')
                current_minutes = h * 60 + m
            except ValueError:
                return jsonify(success=False, message="参考时刻须为00:00至23:59的HH:MM"), 400

        active_trains = []
        timetable_trains = []
        station_load = {s.station_code: 0 for s in stations}

        for train in trains:
            pos = _get_train_position(train, current_minutes)
            if pos:
                stop_index = pos['stop_index']
                next_stop = train.schedule.stops[stop_index if pos['status'] == 'stopped' else stop_index + 1]
                item = {
                    'train_id': train.train_id,
                    'train_type': train.train_type,
                    'status': pos['status'],
                    'station_code': pos.get('station_code'),
                    'station_name': pos.get('station_name'),
                    'from_station': pos.get('from_station'),
                    'to_station': pos.get('to_station'),
                    'from_name': pos.get('from_name'),
                    'to_name': pos.get('to_name'),
                    'progress': pos.get('progress', 0),
                    'delay_minutes': 0,
                    'next_event_station': next_stop.station_name or next_stop.station_code,
                    'next_event_kind': 'departure' if pos['status'] == 'stopped' else 'arrival',
                    'next_event_time': next_stop.departure_time if pos['status'] == 'stopped' else next_stop.arrival_time
                }
                active_trains.append(item)
                if pos['status'] == 'stopped' and pos.get('station_code'):
                    station_load[pos['station_code']] = station_load.get(pos['station_code'], 0) + 1

        active_by_id = {item['train_id']: item for item in active_trains}
        for train in trains:
            stops = train.schedule.stops if train.schedule else []
            if not stops:
                continue
            first, last = stops[0], stops[-1]
            item = dict(active_by_id.get(train.train_id) or {
                'train_id': train.train_id, 'train_type': train.train_type,
                'status': ('pending' if current_minutes < _time_to_minutes(first.arrival_time)
                           else 'completed' if current_minutes > _time_to_minutes(last.departure_time) else 'unknown'),
                'progress': None,
            })
            item.update({
                'entry_station': first.station_name or first.station_code,
                'entry_station_code': first.station_code,
                'entry_time': first.arrival_time,
                'exit_station': last.station_name or last.station_code,
                'exit_station_code': last.station_code,
                'exit_time': last.departure_time,
                'modelled_stop_count': len(stops),
            })
            if item['status'] == 'pending':
                item.update(next_event_station=item['entry_station'], next_event_kind='entry', next_event_time=first.arrival_time)
            timetable_trains.append(item)

        return jsonify({
            'success': True,
            'timestamp': now.isoformat(),
            'reference_time': f"{current_minutes // 60:02d}:{current_minutes % 60:02d}",
            'position_source': 'planned_timetable_interpolation',
            'active_trains_count': len(active_trains),
            'station_load': station_load,
            'trains': active_trains,
            'timetable_trains': timetable_trains,
            'timetable_trains_count': len(timetable_trains)
        })
    except Exception as e:
        logger.error(f"线路状态查询失败: {e}")
        return jsonify({'success': False, 'message': _public_error(e)})


@app.route('/api/diagram', methods=['POST'])
def generate_diagram():
    """
    生成铁路运行图API
    交互契约与可选静态PNG；横轴秒精度时间，纵轴项目站序。
    """
    from visualization.timetable_view import build_timetable_view
    try:
        data = request.json
        if not isinstance(data, dict):
            return jsonify(success=False, message="运行图请求须为JSON对象"), 400
        render_image = data.get('render_image', True)
        if not isinstance(render_image, bool):
            return jsonify(success=False, message="render_image须为布尔值"), 400
        view = build_timetable_view(data.get('original_schedule'), data.get('optimized_schedule'))
        if not render_image:
            return jsonify(success=True, diagram_view=view,
                           original_trains_drawn=view['original_count'],
                           optimized_trains_drawn=view['adjusted_count'],
                           changed_trains=len(view['changed_train_ids']))

        original_schedule = data.get('original_schedule', {})
        optimized_schedule = data.get('optimized_schedule', {})
        if (not isinstance(original_schedule, dict) or not original_schedule
                or not isinstance(optimized_schedule, dict) or not optimized_schedule):
            return jsonify(success=False, message="请提供非空的原始与调整后时刻表"), 400

        highlight_train_ids = view['changed_train_ids']

        # 转换为 railway_diagram.py 需要的格式
        def convert_schedule(schedule_dict):
            """将时刻表转换为列车列表格式，加载全量147列车"""
            trains_list = []
            for train_id, stops in schedule_dict.items():
                trains_list.append({
                    "train_id": train_id,
                    "schedule": {
                        "stops": [
                            {
                                "station_code": stop["station_code"],
                                "station_name": stop.get("station_name", stop["station_code"]),
                                "arrival_time": stop["arrival_time"],
                                "departure_time": stop["departure_time"]
                            }
                            for stop in stops
                        ]
                    }
                })
            return trains_list

        # 渲染全量列车和车站
        original_trains = convert_schedule(original_schedule)
        optimized_trains = convert_schedule(optimized_schedule)

        # 静态导出仍保留原字段，交互页面不必等待PNG编码。
        t0 = time.time()
        img_base64 = create_comparison_diagram(
            original_trains,
            optimized_trains,
            "Railway Train Diagram"
        )
        render_time = time.time() - t0
        n_trains = len(original_trains)
        logger.info(f"[运行图生成] 耗时: {render_time:.2f}秒, 全量绘制: {n_trains}列车")

        return jsonify({
            "success": True,
            "diagram_image": img_base64,
            "render_time": round(render_time, 2),
            "trains_drawn": max(len(original_trains), len(optimized_trains)),
            "changed_trains": len(highlight_train_ids),
            "original_trains_drawn": len(original_trains),
            "optimized_trains_drawn": len(optimized_trains),
            "diagram_view": view
        })

    except ValueError as e:
        return jsonify(success=False, message=str(e)), 400
    except Exception as e:
        return jsonify({
            "success": False,
            "message": _public_error(e)
        })


# Product entrypoints share conversation ownership and durable task services.
register_chat_routes(app, get_agent=lambda: get_agent(),
                     get_original_schedule=lambda: get_original_schedule())
register_rolling_horizon_routes(app)


if __name__ == '__main__':
    # 避免Flask reloader导致的重复启动
    import os
    if os.environ.get('WERKZEUG_RUN_MAIN') != 'true':
        logger.info("=" * 50)
        logger.info(AppConfig.PRODUCT_TITLE)
        logger.info("=" * 50)
        from config import LLMConfig
        logger.info(f"Agent模式: {AGENT_MODE}")
        logger.info(f"LLM提供商: {LLMConfig.get_provider_name()}")
        if LLMConfig.PROVIDER == "vllm":
            logger.info(f"vLLM 服务: {LLMConfig.VLLM_BASE_URL}")
            logger.info(f"基础模型: {LLMConfig.VLLM_BASE_MODEL}, L1 LoRA: {LLMConfig.VLLM_LORA_MODEL}")
        elif LLMConfig.PROVIDER == "dashscope":
            logger.info(f"API模型: {LLMConfig.DASHSCOPE_MODEL}")
        elif LLMConfig.PROVIDER == "local":
            logger.info(f"本地模型: {LLMConfig.LOCAL_BASE_MODEL_PATH}")
            logger.info(f"L1适配器: {LLMConfig.LOCAL_LORA_ADAPTER_PATH}")
            logger.info(f"领域QA适配器: {LLMConfig.DOMAIN_QA_ADAPTER_PATH if LLMConfig.DOMAIN_QA_ENABLED else '未启用'}")

        # 改进：检查端口是否被占用
        import socket
        port = AppConfig.WEB_PORT
        host = AppConfig.WEB_HOST

        # 检查端口是否被占用
        sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        sock.settimeout(1)
        result = sock.connect_ex((host, port))
        sock.close()

        if result == 0:
            logger.warning(f"警告: 端口 {port} 已被占用！")
            logger.warning("请先关闭占用该端口的其他服务")
            logger.warning("或者修改 config/dispatch_env.local.yaml 中的 app.web_port")
            # 尝试下一个端口
            port += 1
            logger.info(f"尝试使用端口 {port}...")

        _ssl_context = ((AppConfig.SSL_CERT_PATH, AppConfig.SSL_KEY_PATH)
                        if os.path.isfile(AppConfig.SSL_CERT_PATH) and os.path.isfile(AppConfig.SSL_KEY_PATH) else None)
        scheme = 'https' if _ssl_context else 'http'
        logger.info(f"访问地址: {scheme}://{host}:{port}")
        logger.info(f"")
        logger.info(f"= 界面访问说明 =")
        logger.info(f"  统一入口：{scheme}://{host}:{port}/")
        logger.info(f"  （智能调度 + 调度器对比 + LLM工作流三合一界面）")
        logger.info(f"=")
        logger.info("按 Ctrl+C 停止服务")
        logger.info("=" * 50)

        # vLLM 可选：设置了 PROVIDER=vllm 时自动检测
        if LLMConfig.PROVIDER == "vllm":
            _vllm_process = _auto_start_vllm(LLMConfig)
            if _vllm_process is not None:
                atexit.register(_cleanup_vllm, _vllm_process)
                signal.signal(signal.SIGINT, lambda s, f: (_cleanup_vllm(_vllm_process), sys.exit(0)))
                signal.signal(signal.SIGTERM, lambda s, f: (_cleanup_vllm(_vllm_process), sys.exit(0)))

        logger.info(f"当前推理后端: {LLMConfig.get_provider_name()}")

        logger.info("[启动 3/3] 开始监听HTTP服务，启动准备耗时%.3f秒；推理权重按相关请求加载",
                    time.perf_counter() - _startup_started)

        # 改进Flask运行配置
        try:
            # SSL 证书 (自签名, 用于 HTTPS 本地开发; 须已导入本机受信任根存储)
            if _ssl_context:
                logger.info(f"SSL 证书已加载: {AppConfig.SSL_CERT_PATH}")
            else:
                logger.warning("SSL 证书未找到, 使用 HTTP 模式")

            # 使用更稳定的配置
            app.run(
                host=host,
                port=port,
                debug=False,
                threaded=True,  # 启用多线程
                use_reloader=False,  # 禁用自动重载避免端口冲突
                ssl_context=_ssl_context,
            )
        except OSError as e:
            if "Address already in use" in str(e):
                logger.error(f"错误: 端口 {port} 被占用")
                logger.error("请关闭占用该端口的进程或更换端口")
            else:
                logger.error(f"服务启动失败: {e}")
            sys.exit(1)
