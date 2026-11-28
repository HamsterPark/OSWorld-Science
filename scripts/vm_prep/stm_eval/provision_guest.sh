#!/usr/bin/env bash
# Host-side provisioner of the ubuntu_stm_eval guest, called by common/build_image.sh as `provision_guest.sh --port P`.
#   STM_COMMIT=<40 hex> STM_SRC_TARBALL=<file> STM_TASKS_JSON=<private tasks.json> provision_guest.sh --port 5191 [--smoke]
# Extra arguments go to stm_setup.py (--smoke, --no-tasks, --no-scrub); build_image.sh passes them through STM_SETUP_ARGS.
set -euo pipefail
PORT=5191
EXTRA=()
while [ $# -gt 0 ]; do case "$1" in --port) PORT=$2; shift 2;; *) EXTRA+=("$1"); shift;; esac; done
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../../.." && pwd)
# shellcheck disable=SC1091
. "$HERE/pins.sh"
# shellcheck disable=SC2086
exec uv --directory "$REPO" run python "$HERE/stm_setup.py" --port "$PORT" --commit "$STM_COMMIT" \
  --src-tarball "$STM_SRC_TARBALL" ${EXTRA[@]+"${EXTRA[@]}"} ${STM_SETUP_ARGS:-}
