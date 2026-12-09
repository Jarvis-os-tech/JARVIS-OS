"""Emit a review-only patch for explicitly recognized CI bootstrap defects."""
from __future__ import annotations

import argparse
import difflib
import json
from pathlib import Path
import re

CI_PATH = ".github/workflows/ci.yml"

# These are configuration migrations, not a generic text/code repair engine.
APT_BWRAP = re.compile(r"(?m)^( +sqlite3 )[ \t]*bwrap([ \t]*)$")
PYTEST_VENV = re.compile(r"(?m)^( +)\.venv/bin/python -m pytest(?=[ \t])")


def candidate(source: str) -> tuple[str, list[str]]:
    fixes: list[str] = []
    updated = source
    if "sudo apt-get install" in updated:
        updated, count = APT_BWRAP.subn(r"\g<1>bubblewrap\2", updated)
        if count:
            fixes.append("Ubuntu package name: bubblewrap")
    if "actions/setup-python@" in updated and not re.search(r"-m[ \t]+venv\b", updated):
        updated, count = PYTEST_VENV.subn(r"\1python -m pytest", updated)
        if count:
            fixes.append("Use the interpreter installed by setup-python")
    return updated, fixes


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    source = Path(CI_PATH).read_text(encoding="utf-8")
    updated, fixes = candidate(source)
    args.output.mkdir(parents=True, exist_ok=True)
    report = {"status": "proposal_only" if fixes else "no_known_repair",
              "rules": fixes, "verified_ci": False, "changed_checkout": False}
    (args.output / "candidate.json").write_text(json.dumps(report, indent=2) + "\n")
    if fixes:
        diff = difflib.unified_diff(source.splitlines(keepends=True),
                                    updated.splitlines(keepends=True),
                                    f"a/{CI_PATH}", f"b/{CI_PATH}")
        (args.output / "candidate.patch").write_text("".join(diff), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
