"""Run a module on the one thread that created it.

MLX (and CUDA contexts) bind models to the loading thread; calling from another
thread fails at runtime while every fake-backed test passes. A thread-affine
module is built, warmed up and called only on its own executor thread.
"""
from __future__ import annotations

import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable


class AffinityExecutor:
    def __init__(self, name: str) -> None:
        self._ex = ThreadPoolExecutor(max_workers=1, thread_name_prefix=f"module-{name}")
        self._ident = self._ex.submit(threading.get_ident).result()

    def run(self, fn: Callable[..., Any], *args: Any, **kwargs: Any) -> Any:
        if threading.get_ident() == self._ident:
            return fn(*args, **kwargs)  # re-entrant: already on the module's thread
        return self._ex.submit(fn, *args, **kwargs).result()

    def shutdown(self) -> None:
        self._ex.shutdown(wait=True)


class AffineProxy:
    """Forwards every attribute access and call to the target's own thread."""

    def __init__(self, target: Any, executor: AffinityExecutor) -> None:
        object.__setattr__(self, "_target", target)
        object.__setattr__(self, "_executor", executor)

    def __getattr__(self, name: str) -> Any:
        executor = self._executor
        value = executor.run(getattr, self._target, name)  # properties evaluate there too
        if callable(value):
            return lambda *a, **kw: executor.run(value, *a, **kw)
        return value
