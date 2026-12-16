# 可选 MCP 边界测试

统一回归使用 `python -B -m unittest discover -s tests -t .`。缺少 JSON Schema 时跳过该模块，缺少 MCP SDK 时跳过协议回调用例。本机完整协议验收使用继承 `lh` 的 `.tools/mcp-env`，其中已安装可选 SDK。

Windows PowerShell，在 `D:/my-project/railway_dispatch`：

```powershell
$env:PYTHONIOENCODING='utf-8'
$env:HF_HUB_OFFLINE='1'
& 'D:/my-project/.tools/mcp-env/Scripts/python.exe' -B -m unittest discover -s tests/mcp -t .
```

`test_retrieval_tools.py` 使用实际产品事实读取与禁用／空查询；错误返回和取消状态为明确夹具。SDK 回调测试直接核对实际注册回调的异常投影，不能替代 stdio 传输验收。

真实七工具协议验收：

```powershell
& 'D:/my-project/.tools/mcp-env/Scripts/python.exe' -B -m scripts.validate_mcp_live --output docs/validation/mcp_local_check --state-dir ../.tools/harness-tmp/mcp-local-check
```

`--output` 须为新目录，`--state-dir` 隔离可变运行状态。实际测试会读取配置中的产品数据和检索资产；原始协议结果与服务日志保存在输出目录。
