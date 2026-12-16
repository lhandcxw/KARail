# -*- coding: utf-8 -*-
"""本地稠密文本嵌入：设备与编码参数统一配置，单条编码使用 LRU 缓存。"""

import logging
import threading
import time
from typing import List, Optional, Union
import os

import numpy as np
from config import DispatchEnvConfig

logger = logging.getLogger(__name__)


class LocalEmbedder:
    """
    本地嵌入引擎 (单例模式)

    使用方式:
        embedder = LocalEmbedder.get_instance()
        embedder.initialize()

        # 单条编码
        vec = embedder.encode("大风天气限速处置")  # -> np.ndarray (1024,)

        # 批量编码
        vecs = embedder.encode_batch(["文本1", "文本2", ...])  # -> np.ndarray (N, 1024)

        # 相似度计算
        sim = embedder.similarity(vec1, vec2)  # -> float (0~1)
    """

    _instance: Optional["LocalEmbedder"] = None
    _lock = threading.Lock()

    def __init__(self):
        self._model = None
        self._init_lock = threading.Lock()
        self._initialized = False
        self._index_identity = None
        self._device = self._resolve_device()
        self._model_name = "BAAI/bge-m3"
        self._dim = 1024
        self._max_length = DispatchEnvConfig.get("rag.embedding.max_length")
        self._batch_size = DispatchEnvConfig.get("rag.embedding.batch_size")
        self._normalize = True
        # P3优化：嵌入缓存（LRU，最多512条，热点查询近零延迟）
        self._cache = {}
        self._cache_max = DispatchEnvConfig.get("rag.embedding.cache_size")
        self._cache_hits = 0
        self._cache_misses = 0

    @staticmethod
    def _resolve_device() -> str:
        """解析嵌入模型推理设备，支持自适应 GPU 选择"""
        try:
            import torch
            if not torch.cuda.is_available():
                return "cpu"
            n_gpus = torch.cuda.device_count()
            try:
                from config import LLMConfig
                embed_id = LLMConfig.get_embed_device_id()
            except Exception:
                embed_id = -2  # 回退到自动检测

            # -2: 自动检测 → 选空闲显存次多的 GPU（避开 LLM 所在 GPU）
            if embed_id == -2:
                if n_gpus == 0:
                    return "cpu"
                # 扫描所有 GPU，按空闲显存降序
                gpu_free = [(i, torch.cuda.mem_get_info(i)[0])
                           for i in range(n_gpus)]
                gpu_free.sort(key=lambda x: x[1], reverse=True)
                if len(gpu_free) >= 2:
                    best = gpu_free[1][0]  # 次空闲 GPU（最优的留给 LLM）
                else:
                    best = gpu_free[0][0]  # 单卡共享
                gpu_name = torch.cuda.get_device_name(best)
                free_gb = torch.cuda.mem_get_info(best)[0] / 1e9
                logger.info(f"[Embedder] 自动选择: GPU {best} ({gpu_name}, {free_gb:.1f}GB free)")
                return f"cuda:{best}"

            # -1: 强制 CPU
            if embed_id == -1:
                logger.info("[Embedder] EMBED_DEVICE_ID=-1, 使用 CPU 模式")
                return "cpu"

            # >=0: 固定指定 GPU
            if embed_id >= 0 and n_gpus > embed_id:
                gpu_name = torch.cuda.get_device_name(embed_id)
                free_gb = torch.cuda.mem_get_info(embed_id)[0] / 1e9
                logger.info(f"[Embedder] 指定 GPU {embed_id} ({gpu_name}, {free_gb:.1f}GB free) 用于嵌入模型")
                return f"cuda:{embed_id}"

            # 无效 ID → 自动回退
            if n_gpus == 1:
                logger.info("[Embedder] 单卡环境，嵌入模型与 LLM 共享 GPU 0")
            else:
                logger.warning(f"[Embedder] EMBED_DEVICE_ID={embed_id} 无效, 自动回退到 GPU 0")
            return "cuda"
        except ImportError:
            return "cpu"

    # ------------------------------------------------------------------
    # 单例管理
    # ------------------------------------------------------------------

    @classmethod
    def get_instance(cls) -> "LocalEmbedder":
        if cls._instance is not None:
            return cls._instance
        with cls._lock:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance

    @classmethod
    def reset_instance(cls):
        with cls._lock:
            if cls._instance is not None:
                del cls._instance
                cls._instance = None
                if cls._gpu_available():
                    import torch
                    torch.cuda.empty_cache()

    # ------------------------------------------------------------------
    # 模型加载
    # ------------------------------------------------------------------

    def initialize(
        self,
        model_name: str = "BAAI/bge-m3",
        device: Optional[str] = None,
        use_fp16: Optional[bool] = None,
        max_length: Optional[int] = None
    ) -> bool:
        """
        初始化嵌入模型

        Args:
            model_name: HuggingFace 模型名或本地路径
            device: 推理设备 (None=自动)
            use_fp16: 是否使用 fp16 精度
            max_length: 最大输入长度

        Returns:
            bool: 是否初始化成功
        """
        with self._init_lock:
            return self._initialize(model_name, device, use_fp16, max_length)

    def _initialize(self, model_name, device, use_fp16, max_length):
        if self._initialized:
            return True

        use_fp16 = DispatchEnvConfig.get("rag.embedding.use_fp16") if use_fp16 is None else use_fp16
        max_length = self._max_length if max_length is None else max_length
        self._model_name = model_name
        self._max_length = max_length
        if device:
            self._device = device

        try:
            from sentence_transformers import SentenceTransformer

            logger.info(f"[Embedder] 加载模型: {model_name}, device={self._device}")

            start = time.time()

            # 构建模型参数
            model_kwargs = {}
            tokenizer_kwargs = {}
            if self._device.startswith("cuda") and use_fp16:
                model_kwargs = {"torch_dtype": "float16"}

            # 强制离线模式，避免 HF 联网超时
            import os as _os
            _os.environ.setdefault("HF_HUB_OFFLINE", "1")
            _os.environ.setdefault("TRANSFORMERS_OFFLINE", "1")

            self._model = SentenceTransformer(
                model_name,
                device=self._device,
                model_kwargs=model_kwargs if model_kwargs else None,
                tokenizer_kwargs=tokenizer_kwargs,
                trust_remote_code=True,
                local_files_only=True
            )

            # 设置最大长度
            self._model.max_seq_length = max_length
            dimension = self._model.get_embedding_dimension()
            if not isinstance(dimension, int) or dimension <= 0:
                raise ValueError("嵌入模型未返回有效维度")
            self._dim = dimension

            load_time = time.time() - start
            self._initialized = True

            logger.info(
                f"[Embedder] 模型加载完成: {model_name}, "
                f"device={self._device}, time={load_time:.1f}s, "
                f"dim={self._model.get_embedding_dimension()}"
            )
            return True

        except ImportError:
            logger.error("[Embedder] sentence-transformers 未安装: pip install sentence-transformers")
            self._initialized = False
            return False
        except Exception as e:
            logger.error(f"[Embedder] 初始化失败: {e}", exc_info=True)
            self._initialized = False
            return False

    # ------------------------------------------------------------------
    # 编码接口
    # ------------------------------------------------------------------

    def encode(
        self,
        text: str,
        normalize: bool = True,
        show_progress: bool = False
    ) -> np.ndarray:
        """
        单条文本编码

        Args:
            text: 输入文本
            normalize: 是否 L2 归一化
            show_progress: 是否显示进度条

        Returns:
            np.ndarray: 嵌入向量 (dim,)
        """
        if not self._initialized:
            raise RuntimeError("LocalEmbedder 未初始化")
        if not text or not text.strip():
            return np.zeros(self._dim, dtype=np.float32)

        # P3优化：LRU缓存 — 热点文本（系统提示词、模板等）近零延迟
        cache_key = (text, normalize)
        with self._lock:
            if cache_key in self._cache:
                self._cache_hits += 1
                self._cache[cache_key] = self._cache.pop(cache_key)
                return self._cache[cache_key].copy()

        self._cache_misses += 1
        embedding = self._model.encode(
            text,
            normalize_embeddings=normalize,
            show_progress_bar=show_progress,
            batch_size=1
        )
        result = embedding.astype(np.float32)

        # 存入缓存（线程安全），超过上限时淘汰最旧的条目
        with self._lock:
            if self._cache_max > 0:
                if len(self._cache) >= self._cache_max:
                    oldest = next(iter(self._cache))
                    del self._cache[oldest]
                self._cache[cache_key] = result.copy()

        # 每256次miss输出一次缓存统计
        if self._cache_hits + self._cache_misses > 0 and (self._cache_hits + self._cache_misses) % 256 == 0:
            total = self._cache_hits + self._cache_misses
            logger.debug(f"[Embedder] 缓存统计: hits={self._cache_hits}, misses={self._cache_misses}, "
                         f"hit_rate={self._cache_hits/total*100:.1f}%, size={len(self._cache)}")

        return result

    def encode_batch(
        self,
        texts: List[str],
        normalize: bool = True,
        batch_size: Optional[int] = None,
        show_progress: bool = False
    ) -> np.ndarray:
        """
        批量文本编码

        Args:
            texts: 文本列表
            normalize: 是否 L2 归一化
            batch_size: 批次大小 (None=使用默认 32)
            show_progress: 是否显示进度条

        Returns:
            np.ndarray: 嵌入向量矩阵 (N, dim)
        """
        if not self._initialized:
            raise RuntimeError("LocalEmbedder 未初始化")
        if not texts:
            return np.zeros((0, self._dim), dtype=np.float32)

        bs = batch_size or self._batch_size

        start = time.time()
        embeddings = self._model.encode(
            texts,
            normalize_embeddings=normalize,
            show_progress_bar=show_progress,
            batch_size=bs,
            convert_to_numpy=True
        )
        elapsed = time.time() - start

        if len(texts) > 1:
            logger.debug(
                f"[Embedder] 批量编码: {len(texts)} 条, "
                f"time={elapsed:.2f}s, speed={len(texts)/elapsed:.0f} docs/s"
            )

        return embeddings.astype(np.float32)

    # ------------------------------------------------------------------
    # 相似度计算
    # ------------------------------------------------------------------

    def similarity(self, a: np.ndarray, b: np.ndarray) -> float:
        """
        余弦相似度 (假设向量已归一化，直接用点积)

        Args:
            a, b: 嵌入向量

        Returns:
            float: 相似度 (-1 ~ 1, 归一化时为 0~1)
        """
        return float(np.dot(a, b))

    # ------------------------------------------------------------------
    # 属性
    # ------------------------------------------------------------------

    @property
    def dim(self) -> int:
        return self._dim

    @property
    def index_identity(self) -> dict:
        """当前加载模型与编码参数的身份；权重变更后须重启并重建索引。"""
        from copy import deepcopy
        from railway_agent.rag.index_manifest import embedding_identity
        with self._init_lock:
            if not self._initialized:
                raise RuntimeError("嵌入模型尚未初始化")
            if self._index_identity is None:
                dtype = str(next(self._model.parameters()).dtype)
                self._index_identity = embedding_identity(self._model_name, self._dim, self._max_length, dtype)
            return deepcopy(self._index_identity)

    @property
    def is_initialized(self) -> bool:
        return self._initialized

    @property
    def device(self) -> str:
        return self._device


# ------------------------------------------------------------------
# 便捷函数
# ------------------------------------------------------------------

def get_embedder() -> LocalEmbedder:
    """获取嵌入引擎单例"""
    return LocalEmbedder.get_instance()


def init_embedder(
    model_name: Optional[str] = None,
    device: Optional[str] = None,
    use_fp16: Optional[bool] = None
) -> bool:
    """初始化嵌入引擎（自动检测 GPU，不回退 CPU）"""
    if model_name is None:
        try:
            from config import LLMConfig
            model_name = LLMConfig.LOCAL_EMBED_MODEL_PATH
        except Exception:
            model_name = "BAAI/bge-m3"  # 最终回退：从 HuggingFace 下载

    embedder = get_embedder()
    if embedder.is_initialized:
        return True

    # 自动检测 GPU 设备，不回退 CPU
    if device is None:
        device = embedder._resolve_device()

    ok = embedder.initialize(model_name=model_name, device=device, use_fp16=use_fp16)
    if not ok:
        import sys
        print(f"[Embedder] GPU 加载失败，不执行 CPU 回退", file=sys.stderr)
    return ok
