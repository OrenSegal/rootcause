"""Shared by the finetune entry points: the base-model pin and one leak guard.

One guard for every finetune entry point that is handed a data path: nothing may train
on the held-out split (benchmarks/ci/test). scripts/ft_build_dataset.py applies the same
rule with its own repository-level check; finetune/cv.py reads the test split on purpose
(leave-repository-out over all 168 cases, PREREGISTRATION.md D1) and is exempt."""

from pathlib import Path

TEST = (Path(__file__).resolve().parent.parent / "benchmarks" / "ci" / "test").resolve()


class LeakageError(RuntimeError):
    pass


def refuse_test_split(*paths: Path) -> None:
    for path in paths:
        resolved = Path(path).resolve()
        if resolved == TEST or TEST in resolved.parents:
            raise LeakageError(f"{path} is inside the held-out test split ({TEST})")


# Base model revision (A4-10). The hub ID alone floats: weights can change under a
# pre-registered result. The commit hash of the revision the committed CV results used was
# not recorded and cannot be resolved offline, so it is None here: the scripts then use the
# hub's default branch and write "unpinned" into run.json. Set this to the 40-character
# commit hash from `huggingface-cli scan-cache` (or the model page's History) on the machine
# that trained, before any new run, and pass it with --revision to override per run.
BASE_REVISION: str | None = None


def revision_note(revision: str | None) -> str:
    return revision or "unpinned (hub default branch; see finetune/common.py BASE_REVISION)"
