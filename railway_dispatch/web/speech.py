"""DashScope 语音转文字端点与模型回退链。"""
import logging
import os
from flask import jsonify, request
from config import AppConfig, LLMConfig

logger = logging.getLogger(__name__)


def speech_to_text():
    """
    语音转文字 API — DashScope Paraformer SDK
    按精度排序的回退链: paraformer-realtime-v2 → v1 → 8k-v2 → 8k-v1
    全部失败时前端回退浏览器 Web Speech API。
    """
    import time as _time_module
    t_start = _time_module.time()

    logger.info("=" * 60)
    logger.info("[STT] 语音识别请求 — API 优先")

    if 'file' not in request.files:
        return jsonify({"success": False, "message": "未收到音频文件", "engine": "api"})

    if request.content_length and request.content_length > AppConfig.UPLOAD_MAX_BYTES:
        return jsonify({"success": False, "message": "音频文件超过大小限制", "engine": "api"}), 413

    audio_data = request.files['file'].read()
    if not audio_data or len(audio_data) < 500:
        return jsonify({"success": False, "message": "音频数据为空或过短", "engine": "api"})

    api_key = LLMConfig.DASHSCOPE_API_KEY
    if not api_key:
        return jsonify({"success": False, "message": "DashScope API Key 未配置", "engine": "none"})

    # 保存临时 WAV 文件 (dashscope SDK 需要文件路径)
    import tempfile as _tempfile
    tmp_path = None
    try:
        with _tempfile.NamedTemporaryFile(suffix='.wav', delete=False) as _tmp:
            _tmp.write(audio_data)
            tmp_path = _tmp.name

        logger.info("[STT] 音频: %d bytes, 临时文件: %s", len(audio_data), tmp_path)

        # 提取采样率(用于模型选择)
        sample_rate = 16000
        if audio_data[:4] == b'RIFF' and len(audio_data) > 40:
            import struct as _struct
            try:
                sample_rate = _struct.unpack_from('<I', audio_data, 24)[0]
            except Exception:
                pass
        logger.info("[STT] 采样率: %d Hz", sample_rate)

        # ──── 模型回退链 (按精度/性能排序) ────
        model_chain = LLMConfig.DASHSCOPE_ASR_MODELS

        import dashscope as _dashscope
        _dashscope.api_key = api_key
        from dashscope.audio.asr import Recognition
        from dashscope.audio.asr.recognition import RecognitionCallback

        class _Callback(RecognitionCallback):
            def on_open(self): pass
            def on_close(self): pass
            def on_event(self, result): pass
            def on_error(self, result): pass
            def on_complete(self): pass

        for entry in model_chain:
            model = entry["model"]
            sr = entry["sample_rate"]
            label = entry["model"]
            t_model = _time_module.time()
            try:
                rec = Recognition(
                    model=model,
                    format="wav",
                    sample_rate=sr,
                    callback=_Callback()
                )
                result = rec.call(tmp_path)
                elapsed = int((_time_module.time() - t_model) * 1000)

                # 解析结果
                output = result.output if hasattr(result, 'output') else None
                text = ""
                if isinstance(output, dict):
                    sentence = output.get('sentence', {})
                    if isinstance(sentence, dict):
                        text = sentence.get('text', '')
                    elif isinstance(sentence, list) and len(sentence) > 0:
                        text = sentence[0].get('text', '') if isinstance(sentence[0], dict) else str(sentence[0])
                elif isinstance(output, list) and len(output) > 0:
                    text = output[0].get('text', '') if isinstance(output[0], dict) else str(output[0])
                elif isinstance(output, str):
                    text = output

                text = text.strip() if text else ""

                if text:
                    total_ms = int((_time_module.time() - t_start) * 1000)
                    logger.info("[STT] ✓ %s 成功 (%dms): %s", label, elapsed, text[:100])
                    logger.info("=" * 60)
                    return jsonify({
                        "success": True,
                        "text": text,
                        "engine": "api",
                        "model_used": model,
                        "latency_ms": total_ms
                    })
                else:
                    logger.info("[STT] ✗ %s 无文本 (%dms) — 尝试下一个模型", label, elapsed)

            except Exception as e:
                elapsed = int((_time_module.time() - t_model) * 1000)
                logger.warning("[STT] ✗ %s 异常 (%dms): %s — 尝试下一个模型", label, elapsed, str(e)[:100])

        # 全部模型失败
        total_ms = int((_time_module.time() - t_start) * 1000)
        logger.warning("[STT] ✗ 所有API模型失败 (%dms) — 回退浏览器引擎", total_ms)
        logger.info("=" * 60)
        return jsonify({
            "success": False,
            "message": "所有API模型均未返回结果",
            "engine": "api"
        })

    finally:
        if tmp_path:
            try: os.unlink(tmp_path)
            except Exception: pass

