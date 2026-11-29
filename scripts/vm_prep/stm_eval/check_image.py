#!/usr/bin/env python3
"""Boot a built ubuntu_stm_eval image and run the evaluation guest's check inside it, one cold boot per task.

    STM_TASKS_JSON=<private tasks.json> check_image.py --image <ubuntu_stm_eval.qcow2> --guest-dir <deploy/osworld/guest of
        the freeze commit> --out <dir for screenshots and logs> [--port 5191] [--scope all-tasks|scenario|quick] [--scan-click X,Y]

For each chosen task (by default every task id of the list, so that every task's `stm-start` is run; `--scope scenario`: the first
id of each scenario; `--scope quick`: only the first id) it
  1. starts a fresh guest from the image (`osci vm start --rebuild`: one console per boot);
  2. uploads check_eval_guest.sh and check_eval_keyboard.py of the freeze commit to /tmp/stm-eval-src;
  3. runs `check_eval_guest.sh --stage <task id>` there as the agent's account, detached (the control plane's /execute
     stops after ~120 s), and pulls its output and screenshots into <out>/<task id>/. With --scan-click and a check that
     types the Scan fields itself (it takes --scan-fields: from the batch-2 freeze on), the check runs as designed, with
     --stage. With an older check (6aa2b19) the runner stages the task itself (the same four lines as --stage), types
     the Scan fields the scan needs, and runs the check without --stage (see SCAN_FIELDS_DEFAULT);
  4. prints the script's PASS / FAIL / NOT-RUN lines.
Exit status 0 only when every check of every task passed (a check that was not run is not a pass), with one known
exception, accepted for batch 1 by the coordinator on 2026-11-29 and nothing else:

  "this account is in neither the sudo nor the admin group" reads `id -nG`, the groups of the checking process. That
  process belongs to the session that logged in at boot, before the task's stm-lockdown took the account out of both
  groups, so it keeps the old group ids. The failure is accepted for a task only when all of these hold:
    - it is the only FAIL of that task's check, and nothing was NOT-RUN (the check's RESULT line says 1 failed, 0 not run);
    - both sudo checks passed ("sudo is refused" and "sudo -S with the base image's password is refused too"): with the
      password unchanged and the old groups still in the process, the refusal is lockdown's rule by account name;
    - the group database lists the account in neither group (`id -nG user`, with the name, asked after the check).
  The check's FAIL line stays as it was; a KNOWN-EXCEPTION line follows it, the summary marks the task, the RESULT line
  says "ok, with 1 known exception", and manifest.txt (next to --out) gets a line saying so and why. From the batch-2
  freeze on, check_eval_guest.sh reads the account's groups (`id -nG "$(id -un)"`) and only reports the session's, so
  this exception no longer comes into play there.

The task list is read for the ids and the scenario names only; no seed, no scenario name and no world value is printed or
written. Nothing this script writes names a seed.
"""
from __future__ import annotations

import argparse
import json
import os
import pathlib
import re
import shlex
import subprocess
import sys
import tempfile

HERE = pathlib.Path(__file__).resolve().parent
REPO = HERE.parents[2]
SNAPSHOT = "ubuntu_stm_eval"
REMOTE = "/tmp/stm-eval-src"
SHOTS = "/tmp/stm-eval-check"
TASK_ID = re.compile(r"[a-z][a-z0-9_]{0,47}")

# the one known exception (see the module docstring)
AGENT = "user"
GROUP_FAIL = "FAIL this account is in neither the sudo nor the admin group"
SUDO_PASSES = ("PASS sudo is refused (sudo -n true fails)", "PASS sudo -S with the base image's password is refused too")
GUEST_RESULT = re.compile(r"^RESULT: (\d+) passed, (\d+) failed, (\d+) not run$")
EXCEPTION_NOTE = ("KNOWN-EXCEPTION this account is in neither the sudo nor the admin group: the running session keeps its "
                  "old group ids; the group database lists the account in neither group (id -nG user); sudo and polkit "
                  "refuse the account by name (both sudo checks passed). Accepted for batch 1 (2026-11-29); from the "
                  "batch-2 freeze on, the check reads the account's groups.")
EXCEPTED: list[str] = []                               # task ids that passed with the known exception

# Staging and the Scan fields (2026-11-29). The check's CSV step clicks Scan, but the scan action needs centre x, centre y
# and size (required, no default: stmbench.instrument.ACTIONS["scan"]), so in a console that has just started the click
# is refused and no CSV can appear (run 46254365263, all nine tasks). The runner therefore stages the task itself, with
# the four lines of check_eval_guest.sh --stage unchanged, types those fields as an operator would, and then runs the
# check without --stage: the check still clicks Scan and judges the CSV itself. Positions in screen pixels of the
# console at 6aa2b19 under the guest's fonts (jammy's fonts-ubuntu 0.83 and fonts-dejavu-core, 1920x1080, 96 DPI, ui
# scale 1.0), computed offscreen on 2026-11-29 and the same in all seven scenarios: the fields' rects are x 1220/1392/
# 1564/1736, y 162, 164x32; there the scan was accepted and its CSVs written. Overridable with
# STM_EVAL_SCAN_FIELDS="x,y;x,y;x,y;x,y" (centre x, centre y, size, pixels).
SCAN_FIELDS_DEFAULT = "1302,178;1474,178;1646,178;1818,178"
SCAN_VALUES = ("0", "0", "20", "64")                   # nm, nm, nm, pixels: a small frame, so the scan is quick
STAGE = (
    'PW=${SUDO_PASSWORD:-password}\n'
    "echo \"$PW\" | sudo -S -p '' sh -c 'chgrp -R stm /opt/stm-bench && chmod -R o-rwx /opt/stm-bench' "
    '|| echo "(staging: closing /opt/stm-bench failed)"\n'
    "echo \"$PW\" | sudo -S -p '' /usr/local/sbin/stm-lockdown || echo \"(staging: stm-lockdown failed)\"\n"
    '/usr/local/bin/stm-start @TASK@ || echo "(staging: stm-start failed)"\n'
    'sleep 3\n'
)


def check_types_fields(guest_dir: pathlib.Path) -> bool:
    """Whether the check of this commit types the Scan fields itself: from the batch-2 freeze on, check_eval_guest.sh
    takes --scan-fields and fills them before its click on Scan; 6aa2b19's does not."""
    try:
        return "--scan-fields" in (guest_dir / "check_eval_guest.sh").read_text(encoding="utf-8")
    except OSError:
        return False


def scan_fields() -> list[tuple[int, int]]:
    spec = os.environ.get("STM_EVAL_SCAN_FIELDS") or SCAN_FIELDS_DEFAULT
    pts = [tuple(int(v) for v in p.split(",")) for p in spec.split(";")]
    if len(pts) != len(SCAN_VALUES) or any(len(p) != 2 or not (0 <= p[0] < 4000 and 0 <= p[1] < 4000) for p in pts):
        raise SystemExit("STM_EVAL_SCAN_FIELDS must be four x,y pairs: centre x, centre y, size, pixels")
    return pts


def fill_script(points: list[tuple[int, int]]) -> str:
    """Python, run in the guest as the agent's account: click each Scan field (twice: a first click may only activate
    the window), select all, and type its value."""
    pairs = ", ".join(f"(({x}, {y}), {v!r})" for (x, y), v in zip(points, SCAN_VALUES))
    return ("import os\nimport time\nimport pyautogui\npyautogui.FAILSAFE = False\n"
            f"for (x, y), text in ({pairs},):\n"
            "    pyautogui.click(x, y)\n    time.sleep(0.6)\n    pyautogui.click(x, y)\n    time.sleep(0.3)\n"
            "    pyautogui.hotkey('ctrl', 'a')\n"
            "    pyautogui.write(text, interval=0.05)\n    time.sleep(0.2)\n"
            f"time.sleep(0.5)\nos.makedirs({SHOTS!r}, exist_ok=True)\n"
            f"pyautogui.screenshot({SHOTS + '/00_after_fill.png'!r})          # pulled with the check's own screenshots\n"
            "print('scan fields typed: centre x, centre y, size, pixels; screenshot 00_after_fill.png')\n")
MANIFEST_NOTE = ("VM check         passed with 1 known exception (the sudo/admin group check, on {n} of {m} tasks): the "
                 "running session keeps its old group ids; the group database lists the account in neither group; sudo "
                 "and polkit refuse it by name (see the KNOWN-EXCEPTION lines of check.log)")


def known_exception(lines: list[str], rc: int, groups_of_account) -> bool:
    """True only for the accepted failure: the group check is the task's only FAIL, nothing was NOT-RUN, both sudo
    refusals passed, and ``groups_of_account()`` (the group database's groups of the agent's account) holds neither
    sudo nor admin. Anything else is a failure as before."""
    if rc != 1:
        return False
    results = [m for m in (GUEST_RESULT.match(ln.strip()) for ln in lines) if m]
    if len(results) != 1 or results[0].group(2) != "1" or results[0].group(3) != "0":
        return False
    fails = [ln for ln in lines if ln.startswith("FAIL ")]
    if len(fails) != 1 or not fails[0].startswith(GROUP_FAIL) or any(ln.startswith("NOT-RUN ") for ln in lines):
        return False
    if not all(any(ln.startswith(p) for ln in lines) for p in SUDO_PASSES):
        return False
    groups = groups_of_account()
    return bool(groups) and "sudo" not in groups and "admin" not in groups


def account_groups(guest) -> list[str]:
    """The agent's account's groups as the group database has them (``id -nG <name>``: not the caller's process groups)."""
    out = (guest.execute(["bash", "-c", f"id -nG {AGENT}"], 30) or {}).get("output") or ""
    return out.split()


def sample_tasks(tasks_path: pathlib.Path, scope: str) -> list[str]:
    """Task ids to boot for. scope: all-tasks (every id: each task's stm-start is run), scenario (the first sorted id of every
    scenario) or quick (just the first id overall)."""
    tasks = json.loads(tasks_path.read_text(encoding="utf-8"))
    if not isinstance(tasks, dict) or not tasks:
        raise SystemExit("the task list must be a non-empty {task_id: {scenario, seed}} object")
    first: dict[str, str] = {}
    for tid in sorted(tasks):
        if not TASK_ID.fullmatch(tid) or not isinstance(tasks[tid], dict) or not isinstance(tasks[tid].get("scenario"), str):
            raise SystemExit("the task list has a malformed entry")
        first.setdefault(tasks[tid]["scenario"], tid)
    if scope == "all-tasks":
        return sorted(tasks)
    ids = sorted(first.values())
    return ids[:1] if scope == "quick" else ids


def osci(*args: str) -> int:
    return subprocess.run(["uv", "--directory", str(REPO), "run", "osci", *args]).returncode


def check_one(task_id: str, a, guest_cls, guest_run) -> bool:
    out_dir = a.out / task_id
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"\n=== {task_id}: cold boot of {a.image.name} on :{a.port}", flush=True)
    if osci("vm", "start", "--snapshot", SNAPSHOT, "--port", str(a.port), "--image", str(a.image), "--rebuild") != 0:
        print("FAIL the image boots and the control plane answers")
        return False
    guest = guest_cls(a.port)
    guest.execute(["bash", "-c", f"rm -rf {REMOTE} {SHOTS}; mkdir -p {REMOTE}"], 60)
    for name in ("check_eval_guest.sh", "check_eval_keyboard.py"):
        guest.upload(a.guest_dir / name, f"{REMOTE}/{name}")
    tmp = pathlib.Path(tempfile.mkdtemp())
    wrapper = tmp / "run_check.sh"
    if a.scan_click and check_types_fields(a.guest_dir):
        # the check of this commit types the Scan fields itself (--scan-fields, from the batch-2 freeze on): run it as
        # designed, with --stage; pass the positions on only when they are overridden here
        args = ["--stage", "--shots", SHOTS, "--scan-click", a.scan_click]
        if os.environ.get("STM_EVAL_SCAN_FIELDS"):
            args += ["--scan-fields", os.environ["STM_EVAL_SCAN_FIELDS"]]
        wrapper.write_text(f"#!/bin/bash\ncd {REMOTE}\nbash {REMOTE}/check_eval_guest.sh {' '.join(map(shlex.quote, args))} "
                           f"{shlex.quote(task_id)} > {REMOTE}/check.log 2>&1\nexit $?\n", encoding="utf-8", newline="\n")
    elif a.scan_click:
        # an older check (6aa2b19) never types the fields: stage here (the check's own --stage lines), type the Scan
        # fields, then the check itself without --stage
        fill = tmp / "fill_scan_fields.py"
        fill.write_text(fill_script(scan_fields()), encoding="utf-8", newline="\n")
        guest.upload(fill, f"{REMOTE}/fill_scan_fields.py")
        args = ["--shots", SHOTS, "--scan-click", a.scan_click]
        wrapper.write_text(
            f"#!/bin/bash\ncd {REMOTE}\n{{\n{STAGE.replace('@TASK@', shlex.quote(task_id))}"
            f"python3 {REMOTE}/fill_scan_fields.py || echo \"(staging: typing the Scan fields failed)\"\n"
            f"}} > {REMOTE}/check.log 2>&1\n"
            f"bash {REMOTE}/check_eval_guest.sh {' '.join(map(shlex.quote, args))} {shlex.quote(task_id)} "
            f">> {REMOTE}/check.log 2>&1\nexit $?\n", encoding="utf-8", newline="\n")
    else:
        args = ["--stage", "--shots", SHOTS]
        wrapper.write_text(f"#!/bin/bash\ncd {REMOTE}\nbash {REMOTE}/check_eval_guest.sh {' '.join(map(shlex.quote, args))} "
                           f"{shlex.quote(task_id)} > {REMOTE}/check.log 2>&1\nexit $?\n", encoding="utf-8", newline="\n")
    rc = guest_run.run(guest, "stm_eval_check", wrapper, a.minutes, keep=False)
    wrapper.unlink(missing_ok=True)
    log = out_dir / "check.log"
    if not guest.pull(f"{REMOTE}/check.log", log):
        print("FAIL the check's output could not be fetched")
        return False
    shots = guest.glob(f"{SHOTS}/*.png")
    for remote in shots:
        guest.pull(remote, out_dir / pathlib.PurePosixPath(remote).name)
    text = log.read_text(encoding="utf-8", errors="replace")
    print(text.rstrip())                               # the check's own lines, its FAIL lines included, unchanged
    print(f"({len(shots)} screenshots in {out_dir})")
    if rc == 0:
        return True
    if known_exception(text.splitlines(), rc, lambda: account_groups(guest)):
        print(EXCEPTION_NOTE)
        EXCEPTED.append(task_id)
        return True
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--image", required=True, type=pathlib.Path)
    ap.add_argument("--guest-dir", required=True, type=pathlib.Path, help="deploy/osworld/guest of the freeze commit")
    ap.add_argument("--out", required=True, type=pathlib.Path)
    ap.add_argument("--tasks-json", default=os.environ.get("STM_TASKS_JSON"))
    ap.add_argument("--port", type=int, default=5191)
    ap.add_argument("--scope", choices=["all-tasks", "scenario", "quick"], default="all-tasks",
                    help="all-tasks: a cold boot for every task of the list; scenario: one per scenario; quick: one task")
    ap.add_argument("--scan-click", default="", help="X,Y of the console's Scan button (check_eval_guest.sh)")
    ap.add_argument("--minutes", type=float, default=15)
    a = ap.parse_args()
    if not a.tasks_json:
        raise SystemExit("give the private task list: STM_TASKS_JSON=<file> or --tasks-json")
    for p in (a.image, a.guest_dir / "check_eval_guest.sh", a.guest_dir / "check_eval_keyboard.py"):
        if not p.is_file():
            raise SystemExit(f"missing: {p.name}")
    ids = sample_tasks(pathlib.Path(a.tasks_json), a.scope)
    a.out.mkdir(parents=True, exist_ok=True)
    sys.path.insert(0, str(REPO / "src"))
    sys.path.insert(0, str(HERE.parent / "common"))
    import guest_run                                   # noqa: E402
    from osworld_science.guest.client import Guest     # noqa: E402

    verdicts = {}
    try:
        for tid in ids:
            verdicts[tid] = check_one(tid, a, Guest, guest_run)
    finally:
        osci("vm", "remove", "--snapshot", SNAPSHOT, "--port", str(a.port))
    print("\n=== summary")
    for tid, ok in verdicts.items():
        print(f"  {'PASS' if ok else 'FAIL'}  {tid}" + ("  (1 known exception: the sudo/admin group check)" if tid in EXCEPTED else ""))
    good = len(verdicts) == len(ids) and all(verdicts.values())
    if good and EXCEPTED:
        manifest = a.out.parent / "manifest.txt"        # deploy/eval/build_image.sh: --out <OUT>/check
        if manifest.is_file():
            with manifest.open("a", encoding="utf-8", newline="\n") as f:
                f.write(MANIFEST_NOTE.format(n=len(EXCEPTED), m=len(ids)) + "\n")
        print(f"RESULT: ok, with 1 known exception (the sudo/admin group check on {len(EXCEPTED)} of {len(ids)} tasks; "
              f"see the KNOWN-EXCEPTION lines)")
    else:
        print("RESULT:", "ok" if good else "FAILED")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
