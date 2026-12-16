"""Bridge durable stop requests to a cooperative request-budget signal."""
from contextlib import contextmanager
import threading


class ExecutionControlError(RuntimeError):
    """A cooperative stop source could not be checked reliably."""


class _CancellationControl:
    def __init__(self,check_stop):
        self.cancel=threading.Event()
        self.check_stop=check_stop
        self.error=None
        self._lock=threading.Lock()

    def refresh(self):
        with self._lock:
            if self.cancel.is_set():return
            try:
                if self.check_stop():self.cancel.set()
            except Exception as error:
                self.error=error
                self.cancel.set()

    def check(self):
        self.refresh()
        if self.error is not None:
            raise ExecutionControlError('停止监控读取失败：'+str(self.error)) from self.error


@contextmanager
def cancellation_monitor(check_stop):
    """Poll durably and check synchronously at boundaries; no silent thread loss."""
    control=_CancellationControl(check_stop);finished=threading.Event()
    control.check()
    def monitor():
        while not finished.wait(.2):
            control.refresh()
            if control.cancel.is_set():return
    thread=threading.Thread(target=monitor,daemon=True,name='task-stop-monitor')
    thread.start()
    try:
        yield control
    finally:
        finished.set()
        if thread.is_alive():thread.join(timeout=2)
        control.check()


@contextmanager
def stop_monitor(store,lease):
    with cancellation_monitor(lambda:store.stop_requested(lease)) as control:
        yield control.cancel
