"""Module framework: describe, discover, validate, build and run modules.

A slot is a role (asr, speaker, …); a module fills one slot. Validation happens
in full before anything is built, and every problem is reported together.
"""
from __future__ import annotations

import importlib
import importlib.util
import logging
import pkgutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Mapping

from pydantic import BaseModel, ValidationError

from openrecall_server.config.errors import ConfigError

from .affinity import AffineProxy, AffinityExecutor

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class BuildContext:
    data_dir: Path
    logger: logging.Logger
    get: Callable[[str], Any]


@dataclass(frozen=True)
class ModuleSpec:
    slot: str
    name: str
    settings: type[BaseModel]
    build: Callable[[BaseModel, BuildContext], Any]
    #: pip extra that provides this module's dependencies, e.g. "fasterwhisper".
    extra: str | None = None
    #: top-level import names the extra provides; checked without importing.
    requires: tuple[str, ...] = ()
    capabilities: Callable[[BaseModel], Any] = lambda settings: None
    thread_affine: bool = False
    #: other slots this module's build() may fetch through ctx.get().
    depends_on: tuple[str, ...] = ()


class Registry:
    def __init__(self, specs: Mapping[tuple[str, str], ModuleSpec]) -> None:
        self._specs = dict(specs)

    def get(self, slot: str, name: str) -> ModuleSpec:
        try:
            return self._specs[(slot, name)]
        except KeyError:
            known = ", ".join(f'"{n}"' for n in self.names(slot)) or "none"
            raise ConfigError(
                f'[{slot}] module = "{name}" is not a known module (known: {known})') from None

    def names(self, slot: str) -> list[str]:
        return sorted(n for s, n in self._specs if s == slot)

    def slots(self) -> list[str]:
        return sorted({s for s, _ in self._specs})


def discover(root: str = "openrecall_server.modules") -> Registry:
    """Import every <root>.<slot>.<name> package and collect its MODULE."""
    package = importlib.import_module(root)
    specs: dict[tuple[str, str], ModuleSpec] = {}
    for slot_info in pkgutil.iter_modules(package.__path__):
        if not slot_info.ispkg:
            continue
        slot_pkg = importlib.import_module(f"{root}.{slot_info.name}")
        for mod_info in pkgutil.iter_modules(slot_pkg.__path__):
            if not mod_info.ispkg:
                continue
            dotted = f"{root}.{slot_info.name}.{mod_info.name}"
            spec = getattr(importlib.import_module(dotted), "MODULE", None)
            if not isinstance(spec, ModuleSpec):
                raise ConfigError(f"{dotted} must define MODULE = ModuleSpec(...)")
            if (spec.slot, spec.name) != (slot_info.name, mod_info.name):
                raise ConfigError(
                    f"{dotted}: MODULE says slot={spec.slot!r} name={spec.name!r}, "
                    f"but its folder is {slot_info.name}/{mod_info.name}")
            specs[(spec.slot, spec.name)] = spec
    return Registry(specs)


@dataclass(frozen=True)
class Selection:
    slot: str
    module: str
    settings: Mapping[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class PlannedModule:
    spec: ModuleSpec
    settings: BaseModel
    capabilities: Any


def _missing(requires: tuple[str, ...]) -> list[str]:
    return [name for name in requires if importlib.util.find_spec(name) is None]


def plan_modules(registry: Registry, selections: list[Selection]) -> list[PlannedModule]:
    """Validate every selection without building anything; return build order."""
    problems: list[str] = []
    planned: dict[str, PlannedModule] = {}
    for sel in selections:
        # SMALL 4: detect duplicate selections for same slot
        if sel.slot in planned:
            problems.append(f'[{sel.slot}] selected more than once')
            continue
        try:
            spec = registry.get(sel.slot, sel.module)
        except ConfigError as e:
            problems.append(str(e))
            continue
        try:
            settings = spec.settings.model_validate(dict(sel.settings))
        except ValidationError as e:
            for err in e.errors():
                key = ".".join(str(p) for p in err["loc"])
                problems.append(f"[{sel.slot}.{sel.module}] {key}: {err['msg']}")
            continue
        missing = _missing(spec.requires)
        if missing:
            # SMALL 3: if extra is None, say "missing packages" not pip line
            if spec.extra is None:
                problems.append(
                    f'[{sel.slot}] module = "{sel.module}" needs missing Python packages: '
                    f"{', '.join(missing)}")
            else:
                problems.append(
                    f'[{sel.slot}] module = "{sel.module}" needs {", ".join(missing)}: '
                    f"pip install -e '.[{spec.extra}]'")
            continue
        # SMALL 5: catch exception from capabilities
        try:
            capabilities = spec.capabilities(settings)
        except Exception as e:
            problems.append(f'[{sel.slot}.{sel.module}] capabilities failed: {e}')
            continue
        planned[sel.slot] = PlannedModule(spec, settings, capabilities)
    for slot, p in planned.items():
        for dep in p.spec.depends_on:
            if dep not in planned and not any(s.slot == dep for s in selections):
                problems.append(f'[{slot}] module = "{p.spec.name}" needs the [{dep}] slot')
    if problems:
        raise ConfigError("module configuration problems:\n"
                          + "\n".join(f"  {p}" for p in problems))
    return _order(planned)


def _order(planned: dict[str, PlannedModule]) -> list[PlannedModule]:
    ordered: list[PlannedModule] = []
    state: dict[str, str] = {}

    def visit(slot: str) -> None:
        if state.get(slot) == "done":
            return
        if state.get(slot) == "visiting":
            raise ConfigError(f"module dependency cycle through [{slot}]")
        state[slot] = "visiting"
        for dep in planned[slot].spec.depends_on:
            visit(dep)
        state[slot] = "done"
        ordered.append(planned[slot])

    for slot in planned:
        visit(slot)
    return ordered


class BuiltModules:
    def __init__(self) -> None:
        self._objects: dict[str, Any] = {}
        self._executors: dict[str, AffinityExecutor] = {}

    def get(self, slot: str) -> Any:
        return self._objects[slot]

    def readiness(self) -> dict[str, bool]:
        out = {}
        for slot, obj in self._objects.items():
            ready = getattr(obj, "ready", None)
            out[slot] = bool(ready()) if callable(ready) else True
        return out

    def close(self) -> None:
        for slot, obj in reversed(list(self._objects.items())):
            close = getattr(obj, "close", None)
            if callable(close):
                try:
                    close()
                except Exception:
                    log.exception("module_close_failed slot=%s", slot)
        for executor in self._executors.values():
            executor.shutdown()


def build_modules(planned: list[PlannedModule], data_dir: Path) -> BuiltModules:
    built = BuiltModules()
    try:
        for p in planned:
            spec = p.spec

            def get(slot: str, _spec: ModuleSpec = spec) -> Any:
                if slot not in _spec.depends_on:
                    raise ConfigError(
                        f"[{_spec.slot}] {_spec.name} asked for [{slot}] without declaring it "
                        f"in depends_on")
                return built.get(slot)

            ctx = BuildContext(data_dir=data_dir, logger=logging.getLogger(
                f"openrecall_server.modules.{spec.slot}.{spec.name}"), get=get)
            if spec.thread_affine:
                executor = AffinityExecutor(f"{spec.slot}-{spec.name}")
                built._executors[spec.slot] = executor
                obj = AffineProxy(executor.run(spec.build, p.settings, ctx), executor)
            else:
                obj = spec.build(p.settings, ctx)
            warmup = getattr(obj, "warmup", None)
            if callable(warmup):
                warmup()
            built._objects[spec.slot] = obj
    except BaseException:
        built.close()
        raise
    return built
