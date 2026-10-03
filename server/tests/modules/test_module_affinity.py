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
