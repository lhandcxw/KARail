"""推理适配器的可识别运行异常。"""


class LoRAUnavailableError(RuntimeError):
    """请求使用 LoRA，但当前引擎未加载适配器。"""


class QACitationError(RuntimeError):
    """领域QA回答未包含当前证据引用，或引用了未提供的标识。"""
