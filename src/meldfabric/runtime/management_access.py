"""Process-lifetime switch for the embedded management HTTP surface."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from multiprocessing.shared_memory import SharedMemory


def _open_buffer(shared: SharedMemory) -> memoryview:
    buffer = shared.buf
    if buffer is None:
        raise RuntimeError("management shared memory is closed")
    return buffer


class ManagementAccess:
    def __init__(self, enabled: bool = True, *, shared: SharedMemory | None = None) -> None:
        self._enabled = enabled
        self._shared = shared

    @classmethod
    def attach(cls, name: str) -> ManagementAccess:
        return cls(shared=SharedMemory(name=name))

    @property
    def enabled(self) -> bool:
        return self._enabled if self._shared is None else bool(_open_buffer(self._shared)[0])

    @enabled.setter
    def enabled(self, value: bool) -> None:
        if self._shared is None:
            self._enabled = value
        else:
            _open_buffer(self._shared)[0] = int(value)

    def close(self) -> None:
        if self._shared is not None:
            self._shared.close()


@contextmanager
def shared_management_access(enabled: bool) -> Iterator[str]:
    shared = SharedMemory(create=True, size=1)
    try:
        _open_buffer(shared)[0] = int(enabled)
        yield shared.name
    finally:
        try:
            shared.unlink()
        finally:
            shared.close()
