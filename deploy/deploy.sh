#!/usr/bin/env bash
# OpenRecall one-command deploy: detect the hardware, pick a profile, start it.
#
#   ./deploy/deploy.sh              # detect, write .env if absent, start
#   ./deploy/deploy.sh --detect     # print what it would choose, change nothing
#   ./deploy/deploy.sh --force      # overwrite an existing .env
#   ./deploy/deploy.sh --profile X  # override detection (apple|nvidia|cpu|cloud)
#
# Generation is idempotent: an existing .env is never overwritten without
# --force, because it holds the operator's endpoints and clobbering it
# silently would be worse than doing nothing. .env carries only compose-level
# facts (uid/gid, data dir, endpoints); models and every other server setting
# live in deploy/config.toml, which is written once and never regenerated
# (--force replaces .env only, not config.toml).
set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
ENV_FILE="$REPO_ROOT/deploy/.env"
COMPOSE_FILE="$REPO_ROOT/deploy/docker-compose.yml"

FORCE=0
DETECT_ONLY=0
PROFILE_OVERRIDE=""

while [ $# -gt 0 ]; do
    case "$1" in
        --force)   FORCE=1 ;;
        --detect)  DETECT_ONLY=1 ;;
        --profile) PROFILE_OVERRIDE="${2:-}"; shift ;;
        -h|--help) sed -n '2,14p' "$0" | sed 's/^# \{0,1\}//'; exit 0 ;;
        *) echo "unknown option: $1" >&2; exit 2 ;;
    esac
    shift
done

# --- Container runtime -------------------------------------------------------
detect_runtime() {
    if command -v docker >/dev/null 2>&1 && docker info >/dev/null 2>&1; then
        echo "docker"
    elif command -v podman >/dev/null 2>&1; then
        echo "podman"
    else
        echo "none"
    fi
}

# --- Hardware ----------------------------------------------------------------
# Order matters: check for a usable GPU before falling back to CPU, and treat
# Apple Silicon specially because a container there cannot reach Metal.
detect_profile() {
    local os arch
    os="$(uname -s)"
    arch="$(uname -m)"

    if [ "$os" = "Darwin" ] && [ "$arch" = "arm64" ]; then
        echo "apple"; return
    fi
    # nvidia-smi present AND actually able to talk to a driver. The binary
    # alone is not enough: it ships in images with no device attached.
    if command -v nvidia-smi >/dev/null 2>&1 && nvidia-smi -L >/dev/null 2>&1; then
        echo "nvidia"; return
    fi
    echo "cpu"
}

RUNTIME="$(detect_runtime)"
PROFILE="${PROFILE_OVERRIDE:-$(detect_profile)}"

echo "detected:"
echo "  os/arch          : $(uname -s)/$(uname -m)"
echo "  container runtime: $RUNTIME"
echo "  profile          : $PROFILE${PROFILE_OVERRIDE:+ (overridden)}"

case "$PROFILE" in
    apple)
        INFERENCE_URL="http://host.docker.internal:8767"
        OLLAMA_HOST="http://host.docker.internal:11434/v1"
        echo "  inference        : NATIVE host process (Docker on macOS has no Metal access)"
        ;;
    nvidia)
        # Inference runs NATIVELY on the host, exactly as on apple — the host
        # is where the driver is. That is why this profile needs no CUDA base
        # image, no GPU device reservation and no nvidia-container-toolkit:
        # nothing GPU-touching runs inside a container. Containerising
        # inference too is a later convenience, not a prerequisite.
        INFERENCE_URL="http://host.docker.internal:8767"
        OLLAMA_HOST="http://host.docker.internal:11434/v1"
        echo "  inference        : NATIVE host process on the GPU"
        echo "  gpu              : $(nvidia-smi --query-gpu=name,memory.total --format=csv,noheader 2>/dev/null | head -1 || echo 'nvidia-smi unavailable')"
        ;;
    cpu)
        INFERENCE_URL="http://inference:8767"
        # No Ollama container is started here, so point at the host's.
        OLLAMA_HOST="http://host.docker.internal:11434/v1"
        echo "  inference        : CPU container (faster-whisper small.en, ~3.5x realtime)"
        ;;
    cloud)
        INFERENCE_URL=""
        OLLAMA_HOST=""
        echo "  inference        : cloud endpoints (nothing local started)"
        ;;
    *)
        echo "unknown profile: $PROFILE" >&2; exit 2 ;;
esac

if [ "$RUNTIME" = "none" ]; then
    echo
    echo "No container runtime found. Install Docker Desktop (macOS) or docker/podman (Linux)."
    exit 1
fi

if [ "$DETECT_ONLY" = "1" ]; then
    echo
    echo "(--detect: nothing written, nothing started)"
    exit 0
fi

# --- .env generation (idempotent) -------------------------------------------
if [ -e "$ENV_FILE" ] && [ "$FORCE" != "1" ]; then
    echo
    echo "$ENV_FILE already exists — leaving it alone."
    echo "It holds your endpoints; pass --force to regenerate it (config.toml is never regenerated)."
    if grep -Eq '^[[:space:]]*(export[[:space:]]+)?OPENRECALL_(INFERENCE_URL=|LLM_|EMBED_|VLM_|ASR_BACKEND=|FASTER_WHISPER_|WHISPER_|SPEAKER_|PARAKEET_)' "$ENV_FILE"; then
        echo
        echo "WARNING: $ENV_FILE sets old-style server settings (OPENRECALL_LLM_*, _EMBED_*,"
        echo "_VLM_*, _ASR_BACKEND, _FASTER_WHISPER_*, _WHISPER_*, _SPEAKER_*, _PARAKEET_*)."
        echo "These are no longer read; model and engine choices now live in deploy/config.toml."
        echo "To migrate them:"
        echo "    set -a; . deploy/.env; set +a; python server/scripts/migrate_config.py --from-env > deploy/config.toml"
    fi
else
    umask 077          # endpoints and, later, possibly keys
    cat > "$ENV_FILE" <<EOF
# Generated by deploy/deploy.sh on $(date -u +%Y-%m-%dT%H:%M:%SZ) for profile: $PROFILE
# Edit freely — this file is never overwritten without --force.

# Match the data volume's owner. Secret creation on first boot is not guarded
# against PermissionError, so a mismatch aborts the container.
OPENRECALL_UID=$(id -u)
OPENRECALL_GID=$(id -g)

# Where the recordings live. Back this up (see deploy/README.md).
OPENRECALL_DATA=./data

# Compose-level overrides for container-only facts (inside a container,
# localhost is the container). Models and everything else live in config.toml.
# Where ASR and speaker embedding run:
OPENRECALL_INFERENCE_URL_OVERRIDE=$INFERENCE_URL
# Ollama (LLM, embeddings, vision):
OPENRECALL_OLLAMA_URL=$OLLAMA_HOST
EOF
    echo
    echo "wrote $ENV_FILE"
fi

# --- config.toml generation (idempotent) ------------------------------------
CONFIG_FILE="$REPO_ROOT/deploy/config.toml"
if [ ! -f "$CONFIG_FILE" ]; then
    case "$PROFILE" in
        nvidia) ASR_TABLE='[asr]
module = "faster_whisper"

[asr.faster_whisper]
device = "cuda"
compute_type = "float16"
model = "large-v3-turbo"' ;;
        cpu) ASR_TABLE='[asr]
module = "faster_whisper"

[asr.faster_whisper]
device = "cpu"
compute_type = "int8"
model = "small.en"' ;;
        *) ASR_TABLE='[asr]
module = "whisper_mlx"' ;;
    esac
    cat > "$CONFIG_FILE" <<EOF
# Generated by deploy/deploy.sh for profile: $PROFILE. Edit freely; see
# server/config.example.toml for every key.
$ASR_TABLE

[llm.openai_compatible]
model = "qwen2.5:7b"

[embed.openai_compatible]
model = "nomic-embed-text"
EOF
    echo "wrote $CONFIG_FILE"
fi

# --- Start -------------------------------------------------------------------
echo
if [ "$PROFILE" = "apple" ] || [ "$PROFILE" = "nvidia" ]; then
    # The honest limit: "one command" does not cover the native sidecar.
    if ! curl -fsS --max-time 2 http://127.0.0.1:8767/info >/dev/null 2>&1; then
        if [ "$PROFILE" = "nvidia" ]; then
            echo "The inference sidecar is not running. On this profile it runs NATIVELY"
            echo "on the host, where the GPU driver is. Start it first, in another"
            echo "terminal:"
            echo
            echo "    cd $REPO_ROOT/server"
            echo "    pip install -e '.[fasterwhisper,speaker]'"
            echo "    python -u scripts/run_inference.py --config $REPO_ROOT/deploy/config.toml \\"
            echo "        --host 0.0.0.0 --port 8767"
            echo
            echo "Check the log says device=cuda, then re-run this script."
            echo "(--host 0.0.0.0 matters: the default 127.0.0.1 is not reachable from"
            echo " inside the container.)"
            echo
            exit 1
        fi
        echo "The inference sidecar is not running. On this profile it runs NATIVELY,"
        echo "because a container on macOS cannot reach Metal. Start it first, in"
        echo "another terminal:"
        echo
        echo "    cd $REPO_ROOT/server"
        echo "    python -u scripts/run_inference.py --config $REPO_ROOT/deploy/config.toml \\"
        echo "        --host 0.0.0.0 --port 8767"
        echo
        echo "(--host 0.0.0.0 matters: the default 127.0.0.1 is not reachable from"
        echo " inside the container.)"
        echo
        echo "Then re-run this script."
        exit 1
    fi
    echo "inference sidecar: reachable on :8767"
fi

# The cpu profile also brings up the inference container; apple and nvidia do
# not, because their sidecar is the native process checked above.
#
# Two explicit calls rather than an args array: macOS ships bash 3.2, where
# expanding an EMPTY array under `set -u` ("${arr[@]}") is an unbound-variable
# error. That broke the apple profile — the default on a Mac — while the cpu
# path, whose array is non-empty, kept working and hid it.
if [ "$PROFILE" = "cpu" ]; then
    echo "starting the core and the CPU inference container…"
    echo "(first run downloads the ASR model into a named volume — allow a few minutes)"
    $RUNTIME compose --env-file "$ENV_FILE" --profile cpu -f "$COMPOSE_FILE" up -d --build
else
    echo "starting the core…"
    $RUNTIME compose --env-file "$ENV_FILE" -f "$COMPOSE_FILE" up -d --build
fi

echo
echo "up. Follow the log for the bearer token and signing key:"
echo "    $RUNTIME compose -f $COMPOSE_FILE logs -f core"
