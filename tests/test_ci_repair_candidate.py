import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "ci_repair_candidate.py"
spec = importlib.util.spec_from_file_location("repair_candidate", SCRIPT)
repair = importlib.util.module_from_spec(spec)
spec.loader.exec_module(repair)


class CandidateTests(unittest.TestCase):
    def test_two_known_fixes_keep_test_path_and_are_idempotent(self):
        source = """- uses: actions/setup-python@v5
- run: |
    sudo apt-get install -y \\
      sqlite3 bwrap
    .venv/bin/python -m pytest tests/test_core.py -q
"""
        updated, rules = repair.candidate(source)
        self.assertEqual(len(rules), 2)
        self.assertIn("sqlite3 bubblewrap", updated)
        self.assertIn("python -m pytest tests/test_core.py -q", updated)
        self.assertEqual(repair.candidate(updated), (updated, []))

    def test_respects_explicit_venv_and_ignores_unrelated_text(self):
        source = """- uses: actions/setup-python@v5
- run: |
    python -m venv .venv
    .venv/bin/python -m pytest -q
    echo bwrap
"""
        self.assertEqual(repair.candidate(source), (source, []))


if __name__ == "__main__":
    unittest.main()
