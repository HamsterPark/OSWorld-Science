#!/usr/bin/env python3
"""Provision the ubuntu_stm_eval guest through the control plane (the host side of provision_guest.sh).

    STM_TASKS_JSON=<private tasks.json> stm_setup.py --port 5191 --commit <40 hex> --src-tarball <git archive> [--smoke]

Like ../stm/stm_setup.py (whose helpers it reuses), with three differences:
  * the source is a tarball of the freeze commit, uploaded to the guest; nothing is fetched from GitHub;
  * the pins (Python build, Qt version) are those of deploy/osworld/guest/pins.sh inside that tarball;
  * the checks also cover the evaluation guest's additions: the data directory /srv/stm-data (stm's, readable,
    not writable by the agent's account, empty before a task) and the system Python's numpy and scipy.
The full check of a built image, with a scan and the keyboard, is check_image.py.

Seeds are never printed: the task list is read for its shape only.
"""
from __future__ import annotations

import argparse
import importlib.util
import os
import pathlib
import re
import subprocess
import sys
import tarfile
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[2]
PIN_NAMES = ("STM_REPO_URL", "PY_RELEASE", "PY_VERSION", "PY_SHA256", "PY_URL", "PYSIDE_PIN", "AGENT_USER", "STM_USER")
PROV = "/tmp/stm-prov"
PINS_IN_TARBALL = "deploy/osworld/guest/pins.sh"


def _load_base():
    """The helpers of the delivered stm provisioner (check_tasks, install_env, run, verify)."""
    spec = importlib.util.spec_from_file_location("stm_setup_base", HERE.parent / "stm" / "stm_setup.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


base = _load_base()


def pins_of_tarball(tarball: pathlib.Path, commit: str) -> dict[str, str]:
    """The pins of the commit's own pins.sh (the caller's environment takes precedence, as in the shell file)."""
    with tarfile.open(tarball) as tf:
        try:
            member = tf.extractfile(PINS_IN_TARBALL)
        except KeyError:
            raise SystemExit(f"the source tarball has no {PINS_IN_TARBALL}") from None
        text = member.read()
    with tempfile.TemporaryDirectory() as td:
        pins_sh = pathlib.Path(td) / "pins.sh"
        pins_sh.write_bytes(text)
        script = 'set -a; . "$1"; set +a; for n in "${@:2}"; do printf "%s=%s\\0" "$n" "${!n}"; done'
        out = subprocess.run(["bash", "-c", script, "_", str(pins_sh), *PIN_NAMES], capture_output=True,
                             check=True).stdout
    pins = dict(item.split("=", 1) for item in out.decode().split("\0") if item)
    pins["STM_COMMIT"] = commit
    return pins


def verify(guest) -> bool:
    ok = base.verify(guest)
    checks = [
        ("the data directory belongs to stm, mode 755", "[ \"$(stat -c '%U %a' /srv/stm-data)\" = 'stm 755' ]"),
        ("the data directory can be read", "ls /srv/stm-data >/dev/null"),
        ("the data directory cannot be written", "! touch /srv/stm-data/.probe 2>/dev/null"),
        ("the system python3 imports numpy and scipy", "/usr/bin/python3 -c 'import numpy, scipy'"),
        ("no data copy exists before a task", "test -z \"$(ls -A /srv/stm-data)\""),
    ]
    for name, cmd in checks:
        rc, out = base.run(guest, cmd, 90)
        print(f"  [{'ok' if rc == 0 else 'FAIL'}] {name}" + ("" if rc == 0 else f"  ({out[-200:]})"))
        ok &= rc == 0
    return ok


def smoke(guest, task_id: str, shot: pathlib.Path, pw: str) -> bool:
    good = base.smoke(guest, task_id, shot, pw)
    rc, files = base.run(guest, "ls -la /srv/stm-data | tail -n +2")
    print("  data copy after start (names only, the console writes it as it saves):\n"
          + "\n".join("    " + ln for ln in files.splitlines()))
    rc2, _ = base.run(guest, "test -z \"$(ls -A /srv/stm-data)\"", 60)
    print(f"  data copy empty again after the reset: {'yes' if rc2 == 0 else 'NO'}")
    return good and rc2 == 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--port", type=int, required=True)
    ap.add_argument("--commit", required=True, help="the freeze commit, 40 hex digits")
    ap.add_argument("--src-tarball", required=True, type=pathlib.Path, help="git archive of the freeze commit")
    ap.add_argument("--tasks-json", default=os.environ.get("STM_TASKS_JSON"))
    ap.add_argument("--no-tasks", action="store_true",
                    help="bake no task list into the image (a seed in an image file is readable by whoever holds it)")
    ap.add_argument("--smoke", action="store_true", help="start the console once through stm-start, then reset")
    ap.add_argument("--no-scrub", action="store_true", help="do not overwrite the free space with zeros")
    ap.add_argument("--minutes", type=float, default=40)
    ap.add_argument("--screenshot", default="stm_eval_smoke.png")
    a = ap.parse_args()
    if not re.fullmatch(r"[0-9a-f]{40}", a.commit) or set(a.commit) == {"0"}:
        raise SystemExit("--commit needs the 40 hex digits of the freeze commit")
    if not a.src_tarball.is_file():
        raise SystemExit("the source tarball does not exist")
    if a.no_tasks and a.smoke:
        raise SystemExit("--smoke needs a task list")
    if not a.tasks_json and not a.no_tasks:
        raise SystemExit("give the private task list: STM_TASKS_JSON=<file> or --tasks-json (or --no-tasks)")
    tasks_path = pathlib.Path(a.tasks_json) if a.tasks_json and not a.no_tasks else None
    ids = base.check_tasks(tasks_path) if tasks_path else []
    pins = pins_of_tarball(a.src_tarball, a.commit)
    if a.no_tasks:
        pins["STM_NO_TASKS"] = "1"
    pw = os.environ.get("SUDO_PASSWORD", "password")

    sys.path.insert(0, str(REPO / "src"))
    sys.path.insert(0, str(HERE.parent / "common"))
    import guest_run                                   # noqa: E402  (common/guest_run.py)
    from osworld_science.guest.client import Guest     # noqa: E402

    guest = Guest(a.port)
    if not guest.alive(require_display=False):
        raise SystemExit(f"no guest on :{a.port}")
    base.run(guest, f"rm -rf {PROV}; mkdir -p -m 700 {PROV}")
    with tempfile.TemporaryDirectory() as td:
        env_file = pathlib.Path(td) / "install.env"
        env_file.write_text(base.install_env(pins), encoding="utf-8")
        guest.upload(env_file, f"{PROV}/install.env")
    guest.upload(a.src_tarball, f"{PROV}/src.tar")
    if tasks_path:
        guest.upload(tasks_path, f"{PROV}/tasks.json")
    base.run(guest, f"chmod 600 {PROV}/*")
    print(f"installing STM-Bench {a.commit[:12]} from the tarball ({len(ids)} tasks baked; the list is not printed)")
    rc = guest_run.run(guest, "stm_bootstrap", HERE / "bootstrap_guest.sh", a.minutes)
    if rc != 0:
        return rc
    base.run(guest, f"rm -rf {PROV}")
    ok = verify(guest)
    if a.smoke:
        ok &= smoke(guest, ids[0], pathlib.Path(a.screenshot), pw)
        ok &= verify(guest)
    if not a.no_scrub:
        print("overwriting free space with zeros (the deleted private copy of the task list must not be recoverable)")
        fill = ("avail=$(df --output=avail -B1M / | tail -1 | tr -d ' '); "
                f"echo {pw} | sudo -S dd if=/dev/zero of=/zero.fill bs=1M count=$((avail-1024)) status=none || true; "
                f"sync; echo {pw} | sudo -S rm -f /zero.fill; sync")
        script = pathlib.Path(tempfile.gettempdir()) / "stm_scrub.sh"
        script.write_text("#!/bin/bash\n" + fill + "\n", encoding="utf-8")
        ok &= guest_run.run(guest, "stm_scrub", script, a.minutes) == 0
        script.unlink(missing_ok=True)
    print("RESULT:", "ok" if ok else "FAILED")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
