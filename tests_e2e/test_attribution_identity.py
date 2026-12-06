"""Required upstream credit is not the operating system's project identity."""
from pathlib import Path

import pytest

from tests_e2e.test_self_validation import _build_synthetic_repo
from tests_e2e.validators import (
    REQUIRED_ATTRIBUTION,
    run_build_jarvis_de_dry_run,
    validate_agents_claude_sync,
    validate_packaging_vm_iso,
)

pytestmark = pytest.mark.self_test


@pytest.mark.parametrize('extra,accepted', [
    ('', True),
    ('# Founder OS — Agent Instructions\n', False),
    ('# CSE-OS — Agent Instructions\n', False),
    (REQUIRED_ATTRIBUTION.replace('Adam M. Adamek', 'Someone Else'), False),
])
def test_identity_allows_only_exact_upstream_credit(tmp_path: Path, extra, accepted):
    text = f'# JARVIS-OS — Agent Instructions\n\n{REQUIRED_ATTRIBUTION}.\n{extra}'
    for name in ('AGENTS.md', 'CLAUDE.md'):
        (tmp_path / name).write_text(text, encoding='utf-8')
    assert validate_agents_claude_sync(tmp_path).ok is accepted


def test_required_credit_does_not_bypass_document_synchronization(tmp_path: Path):
    text = f'# JARVIS-OS\n{REQUIRED_ATTRIBUTION}.\n'
    (tmp_path / 'AGENTS.md').write_text(text, encoding='utf-8')
    (tmp_path / 'CLAUDE.md').write_text(text + 'Different instructions.\n', encoding='utf-8')
    result = validate_agents_claude_sync(tmp_path)
    assert 'AGENTS.md and CLAUDE.md are out of sync' in result.errors


@pytest.mark.parametrize('attribution,accepted', [
    (REQUIRED_ATTRIBUTION, True),
    (REQUIRED_ATTRIBUTION + ' Founder OS is the current project.', False),
    (REQUIRED_ATTRIBUTION.replace('JARVIS-OS', 'CSE-OS'), False),
])
def test_packaging_and_staged_credit_preserve_identity_checks(tmp_path: Path, attribution, accepted):
    repo = _build_synthetic_repo(tmp_path / 'repo')
    script = repo / 'packaging/build-jarvis-de'
    script.write_text(script.read_text(encoding='utf-8').replace(
        'JARVIS-OS by JARVIS-OS Contributors.', attribution + '.'), encoding='utf-8')
    assert validate_packaging_vm_iso(repo).ok is accepted
    staged = run_build_jarvis_de_dry_run(repo, tmp_path / 'build')
    assert staged.ok is accepted, staged.errors
