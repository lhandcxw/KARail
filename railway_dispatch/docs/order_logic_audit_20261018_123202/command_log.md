# 执行命令记录

## BOOT-00
working_directory: D:/my-project
interpreter_or_executable: PowerShell (exec_command)
command: Get-Content AGENTS.md -Raw; Get-Content code-review-promax/SKILL.md -TotalCount 165; Get-Content planning-with-files/SKILL.md -TotalCount 108
timestamp_start: NOT_CAPTURED_BEFORE_AUDIT_DIRECTORY_CREATED
timestamp_end: NOT_CAPTURED_BEFORE_AUDIT_DIRECTORY_CREATED
exit_code: 0
stdout_log: tool output chunk 9305a9 (available in chat; exact text not duplicated)
stderr_log: none observed
files_created: []
production_files_changed: false (read commands only; no prior byte baseline)
notes: prior attachment-reading command belongs to the previous clarification turn.

## BOOT-01
timestamp_start: 2026-10-18T12:32:02.039184+08:00
timestamp_end: 2026-10-18T12:32:04.521583+08:00
working_directory: D:/my-project
interpreter_or_executable: E:\Anaconda3\envs\lh\python.exe
command: bootstrap Python stdin: Git capture, new audit directory, baseline hash inventory and planning files
exit_code: 0
stdout_log: tool output contains audit path/count
stderr_log: none observed
files_created: initial files in this audit directory
production_files_changed: false (bootstrap reads existing files; initial identity established here)
notes: each Git subcommand exact argv/time/stdout/stderr is in bootstrap_git.json.

## C001 (guard rejected before subprocess)
command: audit_runner.py C001 D:/my-project -- rg --files railway_dispatch -g AGENTS.md -g *solver*.py -g *scheduler*.py -g *validator*.py -g *FAIRNESS* -g problem.py -g order_graph.py -g test*.py -g contract.py -g base.py
timestamp_start: 2026-10-18T12:32:45.623680+08:00
timestamp_end: NOT_CAPTURED_ON_PRECHECK_REJECTION
working_directory: D:/my-project
interpreter_or_executable: E:/Anaconda3/envs/lh/python.exe
exit_code: 1
stdout_log: tool chunk 49f587; STOP: production identity changed; no further tests run
stderr_log: none observed
files_created: STOP_PRODUCTION_CHANGED.json
production_files_changed: false (subsequently rechecked against all protected hashes)
notes: helper enumerated workspace instead of railway_dispatch; raw rejection retained, explanation in safety_guard_diagnosis.json; audit helper corrected only.

## C002
```json
{
  "command_id": "C002",
  "timestamp_start": "2026-10-18T12:33:21.429464+08:00",
  "timestamp_end": "2026-10-18T12:33:29.047206+08:00",
  "working_directory": "D:\\my-project",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/diagnose_guard.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C002.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C002.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C002.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C002.stdout.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\safety_guard_diagnosis.json"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C004
```json
{
  "command_id": "C004",
  "timestamp_start": "2026-10-18T12:33:42.845796+08:00",
  "timestamp_end": "2026-10-18T12:33:47.969573+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/inspect_sources.py",
    "docs/ttr_acceptance_20261013/FAIRNESS_AND_BUDGET.md",
    "docs/ttr_acceptance_20261013/FAIRNESS_PROFILE_MATRIX.csv",
    "docs/ttr_acceptance_20261013/REPORT.md",
    "solver/order_graph.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C004.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C004.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C003.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C003.stdout.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C004.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C004.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C003
```json
{
  "command_id": "C003",
  "timestamp_start": "2026-10-18T12:33:42.832248+08:00",
  "timestamp_end": "2026-10-18T12:33:48.086073+08:00",
  "working_directory": "D:\\my-project",
  "interpreter_or_executable": "C:\\Users\\luhang\\AppData\\Local\\OpenAI\\Codex\\bin\\ce4759538b7f2f1a\\rg.EXE",
  "command": [
    "rg",
    "--files",
    "railway_dispatch",
    "-g",
    "AGENTS.md",
    "-g",
    "*solver*.py",
    "-g",
    "*scheduler*.py",
    "-g",
    "*validator*.py",
    "-g",
    "*FAIRNESS*",
    "-g",
    "problem.py",
    "-g",
    "order_graph.py",
    "-g",
    "test*.py",
    "-g",
    "contract.py",
    "-g",
    "base.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C003.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C003.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C003.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C003.stdout.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C004.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C004.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C005
```json
{
  "command_id": "C005",
  "timestamp_start": "2026-10-18T12:34:07.856688+08:00",
  "timestamp_end": "2026-10-18T12:34:25.901371+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/inspect_sources.py",
    "solver/problem.py",
    "rules/ttr_validator.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C005.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C005.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C005.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C005.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C006
```json
{
  "command_id": "C006",
  "timestamp_start": "2026-10-18T12:34:07.868028+08:00",
  "timestamp_end": "2026-10-18T12:34:25.901371+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch",
  "interpreter_or_executable": "C:\\Users\\luhang\\AppData\\Local\\OpenAI\\Codex\\bin\\ce4759538b7f2f1a\\rg.EXE",
  "command": [
    "rg",
    "-n",
    "try_reorder|resource_orders|order_graph|P_FIXED|P_ORDER|station_overtake_permissions|^class |^    def |optimality|search_space_group|status",
    "solver",
    "railway_agent/hierarchical_scheduler.py",
    "scheduler_comparison/scheduler_interface.py",
    "tests",
    "scripts/ttr_acceptance",
    "-g",
    "*.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C006.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C006.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C005.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C005.stdout.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C006.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C006.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C007
```json
{
  "command_id": "C007",
  "timestamp_start": "2026-10-18T12:34:42.785802+08:00",
  "timestamp_end": "2026-10-18T12:34:51.924613+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/inspect_sources.py",
    "solver/base.py@326:424",
    "solver/base.py@708:840",
    "rules/ttr_validator.py@48:145"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C007.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C007.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C007.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C007.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C008
```json
{
  "command_id": "C008",
  "timestamp_start": "2026-10-18T12:35:54.008896+08:00",
  "timestamp_end": "2026-10-18T12:35:58.872510+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/inspect_sources.py",
    "tests/ttr_acceptance/test_core.py",
    "tests/ttr_acceptance/fixtures.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C008.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C008.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C008.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C008.stdout.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C009.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C009.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C009
```json
{
  "command_id": "C009",
  "timestamp_start": "2026-10-18T12:35:54.005896+08:00",
  "timestamp_end": "2026-10-18T12:35:58.932042+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch",
  "interpreter_or_executable": "C:\\Users\\luhang\\AppData\\Local\\OpenAI\\Codex\\bin\\ce4759538b7f2f1a\\rg.EXE",
  "command": [
    "rg",
    "-l",
    "try_reorder|resource_orders|order_graph|P_FIXED|P_ORDER|station_overtake_permissions",
    "tests",
    "docs",
    "experiments",
    "-g",
    "*test*.py",
    "-g",
    "!docs/order_logic_audit_20261018_123202/**"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C009.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C009.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C009.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C009.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C010
```json
{
  "command_id": "C010",
  "timestamp_start": "2026-10-18T12:36:20.566029+08:00",
  "timestamp_end": "2026-10-18T12:36:37.854235+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/run_existing_tests.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C010.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C010.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\existing_test_results.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C010.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C010.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C011
```json
{
  "command_id": "C011",
  "timestamp_start": "2026-10-18T12:36:43.625615+08:00",
  "timestamp_end": "2026-10-18T12:36:48.382310+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/inspect_sources.py",
    "solver/fcfs_scheduler.py",
    "solver/mip_scheduler.py@60:305",
    "solver/max_delay_first_scheduler.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C011.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C011.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C011.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C011.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C012
```json
{
  "command_id": "C012",
  "timestamp_start": "2026-10-18T12:37:00.183428+08:00",
  "timestamp_end": "2026-10-18T12:37:04.915384+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/inspect_sources.py",
    "solver/ga_scheduler.py@98:181",
    "solver/ga_scheduler.py@218:375",
    "solver/pso_scheduler.py@97:187",
    "solver/pso_scheduler.py@188:340"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C012.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C012.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C012.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C012.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C013
```json
{
  "command_id": "C013",
  "timestamp_start": "2026-10-18T12:37:17.435857+08:00",
  "timestamp_end": "2026-10-18T12:37:22.209716+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/inspect_sources.py",
    "solver/ils_scheduler.py@125:335",
    "solver/alns_scheduler.py@152:263",
    "solver/alns_scheduler.py@275:337",
    "solver/alns_scheduler.py@436:490"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C013.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C013.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C013.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C013.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C014
```json
{
  "command_id": "C014",
  "timestamp_start": "2026-10-18T12:37:32.983760+08:00",
  "timestamp_end": "2026-10-18T12:37:37.730630+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch",
  "interpreter_or_executable": "C:\\Users\\luhang\\AppData\\Local\\OpenAI\\Codex\\bin\\ce4759538b7f2f1a\\rg.EXE",
  "command": [
    "rg",
    "-n",
    "^class |^    def |constraint_profile|P_FIXED|P_ORDER|resource_orders|validate_ttr|optimality|_registry|register\\(",
    "scheduler_comparison/scheduler_interface.py",
    "railway_agent/hierarchical_scheduler.py",
    "solver/base.py",
    "solver/mip_scheduler.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C014.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C014.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C014.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C014.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C015
```json
{
  "command_id": "C015",
  "timestamp_start": "2026-10-18T12:37:46.747855+08:00",
  "timestamp_end": "2026-10-18T12:37:51.492190+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/inspect_sources.py",
    "scheduler_comparison/scheduler_interface.py@94:274",
    "railway_agent/hierarchical_scheduler.py@61:188",
    "solver/mip_scheduler.py@1:59"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C015.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C015.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C015.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C015.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C016
```json
{
  "command_id": "C016",
  "timestamp_start": "2026-10-18T12:40:52.074391+08:00",
  "timestamp_end": "2026-10-18T12:40:58.008399+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/probe_order.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C016.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C016.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C016.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C016.stdout.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\probe_order_results.json"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C017
```json
{
  "command_id": "C017",
  "timestamp_start": "2026-10-18T12:42:18.226106+08:00",
  "timestamp_end": "2026-10-18T12:42:23.104862+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/inspect_sources.py",
    "solver/base.py@38:143",
    "scheduler_comparison/scheduler_interface.py@274:285",
    "scheduler_comparison/scheduler_interface.py@581:630",
    "scheduler_comparison/scheduler_interface.py@813:860",
    "solver/contract.py@1:74"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C017.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C017.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C017.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C017.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C018
```json
{
  "command_id": "C018",
  "timestamp_start": "2026-10-18T12:44:30.296876+08:00",
  "timestamp_end": "2026-10-18T12:44:35.299043+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/run_order_audit.py"
  ],
  "exit_code": 1,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C018.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C018.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C018.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C018.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C019
```json
{
  "command_id": "C019",
  "timestamp_start": "2026-10-18T12:45:01.745621+08:00",
  "timestamp_end": "2026-10-18T12:45:12.646980+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/run_order_audit.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C019.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C019.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C019.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C019.stdout.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T01_alns_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T01_alns_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T01_fcfs_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T01_ga_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T01_ga_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T01_hierarchical_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T01_ils_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T01_ils_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T01_max-delay-first_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T01_max-delay-first_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T01_mip_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T01_pso_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T01_pso_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T02_alns_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T02_alns_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T02_fcfs_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T02_ga_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T02_ga_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T02_hierarchical_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T02_ils_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T02_ils_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T02_max-delay-first_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T02_max-delay-first_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T02_mip_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T02_pso_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T02_pso_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_boundary_alns_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_boundary_alns_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_boundary_fcfs_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_boundary_ga_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_boundary_ga_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_boundary_hierarchical_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_boundary_ils_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_boundary_ils_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_boundary_max-delay-first_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_boundary_max-delay-first_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_boundary_mip_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_boundary_pso_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_boundary_pso_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_operator_alns.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_operator_ga.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_operator_ils.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_operator_max-delay-first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_operator_pso.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T05_alns.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T05_fcfs.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T05_ga.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T05_hierarchical.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T05_ils.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T05_max-delay-first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T05_mip.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T05_pso.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_cancel_alns.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_cancel_ga.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_cancel_ils.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_cancel_max-delay-first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_cancel_pso.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_operator_alns.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_operator_ga.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_operator_ils.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_operator_max-delay-first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_operator_pso.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_public_alns_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_public_alns_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_public_fcfs_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_public_ga_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_public_ga_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_public_hierarchical_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_public_ils_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_public_ils_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_public_max-delay-first_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_public_max-delay-first_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_public_mip_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_public_pso_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T06_public_pso_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T07_alns_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T07_alns_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T07_fcfs_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T07_ga_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T07_ga_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T07_hierarchical_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T07_ils_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T07_ils_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T07_max-delay-first_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T07_max-delay-first_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T07_mip_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T07_pso_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T07_pso_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T08_hierarchical_baseline.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T08_hierarchical_internal_window.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T09_alns_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T09_alns_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T09_fcfs_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T09_ga_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T09_ga_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T09_hierarchical_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T09_ils_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T09_ils_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T09_max-delay-first_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T09_max-delay-first_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T09_mip_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T09_pso_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T09_pso_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T10_alns_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T10_alns_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T10_fcfs_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T10_ga_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T10_ga_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T10_hierarchical_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T10_ils_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T10_ils_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T10_max-delay-first_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T10_max-delay-first_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T10_mip_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T10_pso_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T10_pso_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T11_alns_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T11_alns_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T11_fcfs_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T11_ga_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T11_ga_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T11_hierarchical_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T11_ils_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T11_ils_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T11_max-delay-first_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T11_max-delay-first_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T11_mip_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T11_pso_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T11_pso_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_alns_P_FIXED_11_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_alns_P_FIXED_11_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_alns_P_FIXED_23_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_alns_P_FIXED_23_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_alns_P_ORDER_11_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_alns_P_ORDER_11_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_alns_P_ORDER_23_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_alns_P_ORDER_23_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_fcfs_P_FIXED_11_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_fcfs_P_FIXED_11_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_fcfs_P_FIXED_23_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_fcfs_P_FIXED_23_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ga_P_FIXED_11_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ga_P_FIXED_11_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ga_P_FIXED_23_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ga_P_FIXED_23_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ga_P_ORDER_11_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ga_P_ORDER_11_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ga_P_ORDER_23_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ga_P_ORDER_23_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_hierarchical_P_FIXED_11_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_hierarchical_P_FIXED_11_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_hierarchical_P_FIXED_23_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_hierarchical_P_FIXED_23_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ils_P_FIXED_11_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ils_P_FIXED_11_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ils_P_FIXED_23_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ils_P_FIXED_23_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ils_P_ORDER_11_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ils_P_ORDER_11_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ils_P_ORDER_23_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_ils_P_ORDER_23_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_max-delay-first_P_FIXED_11_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_max-delay-first_P_FIXED_11_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_max-delay-first_P_FIXED_23_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_max-delay-first_P_FIXED_23_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_max-delay-first_P_ORDER_11_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_max-delay-first_P_ORDER_11_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_max-delay-first_P_ORDER_23_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_max-delay-first_P_ORDER_23_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_mip_P_FIXED_11_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_mip_P_FIXED_11_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_mip_P_FIXED_23_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_mip_P_FIXED_23_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_pso_P_FIXED_11_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_pso_P_FIXED_11_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_pso_P_FIXED_23_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_pso_P_FIXED_23_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_pso_P_ORDER_11_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_pso_P_ORDER_11_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_pso_P_ORDER_23_first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_pso_P_ORDER_23_repeat.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_summary_alns_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_summary_alns_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_summary_fcfs_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_summary_ga_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_summary_ga_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_summary_hierarchical_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_summary_ils_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_summary_ils_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_summary_max-delay-first_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_summary_max-delay-first_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_summary_mip_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_summary_pso_P_FIXED.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_summary_pso_P_ORDER.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\registry.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_results.json"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C020
```json
{
  "command_id": "C020",
  "timestamp_start": "2026-10-18T12:47:34.772009+08:00",
  "timestamp_end": "2026-10-18T12:47:41.299575+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/supplement_order_audit.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C020.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C020.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C020.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C020.stdout.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\DECODER_mapping_ga.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\DECODER_mapping_pso.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\DECODER_native_ga.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\DECODER_native_pso.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_nonshared_native_alns.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_nonshared_native_ga.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_nonshared_native_ils.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_nonshared_native_max-delay-first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_nonshared_native_pso.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_nonshared_operator_alns.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_nonshared_operator_ga.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_nonshared_operator_ils.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_nonshared_operator_max-delay-first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_nonshared_operator_pso.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_public_boundary_alns.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_public_boundary_ga.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_public_boundary_ils.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_public_boundary_max-delay-first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T04_public_boundary_pso.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_alns_False.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_alns_True.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_fcfs_False.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_fcfs_True.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_ga_False.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_ga_True.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_hierarchical_False.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_hierarchical_True.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_ils_False.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_ils_True.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_max-delay-first_False.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_max-delay-first_True.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_mip_False.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_mip_True.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_pso_False.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_pso_True.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_summary_alns.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_summary_fcfs.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_summary_ga.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_summary_hierarchical.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_summary_ils.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_summary_max-delay-first.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_summary_mip.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\T12_tie_summary_pso.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\VALIDATOR_boolean_time.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\VALIDATOR_dwell_lower_bound.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\VALIDATOR_event_missing.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\VALIDATOR_independence.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\test_evidence\\VALIDATOR_running_lower_bound.json"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C021
```json
{
  "command_id": "C021",
  "timestamp_start": "2026-10-18T12:49:48.988335+08:00",
  "timestamp_end": "2026-10-18T12:49:53.942932+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/catalog_code.py"
  ],
  "exit_code": 1,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C021.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C021.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C021.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C021.stdout.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\source_function_catalog.json"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C022
```json
{
  "command_id": "C022",
  "timestamp_start": "2026-10-18T12:51:14.802438+08:00",
  "timestamp_end": "2026-10-18T12:51:19.988834+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/catalog_code.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C022.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C022.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\CODE_PATH_AUDIT.csv",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\TASK_SPECIFICATION.md",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\environment.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C022.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C022.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C023
```json
{
  "command_id": "C023",
  "timestamp_start": "2026-10-18T12:52:59.451912+08:00",
  "timestamp_end": "2026-10-18T12:53:05.108715+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/reproduce_boundary.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C023.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C023.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\additional_diagnostics.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C023.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C023.stdout.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C024.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C024.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C024
```json
{
  "command_id": "C024",
  "timestamp_start": "2026-10-18T12:52:59.475650+08:00",
  "timestamp_end": "2026-10-18T12:53:05.170060+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/additional_diagnostics.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C024.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C024.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\additional_diagnostics.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C023.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C023.stdout.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C024.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C024.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C025
```json
{
  "command_id": "C025",
  "timestamp_start": "2026-10-18T12:55:29.205982+08:00",
  "timestamp_end": "2026-10-18T12:55:35.256640+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/demonstrate_coverage_gap.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C025.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C025.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\existing_coverage_gap.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C025.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C025.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## C026
```json
{
  "command_id": "C026",
  "timestamp_start": "2026-10-18T12:57:57.956237+08:00",
  "timestamp_end": "2026-10-18T12:58:03.053249+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/build_deliverables.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C026.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C026.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\EXECUTIVE_SUMMARY.md",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\PROJECT_RULES_SNAPSHOT.md",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\SOLVER_CAPABILITY_MATRIX.csv",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C026.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C026.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```

## FINAL-GIT-1
```json
{
  "command_id": "FINAL-GIT-1",
  "timestamp_start": "2026-10-18T13:02:43.754023+08:00",
  "timestamp_end": "2026-10-18T13:02:43.781547+08:00",
  "working_directory": "D:\\my-project",
  "interpreter_or_executable": "git",
  "command": [
    "git",
    "--no-optional-locks",
    "branch",
    "--show-current"
  ],
  "exit_code": 0,
  "files_created": [],
  "production_files_changed": false
}
```
stdout_log: final_git.json, corresponding command stdout field
stderr_log: final_git.json, corresponding stderr field

## FINAL-GIT-2
```json
{
  "command_id": "FINAL-GIT-2",
  "timestamp_start": "2026-10-18T13:02:43.781547+08:00",
  "timestamp_end": "2026-10-18T13:02:43.809644+08:00",
  "working_directory": "D:\\my-project",
  "interpreter_or_executable": "git",
  "command": [
    "git",
    "--no-optional-locks",
    "rev-parse",
    "HEAD"
  ],
  "exit_code": 0,
  "files_created": [],
  "production_files_changed": false
}
```
stdout_log: final_git.json, corresponding command stdout field
stderr_log: final_git.json, corresponding stderr field

## FINAL-GIT-3
```json
{
  "command_id": "FINAL-GIT-3",
  "timestamp_start": "2026-10-18T13:02:43.809644+08:00",
  "timestamp_end": "2026-10-18T13:02:43.896559+08:00",
  "working_directory": "D:\\my-project",
  "interpreter_or_executable": "git",
  "command": [
    "git",
    "--no-optional-locks",
    "status",
    "--short",
    "--untracked-files=all"
  ],
  "exit_code": 0,
  "files_created": [],
  "production_files_changed": false
}
```
stdout_log: final_git.json, corresponding command stdout field
stderr_log: final_git.json, corresponding stderr field

## FINAL-GIT-4
```json
{
  "command_id": "FINAL-GIT-4",
  "timestamp_start": "2026-10-18T13:02:43.896559+08:00",
  "timestamp_end": "2026-10-18T13:02:43.992801+08:00",
  "working_directory": "D:\\my-project",
  "interpreter_or_executable": "git",
  "command": [
    "git",
    "--no-optional-locks",
    "diff",
    "--stat",
    "--",
    "railway_dispatch"
  ],
  "exit_code": 0,
  "files_created": [],
  "production_files_changed": false
}
```
stdout_log: final_git.json, corresponding command stdout field
stderr_log: final_git.json, corresponding stderr field

## C027
```json
{
  "command_id": "C027",
  "timestamp_start": "2026-10-18T13:02:38.774647+08:00",
  "timestamp_end": "2026-10-18T13:02:46.765886+08:00",
  "working_directory": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202",
  "interpreter_or_executable": "E:/Anaconda3/envs/lh/python.exe",
  "command": [
    "E:/Anaconda3/envs/lh/python.exe",
    "-B",
    "D:/my-project/railway_dispatch/docs/order_logic_audit_20261018_123202/finalize_audit.py"
  ],
  "exit_code": 0,
  "stdout_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C027.stdout.log",
  "stderr_log": "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C027.stderr.log",
  "files_created": [
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\FINAL_INTEGRITY.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\evidence_manifest.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\final_git.json",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C027.stderr.log",
    "D:\\my-project\\railway_dispatch\\docs\\order_logic_audit_20261018_123202\\logs\\C027.stdout.log"
  ],
  "production_files_changed": false,
  "differences": []
}
```
