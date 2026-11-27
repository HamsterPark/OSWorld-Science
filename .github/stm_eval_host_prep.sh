#!/usr/bin/env bash
# CI helper of the build-stm-eval workflow (internal evaluation image); the same steps as the delivery run host prep.
# Frees disk space on a GitHub-hosted ubuntu-24.04 runner, opens /dev/kvm and
# /dev/net/tun to the runner user, and installs the host tools the build needs.
# Run it after actions/checkout and before setup-uv: it deletes the hosted tool cache.
set -euo pipefail

df -h / /mnt 2>/dev/null || true

# Preinstalled SDKs the build does not use (about 30 GB on the hosted image).
sudo rm -rf /usr/share/dotnet /usr/local/lib/android /opt/ghc /usr/local/.ghcup \
  /opt/hostedtoolcache /usr/local/share/boost /usr/local/lib/node_modules \
  /usr/local/share/powershell /usr/share/swift /opt/az /usr/share/miniconda \
  /usr/lib/jvm /opt/microsoft /opt/google /usr/lib/google-cloud-sdk \
  /usr/local/aws-cli /usr/local/aws-sam-cli /usr/local/share/chromium /opt/pipx \
  /usr/share/kotlinc /opt/mssql-tools /usr/local/share/vcpkg /usr/local/julia* \
  "$HOME/.rustup" "$HOME/.cargo" || true
docker system prune -af --volumes >/dev/null || true
sudo apt-get clean || true

ls -la /dev/kvm /dev/net/tun
sudo chmod 666 /dev/kvm /dev/net/tun

ok=0
for attempt in 1 2 3 4 5; do
  if sudo apt-get update -qq &&
     sudo DEBIAN_FRONTEND=noninteractive apt-get install -y -qq --no-install-recommends \
       qemu-utils unzip jq; then
    ok=1
    break
  fi
  echo "apt-get attempt $attempt failed; retrying in 15 s"
  sleep 15
done
if [ "$ok" != 1 ]; then
  echo "::error::could not install qemu-utils, unzip and jq"
  exit 1
fi

# The root disk held the 22.8 GiB image with room to spare in the November 2026 runs.
# If a larger second disk is mounted at /mnt, keep the fast VM working copies there.
if mountpoint -q /mnt && [ "$(stat -c %d /mnt)" != "$(stat -c %d /)" ]; then
  avail=$(df -BG --output=avail /mnt | tail -n 1 | tr -dc '0-9')
  if [ "${avail:-0}" -ge 40 ]; then
    sudo mkdir -p /mnt/osci_vm
    sudo chown "$(id -u):$(id -g)" /mnt/osci_vm
    if [ -n "${GITHUB_ENV:-}" ]; then
      echo "OSCI_VM_FAST_DIR=/mnt/osci_vm" >> "$GITHUB_ENV"
    fi
    echo "OSCI_VM_FAST_DIR=/mnt/osci_vm (${avail} GB free)"
  fi
fi

df -h / /mnt 2>/dev/null || true
