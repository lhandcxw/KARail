# -*- coding: utf-8 -*-
"""
vLLM 推理服务管理器
====================
负责 vLLM 服务的启动、健康检查、停止。

架构:
  - 单例管理 vLLM 子进程
  - OpenAI 兼容 API (http://localhost:8000/v1)
  - 自动检测已有 vLLM 进程 (避免重复启动)

使用方式:
    from railway_agent.adapters.vllm_service import VLLMServiceManager
    mgr = VLLMServiceManager.get_instance()
    mgr.ensure_running()  # 阻塞直到服务就绪
    # ... 使用 OpenAI 客户端调用 http://localhost:8000/v1 ...
    mgr.stop()  # 可选: 实验结束后释放 GPU
"""

import logging
import os
import subprocess
import time
import json
import signal
import socket
import sys
import shlex
import threading
from pathlib import PureWindowsPath
from typing import Optional, Dict, Any
from urllib.request import urlopen, Request
from urllib.error import URLError
from config import DispatchEnvConfig, LLMConfig

logger = logging.getLogger(__name__)


def _stream_process_logs(process):
    """持续读取服务输出，避免未消费的 PIPE 阻塞子进程。"""
    def consume():
        try:
            for line in process.stdout:
                logger.info("[vLLM] %s", line.rstrip())
        except (OSError, ValueError) as exc:
            logger.debug("[vLLM] 输出读取结束: %s", exc)
    threading.Thread(target=consume, daemon=True, name="vllm-output").start()


def _wsl_path(path: str) -> str:
    windows = PureWindowsPath(path)
    if not windows.is_absolute() or len(windows.drive) != 2 or windows.drive[1] != ":":
        raise ValueError(f"WSL 自动启动需要本地盘符绝对路径: {path}")
    return f"/mnt/{windows.drive[0].lower()}/" + "/".join(windows.parts[1:])


def _wsl_launch_script(command: list, env_name: str) -> str:
    quoted_env = shlex.quote(env_name)
    candidates = [f'"$HOME"/{prefix}{quoted_env}/bin/activate' for prefix in (
        "miniconda3/envs/", "anaconda3/envs/", "miniforge3/envs/", "")]
    candidates.append(f"/opt/conda/envs/{quoted_env}/bin/activate")
    return (f"for activate in {' '.join(candidates)}; do "
            'if [ -f "$activate" ] && source "$activate"; then break; fi; done; '
            "exec " + shlex.join(command))


class VLLMServiceManager:
    """
    vLLM 推理服务单例管理器

    职责:
      1. 启动 vLLM OpenAI-compatible server
      2. 健康检查 (轮询 /v1/models 直到响应)
      3. 优雅停止 (SIGTERM → SIGKILL)
      4. GPU 显存状态查询
    """

    _instance: Optional["VLLMServiceManager"] = None

    # ──── 默认配置 ────
    DEFAULT_HOST = DispatchEnvConfig.get("llm.vllm.server.host")
    DEFAULT_PORT = DispatchEnvConfig.get("llm.vllm.server.port")
    DEFAULT_MODEL_NAME = LLMConfig.VLLM_BASE_MODEL
    DEFAULT_GPU_MEMORY_UTILIZATION = DispatchEnvConfig.get("llm.vllm.server.gpu_memory_utilization")
    DEFAULT_MAX_MODEL_LEN = DispatchEnvConfig.get("llm.vllm.server.max_model_len")
    DEFAULT_DTYPE = DispatchEnvConfig.get("llm.vllm.server.dtype")
    DEFAULT_MAX_NUM_SEQS = DispatchEnvConfig.get("llm.vllm.server.max_num_seqs")
    DEFAULT_ENABLE_PREFIX_CACHING = DispatchEnvConfig.get("llm.vllm.server.enable_prefix_caching")

    # ──── 超时配置 ────
    STARTUP_TIMEOUT = DispatchEnvConfig.get("llm.vllm.server.startup_timeout")
    HEALTH_CHECK_INTERVAL = DispatchEnvConfig.get("llm.vllm.server.health_check_interval")

    def __init__(self):
        self._process: Optional[subprocess.Popen] = None
        self._host = self.DEFAULT_HOST
        self._port = self.DEFAULT_PORT
        self._model_name = self.DEFAULT_MODEL_NAME
        self._running = False

    # ------------------------------------------------------------------
    # 单例管理
    # ------------------------------------------------------------------

    @classmethod
    def get_instance(cls) -> "VLLMServiceManager":
        if cls._instance is None:
            cls._instance = cls()
        return cls._instance

    @classmethod
    def reset_instance(cls):
        if cls._instance is not None:
            cls._instance.stop()
            cls._instance = None

    # ------------------------------------------------------------------
    # 公共 API
    # ------------------------------------------------------------------

    @property
    def base_url(self) -> str:
        return f"http://{self._host}:{self._port}/v1"

    @property
    def is_running(self) -> bool:
        """检查 vLLM 服务是否就绪 (进程存活 + API 响应)"""
        if self._process is not None:
            poll = self._process.poll()
            if poll is not None:
                # 进程已退出
                self._running = False
                logger.warning(f"[vLLM] 进程已退出, exit_code={poll}")
                return False
        return self._running and self._health_check()

    def ensure_running(
        self,
        model_path: str = None,
        host: str = None,
        port: int = None,
        model_name: str = None,
        gpu_memory_utilization: float = None,
        max_model_len: int = None,
        dtype: str = None,
        max_num_seqs: int = None,
    ) -> bool:
        """
        确保 vLLM 服务运行中。如已运行，跳过启动。

        Args:
            model_path: 模型路径 (绝对路径)
            host: 绑定地址
            port: 服务端口
            model_name: served-model-name (API 中的模型标识)
            gpu_memory_utilization: GPU 显存利用率 (0-1)
            max_model_len: 最大上下文长度
            dtype: 推理精度 ("float16" | "bfloat16" | "auto")
            max_num_seqs: 最大并发序列数

        Returns:
            bool: 服务是否就绪
        """
        if self.is_running:
            logger.info("[vLLM] 服务已在运行中，跳过启动")
            return True

        # 检查是否已有外部 vLLM 进程在监听
        if self._check_port(host or self._host, port or self._port):
            logger.info(f"[vLLM] 检测到监听端口 {host or self._host}:{port or self._port}，检查服务")
            self._host = host or self._host
            self._port = port or self._port
            self._running = self._health_check()
            return self._running

        # 应用参数
        self._host = host or self._host
        self._port = port or self._port
        self._model_name = model_name or self._model_name

        # 解析模型路径
        if model_path is None:
            model_path = LLMConfig.LOCAL_BASE_MODEL_PATH

        model_path = os.path.abspath(model_path)

        if not os.path.exists(model_path):
            logger.error(f"[vLLM] 模型路径不存在: {model_path}")
            return False

        # 构建启动命令
        cmd = self._build_launch_command(
            model_path=model_path,
            host=self._host,
            port=self._port,
            model_name=self._model_name,
            gpu_memory_utilization=gpu_memory_utilization or self.DEFAULT_GPU_MEMORY_UTILIZATION,
            max_model_len=max_model_len or self.DEFAULT_MAX_MODEL_LEN,
            dtype=dtype or self.DEFAULT_DTYPE,
            max_num_seqs=max_num_seqs or self.DEFAULT_MAX_NUM_SEQS,
            enable_prefix_caching=self.DEFAULT_ENABLE_PREFIX_CACHING,
            quantization=DispatchEnvConfig.get("llm.vllm.server.quantization"),
            lora_model=LLMConfig.VLLM_LORA_MODEL,
            lora_path=LLMConfig.LOCAL_LORA_ADAPTER_PATH,
        )

        logger.info(f"[vLLM] 启动命令: {' '.join(cmd)}")
        logger.info(f"[vLLM] 模型路径: {model_path}")
        logger.info(f"[vLLM] API 地址: {self.base_url}")

        try:
            self._process = subprocess.Popen(
                cmd,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                bufsize=1,
                start_new_session=(os.name != "nt"),
                encoding="utf-8", errors="replace",
            )
            _stream_process_logs(self._process)

            # 等待服务就绪
            return self._wait_until_ready()

        except Exception as e:
            logger.error(f"[vLLM] 启动失败: {e}", exc_info=True)
            self._running = False
            return False

    def stop(self, timeout: int = 30):
        """先请求停止，等待超时后强制终止；POSIX 使用独立进程组。"""
        if self._process is None:
            return

        pid = self._process.pid
        logger.info(f"[vLLM] 正在停止服务 (PID={pid})...")

        # POSIX 终止整个进程组；Windows 请求停止子进程。
        try:
            if os.name == "nt":
                self._process.terminate()
            else:
                os.killpg(os.getpgid(pid), signal.SIGTERM)
        except (ProcessLookupError, OSError):
            pass

        # 步骤2: 等待子进程自然退出
        try:
            self._process.wait(timeout=timeout)
            logger.info(f"[vLLM] 服务已优雅退出 (SIGTERM)")
        except subprocess.TimeoutExpired:
            # 等待超时后强制终止。
            logger.warning("[vLLM] 停止超时 (%ss)，强制终止", timeout)
            try:
                if os.name == "nt":
                    self._process.kill()
                else:
                    os.killpg(os.getpgid(pid), signal.SIGKILL)
            except (ProcessLookupError, OSError):
                pass
            self._process.wait(timeout=5)

        self._process = None
        self._running = False

    def get_status(self) -> Dict[str, Any]:
        """获取服务状态信息"""
        gpu_info = {}
        try:
            import torch
            if torch.cuda.is_available():
                free, total = torch.cuda.mem_get_info(0)
                gpu_info = {
                    "gpu_name": torch.cuda.get_device_name(0),
                    "vram_total_gb": round(total / 1e9, 1),
                    "vram_free_gb": round(free / 1e9, 1),
                    "vram_used_gb": round((total - free) / 1e9, 1),
                }
        except Exception:
            pass

        return {
            "running": self.is_running,
            "base_url": self.base_url,
            "model_name": self._model_name,
            "process_pid": self._process.pid if self._process else None,
            **gpu_info,
        }

    # ------------------------------------------------------------------
    # 内部方法
    # ------------------------------------------------------------------

    def _build_launch_command(
        self,
        model_path: str,
        host: str,
        port: int,
        model_name: str,
        gpu_memory_utilization: float,
        max_model_len: int,
        dtype: str,
        max_num_seqs: int,
        enable_prefix_caching: bool = True,
        quantization: Optional[str] = None,
        lora_model: Optional[str] = None,
        lora_path: Optional[str] = None,
    ) -> list:
        """构建 vllm serve 命令行参数"""
        cmd = [
            sys.executable, "-m", "vllm.entrypoints.openai.api_server",
            "--model", model_path,
            "--host", host,
            "--port", str(port),
            "--served-model-name", model_name,
            "--dtype", dtype,
            "--gpu-memory-utilization", str(gpu_memory_utilization),
            "--max-model-len", str(max_model_len),
            "--max-num-seqs", str(max_num_seqs),
            "--trust-remote-code",
        ]
        if enable_prefix_caching:
            cmd.append("--enable-prefix-caching")
        if quantization:
            cmd.extend(["--quantization", quantization])
        if lora_model and lora_path:
            cmd.extend(["--enable-lora", "--lora-modules", f"{lora_model}={lora_path}"])
        return cmd

    def _wait_until_ready(self) -> bool:
        """轮询健康检查直到服务就绪或超时"""
        logger.info(f"[vLLM] 等待服务就绪 (最多 {self.STARTUP_TIMEOUT}s)...")
        start = time.monotonic()

        # 先等待进程启动
        time.sleep(5)

        while time.monotonic() - start < self.STARTUP_TIMEOUT:
            # 检查进程是否存活
            if self._process is not None:
                poll = self._process.poll()
                if poll is not None:
                    logger.error(f"[vLLM] 进程异常退出, exit_code={poll}")
                    self._running = False
                    return False

            # 健康检查
            if self._health_check():
                elapsed = time.monotonic() - start
                logger.info(f"[vLLM] 服务就绪 (耗时 {elapsed:.1f}s)")
                self._running = True
                return True

            time.sleep(self.HEALTH_CHECK_INTERVAL)

        logger.error(f"[vLLM] 服务启动超时 ({self.STARTUP_TIMEOUT}s)")
        self.stop()
        return False

    def _health_check(self) -> bool:
        """通过 /v1/models API 检查 vLLM 服务是否响应"""
        try:
            url = f"http://{self._host}:{self._port}/v1/models"
            req = Request(url, method="GET")
            with urlopen(req, timeout=5) as resp:
                if resp.status == 200:
                    data = json.loads(resp.read().decode())
                    models = data.get("data", []) if isinstance(data, dict) else []
                    return isinstance(models, list) and bool(models)
        except (URLError, OSError, ValueError):
            pass
        return False

    @staticmethod
    def _check_port(host: str, port: int) -> bool:
        """检查端口是否已被监听"""
        try:
            sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
            sock.settimeout(2)
            result = sock.connect_ex((host, port))
            sock.close()
            return result == 0
        except Exception:
            return False


# ------------------------------------------------------------------
# 便捷函数
# ------------------------------------------------------------------

def get_vllm_manager() -> VLLMServiceManager:
    """获取 vLLM 服务管理器单例"""
    return VLLMServiceManager.get_instance()


def ensure_vllm_service(
    model_path: str = None,
    port: Optional[int] = None,
    gpu_memory_utilization: Optional[float] = None,
) -> bool:
    """
    确保 vLLM 服务运行 (一行启动).

    Args:
        model_path: 模型路径, 默认从 config 读取
        port: 服务端口
        gpu_memory_utilization: GPU 显存利用率

    Returns:
        bool: 服务是否就绪
    """
    mgr = get_vllm_manager()
    return mgr.ensure_running(
        model_path=model_path,
        port=port,
        gpu_memory_utilization=gpu_memory_utilization,
    )


def auto_start_vllm(llm_config) -> Optional[subprocess.Popen]:
    """
    vLLM 自动启动：检测 vLLM 是否已在运行（WSL2 或本地），如未运行则通过 WSL 自动拉起。

    架构：vLLM 运行在 WSL2（有 GPU 直通），Flask 运行在 Windows，通过 localhost 通信。
    返回 vLLM 子进程对象，如果已在运行或启动失败则返回 None。
    """
    import time
    import urllib.request
    from urllib.parse import urlsplit

    endpoint = urlsplit(llm_config.VLLM_BASE_URL)
    vllm_url = f"{endpoint.scheme}://{endpoint.netloc}"
    health_url = f"{vllm_url}/health"
    port = endpoint.port or (443 if endpoint.scheme == "https" else 80)

    # 1. 检查 vLLM 是否已在运行
    try:
        req = urllib.request.Request(health_url, method="GET")
        with urllib.request.urlopen(req, timeout=3):
            pass
        logger.info(f"[vLLM] 服务已在运行: {vllm_url}")
        return None
    except Exception:
        pass

    if endpoint.hostname not in ("localhost", "127.0.0.1", "::1"):
        logger.warning("[vLLM] 远程端点未就绪，请在服务器启动服务: %s", llm_config.VLLM_BASE_URL)
        return None

    # 2. 检测 WSL 是否可用
    wsl_available = False
    wsl_distro = os.getenv("VLLM_WSL_DISTRO", DispatchEnvConfig.get("llm.vllm.wsl.distro"))
    try:
        # wsl.exe 输出编码不定（本机实测 stderr = GBK 前缀 + UTF-16LE 混合）；
        # text=True 会按 cp936 解码并在读线程抛 UnicodeDecodeError，故取字节自行解码。
        result = subprocess.run(["wsl", "--list", "--quiet"], capture_output=True, timeout=5)
        raw = result.stdout or b""
        if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
            text_out = raw.decode("utf-16")
        elif b"\x00" in raw:
            text_out = raw.decode("utf-16-le", errors="replace")
        else:
            text_out = raw.decode("utf-8", errors="replace")
        distros = [d.strip() for d in text_out.strip().split('\n') if d.strip()]
        if result.returncode == 0 and distros:
            wsl_available = True
            if not wsl_distro:
                wsl_distro = distros[0]  # 使用第一个可用发行版
            logger.info(f"[vLLM] 检测到 WSL 发行版: {wsl_distro} (可用: {', '.join(distros)})")
    except Exception:
        logger.info("[vLLM] WSL 不可用，跳过自动启动")

    if not wsl_available:
        logger.warning("[vLLM] WSL 不可用，请在配置的端点启动服务: %s", vllm_url)
        return None

    # 3. 构建 WSL 启动命令
    # Windows 路径 → WSL 路径: E:\LH\my-project → /mnt/e/LH/my-project
    base_model_win = os.path.abspath(llm_config.LOCAL_BASE_MODEL_PATH)
    base_model_wsl = _wsl_path(base_model_win)

    base_name = llm_config.VLLM_BASE_MODEL
    lora_path = llm_config.LOCAL_LORA_ADAPTER_PATH
    lora_name = llm_config.VLLM_LORA_MODEL

    # WSL 中的 venv 路径（可配置环境变量 VLLM_WSL_VENV 覆盖）
    wsl_venv = os.getenv("VLLM_WSL_VENV", DispatchEnvConfig.get("llm.vllm.wsl.venv"))

    lora_available = lora_path and (
        os.path.exists(os.path.join(lora_path, "adapter_model.safetensors")) or
        os.path.exists(os.path.join(lora_path, "adapter_model.bin"))
    )

    # LoRA 路径转换
    lora_wsl = ""
    if lora_available:
        lora_wsl = _wsl_path(os.path.abspath(lora_path))

    manager = VLLMServiceManager.get_instance()
    vllm_cmd_parts = manager._build_launch_command(
        model_path=base_model_wsl,
        host=manager.DEFAULT_HOST,
        port=port,
        model_name=base_name,
        gpu_memory_utilization=manager.DEFAULT_GPU_MEMORY_UTILIZATION,
        max_model_len=manager.DEFAULT_MAX_MODEL_LEN,
        dtype=manager.DEFAULT_DTYPE,
        max_num_seqs=manager.DEFAULT_MAX_NUM_SEQS,
        enable_prefix_caching=manager.DEFAULT_ENABLE_PREFIX_CACHING,
        quantization=DispatchEnvConfig.get("llm.vllm.server.quantization"),
        lora_model=lora_name,
        lora_path=lora_wsl,
    )
    vllm_cmd_parts[0] = "python"  # 使用 WSL 环境中的解释器。
    vllm_cmd = shlex.join(vllm_cmd_parts)
    logger.info(f"[vLLM] WSL 模型路径: {base_model_wsl}")
    logger.info(f"[vLLM] vLLM 命令: {vllm_cmd}")

    wsl_args = ["wsl", "-d", wsl_distro, "--", "bash", "-c",
                _wsl_launch_script(vllm_cmd_parts, wsl_venv)]
    try:
        vllm_proc = subprocess.Popen(wsl_args, stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT, text=True, bufsize=1, encoding="utf-8", errors="replace")
        _stream_process_logs(vllm_proc)
        logger.info(f"[vLLM] WSL 子进程已启动 (PID={vllm_proc.pid})")
    except OSError as exc:
        logger.error("[vLLM] WSL 启动失败: %s", exc)
        return None

    # 按配置等待健康检查。
    logger.info("[vLLM] 等待服务就绪...")
    max_wait = DispatchEnvConfig.get("llm.vllm.server.startup_timeout")
    start = time.monotonic()
    while time.monotonic() - start < max_wait:
        exit_code = vllm_proc.poll()
        if exit_code is not None:
            logger.error(f"[vLLM] 子进程退出 (exit code={exit_code})")
            return None
        try:
            req = urllib.request.Request(health_url, method="GET")
            with urllib.request.urlopen(req, timeout=2):
                pass
            logger.info("[vLLM] 服务就绪 (等待 %.1fs)", time.monotonic() - start)
            return vllm_proc
        except Exception:
            time.sleep(manager.HEALTH_CHECK_INTERVAL)

    logger.error(f"[vLLM] 超时 ({max_wait}s)，服务未能就绪。回退到本地引擎。")
    try:
        vllm_proc.kill()
        vllm_proc.wait(timeout=10)
    except Exception:
        pass
    return None


def cleanup_vllm(vllm_process):
    """清理 vLLM 子进程"""
    if vllm_process is None:
        return
    try:
        logger.info("[vLLM] 正在停止服务...")
        vllm_process.terminate()
        vllm_process.wait(timeout=10)
        logger.info("[vLLM] 服务已停止")
    except Exception:
        try:
            vllm_process.kill()
        except Exception:
            pass
