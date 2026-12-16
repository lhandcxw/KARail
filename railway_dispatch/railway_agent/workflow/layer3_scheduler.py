# -*- coding: utf-8 -*-
"""
第三层：调度执行引擎（使用 Scheduler 系统）

职责边界（与 L2 Agent 清晰分离）：
  - L2 Agent：态势感知 + 策略决策 + 调度器选择 + 参数调优
  - L3 Scheduler：纯调度执行引擎，接收明确指令后执行调度

架构要点：
  1. 统一使用 Scheduler 系统，不再混用 Solver/求解器术语
  2. _get_scheduler 使用 SchedulerRegistry.create()
  3. 转换 accident_card 为 DelayInjection
  4. 转换 SchedulerResult 为工作流需要的格式
"""

import logging
import math
from typing import Dict, Any, List, Optional, Tuple
from datetime import datetime
from concurrent.futures import ThreadPoolExecutor, as_completed

from models.workflow_models import AccidentCard
from models.data_models import DelayInjection, InjectedDelay, DelayLocation, delay_seconds_from_minutes
from config import DispatchEnvConfig
from scheduler_comparison.scheduler_interface import SchedulerResult, SchedulerType
from scheduler_comparison.metrics import DELAY_METRICS, ConstraintProfileMismatch, EvaluationMetrics, objective_minutes

logger = logging.getLogger(__name__)


class Layer3Scheduler:
    """
    第三层：调度执行引擎 (L3 Scheduler Engine)

    核心架构：
    - 使用 Scheduler 系统（scheduler_comparison.scheduler_interface）
    - 命名统一：使用 scheduler 替代 solver，与系统其他模块保持一致
    """

    def __init__(self):
        pass

    @staticmethod
    def _describe_solver_config(config):
        """Persist configuration facts without solver objects or cancellation handles."""
        result = {key: value for key, value in config.items()
                  if key not in ('problem_spec', 'cancel_event', 'warm_start_schedule', 'delay_injection')}
        if config.get('problem_spec') is not None:
            result['constraint_profile_fingerprint'] = config['problem_spec'].fingerprint
        return result

    def execute(
        self,
        planning_intent: Optional[str] = None,  # [deprecated] 保留兼容, 不再使用
        accident_card: Optional[AccidentCard] = None,
        trains: Optional[List[Any]] = None,
        stations: Optional[List[Any]] = None,
        planner_decision: Optional[Dict[str, Any]] = None,
        network_snapshot: Optional[Any] = None,
        enable_rag: bool = True
    ) -> Dict[str, Any]:
        """
        L3 纯执行引擎 (v5.0)

        定位: 纯粹的执行者, 消费L2的推荐, 无自主决策逻辑。
        安全决策由L4 PolicyEngine统一负责, L3不越权判断。

        Args:
            planning_intent: [deprecated] 不再使用, 保留仅为调用兼容
            accident_card: 事故信息卡
            trains/stations: 列车/车站数据
            planner_decision: L2 的 planner_decision {recommended_solvers, optimization_objective, agent_reasoning}
            network_snapshot: 网络快照（可选）
        """
        logger.debug("[L3] 纯执行引擎启动")

        if not isinstance(accident_card, AccidentCard):
            return self._build_error_result("validation", "accident_card 必须是 AccidentCard 对象")
        if planner_decision is not None and not isinstance(planner_decision, dict):
            return self._build_error_result("validation", "planner_decision 必须是对象或 None")

        if trains is None or stations is None:
            from models.data_loader import get_trains_pydantic, get_stations_pydantic
            if trains is None:
                trains = get_trains_pydantic()
            if stations is None:
                stations = get_stations_pydantic()

        # ── 消费 L2 推荐 ──
        objective = DispatchEnvConfig.get("agent_workflow.default_objective", "min_total_delay")
        agent_reasoning = ""
        recommended_solvers = []

        if planner_decision and isinstance(planner_decision, dict):
            recommended_solvers = self._normalize_recommended_solvers(
                planner_decision.get("recommended_solvers", [])
            )
            objective = planner_decision.get("optimization_objective", objective)
            agent_reasoning = planner_decision.get("agent_reasoning", "")
        if not isinstance(objective, str) or objective not in DELAY_METRICS:
            return self._build_error_result("validation", "不支持的优化目标")

        # 利用 NetworkSnapshot 裁剪数据范围
        primary_solver = recommended_solvers[0]["solver"] if recommended_solvers else "fcfs"
        original_trains, original_stations = trains, stations
        scope = None
        if network_snapshot is not None and getattr(network_snapshot, 'boundary_context', None) is not None:
            from railway_agent.snapshot_scope import prepare_snapshot_scope
            from solver.problem import ProblemError
            try:
                scope = prepare_snapshot_scope(network_snapshot, self._build_delay_injection(accident_card, {}), objective)
            except (ProblemError, ValueError) as error:
                return self._build_error_result('snapshot', str(error))
            trains, stations = scope.trains, scope.stations
            snapshot_applied = False  # Complete boundary context is retained, not externally cropped.
        else:
            trains, stations = self._apply_snapshot_filter(trains, stations, network_snapshot, primary_solver)
            snapshot_applied = network_snapshot is not None and (trains is not original_trains or stations is not original_stations)
        trains, stations = self._ensure_pydantic_objects(trains, stations)

        # ── 唯一验证: 受影响列车存在性 ──
        if accident_card:
            affected_ids = accident_card.affected_train_ids or []
            if affected_ids:
                train_id_set = {t.train_id if hasattr(t, 'train_id') else t.get('train_id', '')
                               for t in trains}
                missing_ids = [tid for tid in affected_ids if tid not in train_id_set]
                if missing_ids:
                    from models.data_loader import get_trains_pydantic
                    full_trains = get_trains_pydantic()
                    full_train_id_set = {t.train_id for t in full_trains}
                    still_missing = [tid for tid in missing_ids if tid not in full_train_id_set]
                    if still_missing:
                        return self._build_error_result("validation",
                            f"受影响列车 {still_missing} 在全量时刻表中不存在")
                    logger.warning(f"[L3] Snapshot裁剪缺失列车, 回退全量({len(full_trains)}列)")
                    trains = full_trains
                    snapshot_applied = False

        from railway_agent.rag.evidence import retrieve_context, evidence_record
        knowledge_context = retrieve_context(
            "L3", f"{accident_card.scene_category or ''} {primary_solver} 追踪间隔 运行图约束",
            accident_card.model_dump(), enabled=enable_rag)

        # L2未推荐任何求解器 → FCFS安全基线
        if not recommended_solvers:
            logger.warning("[L3] L2未推荐求解器, 使用FCFS安全基线")
            result = self._run_single_scheduler(
                "fcfs", objective, accident_card, trains, stations,
                dict(scope.solver_config('fcfs'), delay_injection=scope.injection) if scope else {}, agent_reasoning, network_snapshot
            )
            result["knowledge_context"] = evidence_record(knowledge_context)
            if scope:
                result['snapshot_scope'] = scope.evidence
            return result

        # ── 纯执行: 严格按L2推荐求解器执行 ──
        solver_names = [rec["solver"] for rec in recommended_solvers]
        if "fcfs" not in solver_names:
            solver_names.insert(0, "fcfs")  # FCFS始终作为安全基线

        logger.info(f"[L3] 执行求解器: {solver_names}, objective={objective}")

        result = self._run_multi_scheduler_comparison(
            solver_names, objective, accident_card, trains, stations,
            recommended_solvers, agent_reasoning, network_snapshot,
            planner_decision=planner_decision, snapshot_applied=snapshot_applied, snapshot_scope=scope
        )
        result["knowledge_context"] = evidence_record(knowledge_context)
        if scope:
            result['snapshot_scope'] = scope.evidence
        return result

    @staticmethod
    def _normalize_recommended_solvers(value: Any) -> List[Dict[str, Any]]:
        """校验并规范化 L2 推荐，阻止非法结构越过 L2/L3 边界。

        未注册的名称会被丢弃；若全部无效，调用方按 FCFS 安全基线执行。
        """
        if not isinstance(value, list):
            logger.warning("[L3] recommended_solvers 不是列表，按空推荐处理")
            return []

        from scheduler_comparison.scheduler_interface import SchedulerRegistry

        available = set(SchedulerRegistry.list_available())
        normalized: List[Dict[str, Any]] = []
        seen = set()
        for item in value:
            if not isinstance(item, dict):
                continue
            name = item.get("solver")
            if not isinstance(name, str):
                continue
            name = name.strip().lower()
            if not name or name not in available or name in seen:
                continue
            record = dict(item)
            record["solver"] = name
            if "time_limit" in record:
                limit = record["time_limit"]
                if isinstance(limit, bool) or not isinstance(limit, (int, float)) or not math.isfinite(limit) or limit <= 0:
                    record.pop("time_limit", None)
            if "optimality_gap" in record:
                gap = record["optimality_gap"]
                if isinstance(gap, bool) or not isinstance(gap, (int, float)) or not math.isfinite(gap) or gap < 0:
                    record.pop("optimality_gap", None)
            normalized.append(record)
            seen.add(name)
        if len(normalized) != len(value):
            logger.warning(
                "[L3] 已过滤 %d 条非法或重复求解器推荐",
                len(value) - len(normalized),
            )
        return normalized


    # ================================================================
    # Snapshot 数据裁剪

    def _apply_snapshot_filter(
        self,
        trains: List[Any],
        stations: List[Any],
        network_snapshot: Optional[Any],
        scheduler_name: str = "fcfs"
    ) -> Tuple[List[Any], List[Any]]:
        """
        利用 NetworkSnapshot 裁剪调度数据范围

        策略：
        1. 所有调度器优先使用 snapshot.trains/stations 中的完整 Dict 数据
        2. 如果 snapshot 数据不可用，回退到 candidate_train_ids 过滤
        3. 如果筛选后为空，沿用全量数据回退
        """
        if not network_snapshot:
            return trains, stations

        # ================================================================
        # 列车裁剪策略
        # ================================================================
        filtered_trains = trains

        # 策略A：优先使用 snapshot.trains 中的完整 Dict 数据
        if hasattr(network_snapshot, 'trains') and network_snapshot.trains:
            snapshot_trains = network_snapshot.trains
            # 验证是否包含完整 schedule 数据
            if (
                isinstance(snapshot_trains, list)
                and len(snapshot_trains) > 0
                and isinstance(snapshot_trains[0], dict)
                and snapshot_trains[0].get('schedule', {}).get('stops')
            ):
                filtered_trains = snapshot_trains
                logger.info(
                    f"[L3] Snapshot 列车数据直接复用: {len(filtered_trains)} 列完整 Dict "
                    f"(原全量 {len(trains)} 列)"
                )
            else:
                logger.debug("[L3] snapshot.trains 数据不完整，回退到 candidate_train_ids 过滤")

        # 策略B：回退到 candidate_train_ids 过滤
        if filtered_trains is trains and hasattr(network_snapshot, 'candidate_train_ids') and network_snapshot.candidate_train_ids:
            candidate_ids = set(network_snapshot.candidate_train_ids)
            filtered_trains = [
                t for t in trains
                if (hasattr(t, 'train_id') and t.train_id in candidate_ids)
                or (isinstance(t, dict) and t.get('train_id') in candidate_ids)
            ]
            if filtered_trains:
                logger.info(
                    f"[L3] Snapshot 列车裁剪: {len(filtered_trains)} 列 (原 {len(trains)} 列)"
                )
            else:
                logger.warning(
                    f"[L3] Snapshot 列车裁剪后为空，回退到全量 {len(trains)} 列"
                )
                filtered_trains = trains

        # ================================================================
        # 车站裁剪策略
        # ================================================================
        filtered_stations = stations

        # 策略A：优先使用 snapshot.stations 中的完整 Dict 数据
        if hasattr(network_snapshot, 'stations') and network_snapshot.stations:
            snapshot_stations = network_snapshot.stations
            if (
                isinstance(snapshot_stations, list)
                and len(snapshot_stations) > 0
                and isinstance(snapshot_stations[0], dict)
                and snapshot_stations[0].get('station_code')
            ):
                filtered_stations = snapshot_stations
                logger.info(
                    f"[L3] Snapshot 车站数据直接复用: {len(filtered_stations)} 个完整 Dict "
                    f"(原全量 {len(stations)} 个)"
                )
            else:
                logger.debug("[L3] snapshot.stations 数据不完整，回退到 station_code 过滤")

        # 策略B：回退到 station_code 过滤
        if filtered_stations is stations and hasattr(network_snapshot, 'stations') and network_snapshot.stations:
            window_codes = set()
            for s in network_snapshot.stations:
                if isinstance(s, dict):
                    code = s.get('station_code')
                    if code:
                        window_codes.add(code)
                elif hasattr(s, 'station_code'):
                    window_codes.add(s.station_code)

            if window_codes:
                filtered_stations = [
                    s for s in stations
                    if (hasattr(s, 'station_code') and s.station_code in window_codes)
                    or (isinstance(s, dict) and s.get('station_code') in window_codes)
                ]
                if filtered_stations:
                    logger.info(
                        f"[L3] Snapshot 车站裁剪: {len(filtered_stations)} 个 (原 {len(stations)} 个)"
                    )
                else:
                    logger.warning(
                        f"[L3] Snapshot 车站裁剪后为空，回退到全量 {len(stations)} 个"
                    )
                    filtered_stations = stations

        return filtered_trains, filtered_stations

    # ================================================================
    # 调度器加载（使用 Scheduler 系统）
    # ================================================================

    def _get_scheduler(self, scheduler_name: str, trains: List, stations: List, **scheduler_kwargs):
        """
        获取调度器实例（使用 Scheduler 系统）

        支持的调度器：
        - fcfs: 先到先服务
        - mip: 混合整数规划
        - max-delay-first: 最大延误优先
        - hierarchical: 分层调度
        - ils: 迭代局部搜索
        - alns: 自适应大邻域搜索
        - ga: 遗传算法
        - pso: 粒子群优化
        """
        try:
            from scheduler_comparison.scheduler_interface import SchedulerRegistry

            # 使用 SchedulerRegistry 创建调度器
            scheduler = SchedulerRegistry.create(scheduler_name, trains, stations, **scheduler_kwargs)

            if scheduler:
                logger.debug(f"[L3] 成功创建调度器: {scheduler_name}")
            else:
                logger.warning(f"[L3] 调度器未注册: {scheduler_name}")

            return scheduler

        except Exception as e:
            logger.error(f"[L3] 加载调度器失败 {scheduler_name}: {e}")
            return None

    # ================================================================
    # 数据类型转换（防御性编程：防止传入 dict 而非 Pydantic 对象）
    # ================================================================

    def _ensure_pydantic_objects(self, trains: List[Any], stations: List[Any]):
        """
        确保 trains 和 stations 是 Pydantic 对象

        问题背景：
        - NetworkSnapshot.trains / NetworkSnapshot.stations 是 List[Dict]
        - 但 FCFSScheduler / MIPScheduler 等期望 List[Train] / List[Station]（Pydantic对象）
        - 如果传入 dict，会导致 AttributeError: 'dict' object has no attribute 'station_code'

        修复策略：
        - 检测到 dict 时，使用 Pydantic 模型构造函数转换
        - 已经是 Pydantic 对象则直接返回
        """
        from models.data_models import Train, Station, TrainSchedule, TrainStop

        # 处理 trains
        if trains and isinstance(trains[0], dict):
            logger.debug(f"[L3] trains 为 dict 列表，转换为 Pydantic Train 对象")
            pydantic_trains = []
            for t in trains:
                try:
                    # Pydantic v1 支持递归解析嵌套 BaseModel
                    train = Train(**t)
                    pydantic_trains.append(train)
                except Exception as e:
                    logger.warning(f"[L3] Train(**dict) 失败: {e}，尝试手动转换")
                    # 手动转换回退
                    schedule_data = t.get("schedule", {}) if isinstance(t.get("schedule"), dict) else {}
                    stops_data = schedule_data.get("stops", []) if isinstance(schedule_data, dict) else []
                    stops = []
                    for s in stops_data:
                        if not isinstance(s, dict):
                            continue
                        stops.append(TrainStop(
                            station_code=s.get("station_code", ""),
                            station_name=s.get("station_name", ""),
                            arrival_time=s.get("arrival_time", ""),
                            departure_time=s.get("departure_time", ""),
                            is_stopped=s.get("is_stopped", True),
                            stop_duration=s.get("stop_duration", 0)
                        ))
                    if stops:
                        pydantic_trains.append(Train(
                            train_id=t.get("train_id", ""),
                            train_type=t.get("train_type", "高速动车组"),
                            schedule=TrainSchedule(stops=stops)
                        ))
            trains = pydantic_trains
            logger.info(f"[L3] 列车数据转换完成: {len(trains)} 列 Pydantic 对象")

        # 处理 stations
        if stations and isinstance(stations[0], dict):
            logger.debug(f"[L3] stations 为 dict 列表，转换为 Pydantic Station 对象")
            pydantic_stations = []
            for s in stations:
                try:
                    station = Station(**s)
                    pydantic_stations.append(station)
                except Exception as e:
                    logger.warning(f"[L3] Station(**dict) 失败: {e}，使用手动转换")
                    pydantic_stations.append(Station(
                        station_code=s.get("station_code", ""),
                        station_name=s.get("station_name", ""),
                        track_count=s.get("track_count", 1),
                        node_type=s.get("node_type", "station")
                    ))
            stations = pydantic_stations
            logger.info(f"[L3] 车站数据转换完成: {len(stations)} 个 Pydantic 对象")

        return trains, stations

    # ================================================================
    # DelayInjection 构建
    # ================================================================

    def _build_delay_injection(
        self,
        accident_card: AccidentCard,
        scheduler_config: Dict[str, Any]
    ) -> DelayInjection:
        """
        构建 DelayInjection

        从 AccidentCard 转换为 DelayInjection
        """
        # 提取受影响列车ID
        affected_train_ids = (
            accident_card.affected_train_ids
            if hasattr(accident_card, 'affected_train_ids') and accident_card.affected_train_ids
            else []
        )

        # 构建注入的延误列表
        injected_delays = []

        if affected_train_ids:
            # 【关键修改】不再使用默认延误时间和默认车站
            # 如果关键信息缺失，直接报错，由上层工作流提示用户补充
            if not accident_card.expected_duration:
                raise ValueError("缺少延误时间信息，请补充预计延误时长（分钟）")
            if not accident_card.location_code:
                raise ValueError("缺少位置信息，请补充事故发生的站点或区间")

            delay_seconds = int(delay_seconds_from_minutes(accident_card.expected_duration))
            location = DelayLocation.from_incident(
                accident_card.location_type, accident_card.location_code, getattr(accident_card, "affected_section", None)
            )

            # 为所有受影响列车注入延误
            for train_id in affected_train_ids:
                injected_delays.append(InjectedDelay(
                    train_id=train_id,
                    location=location.model_copy(deep=True),
                    initial_delay_seconds=delay_seconds,
                    timestamp=(accident_card.start_time.isoformat() if accident_card.start_time
                               else datetime.now().isoformat())
                ))

        # 使用 AccidentCard 的统一接口获取场景类型
        scenario_type = accident_card.scene_type
        scenario_id = accident_card.scene_id

        return DelayInjection(
            scenario_type=scenario_type,
            scenario_id=scenario_id,
            injected_delays=injected_delays,
            affected_trains=affected_train_ids,
            scenario_params=scheduler_config
        )

    # ================================================================
    # 结果构建
    # ================================================================

    def _build_success_result(
        self,
        scheduler_name: str,
        accident_card: AccidentCard,
        scheduler_result,
        scheduler_config: Dict[str, Any]
    ) -> Dict[str, Any]:
        """
        构建成功结果
        """
        metrics = scheduler_result.metrics

        # 提取实际受影响的列车ID
        affected_train_ids = []
        if scheduler_result.optimized_schedule and isinstance(scheduler_result.optimized_schedule, dict):
            affected_train_ids = [
                tid for tid, stops in scheduler_result.optimized_schedule.items()
                if isinstance(stops, list) and any(
                    s.get("delay_seconds", 0) > 0 for s in stops if isinstance(s, dict)
                )
            ]

        # 提取位置信息（供L4及前端使用）
        location = accident_card.location_name or accident_card.location_code or "未知位置"

        return {
            "success": True,
            "skill_execution_result": {
                "success": True,
                "skill_name": scheduler_name,
                **objective_minutes(metrics),
                "avg_delay_minutes": metrics.avg_delay_seconds / 60,
                "solver_metadata": scheduler_result.metadata,
                "affected_trains_count": metrics.affected_trains_count,
                "affected_trains": affected_train_ids,
                "solving_time_seconds": metrics.computation_time,
                "solving_time": metrics.computation_time,
                "scheduler_name": scheduler_name,
                "adjustments": [],
                "optimized_schedule": scheduler_result.optimized_schedule,
                "location": location,
                "location_name": accident_card.location_name or "",
                "location_code": accident_card.location_code or "",
                "scenario_type": accident_card.scene_category or ""
            },
            "solver_response": {
                "success": True,
                "skill_name": scheduler_name,
                "solver_type": scheduler_name,
                "optimized_schedule": scheduler_result.optimized_schedule,
                "solving_time_seconds": metrics.computation_time,
                "metrics": {
                    "max_delay_seconds": metrics.max_delay_seconds,
                    "avg_delay_seconds": metrics.avg_delay_seconds,
                    "fixed_population_avg_max_delay_seconds": metrics.fixed_population_avg_max_delay_seconds,
                    "total_delay_seconds": metrics.total_delay_seconds,
                    "affected_trains_count": metrics.affected_trains_count,
                    "on_time_rate": metrics.on_time_rate,
                    "computation_time": metrics.computation_time
                },
                "message": scheduler_result.message,
                "solver_config_used": self._describe_solver_config(scheduler_config)
            }
        }

    def _configured_scheduler(self, name, trains, stations, config):
        """Both execution paths construct the adapter with the same snapshot scope."""
        keys = ("time_limit", "optimality_gap", "external_snapshot", "problem_spec", "active_station_codes")
        return self._get_scheduler(name, trains, stations, **{k: config[k] for k in keys if k in config})

    @staticmethod
    def _solve_configured(scheduler, injection, objective, config):
        """Keep request overrides private and forward only declared adapter options."""
        supported = scheduler.supported_options
        options = {key: value for key, value in config.items() if key in supported}
        gap = config.get("portfolio_optimality_gap")
        if gap is not None and "optimality_gap" in supported:
            options["optimality_gap"] = gap
        # Registered MIP accepts the schedule as a solve option. Older adapters
        # may only expose an instance setter.
        warm_start = config.get("warm_start_schedule")
        if warm_start and "warm_start_schedule" not in supported and hasattr(scheduler, "set_warm_start"):
            scheduler.set_warm_start(warm_start)
        return scheduler.solve(injection, objective=objective, solver_config=options)

    def _run_single_scheduler(
        self,
        scheduler_name: str,
        objective: str,
        accident_card: AccidentCard,
        trains: List[Any],
        stations: List[Any],
        scheduler_config: Dict[str, Any],
        agent_reasoning: str,
        network_snapshot: Optional[Any] = None
    ) -> Dict[str, Any]:
        """执行单个调度器（紧急/安全兜底场景）"""
        scheduler_config = self._with_task_stop(scheduler_config)
        scheduler = self._configured_scheduler(scheduler_name, trains, stations, scheduler_config)
        if scheduler is None:
            return self._build_error_result(scheduler_name, f"无法获取调度器: {scheduler_name}")

        delay_injection = scheduler_config.get('delay_injection') or self._build_delay_injection(accident_card, self._describe_solver_config(scheduler_config))

        try:
            scheduler_result = self._solve_configured(scheduler, delay_injection, objective, scheduler_config)
            logger.info(
                f"[L3] 单调度器完成: {scheduler_name}, 成功={scheduler_result.success}"
            )
            if scheduler_result.success:
                # ── 专家验证：受影响列车与实际结果的交叉检查 ──
                affected_train_ids = accident_card.affected_train_ids or []
                resp_affected_count = getattr(scheduler_result.metrics, 'affected_trains_count', 0) if hasattr(scheduler_result, 'metrics') else 0
                if affected_train_ids and resp_affected_count == 0:
                    logger.error(
                        f"[L3] 结果异常：事故卡片指定 {len(affected_train_ids)} 列受影响列车 "
                        f"({affected_train_ids})，但求解器 {scheduler_name} 报告 0 列受影响。"
                        f"可能原因：列车ID不在时刻表中或Snapshot裁剪过滤了受影响列车"
                    )
                    return self._build_error_result(
                        scheduler_name,
                        f"求解结果异常：事故指定 {len(affected_train_ids)} 列受影响列车 {affected_train_ids}，"
                        f"但 {scheduler_name} 报告 0 列受影响。请检查列车ID是否在时刻表中。"
                    )
                result = self._build_success_result(
                    scheduler_name, accident_card, scheduler_result, scheduler_config
                )
                # 添加Agent选择原因到结果中
                result["solver_response"]["agent_reasoning"] = agent_reasoning
                result["solver_response"]["comparison_results"] = None
                return result
            else:
                return self._build_error_result(scheduler_name, scheduler_result.message)
        except Exception as e:
            logger.error(f"[L3] 单调度器执行失败 {scheduler_name}: {e}")
            return self._build_error_result(scheduler_name, str(e))

    @staticmethod
    def _with_task_stop(config):
        """在提交线程池之前捕获当前任务的停止信号，不写回请求或检查点。"""
        from railway_agent.request_budget import current_budget

        budget = current_budget()
        if budget is None or not budget.cancel_events or "cancel_event" in config:
            return config
        return {**config, "cancel_event": budget.cancelled}

    def _solver_configs(self, solver_names, recommended_solvers, planner_decision,
                        snapshot_applied, snapshot_scope):
        from scheduler_comparison.scheduler_interface import SchedulerRegistry

        solver_configs = {}
        awareness = planner_decision.get("awareness_data", {}) if planner_decision else {}
        if not isinstance(awareness, dict):
            awareness = {}
        for rec in recommended_solvers:
            cfg = {
                "time_limit": rec.get("time_limit", DispatchEnvConfig.get("agent_workflow.l2_time_limit_default")),
                "optimality_gap": rec.get("optimality_gap", DispatchEnvConfig.get("agent_workflow.l2_optimality_gap_default")),
            }
            adapter_class = SchedulerRegistry.get(rec['solver'])
            cfg.update({key: value for key, value in rec.items()
                        if key in ({'headway_time', 'min_stop_time'} | adapter_class.solver_options)})
            # 态势感知数据注入: 高紧急度场景适度放宽MIP时间限制
            if awareness and rec["solver"] == "mip":
                assessment = awareness.get("assess_impact") or {}
                impact = assessment.get("data", {}) if isinstance(assessment, dict) else {}
                if isinstance(impact, dict):
                    urgency = impact.get("urgency_reference", "")
                    if urgency in ("critical", "high"):
                        cfg["time_limit"] = int(cfg["time_limit"] * 1.5)
            solver_configs[rec["solver"]] = cfg
        if snapshot_scope is not None:
            for name in solver_names:
                solver_configs.setdefault(name, {}).update(snapshot_scope.solver_config(name))
        if snapshot_applied:
            solver_configs.setdefault("hierarchical", {})["external_snapshot"] = True
        return {name: self._with_task_stop(solver_configs.get(name, {})) for name in solver_names}

    def _run_recommended(self, solver_names, solver_configs, objective, delay_injection, trains, stations):
        results = []
        # ── P0：FCFS 始终串行先行，为其他求解器提供热启动初始解 ──
        fcfs_schedule = None
        mdf_schedule = None
        remaining = list(solver_names)

        if "fcfs" in remaining:
            remaining.remove("fcfs")
            fcfs_cfg = solver_configs.get("fcfs", {})
            fcfs_result = self._run_one_scheduler(
                "fcfs", objective, delay_injection, trains, stations, fcfs_cfg
            )
            results.append(fcfs_result)
            if fcfs_result.get("success") and fcfs_result.get("optimized_schedule"):
                fcfs_schedule = fcfs_result["optimized_schedule"]
                logger.info("[L3] FCFS先行完成，提供热启动基线")

        # ── MDF 先跑，为MIP提供备选热启动 ──
        if "max-delay-first" in remaining:
            remaining.remove("max-delay-first")
            mdf_cfg = solver_configs.get("max-delay-first", {})
            mdf_result = self._run_one_scheduler(
                "max-delay-first", objective, delay_injection, trains, stations, mdf_cfg
            )
            results.append(mdf_result)
            if mdf_result.get("success") and mdf_result.get("optimized_schedule"):
                mdf_schedule = mdf_result["optimized_schedule"]

        # ── 并行执行其余求解器（每个使用L2指定的独立参数） ──
        if remaining:
            with ThreadPoolExecutor(max_workers=min(len(remaining), 4)) as executor:
                futures = {}
                for sched_name in remaining:
                    cfg = dict(solver_configs.get(sched_name, {}))
                    warm_schedule = mdf_schedule or fcfs_schedule
                    if warm_schedule:
                        cfg["warm_start_schedule"] = warm_schedule
                    futures[executor.submit(
                        self._run_one_scheduler,
                        sched_name, objective, delay_injection, trains, stations, cfg
                    )] = sched_name

                for future in as_completed(futures):
                    sched_name = futures[future]
                    try:
                        # as_completed 只返回已完成任务；运行时限由求解器配置控制。
                        result = future.result()
                        result["scheduler"] = sched_name
                        results.append(result)
                        if result.get("success"):
                            logger.info(f"[L3] {sched_name}(并行): "
                                       f"总延误={result.get('total_delay_minutes')}分")
                        else:
                            logger.warning(f"[L3] {sched_name}(并行): 失败")
                    except TimeoutError:
                        logger.error(f"[L3] {sched_name}(并行): 求解器报告超时")
                        results.append({"scheduler": sched_name, "success": False,
                                       "error": "求解器报告超时"})
                    except Exception as e:
                        logger.error(f"[L3] {sched_name}(并行)异常: {e}")
                        results.append({"scheduler": sched_name, "success": False,
                                       "error": str(e)})
        return results

    def _append_fallback(self, results, solver_configs, planner_decision, snapshot_applied, snapshot_scope,
                         objective, delay_injection, trains, stations):
        # ── v5.1: 执行L2推荐的fallback_plan (超时/失败时自动切换备选求解器) ──
        fallback_plan = planner_decision.get("fallback_plan", "") if planner_decision else ""
        if fallback_plan and not all(r.get("success") for r in results):
            fallback_solver = self._resolve_fallback(fallback_plan, [r["scheduler"] for r in results])
            if fallback_solver and snapshot_applied:
                from scheduler_comparison.scheduler_interface import SchedulerRegistry
                adapter = SchedulerRegistry.get(fallback_solver)
                if adapter is not None and adapter.requires_complete_model:
                    # A textual fallback must not bypass the same input requirement
                    # enforced by L2 or silently expand this task to a full model.
                    results.append({'scheduler': fallback_solver, 'success': False,
                                    'execution_status': 'not_started',
                                    'error': 'REQUIRES_COMPLETE_MODEL: 外部快照与求解器输入要求不兼容'})
                    logger.warning(f'[L3] 跳过不兼容的fallback: {fallback_solver}')
                    fallback_solver = None
            if fallback_solver and fallback_solver not in [r.get("scheduler") for r in results]:
                logger.info(f"[L3] 执行fallback: {fallback_plan} → {fallback_solver}")
                fb_cfg = dict(solver_configs.get(fallback_solver, {}))
                if snapshot_scope is not None:
                    fb_cfg.update(snapshot_scope.solver_config(fallback_solver))
                fb_cfg = self._with_task_stop(fb_cfg)
                fb_result = self._run_one_scheduler(fallback_solver, objective, delay_injection,
                                                     trains, stations, fb_cfg)
                fb_result["scheduler"] = fallback_solver
                results.append(fb_result)

    def _run_multi_scheduler_comparison(
        self,
        solver_names: List[str],
        objective: str,
        accident_card: AccidentCard,
        trains: List[Any],
        stations: List[Any],
        recommended_solvers: List[Dict[str, Any]],
        agent_reasoning: str,
        network_snapshot: Optional[Any] = None,
        planner_decision: Optional[Dict[str, Any]] = None,
        snapshot_applied: bool = False,
        snapshot_scope=None
    ) -> Dict[str, Any]:
        """
        严格执行L2推荐的求解器列表并对比选最优。

        P0: FCFS先行 + 其余并行 + MIP热启动
        每个求解器使用L2指定的独立time_limit和optimality_gap。
        """
        from railway_agent.solver_selector import SolverSelector

        solver_configs = self._solver_configs(
            solver_names, recommended_solvers, planner_decision, snapshot_applied, snapshot_scope
        )
        delay_injection = (snapshot_scope.injection if snapshot_scope else None) or self._build_delay_injection(accident_card, {})

        logger.info(f"[L3] 多求解器对比: {solver_names}, 优化目标={objective}")

        results = self._run_recommended(solver_names, solver_configs, objective, delay_injection, trains, stations)
        self._append_fallback(results, solver_configs, planner_decision, snapshot_applied, snapshot_scope,
                              objective, delay_injection, trains, stations)

        # ── 评分逻辑 ──
        successful = [r for r in results if r.get("success")]
        if not successful:
            logger.error("[L3] 所有调度器均失败")
            return self._build_error_result(
                solver_names[0] if solver_names else "unknown",
                f"所有调度器均失败: {[r.get('error') for r in results]}"
            )

        try:
            scored_successful, pareto_results = SolverSelector.rank_candidates(successful, objective)
        except ConstraintProfileMismatch as error:
            return self._build_error_result('comparison', str(error))
        pareto_names = [p.get("scheduler", "unknown") for p in pareto_results]
        best = scored_successful[0] if scored_successful else None

        if best:
            best_scheduler = best["scheduler"]
            logger.info(
                f"[L3] 多调度器对比结论: 最优={best_scheduler}, "
                f"得分={best.get('composite_score')}, Pareto={pareto_names}"
            )

            full_best = next(
                (r for r in results if r["scheduler"] == best_scheduler and r.get("success")),
                best
            )

            # ── 专家验证：受影响列车与实际结果的交叉检查 ──
            affected_train_ids = accident_card.affected_train_ids or []
            if affected_train_ids and full_best.get('affected_trains_count', 0) == 0:
                logger.error(
                    f"[L3] 结果异常：事故卡片指定 {len(affected_train_ids)} 列受影响列车 "
                    f"({affected_train_ids})，但最优求解器 {best_scheduler} 报告 0 列受影响。"
                    f"求解耗时={full_best.get('solving_time_seconds', 0)}秒，"
                    f"可能原因：(1) 列车ID不在时刻表中 (2) Snapshot裁剪过滤了受影响列车"
                )
                return self._build_error_result(
                    best_scheduler,
                    f"求解结果异常：事故指定 {len(affected_train_ids)} 列受影响列车 {affected_train_ids}，"
                    f"但 {best_scheduler} 报告 0 列受影响。请检查列车ID是否在时刻表中。"
                )

            summary_lines = []
            for r in scored_successful:
                summary_lines.append(
                    f"{r['scheduler']}: 总延误{r.get('total_delay_minutes')}分, "
                    f"最大延误{r.get('max_delay_minutes')}分, "
                    f"耗时{r.get('solving_time_seconds')}秒, "
                    f"综合得分={r.get('composite_score', 'N/A')}"
                )
            for r in results:
                if not r.get("success"):
                    summary_lines.append(f"{r['scheduler']}: 失败({r.get('error', '')})")

            result = self._build_success_result(
                best_scheduler, accident_card,
                SchedulerResult(
                    success=True,
                    scheduler_name=best_scheduler,
                    scheduler_type=SchedulerType.HIERARCHICAL,  # 多求解器对比不绑定单一类型
                    optimized_schedule=full_best.get('optimized_schedule', {}),
                    metrics=EvaluationMetrics(
                        total_delay_seconds=int(round(full_best.get('total_delay_minutes', 0) * 60)),
                        max_delay_seconds=int(round(full_best.get('max_delay_minutes', 0) * 60)),
                        avg_delay_seconds=float(full_best.get('avg_delay_minutes', 0) * 60),
                        fixed_population_avg_max_delay_seconds=float(full_best.get('fixed_population_avg_max_delay_minutes', 0) * 60),
                        affected_trains_count=int(full_best.get('affected_trains_count', 0)),
                        on_time_rate=float(full_best.get('on_time_rate', 1.0)),
                        computation_time=float(full_best.get('solving_time_seconds', 0)),
                    ),
                    message=f"多调度器对比最优: {best_scheduler}",
                    metadata=full_best.get("solver_metadata", {}),
                ),
                {}  # scheduler_config — 多求解器对比场景无单一配置
            )

            result["solver_response"]["agent_reasoning"] = agent_reasoning

            # ── 多目标 Ensemble 权衡分析 ──
            trade_off = Layer3Scheduler._build_trade_off_analysis(results, best_scheduler, pareto_names)

            result["solver_response"]["comparison_results"] = {
                "strategies_tested": len(solver_names),
                "best_scheduler": best_scheduler,
                "pareto_solvers": pareto_names,
                "comparison_summary": " | ".join(summary_lines),
                "all_results": results,
                "trade_off_analysis": trade_off,
            }
            # 字段名修正: l2_recommended_solvers存求解器名列表, l2_reasoning存推理文本
            result["solver_response"]["l2_recommended_solvers"] = solver_names
            result["solver_response"]["l2_reasoning"] = agent_reasoning
            return result

        return self._build_error_result(
            solver_names[0] if solver_names else "unknown", "评分后无有效最优解"
        )

    @staticmethod
    def _build_trade_off_analysis(results: List[Dict], best_name: str, pareto_names: List[str]) -> Dict:
        """
        构建多目标 Ensemble 的权衡分析。

        分析 MIP 在不同目标函数下的表现差异，为调度员提供决策依据：
          - mip(max):  压制最差延误 → 适合关注旅客体验的场景
          - mip(total): 最小化总延误 → 适合关注运行图恢复的场景
        """
        mip_variants = [r for r in results if r.get("scheduler", "").startswith("mip(") and r.get("success")]
        if len(mip_variants) < 2:
            return {"has_trade_off": False, "message": "无多目标对比数据"}

        variants_analysis = []
        for v in mip_variants:
            name = v["scheduler"]
            label_map = {"mip(max)": "压制最差延误", "mip(total)": "最小化总延误"}
            variants_analysis.append({
                "label": name,
                "description": label_map.get(name, name),
                "max_delay_min": v.get("max_delay_minutes", 0),
                "total_delay_min": v.get("total_delay_minutes", 0),
                "avg_delay_min": v.get("avg_delay_minutes", 0),
                "affected_trains": v.get("affected_trains_count", 0),
                "time_s": v.get("solving_time_seconds", 0),
                "is_pareto": name in pareto_names,
                "is_best": name == best_name,
            })

        if len(variants_analysis) >= 2:
            a, b = variants_analysis[0], variants_analysis[1]
            max_delta = a["max_delay_min"] - b["max_delay_min"]
            total_delta = a["total_delay_min"] - b["total_delay_min"]

            if abs(max_delta) > 0.5 or abs(total_delta) > 1:
                if max_delta > 0 and total_delta < 0:
                    trade_off_msg = (
                        f"权衡: {a['label']} 最大延误多 {max_delta:.0f}min, "
                        f"但总延误少 {abs(total_delta):.0f}min → "
                        f"压制最差列车 vs 全局效率的典型取舍"
                    )
                elif max_delta < 0 and total_delta > 0:
                    trade_off_msg = (
                        f"权衡: {b['label']} 最大延误多 {abs(max_delta):.0f}min, "
                        f"但总延误少 {abs(total_delta):.0f}min → "
                        f"压制最差列车 vs 全局效率的典型取舍"
                    )
                else:
                    direction = "均优" if max_delta <= 0 and total_delta <= 0 else "各有侧重"
                    trade_off_msg = f"两个目标函数结果{direction}，建议调度员根据实际需求选择"
            else:
                trade_off_msg = "两个目标函数结果接近，差异在统计噪声范围内"
        else:
            trade_off_msg = ""

        return {
            "has_trade_off": True,
            "variants": variants_analysis,
            "trade_off_message": trade_off_msg,
            "recommendation": (
                "旅客体验优先 → 选择 mip(max)（压制最差延误）\n"
                "运行图恢复优先 → 选择 mip(total)（最小化总延误）"
            ),
        }

    @staticmethod
    def _resolve_fallback(fallback_plan: str, executed: list) -> Optional[str]:
        """解析L2的fallback_plan文本, 提取备选求解器名"""
        import re
        valid = {'fcfs','mip','max-delay-first','hierarchical','ils','alns','ga','pso'}
        # 匹配 "→xxx" 或 "切换xxx" 或 "使用xxx"
        for pat in [r'→\s*(\S+)', r'切换\s*(\S+)', r'降级为\s*(\S+)', r'使用\s*(\S+)']:
            m = re.search(pat, fallback_plan)
            if m:
                candidate = m.group(1).strip().rstrip(',;.。；;')
                if candidate in valid and candidate not in executed:
                    return candidate
        return None

    def _run_one_scheduler(
        self,
        sched_name: str,
        objective: str,
        delay_injection,
        trains: List[Any],
        stations: List[Any],
        scheduler_config: Dict[str, Any]
    ) -> Dict[str, Any]:
        """执行单个调度器（供并行调用）"""
        scheduler = self._configured_scheduler(sched_name, trains, stations, scheduler_config)
        if scheduler is None:
            return {
                "scheduler": sched_name, "success": False,
                "error": "调度器不可用"
            }
        try:
            resp = self._solve_configured(scheduler, delay_injection, objective, scheduler_config)
            metrics = resp.metrics
            return {
                "scheduler": sched_name,
                "success": resp.success,
                **objective_minutes(metrics, success=resp.success),
                "avg_delay_minutes": getattr(metrics, 'avg_delay_seconds', 0) / 60,
                "solver_metadata": resp.metadata,
                "error": resp.message if not resp.success else None,
                "affected_trains_count": getattr(metrics, 'affected_trains_count', 0),
                "solving_time_seconds": round(getattr(resp, 'solving_time_seconds', getattr(metrics, 'computation_time', 0)), 2),
                "on_time_rate": getattr(metrics, 'on_time_rate', 1.0),
                "optimized_schedule": resp.optimized_schedule if resp.success else {},
            }
        except Exception as e:
            logger.error(f"[L3] {sched_name} 求解异常: {e}")
            return {
                "scheduler": sched_name, "success": False, "error": str(e)
            }

    def _build_error_result(
        self,
        scheduler_name: str,
        error_message: str
    ) -> Dict[str, Any]:
        """
        构建错误结果
        """
        return {
            "success": False,
            "skill_execution_result": {
                "success": False,
                "skill_name": scheduler_name,
                "total_delay_minutes": 0,
                "max_delay_minutes": 0,
                "avg_delay_minutes": 0,
                "affected_trains_count": 0,
                "solving_time_seconds": 0,
                "solving_time": 0,
                "scheduler_name": scheduler_name,
                "error": error_message
            },
            "solver_response": {
                "success": False,
                "skill_name": scheduler_name,
                "solver_type": scheduler_name,
                "optimized_schedule": {},
                "solving_time_seconds": 0.0,
                "metrics": {
                    "max_delay_seconds": 0,
                    "avg_delay_seconds": 0,
                    "total_delay_seconds": 0,
                    "affected_trains_count": 0,
                    "on_time_rate": 1.0,
                    "computation_time": 0.0
                },
                "message": f"求解失败: {error_message}",
                "error": error_message
            }
        }
