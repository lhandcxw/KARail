# QA 运行证据

本目录是产品运行资产。exports/ 包含来源快照、证据单元和新运行清单；raw/ 包含来源快照引用的实际原始文件。VerifiedQARetriever 会校验其指纹。

这是从原训练导出中提取的运行子集，未复制训练样本、训练格式或训练审计记录。来源文字和证据单元保持原版本，运行 manifest 指纹单独固定。不要只保留权重而删除本目录，也不要用空 manifest 替换缺失语料。

构建命令：`python -m scripts.materialize_qa_runtime --help`。该工具不覆盖不同内容的现有文件，不修改研究来源或自动切换配置。
