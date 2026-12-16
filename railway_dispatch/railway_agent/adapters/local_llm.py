# -*- coding: utf-8 -*-
"""共享基座、独立L1与部署LoRA角色切换；加载参数来自统一配置。"""

import logging
import json
import os
import re
import threading
import time
from collections import OrderedDict
from typing import Dict, Any, List, Optional, Tuple

import torch
from railway_agent.adapters.errors import LoRAUnavailableError
from railway_agent.request_budget import check_budget, generation_stopping_criteria, inference_guard

logger = logging.getLogger(__name__)


# top_p 单一权威源 llm_params.local_top_p；仅本地 provider 生效。懒解析防导入期加载 config。
_LOCAL_TOP_P = None


def _resolve_top_p() -> float:
    global _LOCAL_TOP_P
    if _LOCAL_TOP_P is None:
        try:
            from config import DispatchEnvConfig
            _LOCAL_TOP_P = float(DispatchEnvConfig.get("llm_params.local_top_p", 0.9))
        except Exception:
            _LOCAL_TOP_P = 0.9
    return _LOCAL_TOP_P


class LocalLLMEngine:
    """
    本地 LLM 推理引擎 (单例模式)

    使用方式:
        engine = LocalLLMEngine.get_instance()
        # L1 实体提取 (使用 LoRA)
        result = engine.generate_chat(
            messages=[{"role": "system", "content": "..."}, {"role": "user", "content": "..."}],
            use_lora=True,
            temperature=0.0,
            max_new_tokens=256
        )
        # L2 Function Calling (配置general_adapter_path时使用部署适配器)
        result = engine.generate_with_tools(
            messages=[...],
            tools=[{"type": "function", "function": {...}}],
            temperature=0.2,
            max_new_tokens=2048
        )
        # L4 评估 (配置general_adapter_path时使用部署适配器)
        result = engine.generate_chat(
            messages=[...],
            use_lora=False,
            temperature=0.3,
            max_new_tokens=1024
        )
    """

    _instance: Optional["LocalLLMEngine"] = None
    _lock = threading.Lock()

    def __init__(self):
        """私有构造函数, 使用 get_instance() 获取单例"""
        self._model = None
        self._tokenizer = None
        self._device = None
        self._lora_loaded = False
        self._inference_lock = threading.Lock()
        self._chat_generation_observation = threading.local()
        self._initialization_lock = threading.Lock()
        self._base_model_path = None
        self._lora_adapter_path = None
        self._named_adapter_paths = {}

        # 初始化状态
        self._initialized = False
        self._init_error = None

        from config import DispatchEnvConfig
        self._tokenize_cache = OrderedDict()
        self._tokenize_cache_max_size = int(DispatchEnvConfig.get("llm.local.tokenize_cache_size"))

    # ------------------------------------------------------------------
    # 单例管理
    # ------------------------------------------------------------------

    @classmethod
    def get_instance(cls) -> "LocalLLMEngine":
        """获取单例实例 (线程安全)"""
        if cls._instance is not None:
            return cls._instance
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    @classmethod
    def reset_instance(cls):
        """重置单例 (用于重新加载模型)"""
        with cls._lock:
            if cls._instance is not None:
                cls._instance._unload_model()
                cls._instance = None

    # ------------------------------------------------------------------
    # 模型初始化和加载
    # ------------------------------------------------------------------

    def initialize(
        self,
        base_model_path: str,
        lora_adapter_path: Optional[str] = None,
        device: str = "cuda",
        torch_dtype: str = "bfloat16"
    ) -> bool:
        """串行加载共享基座及适配器，保留原初始化接口。"""
        with self._initialization_lock:
            return self._initialize(base_model_path, lora_adapter_path, device, torch_dtype)

    def _initialize(self, base_model_path, lora_adapter_path, device, torch_dtype) -> bool:
        """
        初始化引擎: 加载基础模型和 LoRA 适配器

        Args:
            base_model_path: 基础模型路径 (如 "qwen/")
            lora_adapter_path: LoRA 适配器路径 (如 "output/v3-.../checkpoint-313-remapped/")
            device: 推理设备 ("cuda" | "cpu" | "auto")
            dtype: 模型精度 ("bfloat16" | "float16" | "float32")

        Returns:
            bool: 是否初始化成功
        """
        if self._initialized:
            logger.info("[LocalLLM] 引擎已初始化，跳过重复加载")
            return True

        # 规范化路径：去尾斜杠 + 转绝对路径，避免 HF 将其误判为 repo ID
        base_model_path = os.path.abspath(base_model_path.rstrip("/\\"))
        if lora_adapter_path:
            lora_adapter_path = os.path.abspath(lora_adapter_path.rstrip("/\\"))

        self._base_model_path = base_model_path
        self._lora_adapter_path = lora_adapter_path

        try:
            logger.info(f"[LocalLLM] 开始加载基础模型: {base_model_path}")

            # 延迟导入, 避免启动时不必要的时间消耗
            from transformers import AutoModelForCausalLM, AutoTokenizer
            # torch.backends 必须在函数内首次使用 torch 之前导入
            import torch.backends

            # 加载分词器
            self._tokenizer = AutoTokenizer.from_pretrained(
                base_model_path,
                trust_remote_code=True,
                use_fast=True,
                local_files_only=True
            )
            logger.info(f"[LocalLLM] 分词器加载完成, vocab_size={self._tokenizer.vocab_size}")

            # ──── 推理加速: 设置高效 attention 后端 ────
            try:
                # 优先: Flash SDP (PyTorch 2.x 内置融合attention)
                torch.backends.cuda.enable_flash_sdp(True)
                logger.info("[LocalLLM] Flash SDP attention 已启用")
            except Exception:
                try:
                    # 备选: Memory-efficient attention
                    torch.backends.cuda.enable_mem_efficient_sdp(True)
                    logger.info("[LocalLLM] Memory-efficient SDP attention 已启用")
                except Exception:
                    logger.info("[LocalLLM] 使用默认 attention 实现")
            # cuDNN 自动调优
            torch.backends.cudnn.benchmark = True
            try:
                torch.backends.cudnn.allow_tf32 = True  # TF32 数学加速 (Ampere+)
            except Exception:
                pass

            load_kwargs = self._model_load_kwargs(device, torch_dtype)

            self._model = AutoModelForCausalLM.from_pretrained(
                base_model_path,
                **load_kwargs
            )

            self._device = torch.device(load_kwargs["device_map"])

            # ──── 加载 LoRA 适配器（必须在 torch.compile 之前，避免 _orig_mod 键名不匹配）────
            if lora_adapter_path:
                self._load_lora_adapter(lora_adapter_path)

            # torch.compile 加速推理 (BNB 4-bit 量化层不支持 compile，跳过)
            # 可通过 LOCAL_LLM_DISABLE_COMPILE=1 禁用 compile（实验场景下 LoRA 启/禁切换需要）
            compile_ok = False
            _is_quantized = load_kwargs.get("quantization_config") is not None
            _disable_compile = os.getenv("LOCAL_LLM_DISABLE_COMPILE", "0") == "1"
            if not _is_quantized and not _disable_compile and hasattr(torch, 'compile') and self._device.type == 'cuda':
                try:
                    import warnings
                    with warnings.catch_warnings():
                        warnings.simplefilter("ignore")
                        self._model = torch.compile(
                            self._model,
                            mode="reduce-overhead",
                            fullgraph=False
                        )
                    compile_ok = True
                except Exception as _compile_err:
                    logger.info("[LocalLLM] torch.compile 跳过: %s", _compile_err)

            logger.info(f"[LocalLLM] 基础模型加载完成, device={self._device}, "
                        f"dtype={load_kwargs['dtype']}, compile={compile_ok}, lora={self._lora_loaded}, "
                        f"params={sum(p.numel() for p in self._model.parameters()) / 1e9:.1f}B")

            # ──── 推理设备诊断 ────
            if self._device.type == 'cuda':
                alloc_gb = torch.cuda.memory_allocated(self._device) / 1e9
                reserved_gb = torch.cuda.memory_reserved(self._device) / 1e9
                free_gb, total_gb = torch.cuda.mem_get_info(self._device)
                free_gb /= 1e9; total_gb /= 1e9
                gpu_name = torch.cuda.get_device_name(self._device)
                logger.info("[LocalLLM] ╔══════════════════════════════════════╗")
                logger.info("[LocalLLM] ║  GPU 推理诊断                       ║")
                logger.info(f"[LocalLLM] ║  设备: {gpu_name}")
                logger.info(f"[LocalLLM] ║  显存: {alloc_gb:.1f}GB used / {total_gb:.1f}GB total ({free_gb:.1f}GB free)")
                _compile_status = 'ON' if compile_ok else ('OFF (4-bit量化跳过)' if _is_quantized else 'OFF')
                logger.info(f"[LocalLLM] ║  torch.compile: {_compile_status}")
                logger.info(f"[LocalLLM] ║  Flash SDP: {'ON' if getattr(torch.backends.cuda, 'flash_sdp_enabled', lambda: False)() else 'mem_efficient'}")
                logger.info("[LocalLLM] ╚══════════════════════════════════════╝")

                # 使用既有短输入进行预热。
                self._warmup_model()
            else:
                logger.warning("[LocalLLM] 模型已加载到 CPU")
                logger.warning("[LocalLLM]   请检查: CUDA 是否可用, 显存是否充足")

            self._initialized = True
            logger.info("[LocalLLM] 引擎初始化完成")
            return True

        except Exception as e:
            self._init_error = str(e)
            logger.error(f"[LocalLLM] 引擎初始化失败: {e}", exc_info=True)
            # initialize 已持有初始化锁，异常清理只获取推理锁。
            with self._inference_lock:
                self._release_model()
            return False

    @staticmethod
    def _model_load_kwargs(device: str, dtype_name: str) -> dict:
        """统一构造加载参数；显式配置优先，auto 按显存选择量化策略。"""
        from config import DispatchEnvConfig, LLMConfig

        if device not in ("cpu", "cuda", "auto"):
            raise ValueError(f"不支持的推理设备: {device}")
        dtypes = {"bfloat16": torch.bfloat16, "float16": torch.float16, "float32": torch.float32}
        if dtype_name not in dtypes:
            raise ValueError(f"不支持的模型精度: {dtype_name}")
        mode = DispatchEnvConfig.get("llm.local.quantization")
        if mode not in ("auto", "4bit", "none"):
            raise ValueError(f"不支持的量化配置: {mode}")
        gpu_id = LLMConfig.get_llm_device_id() if device != "cpu" else -1
        kwargs = {"trust_remote_code": True, "local_files_only": True, "attn_implementation": "sdpa"}
        if gpu_id == -1 or not torch.cuda.is_available():
            kwargs.update(device_map="cpu", dtype=torch.float32)
            return kwargs
        if gpu_id < 0 or gpu_id >= torch.cuda.device_count():
            gpu_id = max(range(torch.cuda.device_count()), key=lambda i: torch.cuda.mem_get_info(i)[0])
        memory_gb = torch.cuda.get_device_properties(gpu_id).total_memory / 1e9
        full_min = DispatchEnvConfig.get("llm.local.full_precision_min_gb")
        quant_min = DispatchEnvConfig.get("llm.local.quantization_min_gb")
        if mode == "auto" and memory_gb < quant_min:
            kwargs.update(device_map="cpu", dtype=torch.float32)
            return kwargs
        kwargs.update(device_map=f"cuda:{gpu_id}", dtype=dtypes[dtype_name])
        if mode == "4bit" or (mode == "auto" and memory_gb <= full_min):
            from transformers import BitsAndBytesConfig
            double_quant = DispatchEnvConfig.get("llm.local.double_quant")
            if double_quant is None:
                double_quant = memory_gb >= DispatchEnvConfig.get("llm.local.double_quant_min_gb")
            kwargs["quantization_config"] = BitsAndBytesConfig(
                load_in_4bit=True,
                bnb_4bit_compute_dtype=dtypes[dtype_name],
                bnb_4bit_quant_type=DispatchEnvConfig.get("llm.local.quant_type"),
                bnb_4bit_use_double_quant=double_quant,
            )
        logger.info("[LocalLLM] 加载设备=%s, 精度=%s, 量化=%s", kwargs["device_map"], dtype_name,
                    "4bit" if "quantization_config" in kwargs else "none")
        return kwargs

    def _load_lora_adapter(self, adapter_path: str):
        """
        加载 LoRA 适配器权重

        Args:
            adapter_path: LoRA adapter 目录路径
        """
        try:
            from peft import PeftConfig, PeftModel

            # 检查 adapter 权重文件是否存在
            import os
            safetensors_path = os.path.join(adapter_path, "adapter_model.safetensors")
            bin_path = os.path.join(adapter_path, "adapter_model.bin")

            if not os.path.exists(safetensors_path) and not os.path.exists(bin_path):
                logger.warning(
                    f"[LocalLLM] LoRA 适配器权重文件不存在: {adapter_path}\n"
                    f"  期望文件: adapter_model.safetensors 或 adapter_model.bin\n"
                    f"  当前仅有配置文件: {[f for f in os.listdir(adapter_path) if os.path.isfile(os.path.join(adapter_path, f))]}\n"
                    f"  请从训练服务器下载权重文件后重试。\n"
                    f"  系统将仅使用基础模型进行推理。"
                )
                self._lora_loaded = False
                return

            # 检查 adapter_config.json
            config_path = os.path.join(adapter_path, "adapter_config.json")
            if not os.path.exists(config_path):
                logger.warning(f"[LocalLLM] LoRA 配置文件不存在: {config_path}")
                self._lora_loaded = False
                return

            # 读取 adapter 配置
            with open(config_path, 'r', encoding='utf-8') as f:
                adapter_config = json.load(f)
            logger.info(f"[LocalLLM] LoRA 适配器配置: peft_type={adapter_config.get('peft_type')}, "
                        f"r={adapter_config.get('r')}, alpha={adapter_config.get('lora_alpha')}, "
                        f"task_type={adapter_config.get('task_type')}")

            peft_config = PeftConfig.from_pretrained(adapter_path)
            key_mapping = None
            # Qwen3.5 的多模态 checkpoint 与文本加载器使用不同的语言模块前缀。
            if (getattr(self._model.config, "model_type", None) == "qwen3_5_text"
                    and isinstance(peft_config.target_modules, str)
                    and r"model\.language_model" in peft_config.target_modules):
                peft_config.target_modules = peft_config.target_modules.replace(r"model\.language_model", "model")
                key_mapping = {r"^model\.language_model\.": "model."}
            self._model = PeftModel.from_pretrained(
                self._model,
                adapter_path,
                config=peft_config,
                key_mapping=key_mapping,
                is_trainable=False,
            )

            self._lora_loaded = True
            logger.info(f"[LocalLLM] LoRA 适配器加载成功: {adapter_path}")

            # 默认禁用 LoRA, L1 调用时再启用
            self._model.disable_adapter_layers()
            logger.info("[LocalLLM] LoRA 适配器默认禁用, L1 调用时自动启用")

        except ImportError:
            logger.warning("[LocalLLM] peft 未安装, 无法加载 LoRA 适配器。安装命令: pip install peft")
            self._lora_loaded = False
        except Exception as e:
            logger.error(f"[LocalLLM] LoRA 适配器加载失败: {e}", exc_info=True)
            self._lora_loaded = False

    def load_named_adapter(self, adapter_path: str, adapter_name: str = "domain_qa"):
        """Load a separate QA adapter; never replace the existing default L1.

        Loading and verification hold the same locks as model initialization and
        inference. A changed path requires a process restart rather than silently
        serving a previously loaded checkpoint.
        """
        if adapter_name == "default" or not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]*", adapter_name):
            raise ValueError("命名适配器不能使用default或非法名称")
        path = os.path.abspath(adapter_path)
        with inference_guard(self._initialization_lock), inference_guard(self._inference_lock):
            if not self._initialized or not self._lora_loaded:
                raise LoRAUnavailableError("共享引擎须先加载现有L1，不能用QA权重替代L1")
            prior = self._named_adapter_paths.get(adapter_name)
            if prior:
                if prior != path:
                    raise LoRAUnavailableError("命名适配器路径已变更，请重启后端")
                return
            from peft import PeftConfig
            from safetensors import safe_open
            weight_path = os.path.join(path, "adapter_model.safetensors")
            if not os.path.isfile(weight_path) or not os.path.isfile(os.path.join(path, "adapter_config.json")):
                raise LoRAUnavailableError(f"QA适配器缺少权重或配置: {path}")
            try:
                config = PeftConfig.from_pretrained(path)
                mapping = None
                if (getattr(self._model.config, "model_type", None) == "qwen3_5_text"
                        and isinstance(config.target_modules, str)
                        and r"model\.language_model" in config.target_modules):
                    config.target_modules = config.target_modules.replace(r"model\.language_model", "model")
                    mapping = {r"^model\.language_model\.": "model."}
                self._model.add_adapter(adapter_name, config)
                self._model.load_adapter(path, adapter_name=adapter_name, is_trainable=False, key_mapping=mapping)
                state = self._model.state_dict()
                with safe_open(weight_path, framework="pt", device="cpu") as saved:
                    for key in saved.keys():
                        check_budget('QA适配器张量核验')
                        target = key.replace("model.language_model.", "model.")
                        target = target.replace(".lora_A.weight", f".lora_A.{adapter_name}.weight")
                        target = target.replace(".lora_B.weight", f".lora_B.{adapter_name}.weight")
                        expected = saved.get_tensor(key).float()
                        if (target not in state or not torch.isfinite(expected).all()
                                or not torch.equal(state[target].detach().cpu().float(), expected)):
                            raise LoRAUnavailableError(f"QA适配器张量载入比对失败: {key}")
                self._named_adapter_paths[adapter_name] = path
                self._model.eval()
            except Exception as exc:
                if adapter_name in self._model.peft_config:
                    self._model.delete_adapter(adapter_name)
                raise LoRAUnavailableError(f"命名适配器加载失败: {path}: {exc}") from exc
            finally:
                self._model.set_adapter("default")
                self._model.disable_adapter_layers()

    def _select_chat_adapter(self, use_lora, adapter_name=None):
        """Called only under the inference lock; L1 always selects default."""
        if adapter_name and not use_lora:
            raise ValueError("adapter_name须与use_lora=True一起使用")
        if not use_lora:
            if self._lora_loaded:
                self._model.disable_adapter_layers()
            return
        if not self._lora_loaded:
            raise LoRAUnavailableError("L1 LoRA 适配器未加载，请检查适配器路径及加载日志")
        name = adapter_name or "default"
        if name != "default" and name not in self._named_adapter_paths:
            raise LoRAUnavailableError(f"命名适配器未加载: {name}")
        self._model.set_adapter(name)
        self._model.enable_adapter_layers()

    def _resolve_deployed_role(self, use_lora, adapter_name=None):
        """Resolve legacy base calls before acquiring the inference lock.

        Explicit L1/named calls retain their role. A configured deployment
        adapter must load successfully; failure never silently uses the base.
        """
        from config import LLMConfig
        if adapter_name and not use_lora:
            raise ValueError('adapter_name须与use_lora=True一起使用')
        if not use_lora and LLMConfig.GENERAL_ADAPTER_PATH:
            self.load_named_adapter(LLMConfig.GENERAL_ADAPTER_PATH, 'domain_qa')
            return True, 'domain_qa'
        return use_lora, adapter_name

    def _unload_model(self):
        """卸载模型释放显存"""
        with self._initialization_lock, self._inference_lock:
            self._release_model()

    def _release_model(self):
        if self._model is not None:
            del self._model
            self._model = None
        if self._tokenizer is not None:
            del self._tokenizer
            self._tokenizer = None
        if torch.cuda.is_available():
            torch.cuda.empty_cache()
        self._initialized = False
        self._lora_loaded = False
        self._named_adapter_paths.clear()
        self._tokenize_cache.clear()
        logger.info("[LocalLLM] 模型已卸载, 显存已释放")

    # ------------------------------------------------------------------
    # 推理方法
    # ------------------------------------------------------------------

    def _prepare_inputs(self, tokenized) -> tuple:
        """
        将 tokenizer 输出安全转为 (inputs_dict, input_ids_tensor)。

        apply_chat_template 返回值因 tokenizer 实现而异：
        - BatchEncoding (UserDict，非dict子类)  → .input_ids / .attention_mask
        - dict (纯 dict)                        → ["input_ids"] / ["attention_mask"]
        - Tensor                                 → 直接使用

        Returns:
            (inputs: dict, input_ids: torch.Tensor)
            inputs 一定是普通 dict，input_ids 一定是 2D tensor
        """
        if hasattr(tokenized, 'input_ids') and not isinstance(tokenized, dict):
            # BatchEncoding — 转为普通 dict
            tokenized = tokenized.to(self._device)
            result = {"input_ids": tokenized.input_ids}
            try:
                attn = getattr(tokenized, 'attention_mask', None)
                if attn is not None:
                    result["attention_mask"] = attn
            except Exception:
                pass
            return result, result["input_ids"]
        elif isinstance(tokenized, dict):
            # 纯 dict
            result = {}
            for k, v in tokenized.items():
                if hasattr(v, 'to'):
                    result[k] = v.to(self._device)
                else:
                    result[k] = v
            input_ids = result.get("input_ids")
            if input_ids is None:
                input_ids = list(result.values())[0]
            return result, input_ids
        else:
            # Tensor
            t = tokenized.to(self._device)
            return {"input_ids": t}, t

    def _cache_tokenize(self, key: str, inputs: Dict[str, torch.Tensor]):
        """缓存完整输入的 CPU 副本；容量为零时关闭缓存。"""
        if self._tokenize_cache_max_size <= 0:
            return
        self._tokenize_cache[key] = {name: value.cpu().clone() for name, value in inputs.items()}
        self._tokenize_cache.move_to_end(key)
        while len(self._tokenize_cache) > self._tokenize_cache_max_size:
            self._tokenize_cache.popitem(last=False)

    def _optimized_template_tokenize(self, messages: List[Dict[str, str]],
                                      enable_thinking: bool = False) -> tuple:
        """
        优化的 chat template tokenizer: 基于消息内容的 LRU 缓存。

        对于相同的 (system_prompt + user_input) 组合避免重复 tokenize。
        注意: 不做 token 拼接（会破坏 chat template 特殊标记），
        只缓存完整 messages 的 tokenize 结果。

        Returns:
            (inputs_dict, input_ids_tensor) 同 _prepare_inputs
        """
        if not messages:
            tokenized = self._tokenizer.apply_chat_template(
                [], tokenize=True, add_generation_prompt=True,
                enable_thinking=enable_thinking, return_tensors="pt"
            )
            return self._prepare_inputs(tokenized)

        cache_key = json.dumps([enable_thinking, messages], ensure_ascii=False, sort_keys=True)

        cached = self._tokenize_cache.get(cache_key)
        if cached is not None:
            self._tokenize_cache.move_to_end(cache_key)
            inputs = {name: value.to(self._device).clone() for name, value in cached.items()}
            return inputs, inputs["input_ids"]

        # 缓存未命中：标准 tokenize
        tokenized = self._tokenizer.apply_chat_template(
            messages, tokenize=True, add_generation_prompt=True,
            enable_thinking=enable_thinking, return_tensors="pt"
        )
        result, input_ids = self._prepare_inputs(tokenized)
        self._cache_tokenize(cache_key, result)
        return result, input_ids

    def _budgeted_tokenize(self,messages,max_new_tokens,*,tools=None,enable_thinking=False):
        from config import DispatchEnvConfig
        from harness.context_budget import fit_context,current_history_boundary
        policy=DispatchEnvConfig.get('harness.context_total_tokens',16384)
        config=getattr(self._model,'config',None)
        native=getattr(getattr(config,'text_config',config),'max_position_embeddings',None)
        if native is not None and (isinstance(native,bool) or not isinstance(native,int) or native<=0):
            raise ValueError('模型max_position_embeddings无效')
        if isinstance(policy,bool) or not isinstance(policy,int) or policy<=0:raise ValueError('harness.context_total_tokens须为正整数')
        def encode(selected):
            if tools is None:return self._optimized_template_tokenize(selected,enable_thinking=enable_thinking)
            tokenized=self._tokenizer.apply_chat_template(selected,tools=tools or None,tokenize=True,
                add_generation_prompt=True,enable_thinking=False,return_tensors='pt')
            return self._prepare_inputs(tokenized)
        inputs,ids,record=fit_context(messages,encode,total_limit=min(policy,native) if native else policy,
            reserve_tokens=max_new_tokens,protected_from=current_history_boundary())
        record.update(policy_limit=policy,native_limit=native)
        return inputs,ids,record

    def _warmup_model(self):
        """按已有短输入执行预热；实际耗时记录在日志中。"""
        import time as _time
        logger.info("[LocalLLM] 模型预热中...")
        t0 = _time.perf_counter()

        warmup_msg = [{"role": "user", "content": "你好"}]
        with self._inference_lock:
            try:
                tokenized = self._tokenizer.apply_chat_template(
                    warmup_msg,
                    tokenize=True,
                    add_generation_prompt=True,
                    return_tensors="pt",
                )
                inputs, input_ids = self._prepare_inputs(tokenized)

                with torch.inference_mode():
                    # 第一轮：短序列。
                    self._model.generate(
                        **inputs,
                        max_new_tokens=10,
                        temperature=1.0,
                        do_sample=False,
                        pad_token_id=self._tokenizer.eos_token_id,
                        eos_token_id=self._tokenizer.eos_token_id,
                        use_cache=True,
                    )
                    # 第二轮：增加输出长度。
                    self._model.generate(
                        **inputs,
                        max_new_tokens=50,
                        temperature=1.0,
                        do_sample=False,
                        pad_token_id=self._tokenizer.eos_token_id,
                        eos_token_id=self._tokenizer.eos_token_id,
                        use_cache=True,
                    )
                    # 第三轮：显存充足时增加输出长度。
                    # 仅在显存充足时执行 (L2 需要 1024 tokens)
                    _gpu_free_gb = torch.cuda.mem_get_info(0)[0] / 1e9 if torch.cuda.is_available() else 0
                    if _gpu_free_gb > 4.0:
                        self._model.generate(
                            **inputs,
                            max_new_tokens=80,
                            temperature=1.0,
                            do_sample=False,
                            pad_token_id=self._tokenizer.eos_token_id,
                            eos_token_id=self._tokenizer.eos_token_id,
                            use_cache=True,
                        )

                del inputs, input_ids
                if torch.cuda.is_available():
                    torch.cuda.empty_cache()

                elapsed = _time.perf_counter() - t0
                logger.info(f"[LocalLLM] 模型预热完成 ({elapsed:.1f}s)")
            except Exception as e:
                logger.warning(f"[LocalLLM] 模型预热失败 (无关紧要): {e}")

    def _generate_tokens(self, inputs, *, mode, route, context_record, max_new_tokens,
                         temperature, top_p, stop_sequences=None, streamer=None, criteria=None):
        """Run under the caller's inference lock. Streaming adds its own consumer stop signal."""
        from .model_observability import run_generation

        label = {'chat': '对话', 'tools': '工具', 'stream': '流式'}[mode]
        pad_id = self._tokenizer.pad_token_id
        if streamer is not None and pad_id is None:
            pad_id = self._tokenizer.eos_token_id
        options = {
            'max_new_tokens': max_new_tokens,
            'temperature': temperature if temperature > 0 else 1.0,
            'top_p': top_p, 'do_sample': temperature > 0,
            'pad_token_id': pad_id, 'eos_token_id': self._tokenizer.eos_token_id,
            'use_cache': True,
        }
        if stop_sequences:
            options.update(stop_strings=stop_sequences, tokenizer=self._tokenizer)
        if streamer is not None:
            options['streamer'] = streamer
        budget_stop = generation_stopping_criteria()
        if criteria is None:
            criteria = budget_stop
        elif budget_stop is not None:
            criteria.extend(budget_stop)
        if criteria is not None:
            options['stopping_criteria'] = criteria

        check_budget(label + '生成开始')
        with torch.inference_mode():
            outputs = run_generation(
                lambda: self._model.generate(**inputs, **options),
                input_ids=inputs['input_ids'], tokenizer=self._tokenizer, route=route,
                max_new_tokens=max_new_tokens, mode=mode, context_budget=context_record)
        check_budget(label + '生成完成')
        return outputs

    def _restore_default_adapter(self):
        self._model.disable_adapter_layers()
        self._model.set_adapter("default")

    @staticmethod
    def _release_cache_if_low():
        if torch.cuda.is_available() and torch.cuda.mem_get_info(0)[0] < 2e9:
            import gc
            gc.collect()
            torch.cuda.empty_cache()

    def generate_chat(
        self,
        messages: List[Dict[str, str]],
        use_lora: bool = False,
        temperature: float = 0.0,
        max_new_tokens: int = 256,
        top_p: Optional[float] = None,
        enable_thinking: bool = False,
        stop_sequences: Optional[List[str]] = None,
        adapter_name: Optional[str] = None,
    ) -> Tuple[str, str]:
        """
        基于 messages 列表生成回复 (chat 模式)

        Args:
            messages: OpenAI 格式的消息列表 [{"role": "...", "content": "..."}]
            use_lora: True选择L1或显式命名角色；False选择部署适配器，未配置时才用基座
            temperature: 温度参数 (L1=0.0, L4=0.3)
            max_new_tokens: 最大生成 token 数
            top_p: nucleus sampling 参数
            enable_thinking: 是否启用思考模式 (默认关闭)
            stop_sequences: 停止序列列表

        Returns:
            Tuple[str, str]: (生成的文本, 使用的模型标识)
        """
        self._chat_generation_observation.details = {}
        top_p = _resolve_top_p() if top_p is None else top_p
        if not self._initialized:
            raise RuntimeError("LocalLLMEngine 未初始化, 请先调用 initialize()")

        use_lora, adapter_name = self._resolve_deployed_role(use_lora, adapter_name)
        if use_lora and not self._lora_loaded:
            raise LoRAUnavailableError("L1 LoRA 适配器未加载，请检查适配器路径及加载日志")

        model_tag = f"local:{'lora' if (use_lora and self._lora_loaded) else 'base'}"
        if adapter_name:
            model_tag = f"local:{adapter_name}@{self._named_adapter_paths.get(adapter_name, 'unloaded')}"

        with inference_guard(self._inference_lock):
            try:
                # 构建 chat input → 使用缓存优化的 tokenizer
                inputs,input_ids,context_record=self._budgeted_tokenize(messages,max_new_tokens,enable_thinking=enable_thinking)

                # 切换 LoRA 状态 (仅在已加载时生效)
                self._select_chat_adapter(use_lora, adapter_name)

                start_time = time.perf_counter()
                outputs = self._generate_tokens(
                    {"input_ids": input_ids, "attention_mask": inputs.get("attention_mask")},
                    mode='chat', context_record=context_record, max_new_tokens=max_new_tokens,
                    route={'use_lora': use_lora, 'adapter_name': adapter_name, 'model_tag': model_tag},
                    temperature=temperature, top_p=top_p, stop_sequences=stop_sequences)
                # 解码输出
                input_length = input_ids.shape[-1]
                generated_ids = outputs[0][input_length:]
                eos_ids = self._tokenizer.eos_token_id
                eos_ids = eos_ids if isinstance(eos_ids, list) else [eos_ids]
                last_token = int(generated_ids[-1]) if len(generated_ids) else None
                self._chat_generation_observation.details = {
                    "generated_tokens": len(generated_ids), "input_tokens": input_length,
                    "max_new_tokens": max_new_tokens, "last_token": last_token,
                    "truncated": len(generated_ids) >= max_new_tokens and last_token not in eos_ids,
                    "model_tag": model_tag,
                }
                generated_text = self._tokenizer.decode(
                    generated_ids,
                    skip_special_tokens=True,
                    clean_up_tokenization_spaces=False
                )

                # 释放显存: 仅在显存紧张时清理
                del outputs, inputs, input_ids
                self._release_cache_if_low()

                elapsed = time.perf_counter() - start_time
                speed = f"{len(generated_ids) / elapsed:.1f}" if elapsed > 0 else "n/a"
                logger.info(
                    f"[LocalLLM] 生成完成: model={model_tag}, "
                    f"tokens={len(generated_ids)}, time={elapsed:.1f}s, "
                    f"speed={speed} tok/s"
                )
                logger.debug(f"[LocalLLM] 生成文本 (前200字符): {generated_text[:200]}")

                return generated_text, model_tag

            except TimeoutError:
                raise
            except Exception as e:
                logger.error(f"[LocalLLM] 生成失败: {e}", exc_info=True)
                raise RuntimeError(f"本地模型推理失败: {e}") from e
            finally:
                # 确保 LoRA 状态重置
                if self._lora_loaded and use_lora:
                    self._restore_default_adapter()

    def get_last_chat_generation_details(self):
        """Current thread only; preserves the existing (text, tag) return API."""
        return dict(getattr(self._chat_generation_observation, "details", {}))

    def _stream_generate(self, messages, use_lora, temperature, max_new_tokens, top_p, tools=None, adapter_name=None):
        """工作线程持有推理锁，消费者读到队列结束标记后再结束。"""
        from queue import Empty
        from transformers import TextIteratorStreamer, StoppingCriteria, StoppingCriteriaList
        from config import DispatchEnvConfig

        timeout = float(DispatchEnvConfig.get("llm.local.stream_timeout"))
        join_timeout = float(DispatchEnvConfig.get("llm.local.stream_join_seconds"))
        if timeout <= 0 or join_timeout < 0:
            raise ValueError("stream_timeout 必须为正数，stream_join_seconds 不得为负数")
        stop = threading.Event()
        errors = []
        streamer = TextIteratorStreamer(self._tokenizer, skip_prompt=True,
            skip_special_tokens=True, clean_up_tokenization_spaces=False, timeout=timeout)

        class StopRequested(StoppingCriteria):
            def __call__(self, input_ids, scores, **kwargs):
                return torch.full((input_ids.shape[0],), stop.is_set(),
                                  device=input_ids.device, dtype=torch.bool)

        def generate():
            try:
                with inference_guard(self._inference_lock):
                    if stop.is_set():
                        return
                    if use_lora and not self._lora_loaded:
                        raise LoRAUnavailableError("L1 LoRA 适配器未加载，请检查适配器路径及加载日志")
                    try:
                        self._select_chat_adapter(use_lora, adapter_name)
                        inputs, _, context_record = self._budgeted_tokenize(messages, max_new_tokens, tools=tools)
                        self._generate_tokens(
                            inputs, mode='stream', context_record=context_record, max_new_tokens=max_new_tokens,
                            route={'use_lora': use_lora, 'adapter_name': adapter_name},
                            temperature=temperature, top_p=top_p, streamer=streamer,
                            criteria=StoppingCriteriaList([StopRequested()]))
                    finally:
                        if self._lora_loaded and use_lora:
                            self._restore_default_adapter()
            except Exception as exc:
                errors.append(exc)
            finally:
                streamer.on_finalized_text("", stream_end=True)

        from contextvars import copy_context
        # Carry request budget, model observer, stage and history boundary into the worker.
        generation_context = copy_context()
        worker = threading.Thread(target=lambda:generation_context.run(generate), daemon=True, name="local-llm-stream")
        worker.start()
        try:
            try:
                yield from streamer
            except Empty as exc:
                raise TimeoutError(f"本地流式输出等待超过 {timeout}s") from exc
            worker.join(timeout=join_timeout)
            if worker.is_alive():
                raise TimeoutError("本地生成线程尚未结束")
            if errors:
                if isinstance(errors[0], (LoRAUnavailableError, TimeoutError)):
                    raise errors[0]
                raise RuntimeError(f"本地流式生成失败: {errors[0]}") from errors[0]
            check_budget('流式结果返回')
        finally:
            stop.set()
            worker.join(timeout=join_timeout)
            # GPU 原生调用不能由 Python 强制中止；锁由工作线程持有至实际退出。
            if worker.is_alive():
                logger.warning("[LocalLLM] 已请求停止，生成线程仍在退出中")

    def generate_chat_stream(self, messages: List[Dict[str, str]], use_lora: bool = False,
                             temperature: float = 0.0, max_new_tokens: int = 256,
                             top_p: Optional[float] = None, adapter_name: Optional[str] = None):
        """流式对话；关闭生成器时请求在后续 token 边界停止。"""
        if not self._initialized:
            raise RuntimeError("LocalLLMEngine 未初始化，请先调用 initialize()")
        use_lora, adapter_name = self._resolve_deployed_role(use_lora, adapter_name)
        yield from self._stream_generate(messages, use_lora, temperature, max_new_tokens,
                                        _resolve_top_p() if top_p is None else top_p, adapter_name=adapter_name)

    def generate_with_tools(
        self,
        messages: List[Dict[str, Any]],
        tools: List[Dict[str, Any]],
        temperature: float = 0.2,
        max_new_tokens: int = 2048,
    ) -> Dict[str, Any]:
        """
        带工具调用的生成 (L2 ReAct Agent)

        Qwen3.5 原生支持 tools 参数。chat_template 会将 tools 注入 system prompt,
        模型输出包含 <tool_call> XML 块。本方法解析这些块并返回 OpenAI 兼容格式。

        Args:
            messages: OpenAI 格式的消息历史
            tools: 工具定义列表 (OpenAI function calling 格式)
            temperature: 温度参数
            max_new_tokens: 最大生成 token 数

        Returns:
            Dict: {
                "content": str or None,           # 模型文本回复
                "tool_calls": [...],              # 解析后的工具调用
                "assistant_message": {...},       # 可直接追加到 messages
                "response_type": str              # 模型标识
            }
        """
        if not self._initialized:
            raise RuntimeError("LocalLLMEngine 未初始化, 请先调用 initialize()")

        use_lora, adapter_name = self._resolve_deployed_role(False)
        model_tag = (f"local:{adapter_name}@{self._named_adapter_paths[adapter_name]}"
                     if adapter_name else "local:qwen3.5-9b")
        with inference_guard(self._inference_lock):
            try:
                self._select_chat_adapter(use_lora, adapter_name)

                # Qwen3.5 chat_template 原生支持 tools 参数
                # 会自动将 tools 定义以 <tools> JSON 格式注入 system prompt
                inputs,input_ids,context_record=self._budgeted_tokenize(messages,max_new_tokens,tools=tools)

                start_time = time.perf_counter()
                outputs = self._generate_tokens(
                    inputs, mode='tools', context_record=context_record, max_new_tokens=max_new_tokens,
                    route={'use_lora': use_lora, 'adapter_name': adapter_name, 'model_tag': model_tag},
                    temperature=temperature, top_p=_resolve_top_p(), stop_sequences=["<|im_end|>"])
                # 解码输出
                input_length = input_ids.shape[-1]
                generated_ids = outputs[0][input_length:]
                generated_text = self._tokenizer.decode(
                    generated_ids,
                    skip_special_tokens=False,
                    clean_up_tokenization_spaces=False
                )

                # 释放显存: 仅在显存紧张时清理
                del outputs, inputs, input_ids
                self._release_cache_if_low()

                elapsed = time.perf_counter() - start_time
                logger.info(
                    f"[LocalLLM] 工具调用生成完成: tokens={len(generated_ids)}, "
                    f"time={elapsed:.1f}s"
                )
                logger.debug(f"[LocalLLM] 工具调用原始输出: {generated_text[:500]}")

                return self._format_tool_response(generated_text, model_tag)

            except TimeoutError:
                raise
            except Exception as e:
                logger.error(f"[LocalLLM] 工具调用生成失败: {e}", exc_info=True)
                raise RuntimeError(f"本地模型工具调用失败: {e}") from e
            finally:
                if self._lora_loaded:
                    self._restore_default_adapter()

    def generate_with_tools_stream(self, messages: List[Dict[str, Any]],
                                   tools: List[Dict[str, Any]], temperature: float = 0.2,
                                   max_new_tokens: int = 2048, stream_callback: callable = None) -> Dict[str, Any]:
        """部署角色流式工具调用，完整接收文本后统一解析。"""
        if not self._initialized:
            raise RuntimeError("LocalLLMEngine 未初始化，请先调用 initialize()")
        parts = []
        use_lora, adapter_name = self._resolve_deployed_role(False)
        model_tag = (f"local:{adapter_name}@{self._named_adapter_paths[adapter_name]}:stream"
                     if adapter_name else "local:qwen3.5-9b:stream")
        stream = self._stream_generate(messages, use_lora, temperature, max_new_tokens,
                                       _resolve_top_p(), tools=tools or [], adapter_name=adapter_name)
        try:
            for chunk in stream:
                parts.append(chunk)
                if stream_callback:
                    try:
                        stream_callback(chunk)
                    except Exception as exc:
                        logger.debug("[LocalLLM] 输出回调失败: %s", exc)
        finally:
            stream.close()
        return self._format_tool_response("".join(parts), model_tag)

    def _format_tool_response(self, text: str, response_type: str) -> Dict[str, Any]:
        content, tool_calls = self._parse_tool_call_output(text)
        assistant = {"role": "assistant", "content": content}
        if tool_calls:
            assistant["tool_calls"] = [{"id": tc["id"], "type": "function",
                "function": {"name": tc["name"], "arguments": tc["arguments"]}} for tc in tool_calls]
        return {"content": content, "tool_calls": tool_calls,
                "assistant_message": assistant, "response_type": response_type}

    # ------------------------------------------------------------------
    # 输出解析
    # ------------------------------------------------------------------

    def _parse_tool_call_output(self, text: str) -> Tuple[Optional[str], List[Dict[str, Any]]]:
        """
        从模型输出中解析工具调用

        Qwen3.5 tool call 格式:
            <tool_call>
            <function=assess_impact>
            </function>
            </tool_call>

            <tool_call>
            <function=recommend_solver_strategy>
            <parameter=recommended_solver>
            mip
            </parameter>
            <parameter=optimization_objective>
            min_total_delay
            </parameter>
            <parameter=reasoning>
            因为...
            </parameter>
            </function>
            </tool_call>

        Args:
            text: 模型原始输出 (含 special tokens)

        Returns:
            Tuple[Optional[str], List[Dict]]: (content 文本, tool_calls 列表)
        """
        content = text
        tool_calls = []

        # 移除 thinking 块
        think_pattern = r'<think>.*?</think>\s*'
        content = re.sub(think_pattern, '', content, flags=re.DOTALL)
        content = content.strip()

        # 移除 <|im_end|> token
        content = content.replace('<|im_end|>', '').strip()

        # 提取所有 <tool_call> 块
        tc_pattern = r'<tool_call>(.*?)</tool_call>'
        tc_matches = re.findall(tc_pattern, content, flags=re.DOTALL)

        if not tc_matches:
            # 没有工具调用, 检查是否有 JSON 格式的 tool call (兜底)
            return content, []

        # 移除 tool_call 块, 剩余部分是 content
        for match in tc_matches:
            content = content.replace(f'<tool_call>{match}</tool_call>', '')

        content = content.strip() or None

        # 解析每个 tool_call
        from uuid import uuid4
        for tc_text in tc_matches:
            # 提取 function name
            func_match = re.search(r'<function=([^>]+)>', tc_text)
            if not func_match:
                continue
            func_name = func_match.group(1).strip()

            # 提取 parameters
            params = {}
            param_pattern = r'<parameter=([^>]+)>\s*(.*?)\s*</parameter>'
            param_matches = re.findall(param_pattern, tc_text, flags=re.DOTALL)
            for param_name, param_value in param_matches:
                param_name = param_name.strip()
                param_value = param_value.strip()

                # 尝试解析为 JSON
                try:
                    params[param_name] = json.loads(param_value)
                except (json.JSONDecodeError, TypeError):
                    params[param_name] = param_value

            tool_calls.append({
                "id": f"call_local_{uuid4().hex}",
                "name": func_name,
                "arguments": params  # dict (not JSON string) — Qwen chat_template needs dict for |items iteration
            })

        logger.debug(f"[LocalLLM] 解析到 {len(tool_calls)} 个工具调用: "
                     f"{[tc['name'] for tc in tool_calls]}")

        return content, tool_calls

    def _parse_json_output(self, text: str) -> Dict[str, Any]:
        """
        从模型输出中提取 JSON (L1/L4 使用)

        支持格式:
          1. 纯 JSON: {"scene_category": "突发故障", ...}
          2. Markdown 代码块: ```json {...} ```
          3. 带前缀文本: 根据输入...{"scene_category": ...}

        Args:
            text: 模型原始输出

        Returns:
            Dict: 解析后的 JSON 字典 (失败返回空字典)
        """
        if not text:
            return {}

        # 1. 移除 thinking 块
        text = re.sub(r'<think>.*?</think>\s*', '', text, flags=re.DOTALL)

        # 2. 尝试提取 ```json 代码块
        json_block_match = re.search(r'```json\s*(.*?)\s*```', text, flags=re.DOTALL)
        if json_block_match:
            try:
                return json.loads(json_block_match.group(1).strip())
            except json.JSONDecodeError:
                pass

        # 3. 尝试提取 ``` 代码块
        code_block_match = re.search(r'```\s*(.*?)\s*```', text, flags=re.DOTALL)
        if code_block_match:
            try:
                return json.loads(code_block_match.group(1).strip())
            except json.JSONDecodeError:
                pass

        # 4. 尝试找到第一个完整的 JSON 对象
        brace_start = text.find('{')
        if brace_start != -1:
            brace_end = self._find_matching_brace(text, brace_start)
            if brace_end > brace_start:
                json_str = text[brace_start:brace_end + 1]
                try:
                    return json.loads(json_str)
                except json.JSONDecodeError:
                    pass

        # 5. 全部失败
        logger.warning(f"[LocalLLM] 无法从输出中解析 JSON: {text[:200]}")
        return {}

    @staticmethod
    def _find_matching_brace(text: str, start: int) -> int:
        """找到匹配的右大括号"""
        count = 0
        in_string = False
        string_char = None
        for i in range(start, len(text)):
            char = text[i]
            if not in_string:
                if char in '"\'':
                    in_string = True
                    string_char = char
                elif char == '{':
                    count += 1
                elif char == '}':
                    count -= 1
                    if count == 0:
                        return i
            else:
                if char == string_char and text[i - 1] != '\\':
                    in_string = False
                    string_char = None
        return -1

    # ------------------------------------------------------------------
    # 状态查询
    # ------------------------------------------------------------------

    @property
    def is_initialized(self) -> bool:
        return self._initialized

    @property
    def is_lora_loaded(self) -> bool:
        return self._lora_loaded

    @property
    def device_info(self) -> Dict[str, Any]:
        return {
            "initialized": self._initialized,
            "lora_loaded": self._lora_loaded,
            "device": str(self._device) if self._device else "N/A",
            "base_model_path": self._base_model_path or "N/A",
            "lora_adapter_path": self._lora_adapter_path or "N/A",
            "gpu_memory_allocated_gb": (
                torch.cuda.memory_allocated() / 1e9 if torch.cuda.is_available() else 0
            ),
            "gpu_memory_reserved_gb": (
                torch.cuda.memory_reserved() / 1e9 if torch.cuda.is_available() else 0
            ),
        }


# ------------------------------------------------------------------
# 便捷函数
# ------------------------------------------------------------------

def get_local_engine() -> LocalLLMEngine:
    """获取通用推理引擎单例 (聊天/查询/L2/L4)"""
    return LocalLLMEngine.get_instance()


def init_local_engine(
    base_model_path: Optional[str] = None,
    lora_adapter_path: Optional[str] = None,
    device: Optional[str] = None,
    torch_dtype: Optional[str] = None
) -> bool:
    """
    初始化本地推理引擎 (从 config 调用)

    Args:
        base_model_path: 基础模型路径
        lora_adapter_path: LoRA 适配器路径
        device: 推理设备
        torch_dtype: 模型精度

    Returns:
        bool: 初始化是否成功
    """
    from config import LLMConfig
    base_model_path = LLMConfig.LOCAL_BASE_MODEL_PATH if base_model_path is None else base_model_path
    lora_adapter_path = LLMConfig.LOCAL_LORA_ADAPTER_PATH if lora_adapter_path is None else lora_adapter_path
    device = LLMConfig.LOCAL_DEVICE if device is None else device
    torch_dtype = LLMConfig.LOCAL_TORCH_DTYPE if torch_dtype is None else torch_dtype
    engine = get_local_engine()
    if engine.is_initialized:
        return True
    return engine.initialize(
        base_model_path=base_model_path,
        lora_adapter_path=lora_adapter_path,
        device=device,
        torch_dtype=torch_dtype
    )


