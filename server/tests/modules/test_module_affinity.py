import threading
from pathlib import Path

from pydantic import BaseModel

from openrecall_server.modules.affinity import AffineProxy, AffinityExecutor
from openrecall_server.modules.framework import (
    ModuleSpec, Registry, Selection, build_modules, plan_modules,
)


class S(BaseModel):
    pass


class ThreadBound:
    """Fails like MLX does when used off the thread that created it."""

    def __init__(self):
        self.owner = threading.get_ident()

    def _check(self):
        assert threading.get_ident() == self.owner, "used off its loading thread"

    def transcribe(self, x):
        self._check()
        return x * 2

    @property
    def dim(self):
        self._check()
        return 256

    def warmup(self):
        self._check()
        self.transcribe(1)  # re-entrant call on its own thread must not deadlock


def test_affine_module_is_built_and_called_on_one_dedicated_thread():
    spec = ModuleSpec(slot="asr", name="bound", settings=S,
                      build=lambda s, c: ThreadBound(), thread_affine=True)
    planned = plan_modules(Registry({("asr", "bound"): spec}), [Selection("asr", "bound", {})])
    built = build_modules(planned, Path("."))
    proxy = built.get("asr")
    assert proxy.transcribe(21) == 42
    assert proxy.dim == 256
    results = []
    threads = [threading.Thread(target=lambda: results.append(proxy.transcribe(1)))
               for _ in range(4)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert results == [2, 2, 2, 2]
    built.close()


def test_executor_runs_inline_when_already_on_its_thread():
    ex = AffinityExecutor("t")
    assert ex.run(lambda: ex.run(lambda: 7)) == 7
    ex.shutdown()


def test_proxy_forwards_plain_attributes():
    ex = AffinityExecutor("t")
    target = ex.run(ThreadBound)
    proxy = AffineProxy(target, ex)
    assert proxy.owner == target.owner
    ex.shutdown()


def test_proxy_rejects_generator_methods():
    """IMPORTANT 2: generator methods should raise TypeError."""
    import pytest

    class Generable:
        def gen_method(self):
            yield 1
            yield 2

    ex = AffinityExecutor("t")
    target = ex.run(Generable)
    proxy = AffineProxy(target, ex)

    with pytest.raises(TypeError, match="generator"):
        proxy.gen_method()
    ex.shutdown()


def test_proxy_rejects_async_methods():
    """IMPORTANT 2: async methods should raise TypeError."""
    import pytest

    class Asyncable:
        async def async_method(self):
            return 42

    ex = AffinityExecutor("t")
    target = ex.run(Asyncable)
    proxy = AffineProxy(target, ex)

    with pytest.raises(TypeError, match="coroutine"):
        proxy.async_method()
    ex.shutdown()


def test_proxy_getattr_default():
    """IMPORTANT 2: getattr with default should work."""
    ex = AffinityExecutor("t")
    target = ex.run(ThreadBound)
    proxy = AffineProxy(target, ex)

    assert getattr(proxy, "nonexistent", 7) == 7
    ex.shutdown()


def test_proxy_method_can_call_self_without_deadlock():
    """IMPORTANT 2: a method calling another method on the same target should not deadlock."""
    class SelfCaller:
        def get_value(self):
            return 21

        def double_via_self(self):
            # This calls self.get_value on the target, not through the proxy
            return self.get_value() * 2

    ex = AffinityExecutor("t")
    target = ex.run(SelfCaller)
    proxy = AffineProxy(target, ex)

    result = proxy.double_via_self()
    assert result == 42
    ex.shutdown()
