# stm_eval: the STM-Bench evaluation image (`ubuntu_stm_eval`)

The internal evaluation version of the STM-Bench console on the OSWorld Ubuntu 22.04 base. It differs from
[`../stm/`](../stm/README.md) (the delivered image, nine tasks) in what the model sees and in how it is built:

| | `ubuntu_stm` (delivered) | `ubuntu_stm_eval` |
|---|---|---|
| model's terminal | no data, no numpy | `python3` (system 3.10) with numpy and scipy; Ctrl+Alt+T |
| plain-text data copy | none | `/srv/stm-data`, written by the console, readable by `user`, emptied at task start |
| source of STM-Bench | fetched from GitHub at a pinned commit | a `git archive` tarball of the freeze commit, uploaded to the guest |
| pins (Python, Qt) | `../stm/pins.sh` | `deploy/osworld/guest/pins.sh` inside that tarball |
| snapshot, port, prefix | `ubuntu_stm`, 5190, `osci_stm` | `ubuntu_stm_eval`, 5191, `osci_stm_eval` |
| image file | `data/stm/vm/ubuntu_stm.qcow2` | `data/stm/vm/ubuntu_stm_eval.qcow2` (or `vm/images/`) |

Nothing of the delivered `stm/` directory, its snapshot or its tests is changed.

## Files

| File | Runs | What |
|---|---|---|
| `pins.sh` | sourced | requires `STM_COMMIT` (40 hex) and `STM_SRC_TARBALL`; pins nothing else |
| `build_image.sh` | host | `common/build_image.sh ubuntu_stm_eval 5191 provision_guest.sh` (boot base, provision, check, bake) |
| `provision_guest.sh`, `stm_setup.py` | host | upload the pins of the tarball, the tarball and the private task list; run `bootstrap_guest.sh` detached; verify as `user` (also the data directory and the system numpy/scipy); optional smoke test; scrub |
| `bootstrap_guest.sh` | guest, as `user` | run the commit's `deploy/osworld/guest/install.sh` on the tarball |
| `check_image.py` | host | boot a built image cold, once per task (`--scope`), and run the commit's `check_eval_guest.sh --stage <task id>` in it; fetch output and screenshots |

## Use

Normally through `deploy/eval/build_image.sh` of the STM-Bench repository (see its `deploy/eval/IMAGE.md`), which
makes the tarball, builds the grader image, calls `build_image.sh` here and then `check_image.py`. By hand:

```bash
git -C <STM-Bench> archive --format=tar <freeze ref> > stm-src.tar
STM_COMMIT=<40 hex> STM_SRC_TARBALL=$PWD/stm-src.tar STM_TASKS_JSON=<private tasks.json> \
  STM_SETUP_ARGS="--smoke" scripts/vm_prep/stm_eval/build_image.sh            # port 5191
mkdir -p ~/stm-src && tar -xf stm-src.tar -C ~/stm-src deploy/osworld/guest
STM_TASKS_JSON=<private tasks.json> uv run python scripts/vm_prep/stm_eval/check_image.py \
  --image vm/images/ubuntu_stm_eval.qcow2 --guest-dir ~/stm-src/deploy/osworld/guest --out ./eval-check
```

`tasks.json` is an input of the build, never a file of a repository. The image holds the seeds (only `stm` can read
them); whoever holds the image can read them.

Status: written without a KVM machine, so none of it has run (2026-11-27). Checked: `bash -n` of the scripts, the
snapshot registry and its unit test. Not checked: the build, the smoke test, `check_image.py`, the boot of the image.

## The workflow route

`.github/workflows/build-stm-eval.yml` runs `deploy/eval/build_image.sh` of a given STM-Bench commit on a
GitHub-hosted KVM runner with the task list from the repository secret `STM_EVAL_TASKS_JSON`, and `upload_products.py`
sends the products to a private Hugging Face repository (it refuses the delivered dataset and any public repository).
A push to the branch `eval-guest-check` starts it with the values written in the workflow's env block (the first batch:
the commit, 9 tasks, the repository, all-tasks and the Scan button). Every later push to that branch starts another build.
A dispatch with inputs also works, but only once the file is on the fork's default branch, which it is not: GitHub starts
`workflow_dispatch` only for workflows on the default branch. `.github/stm_eval_host_prep.sh` frees disk space and opens `/dev/kvm`. The commands to set the
secrets and start it are at the top of the workflow file and in `deploy/eval/IMAGE.md` of STM-Bench. Not pushed, not
triggered.
