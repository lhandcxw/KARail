# -*- coding: utf-8 -*-
"""固定资源队列基线：注入后传播，保留计划运行和停站时长下限。"""

from typing import List
import time
import logging

from solver.base import BaseSolver, SolveResult
from models.data_models import Train, Station, DelayInjection

logger = logging.getLogger(__name__)


class FCFSScheduler(BaseSolver):
    """保守P_FIXED资源队列；仅延误传播。"""
    preserve_planned_durations = True

    def solve(self, delay_injection: DelayInjection, objective: str = "min_total_delay") -> SolveResult:
        start_time = time.time()
        self.set_objective(objective)
        if self.problem_spec.profile != 'P_FIXED':
            from solver.problem import ProblemError
            raise ProblemError('FCFS基线仅支持P_FIXED', 'UNSUPPORTED')

        # Step 1: 构建初始解
        schedule, affected_trains, initial_delays = self.build_initial_schedule(delay_injection)

        # Step 2: 标准FCFS不做冗余恢复或发车顺序调整，仅传播
        self.propagate_delays(schedule, allow_compression=False)

        # Step 3: 构建结果
        elapsed = time.time() - start_time
        return self.build_result(
            schedule, elapsed, affected_trains,
            message="FCFS固定资源队列基线（保留计划时长下限）"
        )


def create_fcfs_scheduler(trains: List[Train], stations: List[Station]) -> FCFSScheduler:
    """创建FCFS调度器实例"""
    return FCFSScheduler(trains, stations)
