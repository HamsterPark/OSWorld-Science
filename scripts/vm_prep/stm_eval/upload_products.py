#!/usr/bin/env python3
"""Upload the products of deploy/eval/build_image.sh to a PRIVATE Hugging Face repository.

    HF_TOKEN=<fine-grained token for this one repository> upload_products.py --repo <owner/name> --dir <the build's --out directory>
    HF_TOKEN=... upload_products.py --repo <owner/name> --dir <out> --diagnostics debug/run-<id>     (after every build)

Refuses: a repository that exists and is not private, anything under SciAILab (the delivery), and a directory without
the VM image, the grading image tar, their .sha256 files and manifest.txt, or whose manifest says the VM check did not
pass. Creates the repository private when it does not exist (type: dataset). The products hold the task list's seeds
(inside the image): the repository must stay private. Nothing is printed but file names and sizes.

``--diagnostics PREFIX`` runs after every build, passed or not: it uploads only what shows the console's real layout in
the guest and, after a failure, why: the smoke screenshot, the check's screenshots (``check/<task>/*.png``), ``check.log``
and ``manifest.txt``, under ``PREFIX/`` of an EXISTING private repository. Never the VM image or the grading tar. The screenshots show the console of evaluation
worlds, so they may go only to that private repository, never to a workflow artifact of the (public) fork.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import re
import sys

DELIVERED = "sciailab/"
DIAGNOSTICS = ("smoke.png", "check.log", "manifest.txt", "check/*/*.png")
DIAG_MAX_BYTES = 200 << 20


def _private_api(repo: str, repo_type: str, create: bool):
    token = os.environ.get("HF_TOKEN")
    if not token:
        raise SystemExit("HF_TOKEN is not set")
    from huggingface_hub import HfApi
    from huggingface_hub.utils import RepositoryNotFoundError
    api = HfApi(token=token)
    try:
        info = api.repo_info(repo, repo_type=repo_type)
        if not info.private:
            raise SystemExit("refusing: the repository exists and is not private")
    except RepositoryNotFoundError:
        if not create:
            raise SystemExit("refusing: the repository does not exist (diagnostics go only to the existing private one)")
        api.create_repo(repo, repo_type=repo_type, private=True)
        print("created a private repository")
    return api


def diagnostics(a) -> int:
    if not re.fullmatch(r"debug/[A-Za-z0-9._-]+", a.diagnostics):
        raise SystemExit("--diagnostics must be debug/<name>")
    if not a.dir.is_dir():
        print(f"no build directory {a.dir}: nothing to upload")
        return 0
    files = sorted({p for pat in DIAGNOSTICS for p in a.dir.glob(pat) if p.is_file()})
    if not files:
        print("no screenshot, check.log or manifest.txt in the build directory: nothing to upload")
        return 0
    total = sum(p.stat().st_size for p in files)
    if total > DIAG_MAX_BYTES:
        raise SystemExit(f"refusing: {total} bytes of diagnostics is more than {DIAG_MAX_BYTES}")
    api = _private_api(a.repo, a.repo_type, create=False)
    for p in files:
        print(f"  {p.relative_to(a.dir).as_posix()}  {p.stat().st_size} bytes")
    api.upload_folder(repo_id=a.repo, repo_type=a.repo_type, folder_path=str(a.dir), path_in_repo=a.diagnostics,
                      allow_patterns=list(DIAGNOSTICS), commit_message=f"Diagnostics of a failed build check ({a.diagnostics})")
    print(f"uploaded {len(files)} files, {total} bytes, to {a.diagnostics}/")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--dir", required=True, type=pathlib.Path)
    ap.add_argument("--repo-type", default="dataset", choices=["dataset", "model"])
    ap.add_argument("--diagnostics", default=None, metavar="debug/<name>",
                    help="upload only the check's screenshots, the smoke screenshot, check.log and manifest.txt there")
    a = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", a.repo):
        raise SystemExit("--repo must be owner/name")
    if a.repo.lower().startswith(DELIVERED):
        raise SystemExit("refusing: anything under SciAILab belongs to the delivery; the internal version must not touch it")
    if a.diagnostics is not None:
        return diagnostics(a)
    need = ["ubuntu_stm_eval.qcow2", "ubuntu_stm_eval.qcow2.sha256", "grader_image.tag", "manifest.txt"]
    missing = [n for n in need if not (a.dir / n).is_file()]
    if not list(a.dir.glob("stmbench-grader_*.tar")):
        missing.append("grader tar")
    if missing:
        raise SystemExit(f"the build directory lacks: {', '.join(missing)}")
    if "VM check         passed" not in (a.dir / "manifest.txt").read_text(encoding="utf-8"):
        raise SystemExit("refusing: manifest.txt does not say the VM check passed")
    api = _private_api(a.repo, a.repo_type, create=True)
    for p in sorted(a.dir.rglob("*")):
        if p.is_file():
            print(f"  {p.relative_to(a.dir)}  {p.stat().st_size} bytes")
    api.upload_large_folder(repo_id=a.repo, repo_type=a.repo_type, folder_path=str(a.dir))
    print("uploaded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
