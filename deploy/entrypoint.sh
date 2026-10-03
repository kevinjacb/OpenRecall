#!/bin/sh
# OpenRecall core entrypoint.
#
# Turns the container's environment into gateway flags, and fails fast on the
# handful of misconfigurations that are silent or confusing otherwise. Each
# check below exists because the failure it prevents was observed or traced in
# source — none are speculative.
set -eu

DB="${OPENRECALL_DB:-/data/events.db}"
DATA_DIR="$(dirname "$DB")"

# --- 1. The data volume must be writable BEFORE first boot -------------------
# Secret creation (auth.py, commands/signing.py) wraps only the chmod, not the
# write. On a volume owned by another UID the container dies with a bare
# PermissionError traceback and no indication that ownership is the problem.
#
# The check is a real write, not `[ -w ]`. Docker Desktop's macOS bind mounts
# present permission bits that do not reflect what the container can actually
# do: against a host directory mode 555, `[ -w ]` succeeds and the failure
# surfaces later as `sqlite3.OperationalError: unable to open database file`,
# pointing at the event store rather than at the volume. Observed 2026-09-17,
# on the apple profile this image is built for.
_probe="$DATA_DIR/.openrecall-write-probe.$$"
if ! ( : > "$_probe" ) 2>/dev/null; then
    echo "FATAL: $DATA_DIR is not writable by uid $(id -u)." >&2
    echo "The server creates its token and Ed25519 signing key there on first" >&2
    echo "boot. Fix the volume ownership on the host, e.g.:" >&2
    echo "    sudo chown -R $(id -u):$(id -g) <host path>" >&2
    echo "or rebuild the image with --build-arg UID=\$(id -u) --build-arg GID=\$(id -g)." >&2
    exit 1
fi
rm -f "$_probe"

# --- 2. The configuration must load -------------------------------------------
# One config file (config.toml) now carries every setting: endpoints, model
# names and the inference URL. --check-config loads and validates it exactly
# as the gateway will, and prints every problem at once.
CONFIG="${OPENRECALL_CONFIG:-$DATA_DIR/config.toml}"
if ! python -u /app/scripts/run_gateway.py --config "$CONFIG" --check-config >/tmp/check-config.txt 2>&1; then
    cat /tmp/check-config.txt >&2
    echo "FATAL: the configuration above does not load. Edit $CONFIG." >&2
    exit 1
fi

# --- 3. Secrets go to the volume, not a throwaway layer ----------------------
# --key-file and --token-file are independent flags that do NOT follow --db.
# Left at their defaults they resolve relative to the working directory, which
# is inside the image — so the phone would need re-pairing after every restart.
exec python -u /app/scripts/run_gateway.py \
    --host 0.0.0.0 \
    --port "${OPENRECALL_WS_PORT:-8765}" \
    --http-port "${OPENRECALL_HTTP_PORT:-8766}" \
    --db "$DB" \
    --key-file "${OPENRECALL_KEY_FILE:-$DATA_DIR/server_ed25519.key}" \
    --token-file "${OPENRECALL_TOKEN_FILE:-$DATA_DIR/server_token}" \
    --config "$CONFIG" \
    "$@"
