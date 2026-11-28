#!/usr/bin/env bash
# In-guest bootstrap of the ubuntu_stm_eval snapshot, run through common/guest_run.py as the agent's account (`user`)
# by stm_setup.py. It runs the freeze commit's own deploy/osworld/guest/install.sh on the source tarball that was
# uploaded with it (nothing is fetched from GitHub). Inputs, uploaded to /tmp/stm-prov (mode 0700): install.env (the
# pins of that commit's pins.sh and its STM_COMMIT), src.tar (git archive of the commit) and tasks.json (the private
# task list). Nothing is printed from the task list. All three are removed at the end, tasks.json shredded.
set -euo pipefail
export DEBIAN_FRONTEND=noninteractive
P=/tmp/stm-prov
PW=${SUDO_PASSWORD:-password}
S() { echo "$PW" | sudo -S -E "$@"; }
trap 'shred -u -z "$P/tasks.json" 2>/dev/null || true; rm -rf "$P/src" "$P/src.tar" "$P/install.env"' EXIT

# shellcheck disable=SC1091
. "$P/install.env"
updated=0
for _ in $(seq 1 30); do
  if S apt-get -o DPkg::Lock::Timeout=180 update && S apt-get -o DPkg::Lock::Timeout=180 install --no-install-recommends -y ca-certificates curl tar xz-utils; then
    updated=1
    break
  fi
  sleep 5
done
[ "$updated" = 1 ]
rm -rf "$P/src"; mkdir -p "$P/src"
tar -xf "$P/src.tar" -C "$P/src" deploy/osworld/guest
STM_SRC_TARBALL="$P/src.tar" STM_SKIP_APT_UPDATE=1 STM_TASKS_JSON="$P/tasks.json" STM_INSTALL_ENV="$P/install.env" \
  S bash "$P/src/deploy/osworld/guest/install.sh"
# gsettings commits through dconf on the session bus. The control plane need not export the bus address, and without it
# the write is not committed; use the login session's bus when its socket exists, and read the values back.
uid=$(id -u)
if [ -z "${DBUS_SESSION_BUS_ADDRESS:-}" ] && [ -S "/run/user/$uid/bus" ]; then
  export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$uid}" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus"
fi
gsettings set org.gnome.desktop.notifications show-banners false || true
gsettings set org.gnome.desktop.session idle-delay 0 || true
gsettings set org.gnome.desktop.screensaver lock-enabled false || true
for k in "notifications show-banners" "session idle-delay" "screensaver lock-enabled"; do
  # shellcheck disable=SC2086
  echo "gsettings org.gnome.desktop.$k: $(gsettings get org.gnome.desktop.$k 2>&1 || true)"
done
echo "bootstrap done: ${STM_COMMIT:0:12}"
