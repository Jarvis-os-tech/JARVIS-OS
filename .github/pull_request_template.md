## Description
Brief description of changes and motivation.

## Subsystem(s) Affected
- [ ] Voice
- [ ] Control
- [ ] Memory
- [ ] Kernel
- [ ] Harness
- [ ] Shell
- [ ] Widgets
- [ ] Connectors
- [ ] Department Agents
- [ ] Skills
- [ ] Packaging / ISO
- [ ] Docs / CI / Scripts

## Testing
- [ ] `tests/test_control/` passes (302 tests)
- [ ] `tests/test_skills/` passes (441 tests)
- [ ] `tests/test_memory/` passes (207 tests)
- [ ] Voice latency/responsiveness tests pass
- [ ] Manual verification: `jarvis doctor`, `jarvis task list`, `jarvis say "test"`

## Checklist
- [ ] No changes to frozen voice components (`voice/engine.py`, `voice/downstream.py`, `voice/echo_cancel.py`)
- [ ] No new external dependencies added
- [ ] Config changes documented in `config/config.toml.example`
- [ ] Breaking changes noted in PR description
- [ ] Dead code not reintroduced (see `deadcodes/`)