# 固定指派与容量条件的两个最小反例

以下是单站合成整数小例，保留原到达/发车弱序、图定停站下限、不提前及声明冻结；没有共同区间，故不宣称检验实际区段时距。结论只涉及同质池数学资源。

## SYN_FIXED_COLOR_COST

|事件|原到达|原发车|F资源|
|---|---|---|---|
|A|0|2|FIXTURE:S:STOP:0|
|B|3|4|FIXTURE:S:STOP:0|
|C|6|7|FIXTURE:S:STOP:1|

注入：{"id": "SYN_FIXED_COLOR_COST", "floor": [["A", "S", 1, 4]], "frozen": [["A", "S", 0, 0]]}；停车池K=2，c_in=0，c_out=1秒。

F结果：[["A", "S", 0, 4], ["B", "S", 5, 6], ["C", "S", 6, 7]]

J结果：[["A", "S", 0, 4], ["B", "S", 3, 4], ["C", "S", 6, 7]]；分配：[["A", "S", "JOINT:S:STOP:0"], ["B", "S", "JOINT:S:STOP:1"], ["C", "S", "JOINT:S:STOP:0"]]

独立整数时刻Oracle：{"TD_seconds": 2, "time_combinations_examined": 36, "proof_scope": "ALL_INTEGER_TIMES_WITH_TD_AT_MOST_INCUMBENT", "incumbent": 2}

## SYN_FROZEN_FIXED_COLOR_CONFLICT

|事件|原到达|原发车|F资源|
|---|---|---|---|
|A|0|2|FIXTURE:S:STOP:0|
|B|4|6|FIXTURE:S:STOP:0|
|C|8|10|FIXTURE:S:STOP:1|

注入：{"id": "SYN_FROZEN_FIXED_COLOR_CONFLICT", "floor": [["A", "S", 1, 5]], "frozen": [["B", "S", 0, 4]]}；停车池K=2，c_in=0，c_out=1秒。

F结果：{"reason": "SYNTHETIC_FROZEN_EVENT_CONFLICT", "proof_scope": "FIXED_ASSIGNMENT_ORDERS_AND_DECLARED_INCIDENT", "cycle_weight_seconds": 2, "edges": [{"origin": ["ANCHOR_ZERO", "", -1], "destination": ["A", "S", 1], "seconds": 5, "family": "EVENT_FLOOR", "resource": "", "evidence": "DECLARED_EVENT_LOWER_BOUND"}, {"origin": ["A", "S", 1], "destination": ["B", "S", 0], "seconds": 1, "family": "SYNTHETIC_RESOURCE_CLEARANCE", "resource": "FIXTURE:S:STOP:0", "evidence": "SYNTHETIC_RESEARCH_ASSUMPTION"}, {"origin": ["B", "S", 0], "destination": ["ANCHOR_ZERO", "", -1], "seconds": -4, "family": "FROZEN_UPPER_BOUND", "resource": "", "evidence": "SYNTHETIC_ARRIVAL_FREEZE"}]}

J结果：[["A", "S", 0, 5], ["B", "S", 4, 6], ["C", "S", 8, 10]]；分配：[["A", "S", "JOINT:S:STOP:0"], ["B", "S", "JOINT:S:STOP:1"], ["C", "S", "JOINT:S:STOP:0"]]

独立整数时刻Oracle：{"TD_seconds": 3, "time_combinations_examined": 160, "proof_scope": "ALL_INTEGER_TIMES_WITH_TD_AT_MOST_INCUMBENT", "incumbent": 3}

第一例F的TD为4秒、J为2秒；第二例F因冻结事件冲突无解、J的TD为3秒。两例都不能外推为真实股道改线许可。
