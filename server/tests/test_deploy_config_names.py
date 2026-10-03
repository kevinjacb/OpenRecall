"""Deploy files must not set variables the server refuses at startup."""
import re
from pathlib import Path

from openrecall_server.config.legacy import LEGACY_ENV

DEPLOY = Path(__file__).resolve().parents[2] / "deploy"


def test_no_deploy_file_sets_a_legacy_variable():
    offenders = []
    for path in DEPLOY.iterdir():
        # Dotfiles (.env) are generated per machine and gitignored.
        if path.is_file() and not path.name.startswith("."):
            for n, line in enumerate(path.read_text().splitlines(), 1):
                for name in re.findall(r"\b(OPENRECALL_[A-Z0-9_]+)\b", line):
                    if name in LEGACY_ENV:
                        offenders.append(f"{path.name}:{n} {name}")
    assert not offenders, "\n".join(offenders)
