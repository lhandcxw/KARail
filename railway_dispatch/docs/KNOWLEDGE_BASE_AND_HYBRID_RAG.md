# RAG 与向量检索

## 实现与调用面

| 入口 | 实现 | 输出 |
|---|---|---|
| `RAGRetriever.retrieve(query, top_k)` | 三段式关键词检索及混合语义补充 | `key/content/score/metadata` 文档列表 |
| `retrieve_for_layer(layer, query, accident_card, top_k)` | 层级来源过滤、相关性门控及语义补充 | `content/sources/documents/relevance_gate/fallback_used` 等 |
| `rag.evidence.retrieve_context(layer, query, accident_card=None, enabled=True)` | 消费分层结果并生成有界、可追溯的上下文 | `layer/query/status/sources/content` |
| `retrieve_by_category(query, categories, top_k, min_score, relevance_threshold)` | 指定类别的关键词和混合候选，二次门控 | 含来源及相关性分数的列表 |
| `HybridSearcher.search(query, top_k, categories, min_score)` | BM25、嵌入向量和可选交叉引用扩展 | `doc/source/score/keyword_score/vector_score` |
| `VectorStore.search(query_vec, top_k, min_score)` | FAISS 内积索引，输入向量归一化 | `score/metadata` |

从 `railway_dispatch/` 目录运行，已配置本地嵌入模型和生成索引时：

```python
from railway_agent.rag_retriever import get_retriever

rag = get_retriever()
docs = rag.retrieve('大风天气临时限速处置', top_k=3)
layer_context = rag.retrieve_for_layer('L2', '限速调度求解器约束', top_k=3)
operations = rag.retrieve_by_category('大风临时限速处置', ['operations'], top_k=3)
```

检索无匹配可返回空结果，不能据此判断接口不可调用；结合来源、门控状态及日志判断实际路径。`top_k=0` 和空类别列表返回空结果，非法类型或负数拒绝。

## 实际接线

- L1 在提取前查询术语与处置程序；LoRA 路径使用纯文本参考，保留事故卡输出格式。结构化事实检索读取现有 `l1_foundation` 的站点、拓扑、车次注册表和时刻表，返回查验结果及四份文件哈希；Grounding 仍按原有确定性适配器执行。
- L1 操作指南使用 `HybridOperationRetriever`，其文档表示和通用 FAISS 索引不同；支持 TF-IDF、关键词与可选嵌入。
- L2 自动检索策略和案例参考，其八工具及 ReAct 循环保持原有职责。Portfolio KNN、Oracle 和案例工具继续走各自接口。
- L3 自动获取执行约束参考并附来源记录，不根据检索文本改写求解约束或运行图。
- L4 自动检索法规与评估参考，`enable_rag` 默认开启；结构化求解指标、验证器和 PolicyEngine 仍承担原有计算与裁决职责。
- Light 自动检索程序、术语、规则与线路参考，参考内容进入用户消息；系统提示只包含证据使用规则。`FRONTEND` 路由仍不代表独立 HTTP 检索端点。
- 分层检索在关键词未命中时仍可进入混合语义路径；向量候选经过同一层级来源和文本相关性门控。返回来源总数不超过 `top_k`。全量和按类别检索也可执行混合路径。
- 分层候选召回使用 `enhanced_query`；关键词、向量补充及兜底候选的相关性判定使用 `relevance_query`（原查询及 L1/L2 具体卡片事实），不计入通用层级增强词或 L4 固定提示词。当前门控为词片段和字符重叠计算，不是训练后的 Self-RAG 判别模型；阈值沿用配置，无匹配时返回空来源。

## 数据和配置

知识源位于 `knowledge/`；目录名称表示内容分类，实际消费者由 `rag.routes` 决定，不要求目录编号与消费者层级一一对应。

| 消费层 | 允许知识类别 |
|---|---|
| L1 | `operations/l1_foundation` |
| L2 | `l3_strategy/l4_cases/portfolio`；Portfolio 保持独立查询通路 |
| L3 | `l3_strategy/rules/l1_foundation` |
| L4 | `l1_foundation/rules/reference` |
| Light | `operations/l1_foundation/rules/reference` |

通用向量类别为 `operations/l1_foundation/l3_strategy/rules/l4_cases/reference`。路由与阈值来自 `rag.routes`；层级开关、条数、摘录及上下文上限来自 `rag.context`；结构化事实目录来自 `rag.facts.root`。权重来自 `rag.hybrid`，嵌入配置来自 `rag.embedding`。实际维度由模型读取；本机验证为 CPU 嵌入和 FAISS CPU。

## 依据记录与边界

各层返回 `knowledge_context`，工作流汇总到 `debug_trace.knowledge_contexts`，Agent 对外返回对应记录。`status` 为 `disabled/no_match/retrieved/unavailable`；无匹配或不可用不伪造来源。全局 `enable_rag=False` 同样传递至终端 FCFS 分支。

来源记录包含 `citation_id/category/title/source_path/content_sha256/excerpt`。`source_path` 是知识库逻辑定位符，部分结果不是独立文件路径；哈希对应实际检索正文，摘录可短于该正文。当前默认最多三条、每条摘录 700 字符、来源 JSON 总长 3000 字符。来源须通过层级白名单，缺正文或定位符的条目不作为依据。

检索参考不能替代用户事故事实、工具数据或硬约束验证。L1 解析需要事故字段，参考上下文 JSON 不属于有效事故卡；规则回退按 `response_source` 区分。提示约束及引用记录不能证明自由文本中每项结论均已得到支持，知识文本本身的权威性也未在本轮核验。

2026-10-03 本机重建六类 770 条、1024 维索引并记录嵌入身份；完整性和真实接口调用见验证记录。基础法规索引沿用构建器的前 300 条国家规章、前 100 条局颁规章及正文截断策略，不代表全文法规均已向量化。

同一文档在向量和元数据中逐条对应，元数据保留正文 `text`，供检索和上下文注入。文档身份按类别及 ID 识别。返回元数据为副本；加载前检查维度和条数，失败保留已有实例状态。索引分数不是检索准确率或模型置信度。

## 索引维护

在本目录、配置正确且依赖已安装的环境执行：

```text
python -m railway_agent.rag.knowledge_indexer
python -m railway_agent.rag.knowledge_indexer --force
```

普通构建逐类别核对元数据、源文档和索引，缺失、不一致或不完整的类别重建；`--force` 重建全部。构建会写 `knowledge/indexes/embeddings/`，停止相关服务后进行，不与在线查询并发更新。首次加载模型和批量编码需要时间；没有本机基准支持固定毫秒级时延声明。

构建器也提供 `build_all_indexes(force_rebuild=False, knowledge_root=..., output_dir=...)`，可先输出到独立目录验证再替换产品索引。`manifest.json` 记录模型权重与配置/分词文件摘要、sentence-transformers/transformers/torch 版本、维度、精度、归一化及截断长度，并记录六类索引和元数据摘要。普通构建发现身份不一致也会重建；运行时不加载身份不匹配的混合索引，保留关键词路径并记录原因。旧索引缺少清单时须重新编码，不能只附加当前模型身份。

模型文件或运行包版本改变后重建并重启服务；知识源修改同样须重建。身份在嵌入实例初始化后缓存，维护期间不得修改运行中的模型文件。清单校验不是知识文本权威性核验，也不覆盖 L1 操作指南的独立嵌入路径。

## 来源级检索评测

`scripts/evaluate_rag.py` 读取 JSON 数组，样例包含 `id/layer/query/annotation_status/relevant_sources`；`annotation_status` 为 `reviewed` 或 `draft`。正例提供相关逻辑定位符；负例设 `expect_no_match=true` 且来源为空。可附 `accident_card` 对象。所有样例通过格式检查后才执行检索。

```text
python scripts/evaluate_rag.py --queries queries.json --output output/rag_metrics.json
python scripts/evaluate_rag.py --queries queries.json --output output/rag_draft.json --include-drafts
```

以去重后的 `source_path` 为粒度，按配置 `rag.context.top_k` 计算 Recall、Precision、nDCG 和 MRR，输出来源白名单检查及单次耗时。负例仅在 `no_match` 且无来源时通过；不可用或关闭不计成功。草稿与已审核组分别汇总，草稿指标不能作为已验证的检索质量或论文实验结果。当前知识定位符存在文件、条目和向量分块粒度，人工标注时须使用实际返回的定位符。

真实调用与索引维护证据见 [VERIFICATION.md](VERIFICATION.md)。未来知识图谱尚未实现；应保持可追溯来源和当前层间接口。
