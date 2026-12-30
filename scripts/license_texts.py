#!/usr/bin/env python3
"""The licence texts of what is built into the desktop program: the web packages and the Rust crates.

    ./venv/bin/python scripts/license_texts.py <out-file>

Run after a build (it reads web/node_modules and cargo's own copies; no download). Overview: THIRD_PARTY.md.
"""

from __future__ import annotations

import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
TEXT = re.compile(r"^(licen[cs]e|copying|copyright|notice|unlicense)", re.I)


def texts(folder: Path) -> list:
    return [f.read_text(encoding="utf-8", errors="replace").strip() for f in sorted(folder.iterdir())
            if f.is_file() and TEXT.match(f.name)]


def web_parts() -> list:
    lock = json.loads((ROOT / "web" / "package-lock.json").read_text(encoding="utf-8"))["packages"]
    return [(path.split("node_modules/")[-1], p["version"], p.get("license") or "?", ROOT / "web" / path)
            for path, p in sorted(lock.items()) if path and not p.get("dev") and not p.get("optional")]


def cargo() -> str:
    return shutil.which("cargo") or str(Path.home() / ".cargo" / "bin" / ("cargo.exe" if os.name == "nt" else "cargo"))


def crates() -> list:
    arch = {"amd64": "x86_64", "arm64": "aarch64"}.get(platform.machine().lower(), platform.machine().lower())
    system = "pc-windows-msvc" if os.name == "nt" else "apple-darwin" if sys.platform == "darwin" else "unknown-linux-gnu"
    out = subprocess.run([cargo(), "metadata", "--format-version", "1", "--locked", "--offline", "--filter-platform", f"{arch}-{system}"],
                         cwd=ROOT / "src-tauri", capture_output=True, encoding="utf-8", check=True).stdout
    data = json.loads(out)
    nodes = {n["id"]: n for n in data["resolve"]["nodes"]}
    seen, todo = set(), [data["resolve"]["root"]]
    while todo:     # what the program is made of: no build scripts, no tests
        at = todo.pop()
        if at not in seen:
            seen.add(at)
            todo += [d["pkg"] for d in nodes[at]["deps"] if any(k["kind"] is None for k in d["dep_kinds"])]
    seen.discard(data["resolve"]["root"])
    return sorted((p["name"], p["version"], p["license"] or "?", Path(p["manifest_path"]).parent)
                  for p in data["packages"] if p["id"] in seen)


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__)
        return 2
    parts = web_parts() + crates()
    by_text: dict = {}
    without = []
    for name, version, licence, folder in parts:
        found = texts(folder)
        if not found:
            without.append(f"{name} {version} ({licence})")
        for text in found:
            by_text.setdefault(text, []).append(f"{name} {version} ({licence})")
    line = "=" * 100
    out = ["Licence texts of the parts built into Focal Point Aligner. Overview: THIRD_PARTY.md.",
           "The source of every part is on npmjs.com or crates.io under its name and version."]
    if without:
        out.append("Parts that come without a text of their own; the licence named is in the public list at spdx.org/licenses:\n"
                   + "\n".join(without))
    out += [f"{line}\n" + "\n".join(names) + f"\n{line}\n\n{text}" for text, names in by_text.items()]
    Path(sys.argv[1]).write_text("\n\n".join(out) + "\n", encoding="utf-8")
    print(f"{len(parts)} parts, {len(by_text)} texts, {len(without)} without a text")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
