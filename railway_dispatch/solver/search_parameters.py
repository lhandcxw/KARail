"""Validation of search settings, separate from immutable physical constraints."""
import math
from solver.problem import ProblemError


def finite_number(value, name, lower=0, upper=None):
    if isinstance(value,bool) or not isinstance(value,(int,float)) or not math.isfinite(value) or value<lower or (upper is not None and value>upper):
        raise ProblemError(f'{name}的搜索参数范围或类型无效', 'INVALID_INPUT')


def positive_integer(value,name):
    if isinstance(value,bool) or not isinstance(value,int) or value<=0:
        raise ProblemError(f'{name}须为正整数', 'INVALID_INPUT')


def validate_settings(solver,kind):
    if kind in ('ils','alns'):
        for key in ('INITIAL_TEMP_FACTOR','MIN_TEMPERATURE'):
            finite_number(getattr(solver,key),key)
        finite_number(solver.COOLING_RATE,'COOLING_RATE',1e-15,1)
    if kind=='ils':
        for key in ('RESTART_LIMIT','PERTURB_TRAINS','MAX_PERTURB_TRAINS','REORDER_MAX_STATIONS','REORDER_MAX_PAIRS'):
            positive_integer(getattr(solver,key),key)
    if kind=='alns':
        for key in ('REACTION_FACTOR','MIN_DESTROY_FRAC','MAX_DESTROY_FRAC'):
            finite_number(getattr(solver,key),key,0,1)
        if solver.MIN_DESTROY_FRAC>solver.MAX_DESTROY_FRAC:
            raise ProblemError('destroy比例上下界颠倒','INVALID_INPUT')
        for key in ('SCORE_NEW_BEST','SCORE_BETTER','SCORE_ACCEPTED','SCORE_REJECTED'):
            finite_number(getattr(solver,key),key)
    if kind=='ga':
        for key in ('ELITE_COUNT','TOURNAMENT_SIZE','STAGNATION_LIMIT'):
            positive_integer(getattr(solver,key),key)
        for key in ('CROSSOVER_PROB','MUTATION_PROB'):
            finite_number(getattr(solver,key),key,0,1)
        for key in ('MUTATION_SIGMA','BLX_ALPHA'):
            finite_number(getattr(solver,key),key)
    if kind=='pso':
        for key in ('W_MIN','W_MAX','C1','C2','V_MAX'):
            finite_number(getattr(solver,key),key)
        if solver.W_MIN>solver.W_MAX:
            raise ProblemError('PSO惯性权重上下界颠倒','INVALID_INPUT')
        positive_integer(solver.STAGNATION_LIMIT,'STAGNATION_LIMIT')


def validate_priorities(values,expected):
    if not isinstance(values,(list,tuple)) or len(values)!=expected:
        raise ProblemError('优先级向量维度无效','INVALID_INPUT')
    for value in values:finite_number(value,'priority',0,1)
