# -*- coding: utf-8 -*-
"""L4 案例入库判定、去重、效用评分与清理。

按日期追加 JSONL，索引通过临时文件替换；入库由软件内部策略和指标判定。
"""

import os
import json
import hashlib
import math
import logging
from typing import Dict, Any, Optional, Tuple, List
from datetime import datetime, timedelta
from collections import defaultdict

logger = logging.getLogger(__name__)


# ============== 配置常量 ==============

L4_CASES_DIR = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
    "knowledge", "l4_cases"
)
CASES_SUBDIR = os.path.join(L4_CASES_DIR, "cases")
INDEX_FILE = os.path.join(L4_CASES_DIR, "index.json")

MAX_CASES_GLOBAL = 500
RETENTION_DAYS = 180
SCENE_TYPE_RETENTION_MIN = 10  # 每种场景至少保留10条

# 安全认证门槛（支持英文和中文场景类型键）
ADMISSION_THRESHOLDS = {
    "TEMP_SPEED_LIMIT": {"max_delay": 30, "min_on_time": 0.75},
    "SUDDEN_FAILURE": {"max_delay": 45, "min_on_time": 0.70},
    "SECTION_INTERRUPT": {"max_delay": 60, "min_on_time": 0.60},
    "UNKNOWN": {"max_delay": 30, "min_on_time": 0.75},
    # 中文场景类型映射
    "临时限速": {"max_delay": 30, "min_on_time": 0.75},
    "突发故障": {"max_delay": 45, "min_on_time": 0.70},
    "区间封锁": {"max_delay": 60, "min_on_time": 0.60},
}


# ============== 安全认证策略 ==============

class CaseAdmissionPolicy:
    """L4案例入库安全策略——只有经过完整安全认证的案例才能进入知识库"""

    @staticmethod
    def check_admission(
        policy_decision: Any,
        evaluation_report: Any,
        validation_result: Optional[Dict[str, Any]],
        iteration_count: int
    ) -> Tuple[bool, str]:
        """
        检查案例是否符合入库条件

        Returns:
            (is_admitted, reason)
        """
        # 统一提取 decision 字符串
        decision_str = "UNKNOWN"
        if isinstance(policy_decision, str):
            decision_str = policy_decision
        elif isinstance(policy_decision, dict):
            decision_str = policy_decision.get("decision", "UNKNOWN")
        elif hasattr(policy_decision, "decision"):
            decision_val = getattr(policy_decision, "decision")
            decision_str = str(decision_val.value if hasattr(decision_val, "value") else decision_val)

        # 门槛1：PolicyEngine 必须判定 ACCEPT
        if decision_str.upper() != "ACCEPT":
            return False, f"PolicyEngine未通过: {decision_str}"

        # 统一提取评估字段（支持 Pydantic 和 dict）
        eval_dict = {}
        if isinstance(evaluation_report, dict):
            eval_dict = evaluation_report
        elif hasattr(evaluation_report, "model_dump"):
            eval_dict = evaluation_report.model_dump()
        elif evaluation_report is not None:
            eval_dict = {k: getattr(evaluation_report, k, None) for k in dir(evaluation_report) if not k.startswith("_")}

        # 门槛2：约束验证必须通过
        if (not isinstance(validation_result, dict) or validation_result.get("is_valid") is not True
                or validation_result.get("status") != "checked"):
            return False, "约束验证未通过"

        # 门槛3：评估等级门槛（仅 A/B 级可入库）
        grade = eval_dict.get("evaluation_grade", "C")
        if grade not in ("A", "B"):
            return False, f"评估等级过低: {grade}"

        # 门槛4：方案必须可行
        is_feasible = eval_dict.get("is_feasible")
        if is_feasible is not True:
            return False, "方案不可行"

        # 门槛5：最大延误门槛（按场景类型）
        scene_type = eval_dict.get("scene_type") or (eval_dict.get("metadata") or {}).get("scene_type", "UNKNOWN")
        if not scene_type or scene_type not in ADMISSION_THRESHOLDS:
            scene_type = "UNKNOWN"
        max_delay = eval_dict.get("max_delay_minutes")
        if (isinstance(max_delay, bool) or not isinstance(max_delay, (int, float))
                or not math.isfinite(max_delay) or max_delay < 0):
            return False, "缺少有效的最大延误指标"
        delay_threshold = ADMISSION_THRESHOLDS[scene_type]["max_delay"]
        if max_delay > delay_threshold:
            return False, f"最大延误超标: {max_delay}分钟 > {delay_threshold}分钟"

        # 门槛6：准点率门槛
        on_time_rate = eval_dict.get("on_time_rate", 0.0)
        if (isinstance(on_time_rate, bool) or not isinstance(on_time_rate, (int, float))
                or not math.isfinite(on_time_rate) or not 0 <= on_time_rate <= 1):
            return False, "缺少有效的准点率指标"
        min_on_time = ADMISSION_THRESHOLDS[scene_type]["min_on_time"]
        if on_time_rate < min_on_time:
            return False, f"准点率过低: {on_time_rate*100:.1f}% < {min_on_time*100:.0f}%"

        # 门槛7：至少完成1次完整迭代
        if iteration_count < 1:
            return False, "迭代次数不足"

        return True, "通过全部安全认证"

    @staticmethod
    def calculate_utility_score(
        outcome_metrics: Dict[str, Any],
        safety_cert: Dict[str, Any]
    ) -> float:
        """
        计算案例效用分（0-1，越高越优）
        """
        # 延误维度（权重0.35）
        max_delay = metrics_or_default(outcome_metrics, "max_delay_minutes", 0)
        avg_delay = metrics_or_default(outcome_metrics, "avg_delay_minutes", 0)
        delay_score = max(0, 1 - (max_delay / 60)) * 0.20 + max(0, 1 - (avg_delay / 30)) * 0.15

        # 准点率维度（权重0.25）
        on_time = metrics_or_default(outcome_metrics, "on_time_rate", 0)
        punctuality_score = on_time * 0.25

        # 传播控制维度（权重0.15）
        propagation = metrics_or_default(outcome_metrics, "propagation_coefficient", 0)
        propagation_score = max(0, 1 - propagation) * 0.15

        # 求解效率维度（权重0.10）
        solve_time = metrics_or_default(outcome_metrics, "solving_time_seconds", 0)
        efficiency_score = max(0, 1 - (solve_time / 120)) * 0.10

        # 安全维度（权重0.15）
        safety_score = safety_cert.get("safety_score", 0.8) * 0.15

        total = delay_score + punctuality_score + propagation_score + efficiency_score + safety_score
        return round(min(total, 1.0), 3)


# ============== 辅助函数 ==============

def metrics_or_default(metrics: Dict[str, Any], key: str, default: Any) -> Any:
    """安全获取指标，处理 None"""
    val = metrics.get(key)
    return val if val is not None else default


def _safe_get_attr(obj: Any, attr: str, default: Any = None) -> Any:
    """安全获取对象属性（支持 dict / Pydantic / dataclass）"""
    if obj is None:
        return default
    if isinstance(obj, dict):
        return obj.get(attr, default)
    if hasattr(obj, attr):
        return getattr(obj, attr, default)
    return default


def _safe_model_dump(obj: Any) -> Dict[str, Any]:
    """安全地将对象转为字典（支持 Pydantic v1/v2 / dict / dataclass）"""
    if obj is None:
        return {}
    if isinstance(obj, dict):
        return obj
    if hasattr(obj, "model_dump"):
        return obj.model_dump()
    if hasattr(obj, "dict"):
        return obj.dict()
    if hasattr(obj, "__dict__"):
        return obj.__dict__
    return {}


# ============== 案例管理器 ==============

class CaseManager:
    """
    L4 案例管理器
    负责案例的入库、查询、去重、清理
    """

    def __init__(self, cases_dir: Optional[str] = None, index_file: Optional[str] = None):
        self.cases_dir = cases_dir or CASES_SUBDIR
        self.index_file = index_file or (
            os.path.join(os.path.dirname(os.path.abspath(self.cases_dir)), "index.json")
            if cases_dir else INDEX_FILE)
        os.makedirs(self.cases_dir, exist_ok=True)
        os.makedirs(os.path.dirname(os.path.abspath(self.index_file)), exist_ok=True)

    # ---------- 核心：入库 ----------

    def attempt_admit_case(
        self,
        accident_card: Any,
        network_snapshot: Any,
        l2_result: Dict[str, Any],
        l3_result: Dict[str, Any],
        l4_result: Dict[str, Any],
        iteration_count: int = 1,
        best_iteration: int = 1
    ) -> Tuple[bool, str]:
        """
        尝试将一次成功的工作流结果入库

        Returns:
            (是否入库, 原因)
        """
        try:
            # 1. 提取安全认证所需数据
            policy_decision = l4_result.get("policy_decision")
            evaluation_report = l4_result.get("evaluation_report")
            validation_result = l4_result.get("validation_result")

            # 尝试从 l3_result / skill_execution_result 中获取验证结果
            skill_result = l3_result.get("skill_execution_result", {})
            if validation_result is None and isinstance(skill_result, dict):
                validation_result = skill_result.get("validation_result")

            # 2. 安全认证
            is_admitted, reason = CaseAdmissionPolicy.check_admission(
                policy_decision=policy_decision,
                evaluation_report=evaluation_report,
                validation_result=validation_result,
                iteration_count=iteration_count
            )
            if not is_admitted:
                logger.info(f"[CaseManager] 案例未通过安全认证: {reason}")
                return False, reason

            # 3. 构建场景指纹
            scenario_fp = self._build_scenario_fingerprint(accident_card)

            # 4. 相似性去重检查
            duplicate_case, similarity = self._check_duplicate(scenario_fp)
            replaced_case_id = None
            if duplicate_case and similarity >= 0.92:
                # 高相似度已存在，比较效用，保留更优
                existing_utility = duplicate_case.get("utility_score", 0)
                new_utility = self._preview_utility(evaluation_report, l4_result)
                if new_utility <= existing_utility:
                    logger.info(f"[CaseManager] 高相似案例已存在且效用更高，跳过入库 (sim={similarity:.2f})")
                    return False, f"高相似案例已存在 (sim={similarity:.2f})"
                else:
                    # 替换旧案例
                    replaced_case_id = duplicate_case["case_id"]

            # 5. 构建完整案例记录
            case_record = self._build_case_record(
                scenario_fp=scenario_fp,
                accident_card=accident_card,
                network_snapshot=network_snapshot,
                l2_result=l2_result,
                l3_result=l3_result,
                l4_result=l4_result,
                iteration_count=iteration_count,
                best_iteration=best_iteration,
                reason=reason
            )

            # 6. 持久化
            self._save_case(case_record)
            # 新案例持久化成功后才将旧案例标记删除；写入失败保留旧案例。
            if replaced_case_id:
                self._remove_case(replaced_case_id)
                logger.info(f"[CaseManager] 已替换旧案例 {replaced_case_id}")
            logger.info(f"[CaseManager] 案例入库成功: {case_record['case_id']} (utility={case_record['utility_score']:.3f})")
            return True, case_record["case_id"]

        except Exception as e:
            logger.warning(f"[CaseManager] 案例入库异常: {e}", exc_info=True)
            return False, f"异常: {e}"

    # ---------- 构建记录 ----------

    def _build_case_record(
        self,
        scenario_fp: Dict[str, Any],
        accident_card: Any,
        network_snapshot: Any,
        l2_result: Dict[str, Any],
        l3_result: Dict[str, Any],
        l4_result: Dict[str, Any],
        iteration_count: int,
        best_iteration: int,
        reason: str
    ) -> Dict[str, Any]:
        """构建完整的案例记录"""
        now = datetime.now().isoformat()

        # 提取决策轨迹
        planner_decision = _safe_get_attr(l2_result, "planner_decision", {})
        solver_config = _safe_get_attr(planner_decision, "solver_config", {})
        skill_dispatch = _safe_get_attr(l2_result, "skill_dispatch", "")

        # preferred_solver 在 planner_decision 顶层，不是 solver_config 内部
        selected_solver = _safe_get_attr(planner_decision, "preferred_solver", "unknown")
        if selected_solver == "unknown":
            # 退而求其次：如果 L2 有 strategy_recommendations，从第一个成功推荐中提取
            strategy_recs = _safe_get_attr(l2_result, "strategy_recommendations", [])
            if strategy_recs and isinstance(strategy_recs, list):
                for rec in strategy_recs:
                    if isinstance(rec, dict) and rec.get("success"):
                        selected_solver = rec.get("recommended_solver", selected_solver)
                        break

        # skill_dispatch 是字符串（如 "recommend_solver_strategy"），不是 dict
        skill_name = skill_dispatch if isinstance(skill_dispatch, str) and skill_dispatch else "unknown"

        l2_reasoning = _safe_get_attr(planner_decision, "agent_reasoning", "") or _safe_get_attr(l2_result, "planning_intent", "")

        # 提取结果指标
        skill_execution = _safe_get_attr(l3_result, "skill_execution_result", {})
        if hasattr(skill_execution, "model_dump"):
            skill_execution = skill_execution.model_dump()
        elif not isinstance(skill_execution, dict):
            skill_execution = {}
        selected_solver = (skill_execution.get('scheduler_name') or skill_execution.get('skill_name')
                           or selected_solver)

        eval_report = _safe_get_attr(l4_result, "evaluation_report", {})
        eval_dict = _safe_model_dump(eval_report)

        metrics = {
            "total_delay_minutes": _safe_get_attr(eval_dict, "total_delay_minutes", 0) or _safe_get_attr(skill_execution, "total_delay_minutes", 0),
            "max_delay_minutes": _safe_get_attr(eval_dict, "max_delay_minutes", 0) or _safe_get_attr(skill_execution, "max_delay_minutes", 0),
            "avg_delay_minutes": _safe_get_attr(eval_dict, "avg_delay_minutes", 0) or _safe_get_attr(skill_execution, "avg_delay_minutes", 0),
            "affected_trains_count": _safe_get_attr(eval_dict, "affected_trains_count", 0) or _safe_get_attr(skill_execution, "affected_trains_count", 0),
            "solving_time_seconds": _safe_get_attr(skill_execution, "solving_time", 0) or _safe_get_attr(skill_execution, "solving_time_seconds", 0),
            "on_time_rate": _safe_get_attr(eval_dict, "on_time_rate", 0.0),
            "propagation_coefficient": _safe_get_attr(eval_dict, "propagation_coefficient", 0.0),
            "evaluation_grade": _safe_get_attr(eval_dict, "evaluation_grade", "C"),
        }

        # 安全认证信息
        policy_decision = l4_result.get("policy_decision")
        policy_dict = _safe_model_dump(policy_decision)
        safety_cert = {
            "policy_decision": policy_dict.get("decision", "UNKNOWN"),
            "validation_passed": True,
            "constraint_violations": [],
            "risk_warnings": _safe_get_attr(eval_dict, "risk_warnings", []),
            "safety_score": _safe_get_attr(eval_dict, "feasibility_score", 0.8),
            "evaluated_by": "PolicyEngine-v3.2",
            "certification_time": now,
        }

        # 效用评分
        utility = CaseAdmissionPolicy.calculate_utility_score(metrics, safety_cert)

        # 网络快照摘要
        snapshot_summary = {}
        if network_snapshot:
            candidate_ids = _safe_get_attr(network_snapshot, "candidate_train_ids", [])
            solving_window = _safe_get_attr(network_snapshot, "solving_window", {})
            snapshot_summary = {
                "candidate_train_count": len(candidate_ids) if hasattr(candidate_ids, "__len__") else 0,
                "observation_corridor": solving_window.get("observation_corridor", "N/A") if isinstance(solving_window, dict) else "N/A",
            }

        # 生成 case_id
        case_id = self._generate_case_id(metrics.get("evaluation_grade", "C"))

        # 构建记录
        record = {
            "case_id": case_id,
            "timestamp": now,
            "version": "1.0",
            "scenario_fingerprint": scenario_fp,
            "context_snapshot": {
                "network_snapshot_summary": snapshot_summary,
                "accident_card_hash": self._hash_fingerprint(scenario_fp)
            },
            "decision_trace": {
                "selected_solver": selected_solver,
                "optimization_objective": _safe_get_attr(planner_decision, "optimization_objective", None)
                    or _safe_get_attr(solver_config, "optimization_objective", "min_total_delay"),
                "solver_time_limit": _safe_get_attr(solver_config, "time_limit", None),
                "solver_optimality_gap": _safe_get_attr(solver_config, "optimality_gap", None),
                "l2_reasoning": l2_reasoning,
                "skill_name": skill_name,
            },
            "outcome": {
                "metrics": metrics,
                "score_breakdown": _safe_get_attr(skill_execution, "_score_breakdown", {}),
                "pareto_rank": 1,
                "iteration_selected": best_iteration,
            },
            "safety_certification": safety_cert,
            "utility_score": utility,
            "access_count": 0,
            "last_accessed": None,
            "status": "active",
        }
        return record

    def _build_scenario_fingerprint(self, accident_card: Any) -> Dict[str, Any]:
        """从事故卡片构建场景指纹（委托给 case_retriever 共享函数）"""
        from railway_agent.case_retriever import build_scenario_fingerprint
        return build_scenario_fingerprint(accident_card)

    def _hash_fingerprint(self, fp: Dict[str, Any]) -> str:
        """计算场景指纹的哈希"""
        canonical = json.dumps(fp, sort_keys=True, ensure_ascii=False)
        return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]

    def _generate_case_id(self, grade: str) -> str:
        """生成案例ID: CASE-YYYYMMDD-NNN-G"""
        now = datetime.now()
        date_str = now.strftime("%Y%m%d")
        seq = self._next_sequence_number(date_str)
        return f"CASE-{date_str}-{seq:03d}-{grade}"

    def _next_sequence_number(self, date_str: str) -> int:
        """获取当日下一个序号"""
        index = self._load_index()
        cases_today = [c for c in index.get("cases", []) if c["case_id"].startswith(f"CASE-{date_str}-")]
        return len(cases_today) + 1

    def _preview_utility(self, evaluation_report: Any, l4_result: Dict[str, Any]) -> float:
        """预览效用分（用于去重比较）"""
        eval_dict = _safe_model_dump(evaluation_report)
        metrics = {
            "max_delay_minutes": _safe_get_attr(eval_dict, "max_delay_minutes", 0),
            "avg_delay_minutes": _safe_get_attr(eval_dict, "avg_delay_minutes", 0),
            "on_time_rate": _safe_get_attr(eval_dict, "on_time_rate", 0.0),
            "propagation_coefficient": _safe_get_attr(eval_dict, "propagation_coefficient", 0.0),
            "solving_time_seconds": 0,
        }
        safety_cert = {"safety_score": _safe_get_attr(eval_dict, "feasibility_score", 0.8)}
        return CaseAdmissionPolicy.calculate_utility_score(metrics, safety_cert)

    # ---------- 持久化 ----------

    def _save_case(self, case_record: Dict[str, Any]):
        """保存案例到 JSONL 文件并更新索引"""
        now = datetime.now()
        year_month = now.strftime("%Y/%m")
        file_dir = os.path.join(self.cases_dir, year_month)
        os.makedirs(file_dir, exist_ok=True)

        file_path = os.path.join(file_dir, f"cases_{now.strftime('%Y%m%d')}.jsonl")

        # 追加写入
        with open(file_path, "a", encoding="utf-8") as f:
            f.write(json.dumps(case_record, ensure_ascii=False) + "\n")

        # 更新索引
        self._update_index(case_record)

    def _update_index(self, case_record: Dict[str, Any]):
        """更新索引文件"""
        index = self._load_index()
        summary = {
            "case_id": case_record["case_id"],
            "timestamp": case_record["timestamp"],
            "scene_category": case_record["scenario_fingerprint"]["scene_category"],
            "fault_type": case_record["scenario_fingerprint"]["fault_type"],
            "location_code": case_record["scenario_fingerprint"]["location_code"],
            "selected_solver": case_record["decision_trace"]["selected_solver"],
            "utility_score": case_record["utility_score"],
            "evaluation_grade": case_record["outcome"]["metrics"]["evaluation_grade"],
            "access_count": case_record.get("access_count", 0),
            "last_accessed": case_record.get("last_accessed"),
        }
        index["cases"].append(summary)
        index["case_count"] = len(index["cases"])
        index["last_updated"] = datetime.now().isoformat()

        tmp_path = self.index_file + ".tmp"
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(index, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, self.index_file)

    def _load_index(self) -> Dict[str, Any]:
        """加载索引文件"""
        if not os.path.exists(self.index_file):
            return {"case_count": 0, "last_updated": datetime.now().isoformat(), "cases": []}
        try:
            with open(self.index_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            logger.warning(f"[CaseManager] 索引加载失败: {e}")
            return {"case_count": 0, "last_updated": datetime.now().isoformat(), "cases": []}

    # ---------- 去重 ----------

    def _check_duplicate(self, new_fp: Dict[str, Any]) -> Tuple[Optional[Dict[str, Any]], float]:
        """检查是否存在高相似度案例"""
        from railway_agent.case_retriever import CaseRetriever
        retriever = CaseRetriever()
        # 用 retriever 的相似度计算
        cases = self._load_all_cases()
        best_case = None
        best_sim = 0.0
        for case in cases:
            if case.get("status") != "active":
                continue
            case_fp = case.get("scenario_fingerprint", {})
            sim = retriever.calculate_similarity(new_fp, case_fp)
            if sim > best_sim:
                best_sim = sim
                best_case = case
        return best_case, best_sim

    def _remove_case(self, case_id: str):
        """从索引中标记删除案例（不删文件，仅标记状态）"""
        index = self._load_index()
        for c in index.get("cases", []):
            if c["case_id"] == case_id:
                c["status"] = "deleted"
                break
        index["last_updated"] = datetime.now().isoformat()
        tmp_path = self.index_file + '.tmp'
        with open(tmp_path, "w", encoding="utf-8") as f:
            json.dump(index, f, ensure_ascii=False, indent=2)
        os.replace(tmp_path, self.index_file)

    # ---------- 查询 ----------

    def _load_all_cases(self, active_only: bool = True) -> List[Dict[str, Any]]:
        """从所有 JSONL 文件加载完整案例

        Args:
            active_only: 是否只加载 status == "active" 的案例
        """
        # 如果只需active案例，先加载索引获取已删除的case_id集合
        deleted_ids = set()
        if active_only:
            index = self._load_index()
            for c in index.get("cases", []):
                if c.get("status") == "deleted":
                    deleted_ids.add(c["case_id"])

        cases = []
        for root, _, files in os.walk(self.cases_dir):
            for filename in files:
                if not filename.endswith(".jsonl"):
                    continue
                filepath = os.path.join(root, filename)
                try:
                    with open(filepath, "r", encoding="utf-8") as f:
                        for line in f:
                            line = line.strip()
                            if not line:
                                continue
                            try:
                                case = json.loads(line)
                                if active_only:
                                    # 同时检查案例自身status和索引状态
                                    if case.get("status") != "active":
                                        continue
                                    if case.get("case_id") in deleted_ids:
                                        continue
                                cases.append(case)
                            except json.JSONDecodeError:
                                continue
                except Exception as e:
                    logger.warning(f"[CaseManager] 加载案例文件失败 {filepath}: {e}")
        return cases

    def get_case_stats(self) -> Dict[str, Any]:
        """按完整案例统计可用记录，并报告索引与来源文件的差异。"""
        index = self._load_index()
        indexed_cases = index.get("cases", [])
        active_cases = self._load_all_cases(active_only=True)
        source_ids = {c.get("case_id") for c in self._load_all_cases(active_only=False)}
        indexed_ids = {c.get("case_id") for c in indexed_cases}
        indexed_active_ids = {c.get("case_id") for c in indexed_cases if c.get("status") != "deleted"}
        active_ids = {c.get("case_id") for c in active_cases}
        missing_ids = sorted(case_id for case_id in indexed_ids - source_ids if case_id)
        scene_distribution = defaultdict(int)
        solver_distribution = defaultdict(int)
        for c in active_cases:
            scene_distribution[c.get("scenario_fingerprint", {}).get("scene_category", "未知")] += 1
            solver_distribution[c.get("decision_trace", {}).get("selected_solver", "未知")] += 1
        return {
            "total_cases": len(active_cases),
            "scene_distribution": dict(scene_distribution),
            "solver_distribution": dict(solver_distribution),
            "last_updated": index.get("last_updated"),
            "indexed_case_count": len(indexed_cases),
            "indexed_active_case_count": len(indexed_active_ids),
            "missing_source_case_ids": missing_ids,
            "index_consistent": not missing_ids and indexed_active_ids == active_ids,
        }

    # ---------- 清理 ----------

    def cleanup(self, max_cases: int = MAX_CASES_GLOBAL, retention_days: int = RETENTION_DAYS):
        """
        定期清理低效用案例
        """
        cases = self._load_all_cases()
        if len(cases) <= max_cases:
            return

        cutoff = datetime.now() - timedelta(days=retention_days)

        # 按场景分组
        scene_groups = defaultdict(list)
        for case in cases:
            if case.get("status") != "active":
                continue
            scene = case.get("scenario_fingerprint", {}).get("scene_category", "未知")
            scene_groups[scene].append(case)

        keep_cases = []
        for scene, group in scene_groups.items():
            group.sort(key=lambda x: x.get("utility_score", 0), reverse=True)
            keep_count = max(SCENE_TYPE_RETENTION_MIN, int(len(group) * 0.8))
            keep_cases.extend(group[:keep_count])

        # 全局截断
        keep_cases.sort(key=lambda x: x.get("utility_score", 0), reverse=True)
        if len(keep_cases) > max_cases:
            keep_cases = keep_cases[:max_cases]

        # 重建索引（保留访问计数等元数据）
        new_index = {
            "case_count": len(keep_cases),
            "last_updated": datetime.now().isoformat(),
            "cases": [
                {
                    "case_id": c["case_id"],
                    "timestamp": c["timestamp"],
                    "scene_category": c["scenario_fingerprint"]["scene_category"],
                    "fault_type": c["scenario_fingerprint"]["fault_type"],
                    "location_code": c["scenario_fingerprint"]["location_code"],
                    "selected_solver": c["decision_trace"]["selected_solver"],
                    "utility_score": c["utility_score"],
                    "evaluation_grade": c["outcome"]["metrics"]["evaluation_grade"],
                    "access_count": c.get("access_count", 0),
                    "last_accessed": c.get("last_accessed"),
                    "status": "active",
                }
                for c in keep_cases
            ]
        }

        with open(self.index_file, "w", encoding="utf-8") as f:
            json.dump(new_index, f, ensure_ascii=False, indent=2)

        logger.info(f"[CaseManager] 清理完成: 保留 {len(keep_cases)} 条案例")
