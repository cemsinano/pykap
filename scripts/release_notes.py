"""Print the GitHub release notes for a version, from CHANGELOG.md.

    python scripts/release_notes.py 0.4.2      # or v0.4.2

Used by .github/workflows/publish.yml. Exits with an error if CHANGELOG.md
has no section for the version, so a release never goes out without notes.
"""
from __future__ import annotations

import re
import sys
from pathlib import Path

CHANGELOG = Path(__file__).resolve().parent.parent / "CHANGELOG.md"


def release_notes(version: str, changelog: str) -> str:
    version = version.lstrip("v")
    heading = re.compile(rf"^## {re.escape(version)}(?:\s|$)")
    lines = changelog.splitlines()
    try:
        start = next(i for i, line in enumerate(lines) if heading.match(line)) + 1
    except StopIteration:
        raise LookupError(f"CHANGELOG.md has no section for {version}") from None
    end = next((i for i in range(start, len(lines)) if lines[i].startswith("## ")), len(lines))
    body = "\n".join(lines[start:end]).strip()
    footer = (
        f"Install: `pip install pykap=={version}` · "
        f"[PyPI](https://pypi.org/project/pykap/{version}/) · "
        f"[Full changelog](https://github.com/cemsinano/pykap/blob/master/CHANGELOG.md)"
    )
    return f"{body}\n\n---\n\n{footer}\n"


def main() -> None:
    if len(sys.argv) != 2:
        sys.exit("usage: python scripts/release_notes.py VERSION")
    try:
        print(release_notes(sys.argv[1], CHANGELOG.read_text(encoding="utf-8")), end="")
    except LookupError as error:
        sys.exit(f"error: {error}")


if __name__ == "__main__":
    main()
