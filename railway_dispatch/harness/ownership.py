"""OS-released workspace execution ownership; no timer-based automatic stealing."""
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path


class WorkspaceBusy(RuntimeError):
    pass


class WorkspaceLock:
    def __init__(self, directory, workspace_id):
        self.workspace_id = workspace_id
        self.path = Path(directory) / (hashlib.sha256(workspace_id.encode()).hexdigest() + '.lock')
        self._stream = None
        self._pid = None

    def assert_held(self, workspace_id):
        if self._stream is None or self._pid != os.getpid() or workspace_id != self.workspace_id:
            raise RuntimeError('Workspace execution ownership is required')

    @contextmanager
    def hold(self):
        if self._stream is not None:
            raise RuntimeError('Workspace lock cannot be entered twice')
        self.path.parent.mkdir(parents=True, exist_ok=True)
        stream = self.path.open('a+b')
        stream.seek(0, 2)
        if stream.tell() == 0:
            stream.write(b'0')
            stream.flush()
        stream.seek(0)
        try:
            if os.name == 'nt':
                import msvcrt
                msvcrt.locking(stream.fileno(), msvcrt.LK_NBLCK, 1)
            else:
                import fcntl
                fcntl.flock(stream.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError as error:
            stream.close()
            raise WorkspaceBusy(self.workspace_id) from error
        self._stream, self._pid = stream, os.getpid()
        try:
            yield self
        finally:
            self._stream, self._pid = None, None
            try:
                stream.seek(0)
                if os.name == 'nt':
                    import msvcrt
                    msvcrt.locking(stream.fileno(), msvcrt.LK_UNLCK, 1)
                else:
                    import fcntl
                    fcntl.flock(stream.fileno(), fcntl.LOCK_UN)
            finally:
                stream.close()
