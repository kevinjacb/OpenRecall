import logging
import textwrap
from pathlib import Path

import pytest
from pydantic import BaseModel, ConfigDict

from openrecall_server.config import ConfigError
from openrecall_server.modules.framework import (
    ModuleSpec, Registry, Selection, build_modules, discover, plan_modules,
)


class EchoSettings(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")
    prefix: str = ">"


class Echo:
    def __init__(self, prefix):
        self.prefix, self.warmed, self.closed = prefix, False, False

    def say(self, text):
        return f"{self.prefix}{text}"

    def warmup(self):
        self.warmed = True

    def ready(self):
        return self.warmed

    def close(self):
        self.closed = True


def echo_spec(**kw):
    base = dict(slot="talk", name="echo", settings=EchoSettings,
                build=lambda s, ctx: Echo(s.prefix))
    base.update(kw)
    return ModuleSpec(**base)


def registry(*specs):
    return Registry({(s.slot, s.name): s for s in specs})


def test_plan_validates_settings_and_reports_capabilities():
    spec = echo_spec(capabilities=lambda s: {"prefix_len": len(s.prefix)})
    [p] = plan_modules(registry(spec), [Selection("talk", "echo", {"prefix": "->"})])
    assert p.settings.prefix == "->"
    assert p.capabilities == {"prefix_len": 2}


def test_plan_reports_every_problem_at_once():
    reg = registry(echo_spec(), echo_spec(slot="hear", name="ear"))
    with pytest.raises(ConfigError) as e:
        plan_modules(reg, [Selection("talk", "nope", {}),
                           Selection("hear", "ear", {"prefx": "x"}),
                           Selection("smell", "nose", {})])
    msg = str(e.value)
    assert "[talk] module = \"nope\"" in msg and "echo" in msg
    assert "[hear.ear]" in msg and "prefx" in msg
    assert "smell" in msg


def test_missing_extra_names_the_pip_line():
    spec = echo_spec(extra="echo-extra", requires=("definitely_not_installed_pkg_xyz",))
    with pytest.raises(ConfigError) as e:
        plan_modules(registry(spec), [Selection("talk", "echo", {})])
    assert "pip install -e '.[echo-extra]'" in str(e.value)


def test_unselected_module_with_missing_extra_is_fine():
    broken = echo_spec(name="heavy", requires=("definitely_not_installed_pkg_xyz",))
    plan_modules(registry(echo_spec(), broken), [Selection("talk", "echo", {})])


def test_dependencies_must_be_selected_and_build_first():
    order = []

    def build_a(s, ctx):
        order.append("a")
        return "A"

    def build_b(s, ctx):
        order.append("b")
        return ctx.get("first") + "B"

    a = ModuleSpec(slot="first", name="a", settings=EchoSettings, build=build_a)
    b = ModuleSpec(slot="second", name="b", settings=EchoSettings, build=build_b,
                   depends_on=("first",))
    reg = registry(a, b)
    with pytest.raises(ConfigError, match="needs the \\[first\\] slot"):
        plan_modules(reg, [Selection("second", "b", {})])
    planned = plan_modules(reg, [Selection("second", "b", {}), Selection("first", "a", {})])
    built = build_modules(planned, Path("."))
    assert order == ["a", "b"]
    assert built.get("second") == "AB"


def test_context_refuses_undeclared_slots():
    def build(s, ctx):
        return ctx.get("other")

    spec = echo_spec(build=build)
    other = ModuleSpec(slot="other", name="o", settings=EchoSettings, build=lambda s, c: 1)
    planned = plan_modules(registry(spec, other),
                           [Selection("other", "o", {}), Selection("talk", "echo", {})])
    with pytest.raises(ConfigError, match="depends_on"):
        build_modules(planned, Path("."))


def test_lifecycle_warmup_readiness_close():
    planned = plan_modules(registry(echo_spec()), [Selection("talk", "echo", {})])
    built = build_modules(planned, Path("."))
    echo = built.get("talk")
    assert echo.say("hi") == ">hi"
    assert built.readiness() == {"talk": True}
    built.close()
    assert echo.closed


def test_discover_finds_modules_in_a_package_tree(tmp_path, monkeypatch):
    root = tmp_path / "fakemods"
    (root / "talk" / "echo").mkdir(parents=True)
    (root / "__init__.py").write_text("")
    (root / "talk" / "__init__.py").write_text("")
    (root / "talk" / "echo" / "__init__.py").write_text(textwrap.dedent("""
        from pydantic import BaseModel
        from openrecall_server.modules.framework import ModuleSpec
        class S(BaseModel):
            pass
        MODULE = ModuleSpec(slot="talk", name="echo", settings=S, build=lambda s, c: "built")
    """))
    monkeypatch.syspath_prepend(str(tmp_path))
    reg = discover("fakemods")
    assert reg.names("talk") == ["echo"]


def test_discover_rejects_a_module_whose_spec_disagrees_with_its_folder(tmp_path, monkeypatch):
    root = tmp_path / "badmods"
    (root / "talk" / "echo").mkdir(parents=True)
    for p in (root, root / "talk"):
        (p / "__init__.py").write_text("")
    (root / "talk" / "echo" / "__init__.py").write_text(textwrap.dedent("""
        from pydantic import BaseModel
        from openrecall_server.modules.framework import ModuleSpec
        class S(BaseModel):
            pass
        MODULE = ModuleSpec(slot="talk", name="other", settings=S, build=lambda s, c: 1)
    """))
    monkeypatch.syspath_prepend(str(tmp_path))
    with pytest.raises(ConfigError, match="badmods.talk.echo"):
        discover("badmods")


def test_discover_rejects_a_folder_without_module(tmp_path, monkeypatch):
    root = tmp_path / "emptymods"
    (root / "talk" / "echo").mkdir(parents=True)
    for p in (root, root / "talk", root / "talk" / "echo"):
        (p / "__init__.py").write_text("")
    monkeypatch.syspath_prepend(str(tmp_path))
    with pytest.raises(ConfigError, match="MODULE"):
        discover("emptymods")


def test_real_module_tree_discovers():
    discover()  # empty until Plan B; must not raise


def test_build_cleanup_on_exception():
    """IMPORTANT 1: if build() or warmup() raises, close() all built modules and shut down affinity executors."""
    import threading

    closed_modules = []

    class TrackClose:
        def close(self):
            closed_modules.append(self)

    def build_a(s, ctx):
        obj = TrackClose()
        return obj

    def build_b(s, ctx):
        raise RuntimeError("build_b failed")

    a = ModuleSpec(slot="first", name="a", settings=EchoSettings, build=build_a, thread_affine=True)
    b = ModuleSpec(slot="second", name="b", settings=EchoSettings, build=build_b)
    planned = plan_modules(Registry({("first", "a"): a, ("second", "b"): b}),
                           [Selection("first", "a", {}), Selection("second", "b", {})])

    with pytest.raises(RuntimeError, match="build_b failed"):
        build_modules(planned, Path("."))

    assert len(closed_modules) == 1, "module a's close() should have been called"
    # Check that no "module-" threads remain
    threads = [t for t in threading.enumerate() if "module-" in t.name]
    assert not threads, f"affinity executor threads still alive: {[t.name for t in threads]}"

def test_missing_extra_without_name_says_packages_not_pip():
    """SMALL 3: when extra is None but requires missing, say 'missing packages' not 'pip install'."""
    spec = echo_spec(extra=None, requires=("definitely_not_installed_pkg_xyz",))
    with pytest.raises(ConfigError) as e:
        plan_modules(registry(spec), [Selection("talk", "echo", {})])
    msg = str(e.value)
    assert "missing Python packages" in msg
    assert "pip install" not in msg


def test_duplicate_selection_for_same_slot():
    """SMALL 4: selecting the same slot twice is an error."""
    spec = echo_spec()
    with pytest.raises(ConfigError) as e:
        plan_modules(registry(spec), [Selection("talk", "echo", {"prefix": ">"}),
                                      Selection("talk", "echo", {"prefix": ">>"})])
    assert "selected more than once" in str(e.value)


def test_capabilities_exception_reported():
    """SMALL 5: exception from spec.capabilities() is caught and reported."""
    def bad_capabilities(s):
        raise ValueError("capabilities broken")
    
    spec = echo_spec(capabilities=bad_capabilities)
    with pytest.raises(ConfigError) as e:
        plan_modules(registry(spec), [Selection("talk", "echo", {})])
    msg = str(e.value)
    assert "capabilities failed" in msg
    assert "capabilities broken" in msg


def test_failed_warmup_still_closes_the_module():
    closed = []

    class BadWarm:
        def warmup(self):
            raise RuntimeError("warmup failed")

        def close(self):
            closed.append(True)

    spec = ModuleSpec(slot="talk", name="bad", settings=EchoSettings,
                      build=lambda s, ctx: BadWarm())
    planned = plan_modules(registry(spec), [Selection("talk", "bad", {})])
    with pytest.raises(RuntimeError, match="warmup failed"):
        build_modules(planned, Path("."))
    assert closed == [True]
