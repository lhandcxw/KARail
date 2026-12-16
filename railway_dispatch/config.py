# -*- coding: utf-8 -*-
"""统一配置入口：dispatch_env.yaml → 本机覆盖 → 环境变量。修改后重启进程。"""

import os
import sys
from copy import deepcopy
from threading import RLock
from typing import Optional


def _deep_merge(base: dict, override: dict) -> dict:
    """递归深合并 override 到 base（返回新 dict，不修改入参）。

    仅 dict 递归合并；非 dict 值由 override 覆盖。用于本机/VM 机器级覆盖
    （config/dispatch_env.local.yaml，不入库），实现单代码 + 配置分离。
    """
    if not isinstance(base, dict) or not isinstance(override, dict):
        return override if isinstance(override, dict) else (dict(base) if isinstance(base, dict) else base)
    merged = dict(base)
    for k, v in override.items():
        if k in merged and isinstance(merged[k], dict) and isinstance(v, dict):
            merged[k] = _deep_merge(merged[k], v)
        else:
            merged[k] = v
    return merged


class DispatchEnvConfig:
    """
    列车调度环境配置
    从YAML配置文件加载调度约束参数
    """
    _config_data = None
    _config_lock = RLock()

    @classmethod
    def _load_config(cls):
        """加载YAML配置文件（含机器级本地覆盖）"""
        with cls._config_lock:
            return cls._load_config_locked()

    @classmethod
    def _load_config_locked(cls):
        if cls._config_data is not None:
            return cls._config_data

        import yaml
        config_dir = os.path.join(os.path.dirname(__file__), "config")
        values = cls._get_default_config()

        # 机器级本地覆盖：config/dispatch_env.local.yaml（存在则深合并覆盖）
        # 不入库，承载双机差异（LLM 端点/求解器可用性等），避免 Gitee 双向冲突。
        local_path = os.path.join(config_dir, "dispatch_env.local.yaml")
        try:
            if os.path.exists(local_path):
                with open(local_path, 'r', encoding='utf-8') as f:
                    local_override = yaml.safe_load(f) or {}
                if not isinstance(local_override, dict):
                    print(f"警告: {local_path} 顶层须为映射，已忽略", file=sys.stderr)
                else:
                    values = _deep_merge(values, local_override)
        except Exception as e:
            print(f"警告: 加载本地覆盖配置失败: {e}，忽略", file=sys.stderr)

        # 合并完成后发布，其他线程不读取中间配置。
        cls._config_data = values
        return cls._config_data

    @classmethod
    def _get_default_config(cls):
        """读取未叠加机器覆盖的 YAML 默认配置；每次返回独立字典。"""
        import yaml
        path = os.path.join(os.path.dirname(__file__), "config", "dispatch_env.yaml")
        with open(path, "r", encoding="utf-8") as file:
            values = yaml.safe_load(file)
        if not isinstance(values, dict):
            raise ValueError(f"{path} 顶层须为配置映射")
        return values

    @classmethod
    def get(cls, key_path: str, default=None):
        """
        获取配置值

        Args:
            key_path: 点分隔的路径，如 "constraints.headway_time"
            default: 默认值

        Returns:
            配置值或默认值
        """
        config = cls._load_config()
        keys = key_path.split('.')
        value = config
        for key in keys:
            if isinstance(value, dict) and key in value:
                value = value[key]
            else:
                return default
        return deepcopy(value)

    @classmethod
    def get_constraints(cls) -> dict:
        """获取所有约束配置"""
        return cls.get("constraints", {})

    @classmethod
    def get_station_defaults(cls) -> dict:
        """获取车站默认配置"""
        return cls.get("station_defaults", {})

    # 便捷属性
    @classmethod
    def headway_time(cls) -> int:
        """追踪间隔（秒）"""
        return cls.get("constraints.headway_time", 180)

    @classmethod
    def min_stop_time(cls) -> int:
        """最小停站时间（秒）"""
        return cls.get("constraints.min_stop_time", 120)

    @classmethod
    def min_headway_time(cls) -> int:
        """最小安全间隔（秒）"""
        return cls.get("constraints.min_headway_time", 180)

    @classmethod
    def min_departure_interval(cls) -> int:
        """多股道车站最小发车间隔（秒）"""
        return cls.get("constraints.min_departure_interval", 120)

    @classmethod
    def stop_time_redundancy_ratio(cls) -> float:
        """停站冗余利用比例"""
        return cls.get("constraints.stop_time_redundancy_ratio", 0.8)

    @classmethod
    def running_time_redundancy_ratio(cls) -> float:
        """区间运行冗余利用比例"""
        return cls.get("constraints.running_time_redundancy_ratio", 0.85)

    @classmethod
    def on_time_threshold_seconds(cls) -> int:
        """准点率阈值（秒）：延误小于此值视为准点"""
        return cls.get("constraints.on_time_threshold_seconds", 300)

    @classmethod
    def min_section_time_ratio(cls) -> float:
        """最小区间运行时间系数（用于计算最小区间运行时间 = 标准时间 * 系数）"""
        return cls.get("constraints.min_section_time_ratio", 0.9)

    @classmethod
    def default_track_count(cls) -> int:
        """默认股道数量"""
        return cls.get("station_defaults.default_track_count", 2)

    @classmethod
    def solver_time_limit(cls) -> int:
        """求解器时间限制（秒）"""
        return cls.get("solver.mip.time_limit", 300)

    @classmethod
    def solver_optimality_gap(cls) -> float:
        """求解器最优性间隙"""
        return cls.get("solver.mip.optimality_gap", 0.01)

    @classmethod
    def mip_backend(cls) -> str:
        """MIP求解器后端: 'highs' | 'cbc'"""
        return cls.get("solver.mip.backend", "highs")

    @classmethod
    def mip_highs_threads(cls) -> int:
        """HiGHS求解器线程数: 0=自动, N=使用N个线程"""
        return cls.get("solver.mip.highs_threads", 0)

    @classmethod
    def mip_min_time_limit(cls) -> int:
        """MIP求解器最小时间限制（秒）"""
        return cls.get("solver.mip.min_time_limit", 30)

    @classmethod
    def mip_max_time_limit(cls) -> int:
        """MIP求解器最大时间限制（秒）"""
        return cls.get("solver.mip.max_time_limit", 600)

    @classmethod
    def mip_min_optimality_gap(cls) -> float:
        """MIP求解器最小最优性间隙"""
        return cls.get("solver.mip.min_optimality_gap", 0.01)

    @classmethod
    def mip_max_optimality_gap(cls) -> float:
        """MIP求解器最大最优性间隙"""
        return cls.get("solver.mip.max_optimality_gap", 0.10)

    @classmethod
    def hierarchical_max_trains_for_mip(cls) -> int:
        """分层求解器 MIP 最大列车数"""
        return cls.get("solver.hierarchical.max_trains_for_mip", 50)

    @classmethod
    def hierarchical_max_mip_improvement_minutes(cls) -> float:
        """分层求解器 MIP 最小改进阈值（分钟）"""
        return cls.get("solver.hierarchical.max_mip_improvement_minutes", 0.5)

    @classmethod
    def hierarchical_max_delay_for_fcfs_minutes(cls) -> int:
        """分层求解器 FCFS 即可满足的最大延误阈值（分钟）"""
        return cls.get("solver.hierarchical.max_delay_for_fcfs_minutes", 0)

    # 新增：延误等级配置
    @classmethod
    def delay_levels(cls) -> dict:
        """延误等级定义"""
        return cls.get("delay_levels", {})

    @classmethod
    def get_delay_level_label(cls, delay_minutes) -> str:
        """档位显示名单一源（config delay_levels.<lv>.name）；首桶 [min,max) 命中返回，无命中返回末桶 name"""
        levels = cls.delay_levels()
        last = None
        for level_config in levels.values():
            name = level_config.get("name")
            if name is None:
                continue
            last = name
            min_min = level_config.get("min_minutes", 0)
            max_min = level_config.get("max_minutes", 9999)
            if min_min <= delay_minutes < max_min:
                return name
        return last if last is not None else "严重延误"

    # 新增：求解器配置
    @classmethod
    def solver_config(cls, solver_name: str = None) -> dict:
        """获取求解器配置"""
        if solver_name:
            return cls.get(f"solver.{solver_name}", {})
        return cls.get("solver", {})

    # 新增：场景类型配置
    @classmethod
    def scenario_temporary_speed_limit_default_speed(cls) -> int:
        """临时限速场景默认限速值（km/h）"""
        return cls.get("scenario_types.temporary_speed_limit.default_speed_kmh", 200)

    @classmethod
    def scenario_temporary_speed_limit_default_duration(cls) -> int:
        """临时限速场景默认持续时间（分钟）"""
        return cls.get("scenario_types.temporary_speed_limit.default_duration_minutes", 120)

    # 新增：系统限制
    @classmethod
    def system_limits(cls) -> dict:
        """系统规模限制"""
        return cls.get("system_limits", {})

    @classmethod
    def max_stations(cls) -> int:
        """最大车站数量"""
        return cls.get("system_limits.max_stations", 20)

    @classmethod
    def max_trains(cls) -> int:
        """最大列车数量"""
        return cls.get("system_limits.max_trains", 200)

    # 新增：验证器配置
    @classmethod
    def validator_config(cls) -> dict:
        """验证器配置"""
        return cls.get("validator", {})

    @classmethod
    def standard_section_times(cls) -> list:
        """标准区间运行时间"""
        return cls.get("validator.standard_section_times", [])

    # ========== 公平性测试配置 ==========
    @classmethod
    def test_min_improvement_ratio_vs_baseline(cls) -> float:
        """最小改善率阈值（相对于基线NoOp）：优化求解器总延误减少比例必须超过此值"""
        return cls.get("testing.min_improvement_ratio_vs_baseline", 0.10)

    # ========== 指标评分基准配置 ==========
    @classmethod
    def metrics_scoring_config(cls) -> dict:
        """指标评分基准配置"""
        return cls.get("metrics_scoring", {})

    @classmethod
    def scoring_max_delay_baseline_minutes(cls) -> int:
        """最大延误评分基准（分钟）"""
        return cls.get("metrics_scoring.max_delay_baseline_minutes", 30)

    @classmethod
    def scoring_avg_delay_baseline_minutes(cls) -> int:
        """平均延误评分基准（分钟）"""
        return cls.get("metrics_scoring.avg_delay_baseline_minutes", 30)

    @classmethod
    def scoring_total_delay_baseline_minutes(cls) -> int:
        """总延误评分基准（分钟）"""
        return cls.get("metrics_scoring.total_delay_baseline_minutes", 120)

    @classmethod
    def scoring_affected_trains_baseline(cls) -> int:
        """传播控制评分基准（列）"""
        return cls.get("metrics_scoring.affected_trains_baseline", 10)

    @classmethod
    def scoring_propagation_depth_baseline(cls) -> int:
        """传播深度评分基准（站）"""
        return cls.get("metrics_scoring.propagation_depth_baseline", 5)

    @classmethod
    def scoring_delay_variance_baseline(cls) -> int:
        """延误方差评分基准（秒²）"""
        return cls.get("metrics_scoring.delay_variance_baseline", 3600)

    # ========== 专家指标阈值配置 ==========
    @classmethod
    def expert_metrics_config(cls) -> dict:
        """专家指标阈值配置"""
        return cls.get("expert_metrics", {})

    @classmethod
    def expert_strict_punctuality_threshold(cls) -> int:
        """严格准点率阈值（秒）"""
        return cls.get("expert_metrics.strict_punctuality_threshold_seconds", 180)


_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _setting(key, env=None):
    """读取运行配置；已有环境变量继续优先于 YAML。"""
    if env is not None and env in os.environ:
        return os.environ[env]
    sentinel = object()
    value = DispatchEnvConfig.get(key, sentinel)
    if value is sentinel:
        raise ValueError(f"运行配置缺少 {key}，请检查 config/dispatch_env.yaml")
    return value


def _as_bool(value):
    if isinstance(value, bool):
        return value
    return str(value).strip().lower() == "true"


def _project_path(value):
    if not value:
        return ""
    return os.path.normpath(value if os.path.isabs(value) else os.path.join(_PROJECT_ROOT, value))


class LLMConfig:
    """
    LLM 配置（统一LLM驱动架构）

    支持两种调用方式：
    1. API调用阿里云模型（DashScope）
    2. 调用微调后的本地模型
    """
    PROVIDER = _setting('llm.provider', 'LLM_PROVIDER')

    _PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))

    LOCAL_BASE_MODEL_PATH = _project_path(_setting('llm.local.base_model_path', 'LOCAL_BASE_MODEL_PATH'))

    LOCAL_LORA_ADAPTER_PATH = _project_path(_setting('llm.local.lora_adapter_path', 'LOCAL_LORA_ADAPTER_PATH'))
    _GENERAL_PATH = _setting('llm.general_adapter_path', 'GENERAL_ADAPTER_PATH')
    GENERAL_ADAPTER_PATH = _project_path(_GENERAL_PATH) if _GENERAL_PATH else None

    DOMAIN_QA_ENABLED = str(_setting('llm.domain_qa.enabled', 'DOMAIN_QA_ENABLED')).lower() == 'true'
    _DOMAIN_QA_PATH = _setting('llm.domain_qa.adapter_path', 'DOMAIN_QA_ADAPTER_PATH')
    DOMAIN_QA_ADAPTER_PATH = _project_path(_DOMAIN_QA_PATH) if _DOMAIN_QA_PATH else None
    _QA_CORPUS_PATH = _setting('llm.domain_qa.corpus_path', 'DOMAIN_QA_CORPUS_PATH')
    DOMAIN_QA_CORPUS_PATH = _project_path(_QA_CORPUS_PATH) if _QA_CORPUS_PATH else None
    DOMAIN_QA_CORPUS_MANIFEST_SHA256 = _setting('llm.domain_qa.corpus_manifest_sha256', 'DOMAIN_QA_CORPUS_MANIFEST_SHA256')

    LOCAL_DEVICE = _setting('llm.local.device', 'LOCAL_DEVICE')

    LLM_DEVICE_ID = int(_setting('llm.local.device_id', 'LLM_DEVICE_ID'))
    EMBED_DEVICE_ID = int(_setting('rag.embedding.device_id', 'EMBED_DEVICE_ID'))


    @staticmethod
    def _get_gpu_free_memory():
        """扫描所有 GPU，返回 [(gpu_id, free_bytes), ...]，按空闲显存降序排列"""
        try:
            import torch
            if not torch.cuda.is_available():
                return []
            gpus = [(i, torch.cuda.mem_get_info(i)[0])
                    for i in range(torch.cuda.device_count())]
            gpus.sort(key=lambda x: x[1], reverse=True)
            return gpus
        except Exception:
            return []

    @classmethod
    def get_llm_device_id(cls) -> int:
        """
        获取 LLM 推理 GPU ID，支持三级优先级:
          1. 环境变量 LLM_DEVICE_ID (最高)
          2. 类属性 LLM_DEVICE_ID (>=0 固定, -1=CPU, -2=auto)
          3. 自动检测: 选空闲显存最多的 GPU
        """
        raw = int(os.getenv("LLM_DEVICE_ID", str(cls.LLM_DEVICE_ID)))
        if raw >= 0:
            return raw
        if raw == -1:
            return -1  # CPU
        gpus = cls._get_gpu_free_memory()
        if gpus:
            return gpus[0][0]
        return 0

    @classmethod
    def get_embed_device_id(cls) -> int:
        """
        获取 Embedding 模型 GPU ID，支持三级优先级:
          1. 环境变量 EMBED_DEVICE_ID (最高)
          2. 类属性 EMBED_DEVICE_ID (>=0 固定, -1=CPU, -2=auto)
          3. 自动检测: 选空闲显存次多的 GPU (单卡则与 LLM 共享)
        """
        raw = int(os.getenv("EMBED_DEVICE_ID", str(cls.EMBED_DEVICE_ID)))
        if raw >= 0:
            return raw
        if raw == -1:
            return -1  # CPU
        gpus = cls._get_gpu_free_memory()
        if len(gpus) >= 2:
            return gpus[1][0]  # 次空闲 GPU
        elif gpus:
            return gpus[0][0]  # 单卡: 与 LLM 共享
        return 0

    @classmethod
    def print_gpu_info(cls):
        """打印 GPU 检测信息（启动时调用）"""
        gpus = cls._get_gpu_free_memory()
        if not gpus:
            print("[GPU] 无可用 CUDA GPU")
            return
        llm_id = cls.get_llm_device_id()
        embed_id = cls.get_embed_device_id()
        print(f"[GPU] 检测到 {len(gpus)} 块 GPU, 空闲显存排名:")
        for rank, (gid, free) in enumerate(gpus):
            marker = ""
            if gid == llm_id:
                marker = " ← LLM"
            if gid == embed_id:
                marker += " ← Embed"
            print(f"  #{rank+1}: GPU {gid} ({free/1e9:.1f}GB free){marker}")
        if llm_id == embed_id:
            print(f"[GPU] 单卡模式: LLM + Embed 共享 GPU {llm_id}")
        else:
            print(f"[GPU] 双卡模式: LLM → GPU {llm_id}, Embed → GPU {embed_id}")

    LOCAL_TORCH_DTYPE = _setting('llm.local.dtype', 'LOCAL_TORCH_DTYPE')

    LOCAL_EMBED_MODEL_PATH = _project_path(_setting('rag.embedding.model_path', 'LOCAL_EMBED_MODEL_PATH'))

    L1_EXTRACTION_MODE = _setting('llm.l1.extraction_mode', 'L1_EXTRACTION_MODE')

    L1_FINETUNED_MODEL_PROVIDER = (_setting('llm.l1.provider', 'L1_FINETUNED_PROVIDER')
                                 or (PROVIDER if PROVIDER in ('local', 'vllm', 'ollama', 'transformers') else 'local'))
    L1_FINETUNED_MODEL_NAME = (_setting('llm.l1.model_name', 'L1_FINETUNED_MODEL_NAME')
                             or _setting('llm.vllm.lora_model', 'VLLM_LORA_MODEL')
                             or _setting('llm.vllm.base_model', 'VLLM_BASE_MODEL'))
    L1_FINETUNED_MODEL_PATH = _setting('llm.l1.model_path')
    L1_FINETUNED_API_URL = _setting('llm.l1.api_url', 'VLLM_BASE_URL') or _setting('llm.vllm.base_url', 'VLLM_BASE_URL')
    L1_FINETUNED_TEMPERATURE = float(_setting('llm_params.l1_temperature'))
    L1_FINETUNED_MAX_TOKENS = int(_setting('llm_params.l1_max_tokens'))

    DASHSCOPE_API_KEY = os.getenv("DASHSCOPE_API_KEY", "")
    DASHSCOPE_MODEL = _setting('llm.dashscope.model', 'DASHSCOPE_MODEL')
    DASHSCOPE_ASR_MODELS = _setting('llm.dashscope.asr_models')
    DASHSCOPE_MODELS = _setting('llm.dashscope.models')
    DASHSCOPE_ENABLE_THINKING = _as_bool(_setting('llm.dashscope.enable_thinking'))


    OLLAMA_BASE_URL = _setting('llm.ollama.base_url', 'OLLAMA_BASE_URL')
    OLLAMA_MODEL = _setting('llm.ollama.model', 'OLLAMA_MODEL')

    VLLM_BASE_URL = _setting('llm.vllm.base_url', 'VLLM_BASE_URL')

    VLLM_BASE_MODEL = _setting('llm.vllm.base_model', 'VLLM_BASE_MODEL')

    VLLM_LORA_MODEL = _setting('llm.vllm.lora_model', 'VLLM_LORA_MODEL')

    TRANSFORMERS_MODEL_PATH = _setting('llm.transformers.model_path')
    TRANSFORMERS_DEVICE = _setting('llm.transformers.device')
    TRANSFORMERS_MAX_LENGTH = int(_setting('llm.transformers.max_length'))

    FORCE_LLM_MODE = _as_bool(_setting('llm.force_llm_mode'))

    OPENAI_API_KEY = ""
    OPENAI_MODEL = _setting('llm.openai.model', 'OPENAI_MODEL')

    @classmethod
    def get_model_name(cls) -> str:
        """获取当前使用的模型名称"""
        if cls.PROVIDER == "dashscope":
            return f"dashscope:{cls.DASHSCOPE_MODEL}"
        elif cls.PROVIDER == "ollama":
            return f"ollama:{cls.OLLAMA_MODEL}"
        elif cls.PROVIDER == "openai":
            return f"openai:{cls.OPENAI_MODEL}"
        elif cls.PROVIDER == "vllm":
            return f"vllm:{cls.VLLM_BASE_MODEL} + LoRA:{cls.VLLM_LORA_MODEL} @ {cls.VLLM_BASE_URL}"
        elif cls.PROVIDER == "local":
            return f"local:Qwen3.5-9B+LoRA@{cls.LOCAL_LORA_ADAPTER_PATH}"
        return f"unknown:{cls.PROVIDER}"

    @classmethod
    def get_provider_name(cls) -> str:
        """获取当前使用的提供商名称"""
        provider_map = {
            "dashscope": "阿里云DashScope API",
            "local": "本地GPU推理 (transformers + PEFT + Qwen3.5-9B)",
            "ollama": "Ollama本地模型",
            "vllm": "本地 vLLM 推理 (Qwen3.5-9B + LoRA)",
            "transformers": "Transformers原生加载",
            "openai": "OpenAI"
        }
        return provider_map.get(cls.PROVIDER, cls.PROVIDER)

    @classmethod
    def is_thinking_supported(cls) -> bool:
        """检查当前模型是否支持深度思考模式"""
        supported = os.getenv("DASHSCOPE_THINKING_SUPPORTED_MODELS", ",".join(_setting("llm.dashscope.thinking_supported_models")))
        supported_models = [m.strip() for m in supported.split(",") if m.strip()]
        model_lower = cls.DASHSCOPE_MODEL.lower()
        return any(m in model_lower for m in supported_models)


class AppConfig:
    """应用配置"""
    PRODUCT_NAME = 'KARail'
    PRODUCT_TITLE = f'{PRODUCT_NAME} 智能调度决策平台'
    WEB_HOST = _setting('app.web_host', 'WEB_HOST')
    WEB_PORT = int(_setting('app.web_port', 'WEB_PORT'))
    SSL_CERT_PATH = _project_path(_setting('app.ssl_cert_path'))
    SSL_KEY_PATH = _project_path(_setting('app.ssl_key_path'))

    AGENT_MODE = os.getenv('AGENT_MODE') or _setting('app.agent_mode') or LLMConfig.PROVIDER

    USE_REAL_DATA = _as_bool(_setting('app.use_real_data', 'USE_REAL_DATA'))

    LOG_LEVEL = _setting('app.log_level', 'LOG_LEVEL')
    CORS_ORIGINS = _setting('app.cors_origins', 'CORS_ORIGINS') or []
    UPLOAD_MAX_BYTES = int(_setting('app.upload_max_bytes', 'UPLOAD_MAX_BYTES'))
    EXPOSE_ERROR_DETAILS = _as_bool(_setting('app.expose_error_details', 'EXPOSE_ERROR_DETAILS'))


class SolverConfig:
    """求解器配置"""
    DEFAULT_SOLVER = _setting('solver.default', 'DEFAULT_SOLVER')

    MIP_TIME_LIMIT = int(_setting('solver.mip.time_limit', 'MIP_TIME_LIMIT'))
    MIP_GAP = float(_setting('solver.mip.optimality_gap', 'MIP_GAP'))


# 导出常用配置
llm_config = LLMConfig()
app_config = AppConfig()
solver_config = SolverConfig()


def validate_config():
    """验证配置完整性，失败时明确报错并终止"""
    errors = []
    warnings = []

    if AppConfig.UPLOAD_MAX_BYTES <= 0:
        errors.append("app.upload_max_bytes 必须为正整数")
    if not isinstance(AppConfig.CORS_ORIGINS, (list, tuple, str)):
        errors.append("app.cors_origins 必须是列表或逗号分隔字符串")
    if not isinstance(AppConfig.EXPOSE_ERROR_DETAILS, bool):
        errors.append("app.expose_error_details 必须是布尔值")

    # 验证LLM配置
    if LLMConfig.PROVIDER == "dashscope":
        if not LLMConfig.DASHSCOPE_API_KEY:
            errors.append("DASHSCOPE_API_KEY 未设置，请配置环境变量")

    elif LLMConfig.PROVIDER == "local":
        # 检查基础模型路径
        if os.path.isabs(LLMConfig.LOCAL_BASE_MODEL_PATH):
            base_path = LLMConfig.LOCAL_BASE_MODEL_PATH
        else:
            _dir = os.getcwd()
            base_path = os.path.join(_dir, LLMConfig.LOCAL_BASE_MODEL_PATH)

        if not os.path.exists(base_path):
            errors.append(f"基础模型路径不存在: {LLMConfig.LOCAL_BASE_MODEL_PATH} (解析: {base_path})")
        elif not os.path.exists(os.path.join(base_path, "config.json")):
            errors.append(f"基础模型路径缺少 config.json: {base_path}")

        # 检查 LoRA 适配器
        lora_path = LLMConfig.LOCAL_LORA_ADAPTER_PATH
        if lora_path and os.path.exists(lora_path):
            adapter_config = os.path.join(lora_path, "adapter_config.json")
            adapter_weights = os.path.join(lora_path, "adapter_model.safetensors")
            adapter_weights_bin = os.path.join(lora_path, "adapter_model.bin")
            if not os.path.exists(adapter_config):
                errors.append(f"LoRA 适配器缺少 adapter_config.json: {lora_path}")
            if not os.path.exists(adapter_weights) and not os.path.exists(adapter_weights_bin):
                if (LLMConfig.L1_FINETUNED_MODEL_PROVIDER == "local"
                        and LLMConfig.L1_EXTRACTION_MODE == "finetuned"):
                    errors.append(f"L1 LoRA 适配器缺少权重文件: {lora_path}")
                else:
                    warnings.append(f"LoRA 适配器缺少权重文件: {lora_path}")
        elif lora_path:
            if (LLMConfig.L1_FINETUNED_MODEL_PROVIDER == "local"
                    and LLMConfig.L1_EXTRACTION_MODE == "finetuned"):
                errors.append(f"L1 LoRA 适配器路径不存在: {lora_path}")
            else:
                warnings.append(f"LoRA 适配器路径不存在: {lora_path}")
        elif (LLMConfig.L1_FINETUNED_MODEL_PROVIDER == "local"
              and LLMConfig.L1_EXTRACTION_MODE == "finetuned"):
            errors.append("L1 LoRA 适配器路径未配置")


        general_path = LLMConfig.GENERAL_ADAPTER_PATH
        if general_path:
            if not all(os.path.isfile(os.path.join(general_path, name)) for name in ('adapter_config.json', 'adapter_model.safetensors')):
                errors.append('部署适配器缺少配置或safetensors权重')
            if os.path.normcase(os.path.realpath(general_path)) == os.path.normcase(os.path.realpath(lora_path or '')):
                errors.append('部署适配器不得替换当前L1适配器')
            if LLMConfig.DOMAIN_QA_ENABLED and os.path.normcase(os.path.realpath(general_path)) != os.path.normcase(os.path.realpath(LLMConfig.DOMAIN_QA_ADAPTER_PATH or '')):
                errors.append('部署适配器与领域QA须指向同一权重，避免混用')

        # QA与L1使用独立配置路径，启用QA不改变既有L1权重。
        if LLMConfig.DOMAIN_QA_ENABLED:
            qa_path = LLMConfig.DOMAIN_QA_ADAPTER_PATH
            if not qa_path or not os.path.isfile(os.path.join(qa_path, "adapter_config.json")) or not os.path.isfile(os.path.join(qa_path, "adapter_model.safetensors")):
                errors.append("领域QA适配器缺少有效路径、配置或safetensors权重")
            elif os.path.normcase(os.path.realpath(qa_path)) == os.path.normcase(os.path.realpath(lora_path or "")):
                errors.append("领域QA不得使用当前L1适配器目录")
            corpus_path = LLMConfig.DOMAIN_QA_CORPUS_PATH
            corpus_pin = LLMConfig.DOMAIN_QA_CORPUS_MANIFEST_SHA256
            if not corpus_path or not os.path.isfile(os.path.join(corpus_path, "manifest.json")):
                errors.append("领域QA核验语料清单不存在")
            if not isinstance(corpus_pin, str) or len(corpus_pin) != 64 or any(c not in "0123456789abcdef" for c in corpus_pin):
                errors.append("领域QA语料清单SHA-256必须为64位小写十六进制")

        # 检查 GPU
        try:
            import torch
            if not torch.cuda.is_available():
                warnings.append("CUDA GPU 不可用, 推理将使用 CPU (速度较慢)")
            else:
                gpu_mem = torch.cuda.get_device_properties(0).total_memory / 1e9
                threshold = DispatchEnvConfig.get("llm.local.full_precision_min_gb")
                if DispatchEnvConfig.get("llm.local.quantization") == "none" and gpu_mem < threshold:
                    warnings.append(
                        f"GPU 显存 {gpu_mem:.1f}GB 低于配置的全精度加载阈值 {threshold}GB；"
                        "实际加载需求需测试。"
                    )
        except ImportError:
            warnings.append("PyTorch 未安装, 无法检查 GPU 状态")

    if errors:
        error_msg = "配置验证失败，请检查以下问题：\n" + "\n".join(f"  - {e}" for e in errors)
        print(error_msg, file=sys.stderr)
        sys.exit(1)

    if warnings:
        print("[配置警告]", file=sys.stderr)
        for w in warnings:
            print(f"  ⚠ {w}", file=sys.stderr)

    # 配置摘要由app.py统一打印，避免重复输出
    pass


def get_config_summary() -> str:
    """获取配置摘要"""
    provider_name = LLMConfig.get_provider_name()

    if LLMConfig.PROVIDER == "dashscope":
        api_key_status = "已设置" if LLMConfig.DASHSCOPE_API_KEY else "未设置（请配置环境变量）"
        thinking_support = "支持" if LLMConfig.is_thinking_supported() else "不支持"
        thinking_config = "开启" if LLMConfig.DASHSCOPE_ENABLE_THINKING else "关闭"

        llm_info = f"""
  - 提供商: {provider_name}
  - 模型: {LLMConfig.DASHSCOPE_MODEL}
  - API Key: {api_key_status}
  - 思考模式配置: {thinking_config}
  - 模型思考支持: {thinking_support}"""
    elif LLMConfig.PROVIDER == "vllm":
        llm_info = f"""
  - 提供商: {provider_name}
  - vLLM 服务: {LLMConfig.VLLM_BASE_URL}
  - 基础模型: {LLMConfig.VLLM_BASE_MODEL}
  - L1 LoRA 模型: {LLMConfig.VLLM_LORA_MODEL}
  - L1 推理: temp={LLMConfig.L1_FINETUNED_TEMPERATURE}, max_tokens={LLMConfig.L1_FINETUNED_MAX_TOKENS}
  - L2 推理: temp={DispatchEnvConfig.get('llm_params.agent_temperature', 0.1)}, max_tokens={DispatchEnvConfig.get('llm_params.agent_max_tokens', 512)}
  - L4 推理: temp={DispatchEnvConfig.get('llm_params.evaluation_temperature', 0.3)}, max_tokens={DispatchEnvConfig.get('llm_params.evaluation_max_tokens', 1024)}"""
    elif LLMConfig.PROVIDER == "local":
        llm_info = f"""
  - 提供商: {provider_name}
  - 基础模型: {LLMConfig.LOCAL_BASE_MODEL_PATH}
  - L1适配器: {LLMConfig.LOCAL_LORA_ADAPTER_PATH}
  - 通用任务适配器: {LLMConfig.GENERAL_ADAPTER_PATH or '基座（未配置适配器）'}
  - 领域QA适配器: {LLMConfig.DOMAIN_QA_ADAPTER_PATH if LLMConfig.DOMAIN_QA_ENABLED else '未启用'}
  - 权重加载: 首次相关请求时加载；HTTP健康不代表模型已加载
  - 推理设备: {LLMConfig.LOCAL_DEVICE}
  - 模型精度: {LLMConfig.LOCAL_TORCH_DTYPE}
  - 量化配置: {DispatchEnvConfig.get('llm.local.quantization')}"""
    else:  # Ollama / vLLM / Transformers
        ollama_status = "可用" if LLMConfig.PROVIDER in ["ollama"] else "未使用"
        vllm_status = "可用" if LLMConfig.PROVIDER in ["vllm"] else "未使用"
        transformers_status = "可用" if LLMConfig.PROVIDER in ["transformers"] else "未使用"
        llm_info = f"""
  - 提供商: {provider_name}
  - Ollama模型: {LLMConfig.OLLAMA_MODEL} ({ollama_status})
  - vLLM模型: {LLMConfig.VLLM_BASE_MODEL} ({vllm_status})
  - Transformers路径: {LLMConfig.TRANSFORMERS_MODEL_PATH or '未配置'} ({transformers_status})"""
    # L1 层配置信息
    l1_use_finetuned = LLMConfig.L1_EXTRACTION_MODE == "finetuned"
    l1_mode = "微调模型" if l1_use_finetuned else "Prompt"
    l1_info = f"""
L1数据建模层配置:
  - 实现方式: {l1_mode}"""
    if l1_use_finetuned:
        l1_info += f"""
  - 模型提供商: {LLMConfig.L1_FINETUNED_MODEL_PROVIDER}
  - 模型名称: {LLMConfig.L1_FINETUNED_MODEL_NAME}
  - 基础URL: {LLMConfig.L1_FINETUNED_API_URL}
  - 失败回退: {'是' if not LLMConfig.FORCE_LLM_MODE else '否'}"""

    return f"""
========================================
        {AppConfig.PRODUCT_TITLE} 配置摘要
========================================
LLM配置:{llm_info}
  - 强制LLM模式: {'是' if LLMConfig.FORCE_LLM_MODE else '否'}
{l1_info}

应用配置:
  - Agent模式: {AppConfig.AGENT_MODE}
  - 使用真实数据: {AppConfig.USE_REAL_DATA}
  - 日志级别: {AppConfig.LOG_LEVEL}

服务配置:
  - 地址: {'https' if os.path.isfile(AppConfig.SSL_CERT_PATH) and os.path.isfile(AppConfig.SSL_KEY_PATH) else 'http'}://{AppConfig.WEB_HOST}:{AppConfig.WEB_PORT}
========================================
架构说明：
  - {AppConfig.PRODUCT_NAME} 统一Agent编排架构
  - L1-L4 完整工作流（数据建模→策略规划→求解执行→评估）
  - 多LLM后端支持（DashScope / 本地transformers / vLLM / Ollama）
========================================
"""


# =============================================================================
# 京广高铁线路数据常量（单一数据源）
# =============================================================================

# 车站名称 → 车站代码映射（北京西→安阳东，13站，运行方向排序）
STATION_CODE_MAP = {
    "北京西": "BJX",
    "杜家坎线路所": "DJK",
    "杜家坎": "DJK",
    "涿州东": "ZBD",
    "高碑店东": "GBD",
    "徐水东": "XSD",
    "保定东": "BDD",
    "定州东": "DZD",
    "正定机场": "ZDJ",
    "石家庄": "SJP",
    "高邑西": "GYX",
    "邢台东": "XTD",
    "邯郸东": "HDD",
    "安阳东": "AYD",
}

# 车站代码 → 车站名称反向映射
STATION_NAME_MAP = {code: name for name, code in STATION_CODE_MAP.items()}

# 13站列表（运行方向：北京西→安阳东）
STATION_CODES_ORDERED = ["BJX", "DJK", "ZBD", "GBD", "XSD", "BDD", "DZD", "ZDJ", "SJP", "GYX", "XTD", "HDD", "AYD"]

# 列车总数
TOTAL_TRAINS = 147

# =============================================================================
# 全局超时常量（秒）
# =============================================================================
DEFAULT_LLM_TIMEOUT = float(_setting("timeouts.llm"))
DEFAULT_VLLM_TIMEOUT = float(_setting("timeouts.vllm"))
DEFAULT_OLLAMA_TIMEOUT = float(_setting("timeouts.ollama"))


if __name__ == "__main__":
    validate_config()
