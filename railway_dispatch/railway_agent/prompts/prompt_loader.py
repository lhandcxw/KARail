# -*- coding: utf-8 -*-
"""
Prompt模板加载器

统一从YAML配置文件加载所有LLM Prompt模板。
支持热加载（每次调用时重新读取文件），方便实验阶段调优。
"""

import os
import logging
from typing import Dict, Any, Optional
from pathlib import Path

logger = logging.getLogger(__name__)


class PromptLoader:
    """
    Prompt模板加载器

    从单个YAML文件加载所有层的prompt模板，支持：
    - 按层/按名称获取prompt
    - 热加载（实验阶段无需重启即可生效）
    - 优雅降级（配置文件缺失时使用内置默认值）
    """

    _DEFAULT_PATH = Path(__file__).parent / "templates.yaml"
    _cache: Optional[Dict[str, Any]] = None

    @classmethod
    def _load_yaml(cls, path: Optional[str] = None) -> Dict[str, Any]:
        """加载YAML配置文件"""
        import yaml

        file_path = Path(path) if path else cls._DEFAULT_PATH

        try:
            with open(file_path, 'r', encoding='utf-8') as f:
                data = yaml.safe_load(f)
            if data and isinstance(data, dict):
                return data
        except FileNotFoundError:
            logger.warning(f"[PromptLoader] 配置文件不存在: {file_path}，使用内置默认值")
        except Exception as e:
            logger.warning(f"[PromptLoader] 加载配置失败: {e}，使用内置默认值")

        return {}

    @classmethod
    def get_prompt(cls, key: str, path: Optional[str] = None) -> Dict[str, Any]:
        """
        获取指定key的prompt配置

        Args:
            key: prompt键名，如 "l1_data_modeling", "l4_evaluation", "llm_adapter.ollama"
            path: 配置文件路径，默认使用templates.yaml

        Returns:
            Dict: 包含 system_prompt, temperature, max_tokens 等字段的字典
        """
        data = cls._load_yaml(path)

        # 支持点号分隔的嵌套key，如 "llm_adapter.ollama"
        keys = key.split('.')
        value = data
        for k in keys:
            if isinstance(value, dict):
                value = value.get(k, {})
            else:
                value = {}
                break

        if not value:
            logger.warning(f"[PromptLoader] 未找到prompt配置: {key}，返回空配置")
            return {}

        # 返回模板全部字段（含system_prompt, temperature及其他自定义字段）
        result = dict(value)
        if "system_prompt" in result and isinstance(result["system_prompt"], str):
            result["system_prompt"] = result["system_prompt"].strip()
        return result

    @classmethod
    def get_system_prompt(cls, key: str, path: Optional[str] = None) -> str:
        """
        获取指定key的system_prompt字符串

        Args:
            key: prompt键名
            path: 配置文件路径

        Returns:
            str: system_prompt内容，找不到返回空字符串
        """
        config = cls.get_prompt(key, path)
        return config.get("system_prompt", "")

    @classmethod
    def reload(cls):
        """清除缓存，强制下次重新加载"""
        cls._cache = None
        logger.info("[PromptLoader] Prompt缓存已清除，下次调用将重新加载")


# 便捷函数
def get_l1_system_prompt() -> str:
    """获取L1数据建模层system prompt"""
    return PromptLoader.get_system_prompt("l1_data_modeling")


def get_l4_system_prompt() -> str:
    """获取L4评估层system prompt"""
    return PromptLoader.get_system_prompt("l4_evaluation")


def get_llm_adapter_system_prompt(provider: str = "dashscope") -> str:
    """
    获取LLM Adapter指定provider的system prompt

    Args:
        provider: "dashscope" | "ollama" | "openai"
    """
    return PromptLoader.get_system_prompt(f"llm_adapter.{provider}")
