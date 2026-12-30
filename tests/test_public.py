"""This repo is public: what is committed shows nobody's home folder, and the licence files are there."""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
# "me", "you" and the like stand for a name.
HOME = re.compile(r"(?:[A-Za-z]:[\\/]+Users[\\/]+|(?<![\w.])/(?:Users|home)/)(?!(?:you|me|user|name|someone|x|a|b|test)\b)[A-Za-z][\w.-]*", re.I)


def _committed():
    if not shutil.which("git") or not (ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    out = subprocess.run(["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, encoding="utf-8", check=True).stdout
    return [ROOT / n for n in out.split("\0") if n and (ROOT / n).is_file()]


def test_no_home_folder_is_shown():
    found = {}
    for path in _committed():
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        hits = sorted({m.group(0) for m in HOME.finditer(text)})
        if hits:
            found[path.relative_to(ROOT).as_posix()] = hits
    assert found == {}


def test_licence_files():
    assert "Copyright (c) 2026 Auratyk" in (ROOT / "LICENSE").read_text(encoding="utf-8")
    listed = (ROOT / "THIRD_PARTY.md").read_text(encoding="utf-8").lower()
    for line in (ROOT / "requirements.txt").read_text(encoding="utf-8").split():
        name = re.split(r"[\[<>=]", line)[0]
        assert name.lower() in listed, name


def test_links_between_the_readmes_lead_somewhere():
    for page in ("README.md", "THIRD_PARTY.md", "WINDOWS_SETUP.md", "docs/DEVELOPING.md"):
        folder = (ROOT / page).parent
        for target in re.findall(r"\]\((?!https?:|#)([^)#]+)", (ROOT / page).read_text(encoding="utf-8")):
            assert (folder / target).exists(), f"{page}: {target}"
