# -*- coding: utf-8 -*-
"""
铁路调度系统 - 高铁客运专线评估指标模块
针对高铁客运专线特点设计的专业评估指标体系

高铁客运专线核心关注点：
1. 运行效率：最小化最大延误、控制延误传播
2. 调度质量：平均延误、延误分布均衡性
3. 运营稳定性：受影响列车数、传播深度控制
4. 计算性能：求解时间（用于实时调度决策）
"""

from typing import Dict, List, Any, Optional, Tuple
from dataclasses import dataclass, field
from enum import Enum
import json
import math
from statistics import median

from config import DispatchEnvConfig
from .timetable_metrics import summarize_schedule, dispatcher_metrics, METRIC_CONTRACT_VERSION


# The standalone comparator reads seconds. L3 and tool payloads carry minutes.
DELAY_METRICS = {
    "min_total_delay": "total_delay",
    "min_max_delay": "max_delay",
    "min_avg_delay": "fixed_population_avg_max_delay",
}


def objective_values(metrics, unit, *, success=True):
    """Validate all delay objectives before conversion or ranking. Zero is a measurement."""
    from .timetable_metrics import finite_nonnegative

    values = {}
    for metric in DELAY_METRICS.values():
        field = f"{metric}_{unit}"
        value = metrics.get(field) if isinstance(metrics, dict) else getattr(metrics, field, None)
        # Preserve failed responses' diagnostic fields and historical defaults.
        values[metric] = finite_nonnegative(value, field) if success else (value or 0)
    return values


def objective_minutes(metrics, *, success=True):
    return {f"{name}_minutes": seconds / 60 for name, seconds in objective_values(metrics, "seconds", success=success).items()}


class ConstraintProfileMismatch(ValueError):
    """Successful candidates must identify one common constraint profile."""


def require_common_profile(metadata_rows):
    expected = None
    for metadata in metadata_rows:
        value = metadata.get("constraint_profile_fingerprint") if isinstance(metadata, dict) else None
        if not isinstance(value, str) or not value.strip() or (expected is not None and value != expected):
            raise ConstraintProfileMismatch("候选使用不同或未知的共同硬约束合同，禁止混合排名")
        expected = value


class MetricCategory(str, Enum):
    """指标类别"""
    DELAY = "delay"           # 延误相关指标
    EFFICIENCY = "efficiency" # 效率相关指标
    PROPAGATION = "propagation"  # 传播控制指标
    COMPUTATION = "computation"  # 计算资源指标


@dataclass
class HighSpeedMetricsWeight:
    """
    高铁客运专线指标权重配置
    针对高铁特点优化：重视延误控制和传播抑制
    """
    max_delay_weight: float = 1.0           # 最大延误权重（关键指标）
    avg_delay_weight: float = 0.8           # 平均延误权重
    total_delay_weight: float = 0.5         # 总延误权重
    affected_trains_weight: float = 0.9     # 受影响列车数权重（传播控制）
    propagation_depth_weight: float = 0.7   # 传播深度权重
    propagation_breadth_weight: float = 0.6 # 传播广度权重
    computation_time_weight: float = 0.3    # 计算时间权重
    delay_variance_weight: float = 0.4      # 延误方差权重（均衡性）
    recovery_rate_weight: float = 0.5       # 恢复率权重
    on_time_rate_weight: float = 0.6        # 准点率权重

    def normalize(self) -> 'HighSpeedMetricsWeight':
        """归一化权重，使总和为1"""
        total = (
            self.max_delay_weight +
            self.avg_delay_weight +
            self.total_delay_weight +
            self.affected_trains_weight +
            self.propagation_depth_weight +
            self.propagation_breadth_weight +
            self.computation_time_weight +
            self.delay_variance_weight +
            self.recovery_rate_weight +
            self.on_time_rate_weight
        )
        if total == 0:
            return self
        return HighSpeedMetricsWeight(
            max_delay_weight=self.max_delay_weight / total,
            avg_delay_weight=self.avg_delay_weight / total,
            total_delay_weight=self.total_delay_weight / total,
            affected_trains_weight=self.affected_trains_weight / total,
            propagation_depth_weight=self.propagation_depth_weight / total,
            propagation_breadth_weight=self.propagation_breadth_weight / total,
            computation_time_weight=self.computation_time_weight / total,
            delay_variance_weight=self.delay_variance_weight / total,
            recovery_rate_weight=self.recovery_rate_weight / total,
            on_time_rate_weight=self.on_time_rate_weight / total
        )

    @classmethod
    def for_min_max_delay(cls) -> 'HighSpeedMetricsWeight':
        """优先最小化最大延误（适合关键列车保障）"""
        return cls(
            max_delay_weight=3.0,
            avg_delay_weight=0.5,
            total_delay_weight=0.3,
            affected_trains_weight=0.5,
            propagation_depth_weight=0.4,
            propagation_breadth_weight=0.3,
            computation_time_weight=0.1,
            delay_variance_weight=0.2,
            recovery_rate_weight=0.3,
            on_time_rate_weight=0.4
        ).normalize()

    @classmethod
    def for_min_propagation(cls) -> 'HighSpeedMetricsWeight':
        """优先控制延误传播（适合高密度线路）"""
        return cls(
            max_delay_weight=1.0,
            avg_delay_weight=0.8,
            total_delay_weight=0.5,
            affected_trains_weight=2.0,
            propagation_depth_weight=1.5,
            propagation_breadth_weight=1.2,
            computation_time_weight=0.2,
            delay_variance_weight=0.5,
            recovery_rate_weight=0.8,
            on_time_rate_weight=0.7
        ).normalize()

    @classmethod
    def for_balanced(cls) -> 'HighSpeedMetricsWeight':
        """均衡配置（默认推荐）"""
        return cls(
            max_delay_weight=1.2,
            avg_delay_weight=1.0,
            total_delay_weight=0.6,
            affected_trains_weight=1.0,
            propagation_depth_weight=0.8,
            propagation_breadth_weight=0.6,
            computation_time_weight=0.4,
            delay_variance_weight=0.5,
            recovery_rate_weight=0.6,
            on_time_rate_weight=0.6
        ).normalize()

    @classmethod
    def for_real_time(cls) -> 'HighSpeedMetricsWeight':
        """实时调度场景（重视计算速度）"""
        return cls(
            max_delay_weight=1.0,
            avg_delay_weight=0.8,
            total_delay_weight=0.5,
            affected_trains_weight=0.8,
            propagation_depth_weight=0.5,
            propagation_breadth_weight=0.4,
            computation_time_weight=2.0,
            delay_variance_weight=0.3,
            recovery_rate_weight=0.4,
            on_time_rate_weight=0.5
        ).normalize()

    @classmethod
    def for_min_avg_delay(cls) -> 'HighSpeedMetricsWeight':
        """
        【专家优化】优先最小化平均延误（适合整体服务水平优化）

        专家分析：
        - 平均延误反映整体服务质量
        - 适合注重旅客满意度的场景
        - 但可能忽略极端延误情况
        """
        return cls(
            max_delay_weight=1.0,
            avg_delay_weight=3.0,
            total_delay_weight=1.0,
            affected_trains_weight=0.5,
            propagation_depth_weight=0.4,
            propagation_breadth_weight=0.3,
            computation_time_weight=0.1,
            delay_variance_weight=0.5,
            recovery_rate_weight=0.4,
            on_time_rate_weight=0.6
        ).normalize()

    @classmethod
    def for_min_total_delay(cls) -> 'HighSpeedMetricsWeight':
        """项目自定义的总出发事件延误优先权重；不是行业标准权重。"""
        return cls(
            max_delay_weight=1.0,
            avg_delay_weight=2.0,
            total_delay_weight=3.0,  # 最高权重（核心指标）
            affected_trains_weight=1.5,
            propagation_depth_weight=1.2,
            propagation_breadth_weight=1.0,
            computation_time_weight=0.2,
            delay_variance_weight=0.6,
            recovery_rate_weight=0.7,
            on_time_rate_weight=0.8
        ).normalize()


@dataclass
class EvaluationMetrics:
    """
    高铁客运专线评估指标集
    专注于运行效率和传播控制
    """
    # === 核心延误指标 ===
    max_delay_seconds: int = 0                    # 最大延误（秒）- 最关键
    avg_delay_seconds: float = 0.0                # 平均延误（秒）
    total_delay_seconds: int = 0                  # 总延误（秒）
    median_delay_seconds: float = 0.0             # 中位数延误

    # === 延误分布指标 ===
    delay_variance: float = 0.0                   # 延误方差（均衡性）
    delay_std_dev: float = 0.0                    # 延误标准差

    # === 传播控制指标 ===
    affected_trains_count: int = 0                # 受影响列车数
    propagation_depth: int = 0                    # 传播深度（影响车站数）
    propagation_breadth: int = 0                  # 传播广度（影响列车数）
    propagation_coefficient: float = 0.0          # 传播系数（综合指标）

    # === 恢复能力指标 ===
    recovery_rate: float = 0.0                    # 恢复率（延误减少比例）

    # === 准点率指标 ===
    on_time_rate: float = 1.0                     # 最大出发延误<=项目阈值的列车比例

    # === 计算性能指标 ===
    computation_time: float = 0.0                 # 计算时间（秒）

    # === 详细数据 ===
    delay_by_train: Dict[str, Dict[str, Any]] = field(default_factory=dict)
    delay_by_station: Dict[str, Dict[str, Any]] = field(default_factory=dict)

    fixed_population_avg_max_delay_seconds: float = 0.0
    recovery_available: bool = False
    total_trains: int = 0
    on_time_threshold_seconds: float = 300.0

    def __post_init__(self):
        """保证冗余派生字段与主字段始终一致"""
        import math
        # propagation_breadth 与 affected_trains_count 同义
        self.propagation_breadth = self.affected_trains_count
        # delay_std_dev 由 delay_variance 派生
        self.delay_std_dev = math.sqrt(self.delay_variance) if self.delay_variance >= 0 else 0.0

    def to_dict(self) -> Dict[str, Any]:
        """转换为字典格式"""
        return {
            # 核心延误指标
            "max_delay_seconds": self.max_delay_seconds,
            "max_delay_minutes": round(self.max_delay_seconds / 60, 2),
            "avg_delay_seconds": round(self.avg_delay_seconds, 2),
            "avg_delay_minutes": round(self.avg_delay_seconds / 60, 2),
            "avg_delay_definition": "total_departure_delay_per_affected_train",
            "fixed_population_avg_max_delay_seconds": self.fixed_population_avg_max_delay_seconds,
            "fixed_population_avg_max_delay_minutes": self.fixed_population_avg_max_delay_seconds / 60,
            "total_delay_seconds": self.total_delay_seconds,
            "total_delay_minutes": round(self.total_delay_seconds / 60, 2),
            "median_delay_seconds": round(self.median_delay_seconds, 2),

            # 延误分布
            "delay_variance": round(self.delay_variance, 2),
            "delay_std_dev": round(self.delay_std_dev, 2),

            # 传播控制
            "affected_trains_count": self.affected_trains_count,
            "propagation_depth": self.propagation_depth,
            "propagation_breadth": self.propagation_breadth,
            "propagation_coefficient": round(self.propagation_coefficient, 3),

            # 恢复能力
            "recovery_rate": round(self.recovery_rate * 100, 2) if self.recovery_available else None,
            "recovery_available": self.recovery_available,
            "metric_contract_version": METRIC_CONTRACT_VERSION,
            "total_trains": self.total_trains,
            "on_time_threshold_seconds": self.on_time_threshold_seconds,
            "on_time_operator": "<=",
            "on_time_definition": "maximum_departure_delay_per_train",

            # 准点率
            "on_time_rate": round(self.on_time_rate * 100, 2),

            # 计算性能
            "computation_time": round(self.computation_time, 4)
        }

    def get_summary(self) -> str:
        """获取指标摘要字符串"""
        return (
            f"最大延误: {self.max_delay_seconds // 60}分钟 | "
            f"平均延误: {self.avg_delay_seconds / 60:.1f}分钟 | "
            f"受影响列车: {self.affected_trains_count}列 | "
            f"传播系数: {self.propagation_coefficient:.2f} | "
            f"计算时间: {self.computation_time:.2f}秒"
        )

    def calculate_overall_score(self, weights: Optional[HighSpeedMetricsWeight] = None) -> float:
        """
        计算综合评分（百分制，越高越好）

        Args:
            weights: 指标权重配置

        Returns:
            综合评分（0-100）
        """
        return round(100.0 - self.calculate_loss_score(weights), 2)

    def calculate_loss_score(self, weights=None, *, fixed_population=False):
        """Project loss in [0,100]; normalize only available weighted components."""
        w = weights or HighSpeedMetricsWeight.for_balanced()
        def scaled(value, baseline):
            if not math.isfinite(baseline) or baseline <= 0:
                raise ValueError('评分基准须为正有限数值')
            return min(100.0, max(0.0, value / baseline * 100))
        average = self.fixed_population_avg_max_delay_seconds if fixed_population else self.avg_delay_seconds
        components = {
            'max_delay': scaled(self.max_delay_seconds / 60, DispatchEnvConfig.scoring_max_delay_baseline_minutes()),
            'avg_delay': scaled(average / 60, DispatchEnvConfig.scoring_avg_delay_baseline_minutes()),
            'total_delay': scaled(self.total_delay_seconds / 60, DispatchEnvConfig.scoring_total_delay_baseline_minutes()),
            'affected_trains': scaled(self.affected_trains_count, DispatchEnvConfig.scoring_affected_trains_baseline()),
            'propagation_depth': scaled(self.propagation_depth, DispatchEnvConfig.scoring_propagation_depth_baseline()),
            'propagation_breadth': scaled(self.propagation_breadth, DispatchEnvConfig.scoring_affected_trains_baseline()),
            'computation_time': scaled(self.computation_time, 60.0),
            'delay_variance': scaled(self.delay_variance, DispatchEnvConfig.scoring_delay_variance_baseline()),
            'on_time_rate': (1 - self.on_time_rate) * 100,
        }
        if self.recovery_available:
            components['recovery_rate'] = (1 - self.recovery_rate) * 100
        weighted, denominator = 0.0, 0.0
        for name, loss in components.items():
            weight = getattr(w, name + '_weight')
            if not math.isfinite(weight) or weight < 0:
                raise ValueError('评分权重须为非负有限数值')
            weighted += loss * weight; denominator += weight
        if denominator <= 0:
            raise ValueError('可用评分权重之和须大于零')
        return weighted / denominator



class MetricsDefinition:
    """
    指标定义类
    提供指标的计算、验证和分析功能
    """

    @classmethod
    def calculate_metrics(
        cls,
        schedule: Dict[str, List[Dict]],
        original_schedule: Optional[Dict[str, List[Dict]]] = None,
        computation_time: float = 0.0
    ) -> EvaluationMetrics:
        """
        从调度方案计算完整指标

        Args:
            schedule: 优化后的时刻表
            original_schedule: 原始时刻表（可选，用于计算恢复率）
            computation_time: 计算时间

        Returns:
            EvaluationMetrics: 完整的评估指标
        """
        summary = summarize_schedule(schedule, original_schedule)
        baseline = summarize_schedule(original_schedule) if original_schedule is not None else None
        computation_time = float(computation_time)
        if not math.isfinite(computation_time) or computation_time < 0:
            raise ValueError('计算时间须为非负有限数值')
        # Detailed distributions use only positive delays. The shared summary
        # includes every train when computing variance and fixed-population means.
        delay_by_train = {}
        delay_by_station = {}
        affected_maxima = []
        for tid, delays in summary['departure_delays_by_train'].items():
            positive = []
            for stop, delay in zip(schedule[tid], delays):
                if delay > 0:
                    positive.append(delay)
                    delay_by_station.setdefault(stop['station_code'], []).append(delay)
            count = len(positive)
            total = sum(positive)
            peak = max(positive, default=0)
            if count:
                affected_maxima.append(peak)
            delay_by_train[tid] = {
                'max': peak, 'avg': total / count if count else 0, 'total': total,
                'count': count, 'propagation_depth': count,
            }

        total_delay = summary['total_delay_seconds']
        average = summary['avg_delay_seconds']
        coefficient = summary['propagation_coefficient']
        if isinstance(total_delay, float):
            # Legacy counter-only callers may supply fractional seconds. Keep
            # their flat sum order before conversion to integer seconds.
            total_delay = sum(d for values in summary['departure_delays_by_train'].values() for d in values)
            affected = summary['affected_trains_count']
            average = total_delay / affected if affected else 0.0
            coefficient = summary['propagation_depth'] / (average / 60) if average else 0.0

        recovery_available = bool(baseline and baseline['total_delay_seconds'] > 0)
        recovery_rate = 0.0
        if recovery_available:
            original_total = baseline['total_delay_seconds']
            recovery_rate = max(0, (original_total - total_delay) / original_total)

        return EvaluationMetrics(
            max_delay_seconds=int(summary['max_delay_seconds']),
            avg_delay_seconds=float(average),
            total_delay_seconds=int(total_delay),
            median_delay_seconds=float(median(affected_maxima)) if affected_maxima else 0.0,
            delay_variance=float(summary['delay_variance']),
            delay_std_dev=math.sqrt(summary['delay_variance']),
            affected_trains_count=summary['affected_trains_count'],
            propagation_depth=summary['propagation_depth'],
            propagation_breadth=summary['affected_trains_count'],
            propagation_coefficient=float(coefficient),
            recovery_rate=float(recovery_rate),
            on_time_rate=summary['on_time_rate'],
            computation_time=computation_time,
            recovery_available=recovery_available,
            total_trains=summary['total_trains'],
            on_time_threshold_seconds=summary['on_time_threshold_seconds'],
            fixed_population_avg_max_delay_seconds=summary['fixed_population_avg_max_delay_seconds'],
            delay_by_train=delay_by_train,
            delay_by_station={code: {'delays': values, 'max': max(values), 'avg': sum(values) / len(values)}
                              for code, values in delay_by_station.items()},
        )

    @classmethod
    def compare_metrics(
        cls,
        metrics_a: EvaluationMetrics,
        metrics_b: EvaluationMetrics,
        weights: Optional[HighSpeedMetricsWeight] = None
    ) -> Dict[str, Any]:
        """
        比较两组指标

        Args:
            metrics_a: 方案A的指标
            metrics_b: 方案B的指标
            weights: 指标权重（可选）

        Returns:
            比较结果字典
        """
        if weights is None:
            weights = HighSpeedMetricsWeight.for_balanced()

        w = weights.normalize()

        # 计算综合得分
        score_a = metrics_a.calculate_overall_score(weights)
        score_b = metrics_b.calculate_overall_score(weights)

        # 计算各指标差异
        def calc_diff(a, b, lower_is_better=True):
            if b == 0:
                return 0 if a == 0 else (100 if lower_is_better else -100)
            diff = (a - b) / b * 100
            return diff if lower_is_better else -diff

        comparison = {
            "overall_score_a": score_a,
            "overall_score_b": score_b,
            "better_option": "A" if score_a > score_b else "B",
            "score_diff": score_a - score_b,

            # 各指标对比
            "max_delay_diff": calc_diff(
                metrics_a.max_delay_seconds, metrics_b.max_delay_seconds
            ),
            "avg_delay_diff": calc_diff(
                metrics_a.avg_delay_seconds, metrics_b.avg_delay_seconds
            ),
            "affected_trains_diff": calc_diff(
                metrics_a.affected_trains_count, metrics_b.affected_trains_count
            ),
            "propagation_depth_diff": calc_diff(
                metrics_a.propagation_depth, metrics_b.propagation_depth
            ),
            "recovery_rate_diff": calc_diff(
                metrics_a.recovery_rate, metrics_b.recovery_rate, lower_is_better=False
            ) if metrics_a.recovery_available and metrics_b.recovery_available else None,
            "computation_time_diff": calc_diff(
                metrics_a.computation_time, metrics_b.computation_time
            )
        }

        return comparison

    @classmethod
    def generate_recommendation(
        cls,
        metrics: EvaluationMetrics,
        weights: HighSpeedMetricsWeight,
        scheduler_name: str
    ) -> str:
        """
        生成推荐理由说明

        Args:
            metrics: 评估指标
            weights: 使用的权重配置
            scheduler_name: 调度器名称

        Returns:
            推荐理由字符串
        """
        reasons = []
        w = weights.normalize()

        if w.max_delay_weight > 0.15:
            reasons.append(f"最大延误 {metrics.max_delay_seconds // 60} 分钟")

        if w.avg_delay_weight > 0.15:
            reasons.append(f"平均延误 {metrics.avg_delay_seconds / 60:.1f} 分钟")

        if w.affected_trains_weight > 0.15:
            reasons.append(f"影响 {metrics.affected_trains_count} 列列车")

        if w.propagation_depth_weight > 0.15:
            reasons.append(f"传播深度 {metrics.propagation_depth} 站")

        if w.recovery_rate_weight > 0.15 and metrics.recovery_available:
            reasons.append(f"恢复率 {metrics.recovery_rate * 100:.1f}%")

        if w.computation_time_weight > 0.15:
            reasons.append(f"计算时间 {metrics.computation_time:.2f} 秒")

        return f"{scheduler_name}方案：{', '.join(reasons)}"


@dataclass
class BaselineComparisonResult:
    """
    【专家设计】求解器与基线的对比结果

    高铁调度专家视角：
    - 总延误改善率是运营效益的核心KPI，必须保留
    - 但单一指标可能掩盖极端情况，需同时报告max_delay改善率
    - 受影响列车数改善率反映传播控制能力
    """
    scheduler_name: str
    baseline_name: str

    # 核心指标改善率（正值=改善，负值=恶化）
    max_delay_improvement_rate: float = 0.0
    avg_delay_improvement_rate: float = 0.0
    total_delay_improvement_rate: float = 0.0
    affected_trains_improvement_rate: float = 0.0

    # 绝对数值对比
    max_delay_delta_seconds: int = 0
    avg_delay_delta_seconds: float = 0.0
    total_delay_delta_seconds: int = 0
    affected_trains_delta: int = 0

    # 综合判定
    is_better: bool = False
    recommendation: str = ""

    def to_dict(self) -> Dict[str, Any]:
        return {
            "scheduler_name": self.scheduler_name,
            "baseline_name": self.baseline_name,
            "max_delay_improvement_rate": round(self.max_delay_improvement_rate * 100, 2),
            "avg_delay_improvement_rate": round(self.avg_delay_improvement_rate * 100, 2),
            "total_delay_improvement_rate": round(self.total_delay_improvement_rate * 100, 2),
            "affected_trains_improvement_rate": round(self.affected_trains_improvement_rate * 100, 2),
            "max_delay_delta_seconds": self.max_delay_delta_seconds,
            "avg_delay_delta_seconds": round(self.avg_delay_delta_seconds, 2),
            "total_delay_delta_seconds": self.total_delay_delta_seconds,
            "affected_trains_delta": self.affected_trains_delta,
            "is_better": self.is_better,
            "recommendation": self.recommendation,
        }


class BaselineComparator:
    """
    【专家设计】求解器结果与基线的标准化对比器

    使用场景：
    1. 选择最优求解器：对比各求解器 vs NoOp/FCFS基线
    2. 验证优化有效性：确保优化后总延误确实降低
    3. 公平性评估：避免"牺牲少数列车降低总延误"的情况

    设计原则：
    - 总延误是核心指标，但不是唯一指标
    - 必须同时满足：total_delay改善率 > 阈值 AND max_delay不显著恶化
    - 参考：《高速铁路列车运行图编制理论与方法》以总延误为核心优化目标
    """

    @classmethod
    def compare_vs_baseline(
        cls,
        solver_metrics: EvaluationMetrics,
        baseline_metrics: EvaluationMetrics,
        scheduler_name: str = "solver",
        baseline_name: str = "baseline"
    ) -> BaselineComparisonResult:
        """
        对比求解器与基线

        Args:
            solver_metrics: 求解器指标
            baseline_metrics: 基线指标（NoOp或FCFS）
            scheduler_name: 求解器名称
            baseline_name: 基线名称

        Returns:
            BaselineComparisonResult: 对比结果
        """
        # 计算改善率（正值表示改善）
        def calc_rate(solver_val, baseline_val):
            if baseline_val == 0:
                return 0.0 if solver_val == 0 else (-1.0 if solver_val > 0 else 1.0)
            return (baseline_val - solver_val) / baseline_val

        max_delay_rate = calc_rate(solver_metrics.max_delay_seconds, baseline_metrics.max_delay_seconds)
        avg_delay_rate = calc_rate(solver_metrics.avg_delay_seconds, baseline_metrics.avg_delay_seconds)
        total_delay_rate = calc_rate(solver_metrics.total_delay_seconds, baseline_metrics.total_delay_seconds)
        affected_rate = calc_rate(solver_metrics.affected_trains_count, baseline_metrics.affected_trains_count)

        # 判定是否"更好"：总延误改善率必须超过阈值，且max_delay不显著恶化
        min_improvement = DispatchEnvConfig.test_min_improvement_ratio_vs_baseline()
        # max_delay恶化容忍度：不超过基线的20%（避免为降低总延误而牺牲个别列车）
        max_delay_worsening_tolerance = -0.20

        is_better = (
            total_delay_rate >= min_improvement and
            max_delay_rate > max_delay_worsening_tolerance
        )

        # 生成推荐语
        reasons = []
        if total_delay_rate >= min_improvement:
            reasons.append(f"总延误降低 {total_delay_rate*100:.1f}%")
        if max_delay_rate > 0:
            reasons.append(f"最大延误降低 {max_delay_rate*100:.1f}%")
        elif max_delay_rate <= max_delay_worsening_tolerance:
            reasons.append(f"最大延误恶化 {abs(max_delay_rate)*100:.1f}%（需关注）")
        if avg_delay_rate > 0:
            reasons.append(f"平均延误降低 {avg_delay_rate*100:.1f}%")
        if affected_rate > 0:
            reasons.append(f"受影响列车减少 {affected_rate*100:.1f}%")

        recommendation = "；".join(reasons) if reasons else "无明显改善"

        return BaselineComparisonResult(
            scheduler_name=scheduler_name,
            baseline_name=baseline_name,
            max_delay_improvement_rate=max_delay_rate,
            avg_delay_improvement_rate=avg_delay_rate,
            total_delay_improvement_rate=total_delay_rate,
            affected_trains_improvement_rate=affected_rate,
            max_delay_delta_seconds=solver_metrics.max_delay_seconds - baseline_metrics.max_delay_seconds,
            avg_delay_delta_seconds=solver_metrics.avg_delay_seconds - baseline_metrics.avg_delay_seconds,
            total_delay_delta_seconds=solver_metrics.total_delay_seconds - baseline_metrics.total_delay_seconds,
            affected_trains_delta=solver_metrics.affected_trains_count - baseline_metrics.affected_trains_count,
            is_better=is_better,
            recommendation=recommendation,
        )

    @classmethod
    def rank_solvers_vs_baseline(
        cls,
        baseline_metrics: EvaluationMetrics,
        solver_results: List[Tuple[str, EvaluationMetrics]],
        weights: Optional[HighSpeedMetricsWeight] = None
    ) -> List[BaselineComparisonResult]:
        """
        对多个求解器按与基线的对比结果排序

        Args:
            baseline_metrics: 基线指标
            solver_results: [(solver_name, metrics), ...]
            weights: 可选的权重配置

        Returns:
            按综合改善率排序的对比结果列表
        """
        if weights is None:
            weights = HighSpeedMetricsWeight.for_min_total_delay()

        w = weights.normalize()
        comparisons = []

        for name, metrics in solver_results:
            comp = cls.compare_vs_baseline(metrics, baseline_metrics, name, "baseline")
            # 综合改善得分（加权）
            comp_score = (
                w.max_delay_weight * comp.max_delay_improvement_rate +
                w.avg_delay_weight * comp.avg_delay_improvement_rate +
                w.total_delay_weight * comp.total_delay_improvement_rate +
                w.affected_trains_weight * comp.affected_trains_improvement_rate
            )
            comparisons.append((comp_score, comp))

        comparisons.sort(key=lambda x: x[0], reverse=True)
        return [c[1] for c in comparisons]


# 测试代码
if __name__ == "__main__":
    # 测试指标计算
    test_schedule = {
        "G1001": [
            {"station_code": "BJX", "delay_seconds": 0},
            {"station_code": "SJP", "delay_seconds": 300},
            {"station_code": "BDD", "delay_seconds": 600}
        ],
        "G1002": [
            {"station_code": "BJX", "delay_seconds": 120},
            {"station_code": "SJP", "delay_seconds": 420}
        ]
    }

    metrics = MetricsDefinition.calculate_metrics(test_schedule, computation_time=0.5)
    print("高铁客运专线评估指标:")
    print(json.dumps(metrics.to_dict(), indent=2, ensure_ascii=False))
    print(f"\n摘要: {metrics.get_summary()}")
    print(f"\n综合评分: {metrics.calculate_overall_score():.2f} 分")

    # 测试不同权重配置
    print("\n" + "=" * 60)
    print("不同权重配置下的评分")
    print("=" * 60)

    configs = [
        ("最小化最大延误", HighSpeedMetricsWeight.for_min_max_delay()),
        ("最小化传播", HighSpeedMetricsWeight.for_min_propagation()),
        ("均衡配置", HighSpeedMetricsWeight.for_balanced()),
        ("实时调度", HighSpeedMetricsWeight.for_real_time())
    ]

    for name, weight in configs:
        score = metrics.calculate_overall_score(weight)
        print(f"{name}: {score:.2f} 分")


def compute_dispatcher_metrics(original_schedule, optimized_schedule):
    """
    计算调度员关心的现实场景指标
    """
    return dispatcher_metrics(original_schedule, optimized_schedule)
