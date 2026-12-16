"""Public solver API. Importing a contract must not initialize every algorithm."""
from importlib import import_module

_EXPORTS = {
    'BaseSolver': 'solver.base',
    'SolveResult': 'solver.base',
    'FCFSScheduler': 'solver.fcfs_scheduler',
    'create_fcfs_scheduler': 'solver.fcfs_scheduler',
    'MIPScheduler': 'solver.mip_scheduler',
    'create_mip_scheduler': 'solver.mip_scheduler',
    'MaxDelayFirstScheduler': 'solver.max_delay_first_scheduler',
    'ILSSolver': 'solver.ils_scheduler',
    'ALNSSolver': 'solver.alns_scheduler',
    'GASolver': 'solver.ga_scheduler',
    'PSOSolver': 'solver.pso_scheduler',
    'RollingHorizonScheduler': 'solver.rolling_horizon',
}
__all__ = list(_EXPORTS)


def __getattr__(name):
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
    value = getattr(import_module(module), name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))
