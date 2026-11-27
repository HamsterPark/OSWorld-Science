#!/usr/bin/env python3
"""Boot a built ubuntu_stm_eval image and run the evaluation guest's check inside it, one cold boot per task.

    STM_TASKS_JSON=<private tasks.json> check_image.py --image <ubuntu_stm_eval.qcow2> --guest-dir <deploy/osworld/guest of
        the freeze commit> --out <dir for screenshots and logs> [--port 5191] [--scope all-tasks|scenario|quick] [--scan-click X,Y]

For each chosen task (by default every task id of the list, so that every task's `stm-start` is run; `--scope scenario`: the first
id of each scenario; `--scope quick`: only the first id) it
  1. starts a fresh guest from the image (`osci vm start --rebuild`: one console per boot);
  2. uploads check_eval_guest.sh and check_eval_keyboard.py of the freeze commit to /tmp/stm-eval-src;
  3. runs `check_eval_guest.sh --stage <task id>` there as the agent's account, detached (the control plane's /execute
     stops after ~120 s), and pulls its output and screenshots into <out>/<task id>/;
  4. prints the script's PASS / FAIL / NOT-RUN lines.
Exit status 0 only when every check of every task passed (a check that was not run is not a pass).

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
    args = ["--stage", "--shots", SHOTS]
    if a.scan_click:
        args += ["--scan-click", a.scan_click]
    wrapper = pathlib.Path(tempfile.mkdtemp()) / "run_check.sh"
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
    print(log.read_text(encoding="utf-8", errors="replace").rstrip())
    print(f"({len(shots)} screenshots in {out_dir})")
    return rc == 0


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
        print(f"  {'PASS' if ok else 'FAIL'}  {tid}")
    good = len(verdicts) == len(ids) and all(verdicts.values())
    print("RESULT:", "ok" if good else "FAILED")
    return 0 if good else 1


if __name__ == "__main__":
    sys.exit(main())
