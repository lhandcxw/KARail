"""Independent tiny reference: no graph, solver, or validator imports."""
from itertools import permutations,product

def objective_values(spec,times):
    rows={}
    for e in spec.events:rows.setdefault(e.train,[]).append(times[e.key][1]-e.departure)
    return {'min_total_delay':sum(sum(r) for r in rows.values()),
            'min_max_delay':max((max(r) for r in rows.values()),default=0),
            'min_avg_delay':sum(max(r) for r in rows.values())/len(rows) if rows else 0.0}

def fixed_reference(spec,floors,orders=None):
    orders=orders or dict(spec.fixed_orders)
    values={(*e.key,side):original+floors.get(e.key,0) for e in spec.events
            for side,original in ((0,e.arrival),(1,e.departure))}
    inequalities=[]
    for e in spec.events:
        inequalities.append(((*e.key,0),(*e.key,1),e.dwell))
        if e.through:inequalities.append(((*e.key,1),(*e.key,0),0))
    grouped={}
    for r in spec.runs:
        inequalities.append(((r.train,r.origin,1),(r.train,r.destination,0),r.minimum))
        grouped.setdefault(r.resource,{})[r.train]=r
    for resource,ids in orders.items():
        for index,first in enumerate(ids):
            for second in ids[index+1:]:
                a,b=grouped[resource][first],grouped[resource][second]
                dep,arr=spec.headway(first,second,resource)
                inequalities.extend([((first,a.origin,1),(second,b.origin,1),dep),
                                     ((first,a.destination,0),(second,b.destination,0),arr)])
    for station,platform,ids in spec.platform_orders:
        for first,second in zip(ids,ids[1:]):
            inequalities.append(((first,station,1),(second,station,0),spec.platform_clearance))
    for tid,station,side,value in spec.frozen_events:values[(tid,station,side)]=max(values[(tid,station,side)],value)
    for _ in range(len(values)):
        changed=False
        for first,second,minimum in inequalities:
            if values[second]<values[first]+minimum:
                values[second]=values[first]+minimum;changed=True
        if not changed:break
    else:return None
    if any(values[(tid,station,side)]!=value for tid,station,side,value in spec.frozen_events):return None
    if spec.horizon_end is not None and max(values.values())>spec.horizon_end:return None
    return {e.key:[values[(*e.key,0)],values[(*e.key,1)]] for e in spec.events}

def two_train_order_reference(spec,floors):
    """Only the explicit two-train, single permission fixture is exhaustive."""
    resources=[];choices=[]
    for resource,ids in spec.fixed_orders:
        assert len(ids)<=2
        origin=next(r.origin for r in spec.runs if r.resource==resource)
        resources.append(resource)
        choices.append(list(permutations(ids)) if origin in spec.permitted_stations else [ids])
    result=[]
    for rows in product(*choices):
        orders=dict(zip(resources,rows));times=fixed_reference(spec,floors,orders)
        if times is not None:result.append((orders,times,objective_values(spec,times)))
    return result
