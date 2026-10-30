import shutil
import subprocess
from pathlib import Path

import pytest

REPO = Path(__file__).resolve().parents[2]


@pytest.fixture(params=["true", "false"])  # git's bracket-class matching breaks under core.ignorecase=true
def ignored(tmp_path, request):
    shutil.copy(REPO / ".gitignore", tmp_path / ".gitignore")
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    subprocess.run(["git", "config", "core.ignorecase", request.param], cwd=tmp_path, check=True)

    def check(path):
        return subprocess.run(["git", "check-ignore", "-q", path], cwd=tmp_path).returncode == 0
    return check


@pytest.mark.parametrize("path", [
    "cache/0123abcd.txt",             # SAM and Wonder text outputs are committed
    "runs/P1/sam-input.mp4",          # exact SAM input copies are committed
    "runs/F2/sam-input.mp4",
    "runs/P2/sam-input.video.masked.mp4",
    "runs/S1/sam-input.mp4",
    "runs/P1/measure/fits.json",
    "spend.jsonl",
])
def test_committed_paths_not_ignored(ignored, path):
    assert not ignored(path)


@pytest.mark.parametrize("path", [
    "runs/P1/video.mp4",              # raw clips stay out of git
    "runs/P1/overlay.mp4",
    "runs/P1/measure/overlay.mp4",
    "runs/c01/sam-input.mp4",         # car project runs stay ignored
    "runs/r00/video.mp4",
    "cache/blob.bin",
    "cache/sub/other.json",
    ".env",
])
def test_other_paths_still_ignored(ignored, path):
    assert ignored(path)
