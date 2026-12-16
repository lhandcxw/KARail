"""Common algorithm budget/cancellation signals, separate from hard constraints."""


class RuntimeStop(RuntimeError):
    def __init__(self, reason):
        super().__init__(reason)
        self.reason = reason
