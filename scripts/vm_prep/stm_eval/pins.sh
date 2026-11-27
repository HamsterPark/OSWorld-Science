#!/usr/bin/env bash
# What the ubuntu_stm_eval build takes from its caller (sourced by the scripts of this directory).
#
# Unlike ../stm/pins.sh this file pins nothing about STM-Bench: the freeze commit, and with it the Python build, the Qt
# version and the package list, come from the tarball of that commit (deploy/osworld/guest/pins.sh and apt-packages.txt
# inside it). Nothing here may default to a commit: an image built from "whatever was current" is not a frozen one.
#
#   STM_COMMIT        the freeze commit, 40 hex digits (the tarball's `git archive` of it is STM_SRC_TARBALL)
#   STM_SRC_TARBALL   `git archive` of that commit (deploy/eval/build_image.sh of STM-Bench makes it)
#   STM_TASKS_JSON    the private task list {task_id: {scenario, seed}}; an input of the build, never a repository file
: "${STM_COMMIT:?STM_COMMIT: the freeze commit, 40 hex digits}"
: "${STM_SRC_TARBALL:?STM_SRC_TARBALL: git archive of the freeze commit}"
case "$STM_COMMIT" in *[!0-9a-f]*) echo "STM_COMMIT is not hex"; exit 1;; esac
[ "${#STM_COMMIT}" -eq 40 ] || { echo "STM_COMMIT needs all 40 hex digits"; exit 1; }
[ "${STM_COMMIT//0/}" != "" ] || { echo "STM_COMMIT is the placeholder"; exit 1; }
[ -s "$STM_SRC_TARBALL" ] || { echo "no source tarball at STM_SRC_TARBALL"; exit 1; }
# The account the agent works as in the OSWorld base image, and the console's service account (the guest's pins.sh
# has the same defaults).
export AGENT_USER=${AGENT_USER:-user}
export STM_USER=${STM_USER:-stm}
