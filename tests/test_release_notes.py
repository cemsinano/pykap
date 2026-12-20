"""scripts/release_notes.py: the GitHub release notes come from CHANGELOG.md."""
from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

from pykap import __version__

ROOT = Path(__file__).resolve().parent.parent
_spec = importlib.util.spec_from_file_location("release_notes", ROOT / "scripts" / "release_notes.py")
release_notes_module = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(release_notes_module)
release_notes = release_notes_module.release_notes

CHANGELOG = """# Changelog

## 1.1.0 — 2027-01-02

### Added
- New thing.

## 1.0.10

- Old fix.

## 1.0.1
- Older fix.
"""


def test_current_version_has_release_notes():
    """The publish workflow refuses to release a version without them."""
    notes = release_notes(__version__, (ROOT / "CHANGELOG.md").read_text(encoding="utf-8"))
    assert f"pip install pykap=={__version__}" in notes
    assert notes.split("\n---\n")[0].strip()


def test_release_notes_take_one_section():
    notes = release_notes("v1.1.0", CHANGELOG)
    assert notes.startswith("### Added\n- New thing.\n\n---\n")
    assert "Old fix" not in notes
    assert release_notes("1.0.1", CHANGELOG).startswith("- Older fix.")  # not 1.0.10


def test_release_notes_for_unknown_version():
    with pytest.raises(LookupError, match="no section for 1.0"):
        release_notes("1.0", CHANGELOG)
