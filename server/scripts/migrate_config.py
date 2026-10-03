#!/usr/bin/env python3
"""Convert old OPENRECALL_* environment variables or an old-layout config.toml
into the new config.toml layout.

    python scripts/migrate_config.py --from-env > config.toml
    python scripts/migrate_config.py --from-file old-config.toml > config.toml

The output is validated before it is printed; anything that cannot be carried
over is listed on stderr.
"""
from __future__ import annotations

import argparse
import sys
import tomllib
from pathlib import Path

from openrecall_server.config import AppConfig
from openrecall_server.config.cli import current_environment
from openrecall_server.config.legacy import (
    LEGACY_ENV, dump_toml, flatten_old_file, migrate_legacy,
)


def main() -> None:
    ap = argparse.ArgumentParser(description=__doc__,
                                 formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--from-env", action="store_true",
                     help="read the legacy OPENRECALL_* variables from this shell")
    src.add_argument("--from-file", metavar="PATH", help="an old-layout config.toml")
    args = ap.parse_args()

    if args.from_env:
        flat = {k: v for k, v in current_environment().items() if k in LEGACY_ENV}
    else:
        with Path(args.from_file).open("rb") as f:
            flat = flatten_old_file(tomllib.load(f))
    data, notes = migrate_legacy(flat)
    text = dump_toml(data)
    AppConfig.model_validate(tomllib.loads(text))  # never print text that will not load
    for note in notes:
        print(f"note: {note}", file=sys.stderr)
    sys.stdout.write(text)


if __name__ == "__main__":
    main()
