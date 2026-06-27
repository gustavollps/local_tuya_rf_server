#!/usr/bin/env bash
set -euo pipefail

# Edit these values for your Termux/SSH server.
REMOTE_USER="u0_a366"
REMOTE_HOST="192.168.196.172"
REMOTE_PORT="8022"

REMOTE_DIR="~/tuya"
REMOTE_VENV="~/tuya_env/bin/activate"
REMOTE_MODULE="app.main"
REMOTE_LOG="$REMOTE_DIR/tuya_server.log"
REMOTE_PID="$REMOTE_DIR/tuya_server.pid"
SERVER_ARGS=""
SSH_OPTIONS=(
  -o ServerAliveInterval=10
  -o ServerAliveCountMax=3
  -o ConnectTimeout=10
)

LOCAL_PATHS=("app")

log() {
  printf '[deploy] %s\n' "$*" >&2
}

if [[ -n "$REMOTE_USER" ]]; then
  SSH_TARGET="$REMOTE_USER@$REMOTE_HOST"
else
  SSH_TARGET="$REMOTE_HOST"
fi

for path in "${LOCAL_PATHS[@]}"; do
  if [[ ! -e "$path" ]]; then
    echo "Missing local path: $path" >&2
    exit 1
  fi
done

log "Target: $SSH_TARGET:$REMOTE_DIR"
log "Paths: ${LOCAL_PATHS[*]}"
log "Checking SSH connectivity..."
ssh "${SSH_OPTIONS[@]}" -p "$REMOTE_PORT" "$SSH_TARGET" "echo '[remote] ssh ok'"

remote_script=$(
printf 'REMOTE_DIR=%q\n' "$REMOTE_DIR"
printf 'REMOTE_VENV=%q\n' "$REMOTE_VENV"
printf 'REMOTE_MODULE=%q\n' "$REMOTE_MODULE"
printf 'REMOTE_LOG=%q\n' "$REMOTE_LOG"
printf 'REMOTE_PID=%q\n' "$REMOTE_PID"
printf 'SERVER_ARGS=%q\n' "$SERVER_ARGS"
cat <<'REMOTE_SCRIPT'
set -euo pipefail

log() {
  printf '[remote] %s\n' "$*" >&2
}

REMOTE_DIR="${REMOTE_DIR/#\~/$HOME}"
REMOTE_VENV="${REMOTE_VENV/#\~/$HOME}"
REMOTE_LOG="${REMOTE_LOG/#\~/$HOME}"
REMOTE_PID="${REMOTE_PID/#\~/$HOME}"
OLD_REMOTE_SERVER="$REMOTE_DIR/tuya_server.py"

log "Resolved REMOTE_DIR=$REMOTE_DIR"
log "Creating remote directory"
mkdir -p "$REMOTE_DIR"

if [[ -f "$REMOTE_PID" ]]; then
  log "Found PID file: $REMOTE_PID"
  old_pid="$(cat "$REMOTE_PID" 2>/dev/null || true)"
  if [[ -n "$old_pid" ]] && kill -0 "$old_pid" 2>/dev/null; then
    log "Stopping previous PID $old_pid"
    kill "$old_pid" 2>/dev/null || true
  else
    log "PID file did not point to a running process"
  fi
else
  log "No PID file found"
fi

log "Killing any remaining old or new server processes"
pkill -f "$OLD_REMOTE_SERVER" 2>/dev/null || true
pkill -f "python.*-m $REMOTE_MODULE" 2>/dev/null || true
sleep 1
pkill -9 -f "$OLD_REMOTE_SERVER" 2>/dev/null || true
pkill -9 -f "python.*-m $REMOTE_MODULE" 2>/dev/null || true

log "Removing old single-file server layout"
rm -f "$REMOTE_DIR/tuya_server.py" "$REMOTE_DIR/devices.py"
rm -rf "$REMOTE_DIR/__pycache__" "$REMOTE_DIR/app"

log "Receiving uploaded files"
tar -xf - -C "$REMOTE_DIR"
log "Upload extracted"

log "Activating venv: $REMOTE_VENV"
cd "$REMOTE_DIR"
# shellcheck disable=SC1090
source "$REMOTE_VENV"

log "Starting server"
nohup bash -c '
while true; do
  python -m "$1" $2
  status="$?"
  printf "[remote] %s exited with status %s; restarting in 2s\n" "$1" "$status" >&2
  sleep 2
done
' bash "$REMOTE_MODULE" "$SERVER_ARGS" > "$REMOTE_LOG" 2>&1 &
new_pid="$!"
echo "$new_pid" > "$REMOTE_PID"

sleep 1
if kill -0 "$new_pid" 2>/dev/null; then
  log "Started $REMOTE_MODULE with PID $new_pid"
  log "Log: $REMOTE_LOG"
else
  log "Server process exited immediately. Last log lines:"
  tail -n 40 "$REMOTE_LOG" >&2 || true
  exit 1
fi
REMOTE_SCRIPT
)

log "Uploading files and running remote deploy..."
tar --exclude='*/__pycache__' --exclude='*.pyc' -cf - "${LOCAL_PATHS[@]}" | ssh "${SSH_OPTIONS[@]}" -p "$REMOTE_PORT" "$SSH_TARGET" \
  "bash -lc $(printf '%q' "$remote_script")"
log "Deploy finished"
