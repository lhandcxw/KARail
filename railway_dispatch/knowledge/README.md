# 调度知识库

知识源和生成索引分离；当前接口、路由和维护方式见 [RAG 文档](../docs/KNOWLEDGE_BASE_AND_HYBRID_RAG.md)。

| 目录 | 内容 |
|---|---|
| `l1_foundation/` | 术语、法规、场景定义与结构化线路事实 |
| `operations/` | 处置程序 JSON |
| `l3_strategy/` | 求解器策略、约束、运行模式和限速数据 |
| `l4_cases/` | 案例模型、索引及 JSONL 案例 |
| `rules/` | 规则和应急索引文本 |
| `reference/` | 线路与时刻表参考文本 |
| `indexes/` | 交叉引用 JSON；`embeddings/` 保存配对的 FAISS 索引和正文元数据 |
| `portfolio/` | v2 冻结发布物及仍被实验依赖的旧输入 |

通用检索公开入口为 `railway_agent.rag_retriever.get_retriever()`；L1–L4 与 Light 通过 `railway_agent.rag.evidence.retrieve_context()` 消费分层来源。各层白名单、开关、阈值及摘录上限见 `config/dispatch_env.yaml` 的 `rag` 配置。

L1 结构化事实直接读取 `l1_foundation` 中的 `station_code_map.json/topology.json/train_registry.json/timetable.json`，不另建重复事实包。Portfolio 使用独立的 `railway_agent.portfolio.query_portfolio()`，不作为通用 FAISS 类别。

产品只使用 Portfolio v2；两份 v1 JSON 和三个旧离线模块保留供实验依赖，未使用的 `_legacy/` 已删除。发布物、实验数据和权重不应由知识索引构建覆盖。Portfolio 细节见 [设计文档](../docs/PORTFOLIO_DESIGN.md)。

普通索引构建逐类别核对正文元数据与当前源文档；模型改变须强制重建。维护命令、CPU/GPU 条件及可追溯限制见 RAG 文档；本机验证范围见 [验证记录](../docs/VERIFICATION.md)。知识文本的法规来源与数值准确性不等于程序测试通过，本轮没有联网核验其权威性。
