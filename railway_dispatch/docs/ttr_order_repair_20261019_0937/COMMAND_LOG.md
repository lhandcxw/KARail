
## B001 / BASELINE

```json
{
  "command_id": "B001",
  "argv": [
    "git",
    "--no-optional-locks",
    "branch",
    "--show-current"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:38:20.128597+08:00",
  "end": "2026-10-19T09:38:20.152213+08:00",
  "exit_code": 0,
  "phase": "BASELINE",
  "test_ids": [],
  "stdout": "logs/B001.stdout.log",
  "stderr": "logs/B001.stderr.log"
}
```

## B002 / BASELINE

```json
{
  "command_id": "B002",
  "argv": [
    "git",
    "--no-optional-locks",
    "rev-parse",
    "HEAD"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:38:20.153217+08:00",
  "end": "2026-10-19T09:38:20.175309+08:00",
  "exit_code": 0,
  "phase": "BASELINE",
  "test_ids": [],
  "stdout": "logs/B002.stdout.log",
  "stderr": "logs/B002.stderr.log"
}
```

## B003 / BASELINE

```json
{
  "command_id": "B003",
  "argv": [
    "git",
    "--no-optional-locks",
    "status",
    "--porcelain=v1",
    "--untracked-files=all"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:38:20.176310+08:00",
  "end": "2026-10-19T09:38:20.242431+08:00",
  "exit_code": 0,
  "phase": "BASELINE",
  "test_ids": [],
  "stdout": "logs/B003.stdout.log",
  "stderr": "logs/B003.stderr.log"
}
```

## B004 / BASELINE

```json
{
  "command_id": "B004",
  "argv": [
    "git",
    "--no-optional-locks",
    "diff",
    "--",
    "rules/ttr_validator.py",
    "solver/base.py",
    "solver/problem.py",
    "solver/order_graph.py",
    "scheduler_comparison/scheduler_interface.py",
    "tests/ttr_acceptance/test_core.py"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:38:20.243431+08:00",
  "end": "2026-10-19T09:38:20.268917+08:00",
  "exit_code": 0,
  "phase": "BASELINE",
  "test_ids": [],
  "stdout": "logs/B004.stdout.log",
  "stderr": "logs/B004.stderr.log"
}
```

## B005 / BASELINE

```json
{
  "command_id": "B005",
  "argv": [
    "git",
    "--no-optional-locks",
    "diff",
    "--stat"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:38:20.269974+08:00",
  "end": "2026-10-19T09:38:20.476269+08:00",
  "exit_code": 0,
  "phase": "BASELINE",
  "test_ids": [],
  "stdout": "logs/B005.stdout.log",
  "stderr": "logs/B005.stderr.log"
}
```

## B006 / BASELINE

```json
{
  "command_id": "B006",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\reproduce_boundary.py"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:38:28.184277+08:00",
  "end": "2026-10-19T09:38:29.523943+08:00",
  "exit_code": 0,
  "phase": "BASELINE",
  "test_ids": [
    "P1-T01"
  ],
  "stdout": "logs/B006.stdout.log",
  "stderr": "logs/B006.stderr.log"
}
```

## B007 / BASELINE

```json
{
  "command_id": "B007",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "scripts/ttr_acceptance/run_tests.py",
    "--output",
    "docs/ttr_order_repair_20261019_0937/core_baseline"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:40:22.694345+08:00",
  "end": "2026-10-19T09:40:34.144125+08:00",
  "exit_code": 0,
  "phase": "BASELINE",
  "test_ids": [],
  "stdout": "logs/B007.stdout.log",
  "stderr": "logs/B007.stderr.log"
}
```

## B008 / BASELINE

```json
{
  "command_id": "B008",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/test_phase1.py",
    "phase1_before",
    "B008"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:40:32.845569+08:00",
  "end": "2026-10-19T09:40:37.757772+08:00",
  "exit_code": 1,
  "phase": "BASELINE",
  "test_ids": [],
  "stdout": "logs/B008.stdout.log",
  "stderr": "logs/B008.stderr.log"
}
```

## P101 / PHASE1

```json
{
  "command_id": "P101",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/test_phase1.py",
    "phase1",
    "P101"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:41:09.426877+08:00",
  "end": "2026-10-19T09:41:10.656682+08:00",
  "exit_code": 1,
  "phase": "PHASE1",
  "test_ids": [],
  "stdout": "logs/P101.stdout.log",
  "stderr": "logs/P101.stderr.log"
}
```

## P102 / PHASE1

```json
{
  "command_id": "P102",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/test_phase1.py",
    "phase1_pass",
    "P102"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:41:36.141129+08:00",
  "end": "2026-10-19T09:41:37.397122+08:00",
  "exit_code": 0,
  "phase": "PHASE1",
  "test_ids": [],
  "stdout": "logs/P102.stdout.log",
  "stderr": "logs/P102.stderr.log"
}
```

## P103 / PHASE1

```json
{
  "command_id": "P103",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "scripts/ttr_acceptance/run_tests.py",
    "--output",
    "docs/ttr_order_repair_20261019_0937/core_phase1"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:41:37.866890+08:00",
  "end": "2026-10-19T09:41:47.412621+08:00",
  "exit_code": 0,
  "phase": "PHASE1",
  "test_ids": [],
  "stdout": "logs/P103.stdout.log",
  "stderr": "logs/P103.stderr.log"
}
```

## P104 / PHASE1

```json
{
  "command_id": "P104",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/check_integrity.py",
    "phase1"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:42:17.650694+08:00",
  "end": "2026-10-19T09:42:19.264249+08:00",
  "exit_code": 0,
  "phase": "PHASE1",
  "test_ids": [],
  "stdout": "logs/P104.stdout.log",
  "stderr": "logs/P104.stderr.log"
}
```

## G101 / PHASE1

```json
{
  "command_id": "G101",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/gates.py",
    "1"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:42:38.916429+08:00",
  "end": "2026-10-19T09:42:39.017338+08:00",
  "exit_code": 0,
  "phase": "PHASE1",
  "test_ids": [],
  "stdout": "logs/G101.stdout.log",
  "stderr": "logs/G101.stderr.log"
}
```

## P201 / PHASE2

```json
{
  "command_id": "P201",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/test_phase2.py",
    "phase2",
    "P201"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:43:19.846036+08:00",
  "end": "2026-10-19T09:43:22.871147+08:00",
  "exit_code": 0,
  "phase": "PHASE2",
  "test_ids": [],
  "stdout": "logs/P201.stdout.log",
  "stderr": "logs/P201.stderr.log"
}
```

## G201 / PHASE2

```json
{
  "command_id": "G201",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/gates.py",
    "2"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:43:52.155988+08:00",
  "end": "2026-10-19T09:43:52.272936+08:00",
  "exit_code": 0,
  "phase": "PHASE2",
  "test_ids": [],
  "stdout": "logs/G201.stdout.log",
  "stderr": "logs/G201.stderr.log"
}
```

## P301 / PHASE3

```json
{
  "command_id": "P301",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/test_phase1.py",
    "phase3_p1",
    "P301"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:45:56.245433+08:00",
  "end": "2026-10-19T09:45:57.563991+08:00",
  "exit_code": 0,
  "phase": "PHASE3",
  "test_ids": [],
  "stdout": "logs/P301.stdout.log",
  "stderr": "logs/P301.stderr.log"
}
```

## P302 / PHASE3

```json
{
  "command_id": "P302",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/test_phase2.py",
    "phase3_p2",
    "P302"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:45:57.992116+08:00",
  "end": "2026-10-19T09:46:01.053468+08:00",
  "exit_code": 0,
  "phase": "PHASE3",
  "test_ids": [],
  "stdout": "logs/P302.stdout.log",
  "stderr": "logs/P302.stderr.log"
}
```

## P303 / PHASE3

```json
{
  "command_id": "P303",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "scripts/ttr_acceptance/run_tests.py",
    "--output",
    "docs/ttr_order_repair_20261019_0937/core_phase3"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:46:01.485327+08:00",
  "end": "2026-10-19T09:46:11.290383+08:00",
  "exit_code": 0,
  "phase": "PHASE3",
  "test_ids": [],
  "stdout": "logs/P303.stdout.log",
  "stderr": "logs/P303.stderr.log"
}
```

## RB01

```json
{
  "command_id": "RB01",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "docs/m0a_capacity_joint_prototype_20261017/test_prototype.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB01.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:28.552446+08:00",
  "end": "2026-10-19T09:46:29.185690+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "docs/m0a_capacity_joint_prototype_20261017/test_prototype.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB01.stdout.log",
  "stderr": "related_baseline\\RB01.stderr.log"
}
```

## RB02

```json
{
  "command_id": "RB02",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "docs/m0a_real_track_capacity_audit_20261016/test_capacity.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB02.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:29.191690+08:00",
  "end": "2026-10-19T09:46:29.403248+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "docs/m0a_real_track_capacity_audit_20261016/test_capacity.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB02.stdout.log",
  "stderr": "related_baseline\\RB02.stderr.log"
}
```

## RB03

```json
{
  "command_id": "RB03",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "docs/m0a_reference_model_audit_20261016/test_reference.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB03.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:29.412255+08:00",
  "end": "2026-10-19T09:46:31.991498+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "docs/m0a_reference_model_audit_20261016/test_reference.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB03.stdout.log",
  "stderr": "related_baseline\\RB03.stderr.log"
}
```

## RB04

```json
{
  "command_id": "RB04",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "docs/m0a_resource_robustness_20261016/test_robustness.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB04.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:32.000498+08:00",
  "end": "2026-10-19T09:46:33.202605+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "docs/m0a_resource_robustness_20261016/test_robustness.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB04.stdout.log",
  "stderr": "related_baseline\\RB04.stderr.log"
}
```

## RB05

```json
{
  "command_id": "RB05",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/exp2/tests/test_remediation.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB05.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:33.210107+08:00",
  "end": "2026-10-19T09:46:33.345786+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/exp2/tests/test_remediation.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB05.stdout.log",
  "stderr": "related_baseline\\RB05.stderr.log"
}
```

## RB06

```json
{
  "command_id": "RB06",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/exp3/tests/test_remediation.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB06.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:33.350786+08:00",
  "end": "2026-10-19T09:46:33.868325+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/exp3/tests/test_remediation.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB06.stdout.log",
  "stderr": "related_baseline\\RB06.stderr.log"
}
```

## RB07

```json
{
  "command_id": "RB07",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/exp4/tests/test_f2_inject_golden.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB07.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:33.874327+08:00",
  "end": "2026-10-19T09:46:34.372068+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/exp4/tests/test_f2_inject_golden.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB07.stdout.log",
  "stderr": "related_baseline\\RB07.stderr.log"
}
```

## RB08

```json
{
  "command_id": "RB08",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/exp4/tests/test_metric_engine_golden.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB08.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:34.377572+08:00",
  "end": "2026-10-19T09:46:34.523354+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/exp4/tests/test_metric_engine_golden.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB08.stdout.log",
  "stderr": "related_baseline\\RB08.stderr.log"
}
```

## RB09

```json
{
  "command_id": "RB09",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/exp5/tests/test_metric_golden.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB09.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:34.529355+08:00",
  "end": "2026-10-19T09:46:34.658393+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/exp5/tests/test_metric_golden.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB09.stdout.log",
  "stderr": "related_baseline\\RB09.stderr.log"
}
```

## RB10

```json
{
  "command_id": "RB10",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_data_isolation_v9.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB10.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:34.666897+08:00",
  "end": "2026-10-19T09:46:34.762176+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_data_isolation_v9.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB10.stdout.log",
  "stderr": "related_baseline\\RB10.stderr.log"
}
```

## RB11

```json
{
  "command_id": "RB11",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_metrics_v9.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB11.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:34.768683+08:00",
  "end": "2026-10-19T09:46:34.867285+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_metrics_v9.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB11.stdout.log",
  "stderr": "related_baseline\\RB11.stderr.log"
}
```

## RB12

```json
{
  "command_id": "RB12",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_planner_schema_v9.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB12.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:34.875290+08:00",
  "end": "2026-10-19T09:46:34.966815+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_planner_schema_v9.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB12.stdout.log",
  "stderr": "related_baseline\\RB12.stderr.log"
}
```

## RB13

```json
{
  "command_id": "RB13",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_scenario_type_v9.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB13.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:34.981834+08:00",
  "end": "2026-10-19T09:46:35.568665+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_scenario_type_v9.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB13.stdout.log",
  "stderr": "related_baseline\\RB13.stderr.log"
}
```

## RB14

```json
{
  "command_id": "RB14",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_split_v9.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB14.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:35.577665+08:00",
  "end": "2026-10-19T09:46:35.662687+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_split_v9.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB14.stdout.log",
  "stderr": "related_baseline\\RB14.stderr.log"
}
```

## RB15

```json
{
  "command_id": "RB15",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_adapter.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB15.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:35.670193+08:00",
  "end": "2026-10-19T09:46:35.757987+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_adapter.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB15.stdout.log",
  "stderr": "related_baseline\\RB15.stderr.log"
}
```

## RB16

```json
{
  "command_id": "RB16",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_cost_model.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB16.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:35.763491+08:00",
  "end": "2026-10-19T09:46:35.860140+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_cost_model.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB16.stdout.log",
  "stderr": "related_baseline\\RB16.stderr.log"
}
```

## RB17

```json
{
  "command_id": "RB17",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_data_isolation.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB17.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:35.868642+08:00",
  "end": "2026-10-19T09:46:35.959944+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_data_isolation.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB17.stdout.log",
  "stderr": "related_baseline\\RB17.stderr.log"
}
```

## RB18

```json
{
  "command_id": "RB18",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_gate_negative_paths.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB18.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:35.966943+08:00",
  "end": "2026-10-19T09:46:36.053969+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_gate_negative_paths.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB18.stdout.log",
  "stderr": "related_baseline\\RB18.stderr.log"
}
```

## RB19

```json
{
  "command_id": "RB19",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_input_contract.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB19.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:36.060973+08:00",
  "end": "2026-10-19T09:46:36.211249+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_input_contract.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB19.stdout.log",
  "stderr": "related_baseline\\RB19.stderr.log"
}
```

## RB20

```json
{
  "command_id": "RB20",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_l3_smoke.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB20.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:36.221759+08:00",
  "end": "2026-10-19T09:46:36.369547+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_l3_smoke.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB20.stdout.log",
  "stderr": "related_baseline\\RB20.stderr.log"
}
```

## RB21

```json
{
  "command_id": "RB21",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_manifest_integrity.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB21.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:36.376547+08:00",
  "end": "2026-10-19T09:46:36.491474+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_manifest_integrity.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB21.stdout.log",
  "stderr": "related_baseline\\RB21.stderr.log"
}
```

## RB22

```json
{
  "command_id": "RB22",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_metrics_exp3.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB22.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:36.497474+08:00",
  "end": "2026-10-19T09:46:36.600507+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_metrics_exp3.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB22.stdout.log",
  "stderr": "related_baseline\\RB22.stderr.log"
}
```

## RB23

```json
{
  "command_id": "RB23",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_result_schema.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB23.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:36.607008+08:00",
  "end": "2026-10-19T09:46:36.701788+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_result_schema.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB23.stdout.log",
  "stderr": "related_baseline\\RB23.stderr.log"
}
```

## RB24

```json
{
  "command_id": "RB24",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp4_closed_loop/tests/test_evaluation.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB24.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:36.707788+08:00",
  "end": "2026-10-19T09:46:36.805965+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp4_closed_loop/tests/test_evaluation.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB24.stdout.log",
  "stderr": "related_baseline\\RB24.stderr.log"
}
```

## RB25

```json
{
  "command_id": "RB25",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp4_closed_loop/tests/test_preflight.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB25.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:36.813469+08:00",
  "end": "2026-10-19T09:46:36.931494+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp4_closed_loop/tests/test_preflight.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB25.stdout.log",
  "stderr": "related_baseline\\RB25.stderr.log"
}
```

## RB26

```json
{
  "command_id": "RB26",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_contracts.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB26.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:36.942000+08:00",
  "end": "2026-10-19T09:46:37.085106+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_contracts.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB26.stdout.log",
  "stderr": "related_baseline\\RB26.stderr.log"
}
```

## RB27

```json
{
  "command_id": "RB27",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_p4_static_audit.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB27.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:37.093106+08:00",
  "end": "2026-10-19T09:46:37.288802+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_p4_static_audit.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB27.stdout.log",
  "stderr": "related_baseline\\RB27.stderr.log"
}
```

## RB28

```json
{
  "command_id": "RB28",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_process_worker.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB28.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:37.291304+08:00",
  "end": "2026-10-19T09:46:37.490169+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_process_worker.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB28.stdout.log",
  "stderr": "related_baseline\\RB28.stderr.log"
}
```

## RB29

```json
{
  "command_id": "RB29",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "tests/ttr_acceptance/test_core.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\RB29.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:37.497169+08:00",
  "end": "2026-10-19T09:46:48.827792+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_BASELINE",
  "test_ids": [
    "P3-T14",
    "tests/ttr_acceptance/test_core.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_baseline\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_baseline\\RB29.stdout.log",
  "stderr": "related_baseline\\RB29.stderr.log"
}
```

## RA01

```json
{
  "command_id": "RA01",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "docs/m0a_capacity_joint_prototype_20261017/test_prototype.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA01.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:48.844200+08:00",
  "end": "2026-10-19T09:46:49.322998+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "docs/m0a_capacity_joint_prototype_20261017/test_prototype.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA01.stdout.log",
  "stderr": "related_after\\RA01.stderr.log"
}
```

## RA02

```json
{
  "command_id": "RA02",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "docs/m0a_real_track_capacity_audit_20261016/test_capacity.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA02.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:49.325433+08:00",
  "end": "2026-10-19T09:46:49.536402+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "docs/m0a_real_track_capacity_audit_20261016/test_capacity.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA02.stdout.log",
  "stderr": "related_after\\RA02.stderr.log"
}
```

## RA03

```json
{
  "command_id": "RA03",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "docs/m0a_reference_model_audit_20261016/test_reference.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA03.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:49.539404+08:00",
  "end": "2026-10-19T09:46:52.084812+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "docs/m0a_reference_model_audit_20261016/test_reference.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA03.stdout.log",
  "stderr": "related_after\\RA03.stderr.log"
}
```

## RA04

```json
{
  "command_id": "RA04",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "docs/m0a_resource_robustness_20261016/test_robustness.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA04.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:52.087812+08:00",
  "end": "2026-10-19T09:46:53.285677+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "docs/m0a_resource_robustness_20261016/test_robustness.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA04.stdout.log",
  "stderr": "related_after\\RA04.stderr.log"
}
```

## RA05

```json
{
  "command_id": "RA05",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/exp2/tests/test_remediation.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA05.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:53.287677+08:00",
  "end": "2026-10-19T09:46:53.410797+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/exp2/tests/test_remediation.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA05.stdout.log",
  "stderr": "related_after\\RA05.stderr.log"
}
```

## RA06

```json
{
  "command_id": "RA06",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/exp3/tests/test_remediation.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA06.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:53.412797+08:00",
  "end": "2026-10-19T09:46:53.882349+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/exp3/tests/test_remediation.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA06.stdout.log",
  "stderr": "related_after\\RA06.stderr.log"
}
```

## RA07

```json
{
  "command_id": "RA07",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/exp4/tests/test_f2_inject_golden.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA07.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:53.884349+08:00",
  "end": "2026-10-19T09:46:54.399687+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/exp4/tests/test_f2_inject_golden.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA07.stdout.log",
  "stderr": "related_after\\RA07.stderr.log"
}
```

## RA08

```json
{
  "command_id": "RA08",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/exp4/tests/test_metric_engine_golden.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA08.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:54.403191+08:00",
  "end": "2026-10-19T09:46:54.526358+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/exp4/tests/test_metric_engine_golden.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA08.stdout.log",
  "stderr": "related_after\\RA08.stderr.log"
}
```

## RA09

```json
{
  "command_id": "RA09",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/exp5/tests/test_metric_golden.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA09.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:54.528358+08:00",
  "end": "2026-10-19T09:46:54.630887+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/exp5/tests/test_metric_golden.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA09.stdout.log",
  "stderr": "related_after\\RA09.stderr.log"
}
```

## RA10

```json
{
  "command_id": "RA10",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_data_isolation_v9.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA10.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:54.633889+08:00",
  "end": "2026-10-19T09:46:54.717911+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_data_isolation_v9.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA10.stdout.log",
  "stderr": "related_after\\RA10.stderr.log"
}
```

## RA11

```json
{
  "command_id": "RA11",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_metrics_v9.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA11.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:54.719911+08:00",
  "end": "2026-10-19T09:46:54.810355+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_metrics_v9.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA11.stdout.log",
  "stderr": "related_after\\RA11.stderr.log"
}
```

## RA12

```json
{
  "command_id": "RA12",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_planner_schema_v9.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA12.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:54.812357+08:00",
  "end": "2026-10-19T09:46:54.907769+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_planner_schema_v9.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA12.stdout.log",
  "stderr": "related_after\\RA12.stderr.log"
}
```

## RA13

```json
{
  "command_id": "RA13",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_scenario_type_v9.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA13.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:54.919009+08:00",
  "end": "2026-10-19T09:46:55.433609+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_scenario_type_v9.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA13.stdout.log",
  "stderr": "related_after\\RA13.stderr.log"
}
```

## RA14

```json
{
  "command_id": "RA14",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_split_v9.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA14.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:55.435609+08:00",
  "end": "2026-10-19T09:46:55.524876+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp2_solver_recommendation/tests/test_split_v9.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA14.stdout.log",
  "stderr": "related_after\\RA14.stderr.log"
}
```

## RA15

```json
{
  "command_id": "RA15",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_adapter.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA15.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:55.527375+08:00",
  "end": "2026-10-19T09:46:55.651464+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_adapter.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA15.stdout.log",
  "stderr": "related_after\\RA15.stderr.log"
}
```

## RA16

```json
{
  "command_id": "RA16",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_cost_model.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA16.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:55.653464+08:00",
  "end": "2026-10-19T09:46:55.741286+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_cost_model.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA16.stdout.log",
  "stderr": "related_after\\RA16.stderr.log"
}
```

## RA17

```json
{
  "command_id": "RA17",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_data_isolation.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA17.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:55.743286+08:00",
  "end": "2026-10-19T09:46:55.831444+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_data_isolation.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA17.stdout.log",
  "stderr": "related_after\\RA17.stderr.log"
}
```

## RA18

```json
{
  "command_id": "RA18",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_gate_negative_paths.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA18.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:55.833444+08:00",
  "end": "2026-10-19T09:46:55.919701+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_gate_negative_paths.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA18.stdout.log",
  "stderr": "related_after\\RA18.stderr.log"
}
```

## RA19

```json
{
  "command_id": "RA19",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_input_contract.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA19.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:55.922701+08:00",
  "end": "2026-10-19T09:46:56.032259+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_input_contract.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA19.stdout.log",
  "stderr": "related_after\\RA19.stderr.log"
}
```

## RA20

```json
{
  "command_id": "RA20",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_l3_smoke.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA20.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:56.034261+08:00",
  "end": "2026-10-19T09:46:56.121015+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_l3_smoke.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA20.stdout.log",
  "stderr": "related_after\\RA20.stderr.log"
}
```

## RA21

```json
{
  "command_id": "RA21",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_manifest_integrity.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA21.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:56.123015+08:00",
  "end": "2026-10-19T09:46:56.223425+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_manifest_integrity.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA21.stdout.log",
  "stderr": "related_after\\RA21.stderr.log"
}
```

## RA22

```json
{
  "command_id": "RA22",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_metrics_exp3.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA22.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:56.225425+08:00",
  "end": "2026-10-19T09:46:56.320780+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_metrics_exp3.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA22.stdout.log",
  "stderr": "related_after\\RA22.stderr.log"
}
```

## RA23

```json
{
  "command_id": "RA23",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_result_schema.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA23.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:56.323782+08:00",
  "end": "2026-10-19T09:46:56.420654+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp3_multisolver_v2/tests/test_result_schema.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA23.stdout.log",
  "stderr": "related_after\\RA23.stderr.log"
}
```

## RA24

```json
{
  "command_id": "RA24",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp4_closed_loop/tests/test_evaluation.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA24.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:56.423654+08:00",
  "end": "2026-10-19T09:46:56.523603+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp4_closed_loop/tests/test_evaluation.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA24.stdout.log",
  "stderr": "related_after\\RA24.stderr.log"
}
```

## RA25

```json
{
  "command_id": "RA25",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/exp4_closed_loop/tests/test_preflight.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA25.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:56.526605+08:00",
  "end": "2026-10-19T09:46:56.625436+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/exp4_closed_loop/tests/test_preflight.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA25.stdout.log",
  "stderr": "related_after\\RA25.stderr.log"
}
```

## RA26

```json
{
  "command_id": "RA26",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_contracts.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA26.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:56.638044+08:00",
  "end": "2026-10-19T09:46:56.747294+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_contracts.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA26.stdout.log",
  "stderr": "related_after\\RA26.stderr.log"
}
```

## RA27

```json
{
  "command_id": "RA27",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_p4_static_audit.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA27.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:56.757296+08:00",
  "end": "2026-10-19T09:46:56.889501+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_p4_static_audit.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA27.stdout.log",
  "stderr": "related_after\\RA27.stderr.log"
}
```

## RA28

```json
{
  "command_id": "RA28",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_process_worker.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA28.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:56.891505+08:00",
  "end": "2026-10-19T09:46:57.032908+08:00",
  "exit_code": 1,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_process_worker.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA28.stdout.log",
  "stderr": "related_after\\RA28.stderr.log"
}
```

## RA29

```json
{
  "command_id": "RA29",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "tests/ttr_acceptance/test_core.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\RA29.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
  "start": "2026-10-19T09:46:57.035910+08:00",
  "end": "2026-10-19T09:47:06.617022+08:00",
  "exit_code": 0,
  "phase": "PHASE3_EXISTING_AFTER",
  "test_ids": [
    "P3-T14",
    "tests/ttr_acceptance/test_core.py"
  ],
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "PYTHONPATH": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "TEMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "TMP": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\temp",
    "MPLCONFIGDIR": "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_after\\matplotlib",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "stdout": "related_after\\RA29.stdout.log",
  "stderr": "related_after\\RA29.stderr.log"
}
```

## P304 / PHASE3

```json
{
  "command_id": "P304",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/run_related.py"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:46:24.752692+08:00",
  "end": "2026-10-19T09:47:06.634617+08:00",
  "exit_code": 0,
  "phase": "PHASE3",
  "test_ids": [],
  "stdout": "logs/P304.stdout.log",
  "stderr": "logs/P304.stderr.log"
}
```

## P305 / PHASE3

```json
{
  "command_id": "P305",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/test_phase3.py",
    "phase3",
    "P305"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:48:09.857563+08:00",
  "end": "2026-10-19T09:48:14.115888+08:00",
  "exit_code": 0,
  "phase": "PHASE3",
  "test_ids": [],
  "stdout": "logs/P305.stdout.log",
  "stderr": "logs/P305.stderr.log"
}
```

## RS01 / PHASE3_SUPPLEMENT

```json
{
  "command_id": "RS01",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_p4_static_audit.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\static_baseline.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:49:44.296961+08:00",
  "end": "2026-10-19T09:49:44.423971+08:00",
  "exit_code": 0,
  "phase": "PHASE3_SUPPLEMENT",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_p4_static_audit.py"
  ],
  "stdout": "logs/RS01.stdout.log",
  "stderr": "logs/RS01.stderr.log"
}
```

## RS02 / PHASE3_SUPPLEMENT

```json
{
  "command_id": "RS02",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\related_module_runner.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\isolated_project\\railway_dispatch",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_p4_static_audit.py",
    "D:\\my-project\\railway_dispatch\\docs\\ttr_order_repair_20261019_0937\\static_after.json"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:49:44.433484+08:00",
  "end": "2026-10-19T09:49:44.564582+08:00",
  "exit_code": 0,
  "phase": "PHASE3_SUPPLEMENT",
  "test_ids": [
    "P3-T14",
    "experiments/tii_experiments/portfolio_expansion_v2/tests/test_p4_static_audit.py"
  ],
  "stdout": "logs/RS02.stdout.log",
  "stderr": "logs/RS02.stderr.log"
}
```

## P306 / PHASE3

```json
{
  "command_id": "P306",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/supplement_related.py"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:49:44.228103+08:00",
  "end": "2026-10-19T09:49:44.587875+08:00",
  "exit_code": 0,
  "phase": "PHASE3",
  "test_ids": [],
  "stdout": "logs/P306.stdout.log",
  "stderr": "logs/P306.stderr.log"
}
```

## F001 / FINAL_INTEGRITY

```json
{
  "command_id": "F001",
  "argv": [
    "git",
    "--no-optional-locks",
    "branch",
    "--show-current"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:51:01.986906+08:00",
  "end": "2026-10-19T09:51:02.009415+08:00",
  "exit_code": 0,
  "phase": "FINAL_INTEGRITY",
  "test_ids": [],
  "stdout": "logs/F001.stdout.log",
  "stderr": "logs/F001.stderr.log"
}
```

## F002 / FINAL_INTEGRITY

```json
{
  "command_id": "F002",
  "argv": [
    "git",
    "--no-optional-locks",
    "rev-parse",
    "HEAD"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:51:02.011421+08:00",
  "end": "2026-10-19T09:51:02.034925+08:00",
  "exit_code": 0,
  "phase": "FINAL_INTEGRITY",
  "test_ids": [],
  "stdout": "logs/F002.stdout.log",
  "stderr": "logs/F002.stderr.log"
}
```

## F003 / FINAL_INTEGRITY

```json
{
  "command_id": "F003",
  "argv": [
    "git",
    "--no-optional-locks",
    "status",
    "--porcelain=v1",
    "--untracked-files=all"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:51:02.035925+08:00",
  "end": "2026-10-19T09:51:02.138066+08:00",
  "exit_code": 0,
  "phase": "FINAL_INTEGRITY",
  "test_ids": [],
  "stdout": "logs/F003.stdout.log",
  "stderr": "logs/F003.stderr.log"
}
```

## F004 / FINAL_INTEGRITY

```json
{
  "command_id": "F004",
  "argv": [
    "git",
    "--no-optional-locks",
    "diff",
    "--stat"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:51:02.139067+08:00",
  "end": "2026-10-19T09:51:02.351649+08:00",
  "exit_code": 0,
  "phase": "FINAL_INTEGRITY",
  "test_ids": [],
  "stdout": "logs/F004.stdout.log",
  "stderr": "logs/F004.stderr.log"
}
```

## F000 / FINAL

```json
{
  "command_id": "F000",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/finalize.py"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:50:59.317145+08:00",
  "end": "2026-10-19T09:51:02.382157+08:00",
  "exit_code": 1,
  "phase": "FINAL",
  "test_ids": [],
  "stdout": "logs/F000.stdout.log",
  "stderr": "logs/F000.stderr.log"
}
```

## F101 / FINAL_INTEGRITY

```json
{
  "command_id": "F101",
  "argv": [
    "git",
    "--no-optional-locks",
    "branch",
    "--show-current"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:51:50.651824+08:00",
  "end": "2026-10-19T09:51:50.674330+08:00",
  "exit_code": 0,
  "phase": "FINAL_INTEGRITY",
  "test_ids": [],
  "stdout": "logs/F101.stdout.log",
  "stderr": "logs/F101.stderr.log"
}
```

## F102 / FINAL_INTEGRITY

```json
{
  "command_id": "F102",
  "argv": [
    "git",
    "--no-optional-locks",
    "rev-parse",
    "HEAD"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:51:50.674832+08:00",
  "end": "2026-10-19T09:51:50.696340+08:00",
  "exit_code": 0,
  "phase": "FINAL_INTEGRITY",
  "test_ids": [],
  "stdout": "logs/F102.stdout.log",
  "stderr": "logs/F102.stderr.log"
}
```

## F103 / FINAL_INTEGRITY

```json
{
  "command_id": "F103",
  "argv": [
    "git",
    "--no-optional-locks",
    "status",
    "--porcelain=v1",
    "--untracked-files=all"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:51:50.697340+08:00",
  "end": "2026-10-19T09:51:50.795911+08:00",
  "exit_code": 0,
  "phase": "FINAL_INTEGRITY",
  "test_ids": [],
  "stdout": "logs/F103.stdout.log",
  "stderr": "logs/F103.stderr.log"
}
```

## F104 / FINAL_INTEGRITY

```json
{
  "command_id": "F104",
  "argv": [
    "git",
    "--no-optional-locks",
    "diff",
    "--stat"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:51:50.797413+08:00",
  "end": "2026-10-19T09:51:51.004699+08:00",
  "exit_code": 0,
  "phase": "FINAL_INTEGRITY",
  "test_ids": [],
  "stdout": "logs/F104.stdout.log",
  "stderr": "logs/F104.stderr.log"
}
```

## F100 / FINAL

```json
{
  "command_id": "F100",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/finalize.py",
    "1"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:51:48.046201+08:00",
  "end": "2026-10-19T09:51:51.040206+08:00",
  "exit_code": 0,
  "phase": "FINAL",
  "test_ids": [],
  "stdout": "logs/F100.stdout.log",
  "stderr": "logs/F100.stderr.log"
}
```

## F200 / DELIVERY

```json
{
  "command_id": "F200",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/validate_delivery.py"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:52:40.542035+08:00",
  "end": "2026-10-19T09:52:43.060223+08:00",
  "exit_code": 0,
  "phase": "DELIVERY",
  "test_ids": [],
  "stdout": "logs/F200.stdout.log",
  "stderr": "logs/F200.stderr.log"
}
```

## F201 / DELIVERY

```json
{
  "command_id": "F201",
  "argv": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "docs/ttr_order_repair_20261019_0937/validate_delivery.py"
  ],
  "cwd": "D:\\my-project\\railway_dispatch",
  "environment": {
    "PYTHONIOENCODING": "utf-8",
    "PYTHONDONTWRITEBYTECODE": "1",
    "GIT_OPTIONAL_LOCKS": "0"
  },
  "start": "2026-10-19T09:52:59.038088+08:00",
  "end": "2026-10-19T09:53:01.431956+08:00",
  "exit_code": 0,
  "phase": "DELIVERY",
  "test_ids": [],
  "stdout": "logs/F201.stdout.log",
  "stderr": "logs/F201.stderr.log"
}
```
