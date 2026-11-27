#!/usr/bin/env python3
"""Upload the products of deploy/eval/build_image.sh to a PRIVATE Hugging Face repository.

    HF_TOKEN=<fine-grained token for this one repository> upload_products.py --repo <owner/name> --dir <the build's --out directory>

Refuses: a repository that exists and is not private, anything under SciAILab (the delivery), and a directory without
the VM image, the grading image tar, their .sha256 files and manifest.txt, or whose manifest says the VM check did not
pass. Creates the repository private when it does not exist (type: dataset). The products hold the task list's seeds
(inside the image): the repository must stay private. Nothing is printed but file names and sizes.
"""
from __future__ import annotations

import argparse
import os
import pathlib
import re
import sys

DELIVERED = "sciailab/"


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    ap.add_argument("--repo", required=True)
    ap.add_argument("--dir", required=True, type=pathlib.Path)
    ap.add_argument("--repo-type", default="dataset", choices=["dataset", "model"])
    a = ap.parse_args()
    if not re.fullmatch(r"[A-Za-z0-9._-]+/[A-Za-z0-9._-]+", a.repo):
        raise SystemExit("--repo must be owner/name")
    if a.repo.lower().startswith(DELIVERED):
        raise SystemExit("refusing: anything under SciAILab belongs to the delivery; the internal version must not touch it")
    need = ["ubuntu_stm_eval.qcow2", "ubuntu_stm_eval.qcow2.sha256", "grader_image.tag", "manifest.txt"]
    missing = [n for n in need if not (a.dir / n).is_file()]
    if not list(a.dir.glob("stmbench-grader_*.tar")):
        missing.append("grader tar")
    if missing:
        raise SystemExit(f"the build directory lacks: {', '.join(missing)}")
    if "VM check         passed" not in (a.dir / "manifest.txt").read_text(encoding="utf-8"):
        raise SystemExit("refusing: manifest.txt does not say the VM check passed")
    token = os.environ.get("HF_TOKEN")
    if not token:
        raise SystemExit("HF_TOKEN is not set")
    from huggingface_hub import HfApi
    from huggingface_hub.utils import RepositoryNotFoundError
    api = HfApi(token=token)
    try:
        info = api.repo_info(a.repo, repo_type=a.repo_type)
        if not info.private:
            raise SystemExit("refusing: the repository exists and is not private")
    except RepositoryNotFoundError:
        api.create_repo(a.repo, repo_type=a.repo_type, private=True)
        print("created a private repository")
    for p in sorted(a.dir.rglob("*")):
        if p.is_file():
            print(f"  {p.relative_to(a.dir)}  {p.stat().st_size} bytes")
    api.upload_large_folder(repo_id=a.repo, repo_type=a.repo_type, folder_path=str(a.dir))
    print("uploaded")
    return 0


if __name__ == "__main__":
    sys.exit(main())
