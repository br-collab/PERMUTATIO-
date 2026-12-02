"""House rule: no en dashes or em dashes anywhere in the repository.

Scans every tracked text file and exits non-zero, listing file and line, if it
finds U+2013 (en dash) or U+2014 (em dash).
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

FORBIDDEN = {chr(0x2013): "en dash", chr(0x2014): "em dash"}
TEXT_SUFFIXES = {
    ".py",
    ".md",
    ".json",
    ".toml",
    ".yml",
    ".yaml",
    ".txt",
    ".cfg",
    ".ini",
    ".html",
    ".css",
    ".js",
    "",
}


def tracked_files(root: Path) -> list[Path]:
    out = subprocess.run(
        ["git", "ls-files"], cwd=root, check=True, capture_output=True, text=True
    ).stdout
    return [root / line for line in out.splitlines() if line]


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    problems: list[str] = []
    for path in tracked_files(root):
        if path.suffix not in TEXT_SUFFIXES or not path.is_file():
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except UnicodeDecodeError:
            continue
        for number, line in enumerate(text.splitlines(), start=1):
            for char, name in FORBIDDEN.items():
                if char in line:
                    problems.append(f"{path.relative_to(root)}:{number}: {name}")
    for problem in problems:
        print(problem)
    if problems:
        print(f"{len(problems)} forbidden dash(es) found")
        return 1
    print("no en or em dashes found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
