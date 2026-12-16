# -*- coding: utf-8 -*-
"""
FAISS 向量存储
===============
为知识库文档提供高效的稠密向量检索。

特性:
  - FAISS IndexFlatIP (内积, 适配归一化向量的余弦相似度)
  - 批量插入与搜索
  - 元数据关联 (文档 ID, 来源, 分类)
  - 磁盘持久化 (索引 + 元数据)
  - 增量更新支持

使用方式:
    store = VectorStore(dim=1024)
    store.add(vectors, metadata_list)
    results = store.search(query_vec, top_k=5)
    store.save("knowledge.index", "metadata.json")
    store.load("knowledge.index", "metadata.json")
"""

import json
import logging
import os
import time
from copy import deepcopy
from typing import Any, Dict, List, Optional, Tuple

import numpy as np

logger = logging.getLogger(__name__)


class VectorStore:
    """
    FAISS 向量存储

    存储格式:
      - 索引文件: {name}.index (FAISS 二进制)
      - 元数据文件: {name}.meta.json (JSON)
    """

    def __init__(self, dim: int = 1024):
        """
        初始化向量存储

        Args:
            dim: 向量维度 (BGE-M3 默认 1024)
        """
        self._dim = dim
        self._index = None
        self._metadata: List[Dict[str, Any]] = []
        self._use_gpu = False
        self._gpu_res = None
        self._gpu_warned = False  # 每个实例仅警告一次 GPU 不可用

        # 检测 faiss 是否真正支持 GPU（不能仅依赖 torch.cuda.is_available()）
        try:
            import torch
            if torch.cuda.is_available():
                import faiss
                # 抑制 FAISS 加载日志噪音（AVX512/AVX2 等 INFO 消息）
                import logging as _logging
                _logging.getLogger('faiss.loader').setLevel(_logging.WARNING)
                if hasattr(faiss, 'StandardGpuResources') and hasattr(faiss, 'index_cpu_to_gpu'):
                    self._use_gpu = True
                else:
                    logger.debug("[VectorStore] faiss-cpu 已安装, GPU 加速不可用, 使用 CPU 模式")
        except ImportError:
            pass

    # ------------------------------------------------------------------
    # 初始化
    # ------------------------------------------------------------------

    def _create_index(self, dim: int):
        """创建 FAISS 索引"""
        import faiss

        # IndexFlatIP: 内积索引，配合归一化向量 = 余弦相似度
        index = faiss.IndexFlatIP(dim)

        # GPU 加速
        if self._use_gpu:
            try:
                self._gpu_res = faiss.StandardGpuResources()
                index = faiss.index_cpu_to_gpu(self._gpu_res, 0, index)
                logger.info(f"[VectorStore] FAISS GPU 索引已创建, dim={dim}")
            except Exception as e:
                if not self._gpu_warned:
                    logger.warning(f"[VectorStore] GPU 索引创建失败, 回退 CPU: {e}")
                    self._gpu_warned = True
                self._use_gpu = False

        self._index = index

    @property
    def size(self) -> int:
        return len(self._metadata) if self._metadata is not None else 0

    def metadata_snapshot(self) -> List[Dict[str, Any]]:
        """复制已加载的索引元数据，隔离关键词检索端对嵌套字段的修改。"""
        return deepcopy(self._metadata)

    @property
    def dim(self) -> int:
        return self._dim

    # ------------------------------------------------------------------
    # 数据操作
    # ------------------------------------------------------------------

    def add(
        self,
        vectors: np.ndarray,
        metadata_list: List[Dict[str, Any]]
    ):
        """
        添加向量和元数据

        Args:
            vectors: 向量矩阵 (N, dim)
            metadata_list: 元数据列表 [{id, source, category, text, ...}, ...]
        """
        vectors = np.asarray(vectors, dtype=np.float32)
        if vectors.ndim != 2 or vectors.shape[1] != self._dim:
            raise ValueError(f"向量必须是 (N, {self._dim}) 矩阵")
        if not isinstance(metadata_list, list) or len(metadata_list) != len(vectors) or not all(isinstance(item, dict) for item in metadata_list):
            raise ValueError("元数据列表必须与向量逐条对应")
        if not np.isfinite(vectors).all():
            raise ValueError("向量包含非有限值")
        if len(vectors) == 0:
            return

        if self._index is None:
            self._create_index(vectors.shape[1])

        # L2 归一化 (配合 IndexFlatIP 做余弦相似度)
        vectors = vectors.astype(np.float32)
        faiss_norm = np.linalg.norm(vectors, axis=1, keepdims=True)
        faiss_norm = np.maximum(faiss_norm, 1e-12)  # 避免除零
        vectors = vectors / faiss_norm

        start = time.time()
        self._index.add(vectors)
        self._metadata.extend(deepcopy(metadata_list))
        elapsed = time.time() - start

        logger.debug(
            f"[VectorStore] 添加 {len(vectors)} 条向量, "
            f"time={elapsed:.3f}s, total={self.size}"
        )

    def search(
        self,
        query_vec: np.ndarray,
        top_k: int = 5,
        min_score: float = 0.0
    ) -> List[Dict[str, Any]]:
        """
        搜索 top-K 最相似向量

        Args:
            query_vec: 查询向量 (dim,) 或 (1, dim)
            top_k: 返回数量
            min_score: 最小相似度阈值 (0~1)

        Returns:
            List[Dict]: [{"score": 0.95, "metadata": {...}}, ...]
        """
        if self._index is None or self.size == 0:
            return []

        if isinstance(top_k, bool) or not isinstance(top_k, int) or top_k < 0:
            raise ValueError("top_k 必须为非负整数")
        if top_k == 0:
            return []
        k = min(top_k, self.size)

        # 归一化查询向量
        query_vec = np.asarray(query_vec, dtype=np.float32)
        if query_vec.ndim == 1:
            query_vec = query_vec.reshape(1, -1)
        if query_vec.shape != (1, self._dim) or not np.isfinite(query_vec).all():
            raise ValueError(f"查询向量必须是有限的 ({self._dim},) 或 (1, {self._dim}) 向量")
        query_norm = np.linalg.norm(query_vec, axis=1, keepdims=True)
        query_norm = np.maximum(query_norm, 1e-12)
        query_vec = query_vec / query_norm

        scores, indices = self._index.search(query_vec, k)

        results = []
        for score, idx in zip(scores[0], indices[0]):
            if idx < 0 or idx >= len(self._metadata):
                continue
            # 单位向量内积为余弦相似度；此处将负分裁剪为 0。
            normalized_score = max(0.0, min(1.0, float(score)))
            if normalized_score < min_score:
                continue
            results.append({
                "score": round(normalized_score, 4),
                "metadata": deepcopy(self._metadata[idx])
            })

        return results

    # ------------------------------------------------------------------
    # 持久化
    # ------------------------------------------------------------------

    def save(self, index_path: str, meta_path: Optional[str] = None):
        """
        保存向量索引和元数据

        Args:
            index_path: FAISS 索引文件路径 (.index)
            meta_path: 元数据 JSON 路径 (None=同目录同名 .meta.json)
        """
        if self._index is None:
            logger.warning("[VectorStore] 索引为空, 跳过保存")
            return

        import faiss

        # 如果索引在 GPU 上，先移回 CPU
        if self._use_gpu and self._gpu_res is not None:
            cpu_index = faiss.index_gpu_to_cpu(self._index)
        else:
            cpu_index = self._index

        faiss.write_index(cpu_index, index_path)
        logger.info(f"[VectorStore] 索引已保存: {index_path} ({self.size} 条)")

        # 保存元数据
        if meta_path is None:
            meta_path = index_path.replace(".index", ".meta.json")
        with open(meta_path, "w", encoding="utf-8") as f:
            json.dump(self._metadata, f, ensure_ascii=False, indent=2)
        logger.info(f"[VectorStore] 元数据已保存: {meta_path}")

    def load(self, index_path: str, meta_path: Optional[str] = None, expected_identity: Optional[dict] = None):
        """
        加载向量索引和元数据

        Args:
            index_path: FAISS 索引文件路径
            meta_path: 元数据 JSON 路径 (None=同目录同名 .meta.json)
        """
        import faiss

        if not os.path.exists(index_path):
            logger.warning(f"[VectorStore] 索引文件不存在: {index_path}")
            return False

        if meta_path is None:
            meta_path = index_path.replace(".index", ".meta.json")
        if not os.path.exists(meta_path):
            logger.warning("[VectorStore] 元数据文件不存在: %s", meta_path)
            return False
        if expected_identity is not None:
            from railway_agent.rag.index_manifest import validate_index_manifest
            validate_index_manifest(index_path, meta_path, expected_identity)
        with open(meta_path, "r", encoding="utf-8") as f:
            metadata = json.load(f)
        cpu_index = faiss.read_index(index_path)
        if cpu_index.d != self._dim:
            raise ValueError(f"索引维度 {cpu_index.d} 与嵌入维度 {self._dim} 不一致")
        if not isinstance(metadata, list) or len(metadata) != cpu_index.ntotal or not all(isinstance(item, dict) for item in metadata):
            raise ValueError("索引与元数据数量或结构不一致")

        # 完整校验后再更新当前实例。
        if self._use_gpu:
            try:
                self._gpu_res = faiss.StandardGpuResources()
                self._index = faiss.index_cpu_to_gpu(self._gpu_res, 0, cpu_index)
            except Exception:
                logger.warning("[VectorStore] GPU 索引加载失败, 使用 CPU")
                self._index = cpu_index
                self._use_gpu = False
        else:
            self._index = cpu_index
        self._metadata = metadata

        logger.info(
            f"[VectorStore] 索引已加载: {index_path} "
            f"({self.size} 条, dim={self._index.d})"
        )
        return True

    def clear(self):
        """清空存储"""
        if self._index is not None:
            self._index.reset()
        self._metadata = []


# ------------------------------------------------------------------
# 预计算工具
# ------------------------------------------------------------------

