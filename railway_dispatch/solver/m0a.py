"""Opt-in fixed planned-section-order macro model; no physical platform claims."""
from rules.ttr_validator import validate_ttr
from solver.order_graph import earliest_times
from solver.problem import ProblemError, Schedule, compile_problem


def compile_m0a(trains, stations, *, constraint_profile=None):
    """Use the task's research headways; leave global defaults untouched.

    Existing run/dwell overrides, pair headways and frozen-event inputs remain
    available. Resource and station order choices are not optimization variables.
    """
    cfg = {'departure_headway': 120, 'arrival_headway': 180}
    cfg.update(constraint_profile or {})
    if cfg.get('model_policy', 'M0_A') != 'M0_A' or cfg.get('profile', 'P_FIXED') != 'P_FIXED':
        raise ProblemError('compile_m0a要求M0_A/P_FIXED', 'INVALID_INPUT')
    cfg.update(model_policy='M0_A', profile='P_FIXED')
    return compile_problem(trains, stations, constraint_profile=cfg)


def solve_m0a(spec, injection_floors=None):
    """Reuse the existing earliest-time closure and direct contract validator.

    Floors are nonnegative seconds relative to both original event sides. Frozen
    contradictions propagate as FixedOrderInfeasible; inputs are never relaxed.
    """
    if spec.model_policy != 'M0_A' or spec.profile != 'P_FIXED':
        raise ProblemError('solve_m0a要求M0_A/P_FIXED', 'INVALID_INPUT')
    floors = dict(injection_floors or {})
    known = spec.event_map()
    for key, value in floors.items():
        if key not in known or isinstance(value, bool) or not isinstance(value, int) or value < 0:
            raise ProblemError('扰动节点须存在，延误须为非负整数秒', 'INVALID_INPUT')
    orders = spec.orders()
    schedule = Schedule(earliest_times(spec, floors, orders), orders)
    checked = validate_ttr(spec, schedule, floors, orders)
    if not checked.valid:
        raise ProblemError(str(checked.violations[:5]), 'INVALID')
    return schedule
