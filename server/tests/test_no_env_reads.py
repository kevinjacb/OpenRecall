"""G2: only openrecall_server/config/ may read the process environment."""
import ast
from pathlib import Path

SERVER = Path(__file__).resolve().parents[1]
ALLOWED = SERVER / "src" / "openrecall_server" / "config"


def _env_reads(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(), filename=str(path))
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and node.attr in ("environ", "getenv", "environb"):
            hits.append(f"{path.relative_to(SERVER)}:{node.lineno} .{node.attr}")
        if isinstance(node, ast.ImportFrom) and node.module == "os":
            for alias in node.names:
                if alias.name in ("environ", "getenv", "environb"):
                    hits.append(f"{path.relative_to(SERVER)}:{node.lineno} from os import "
                                f"{alias.name}")
    return hits


def test_nothing_outside_the_config_package_reads_the_environment():
    files = [p for root in ("src", "scripts") for p in (SERVER / root).rglob("*.py")
             if ALLOWED not in p.parents]
    hits = [h for p in files for h in _env_reads(p)]
    assert not hits, "read config via AppConfig instead:\n" + "\n".join(hits)


def test_no_from_env_constructors_remain():
    offenders = [str(p.relative_to(SERVER)) for p in (SERVER / "src").rglob("*.py")
                 if "def from_env" in p.read_text() or "def load_agent_config" in p.read_text()]
    assert not offenders, offenders
