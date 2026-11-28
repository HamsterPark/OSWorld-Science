#!/usr/bin/env bash
# Build vm/images/ubuntu_stm_eval.qcow2: the OSWorld base + the STM-Bench evaluation console (see README.md).
# Normally called by deploy/eval/build_image.sh of the STM-Bench repository, which prepares the inputs and checks the
# result; it can be run by hand:
#
#   STM_COMMIT=<40 hex> STM_SRC_TARBALL=<git archive of it> STM_TASKS_JSON=<private tasks.json> \
#     [STM_SETUP_ARGS="--smoke"] scripts/vm_prep/stm_eval/build_image.sh [port]       # default 5191
#
# Unlike ../stm/build_image.sh nothing is fetched from GitHub: the source is the tarball, so the build needs no
# account, token or network path to the repository (apt and the Python and Qt downloads still need the network).
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
# shellcheck disable=SC1091
. "$HERE/pins.sh"
case " ${STM_SETUP_ARGS:-} " in
  *" --no-tasks "*) ;;
  *) : "${STM_TASKS_JSON:?the private task list: STM_TASKS_JSON=<file> (or STM_SETUP_ARGS=--no-tasks)}" ;;
esac
exec "$HERE/../common/build_image.sh" ubuntu_stm_eval "${1:-5191}" "$HERE/provision_guest.sh"
