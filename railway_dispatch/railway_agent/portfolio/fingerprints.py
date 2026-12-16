# -*- coding: utf-8 -*-
"""
Portfolio v2 — 指纹与 ID 生成（产品单源）
=========================================
实验 `experiments/tii_experiments/portfolio_expansion_v2/src/fingerprints.py`
的产品化镜像：仅保留纯哈希函数（无跨模块导入），供 L2 在线桥生成确定性
instance_id 与指纹比较。省略 recompute_scenario_id（其内含 `from src.contracts`
懒导入，属实验命名空间）。
"""
import json
import hashlib
from pathlib import Path
from typing import Dict, List, Any


def semantic_sha256(obj: Any) -> str:
    """规范化 JSON 语义 SHA-256（按键排序，UTF-8，无空格）

    Returns:
        "sha256:<64 hex chars>"
    """
    canonical = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    h = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    return f"sha256:{h}"


def file_sha256(filepath: Path) -> str:
    """计算文件字节 SHA-256

    Returns:
        "sha256:<64 hex chars>"
    """
    sha = hashlib.sha256()
    with open(filepath, "rb") as f:
        while True:
            chunk = f.read(65536)
            if not chunk:
                break
            sha.update(chunk)
    return f"sha256:{sha.hexdigest()}"


def compute_base_condition_fingerprint(
    station_code: str,
    duration_minutes: int,
    primary_trains: List[str],
    timetable_hash: str,
    topology_hash: str,
) -> str:
    """计算基础条件指纹（与场景族无关）

    用于标识 180 个物理上唯一的基础条件。
    输入字段：station_code, duration_minutes, sorted(primary_trains),
             initial_delay_train_count, source timetable hash, source topology hash
    """
    payload = {
        "station_code": station_code,
        "duration_minutes": duration_minutes,
        "primary_trains": sorted(primary_trains),
        "initial_delay_train_count": len(primary_trains),
        "timetable_hash": timetable_hash,
        "topology_hash": topology_hash,
    }
    return semantic_sha256(payload)


def compute_perturbation_fingerprint(
    base_condition_fingerprint: str,
    scenario_family: str,
    constraint_template_version: str,
    constraint_params: Dict[str, Any],
    compiled_delay_injection: Dict[str, Any],
) -> str:
    """计算扰动指纹（包含场景族和约束载荷）"""
    payload = {
        "base_condition_fingerprint": base_condition_fingerprint,
        "scenario_family": scenario_family,
        "constraint_template_version": constraint_template_version,
        "constraint_params": constraint_params,
        "compiled_delay_injection": compiled_delay_injection,
    }
    return semantic_sha256(payload)


def generate_scenario_id(
    family_code: str,
    base_condition_fingerprint: str,
    perturbation_fingerprint: str,
) -> str:
    """生成场景 ID: pfv2-<family_code>-<base_hash_12>-<perturb_hash_12>"""
    # 从 "sha256:<64 hex chars>" 中提取 12 位短哈希
    base_hash = base_condition_fingerprint.split(":", 1)[1][:12]
    perturb_hash = perturbation_fingerprint.split(":", 1)[1][:12]
    return f"pfv2-{family_code}-{base_hash}-{perturb_hash}"


def run_input_hash(
    scenario_id: str,
    solver: str,
    seed: int,
    solver_params: Dict[str, Any],
) -> str:
    """计算单次 run 的输入指纹（用于幂等检测）"""
    payload = {
        "scenario_id": scenario_id,
        "solver": solver,
        "seed": seed,
        "solver_params": solver_params,
    }
    return semantic_sha256(payload)
