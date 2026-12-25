"""No file in the repository holds a merge's conflict markers.

A merge of two branches that both wrote in the developers' manual was once committed with its conflict markers still
in the hand-written page: the generated tables were made again, the prose around them was not looked at. Nothing
failed, because no test reads that prose. This one reads every tracked text file.
"""
from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
# A conflict's first and last line, as git writes them: seven marks, a space, then the side's name.
_MARKS = ("<" * 7 + " ", ">" * 7 + " ")
_TEXT = {".py", ".js", ".mjs", ".json", ".md", ".html", ".css", ".yaml", ".yml", ".txt", ".php", ".toml", ".cfg", ".sh"}


def test_no_file_holds_conflict_markers():
    names = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
    found = []
    for name in names:
        path = ROOT / name
        if path.suffix.lower() not in _TEXT or "vendor" in path.parts or not path.is_file():
            continue
        for n, line in enumerate(path.read_text(encoding="utf-8", errors="replace").split("\n"), 1):
            if line.startswith(_MARKS):
                found.append(f"{name}:{n}")
                break
    assert not found, "merge conflict markers left in: " + ", ".join(found)
