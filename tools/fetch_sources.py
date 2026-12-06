#!/usr/bin/env python3
"""Fetch the pinned Yaul, Beetle, GNU binutils and GCC build inputs."""
import hashlib
import json
import os
import shutil
from pathlib import Path
import subprocess
import tarfile
import tempfile
from urllib.request import urlretrieve

ROOT = Path(__file__).resolve().parents[1]
DEPS = ROOT / ".deps"


def git(repo, *args):
    return subprocess.check_output(["git", "-C", repo, *args], text=True)


def checkout(name, spec):
    dest = DEPS / name
    if not dest.exists():
        with tempfile.TemporaryDirectory(dir=DEPS) as tmp:
            git(tmp, "init", "--quiet")
            git(tmp, "fetch", "--depth=1", spec["url"], spec["commit"])
            git(tmp, "checkout", "--detach", "FETCH_HEAD")
            # Move the complete clone only after fetch and checkout succeed.
            dest.mkdir()
            for path in Path(tmp).iterdir():
                path.rename(dest / path.name)
    if git(dest, "rev-parse", "HEAD").strip() != spec["commit"]:
        raise SystemExit(f"{name}: revision differs from sources.lock.json")
    # Compare the tracked tree against the exact result of applying our patches.
    with tempfile.TemporaryDirectory(dir=DEPS) as tmp:
        env = dict(os.environ, GIT_INDEX_FILE=str(Path(tmp) / "index"))
        args = ["git", "-C", dest]
        subprocess.run([*args, "read-tree", "HEAD"], env=env, check=True)
        for patch in sorted((ROOT / "tools/patches").glob(f"{name}-*.patch")):
            subprocess.run([*args, "apply", "--cached", patch], env=env, check=True)
            present = subprocess.run([*args, "apply", "--reverse", "--check", patch],
                                     capture_output=True).returncode == 0
            if not present:
                git(dest, "apply", str(patch))
        subprocess.run([*args, "update-index", "--refresh"], env=env, check=True)
        subprocess.run([*args, "diff-files", "--quiet"], env=env, check=True)


def fetch_archive(spec):
    archive = DEPS / "downloads" / spec["file"]
    archive.parent.mkdir(exist_ok=True)
    if not archive.exists():
        package = archive.name.removesuffix(".tar.xz")
        directory = f"gcc/{package}" if package.startswith("gcc-") else "binutils"
        with tempfile.NamedTemporaryFile(dir=archive.parent) as tmp:
            urlretrieve(f"https://ftp.gnu.org/gnu/{directory}/{archive.name}", tmp.name)
            if hashlib.file_digest(tmp, "sha256").hexdigest() != spec["sha256"]:
                raise SystemExit(f"Download checksum mismatch: {archive.name}")
            shutil.copyfile(tmp.name, archive)
    with archive.open("rb") as file:
        if hashlib.file_digest(file, "sha256").hexdigest() != spec["sha256"]:
            raise SystemExit(f"Archive checksum mismatch: {archive.name}")
    directory = archive.name.removesuffix(".tar.xz")
    if not (DEPS / directory).exists():
        with tempfile.TemporaryDirectory(dir=DEPS) as tmp:
            with tarfile.open(archive) as tar:
                tar.extractall(tmp, filter="data")
            (Path(tmp) / directory).rename(DEPS / directory)


if __name__ == "__main__":
    DEPS.mkdir(exist_ok=True)
    lock = json.loads((ROOT / "sources.lock.json").read_text())
    for name in ("libyaul", "beetle-saturn"):
        checkout(name, lock[name])
    for spec in lock["archives"]:
        fetch_archive(spec)
