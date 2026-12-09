# JARVIS-OS Repository Structure Exploration

## Completed: 2026-12-09

### Top-Level Directory Overview

```
.
├── .git/                      # Git repository
├── AGENTS.md                  # Agent instructions (synced with CLAUDE.md)
├── CLAUDE.md                  # Canonical master instructions
├── docs/                      # Documentation and designs
├── display_server/hypr/       # Hyprland configuration
├── scripts/                   # Utility scripts
├── shell/                     # QML shell UI
├── control/                   # Desktop control tools
├── harness/                   # Task orchestration
├── memory/                    # Persistent memory system
├── skills/                    # Modular skills
├── voice/                     # Voice interaction daemon
├── widgets/                   # UI widgets
├── tests/                     # Test suite
├── connectors/                # External API integrations
├── kernel/                    # Core agent runtime
├── bin/                       # CLI binaries
├── config/                    # Configuration files
├── systemd/                   # Systemd services
├── packaging/                 # Build packaging
├── knowledge-base/            # Lessons learned
├── learning/                  # Learning/evidence system
├── jarvis_plugins/            # JARVIS plugins
├── skills/domains/            # Skill domains
├── skill_manifests/           # Skill metadata
├── .env                       # Environment variables
├── requirements.txt           # Python dependencies
└── .github/                   # GitHub workflows
```

### Key Subsystems

| Area | Key Files | Purpose |
|------|-----------|---------|
| **Voice** | `voice/daemon.py`, `voice/config.py`, `voice/ipc.py` | Voice input/output, wake-word, plugins |
| **Desktop Control** | `control/tools.py`, `control/security.py`, `control/keys.py` | Tool schemas, policy, keybindings |
| **Kernel/Agent** | `kernel/agent.py`, `kernel/config.py`, `kernel/ipc.py` | Core agent, IPC, task supervision |
| **Skills** | `skills/system_control.py`, `skills/gui_control.py`, `skills/system_power.py` | Capability modules |
| **Memory** | `memory/vault_layout.py`, `memory/skills.py`, `memory/config.py` | Persistent storage, vault |
| **Harness** | `harness/agent_orchestrator.py`, `harness/routing.py` | Agent orchestration, task routing |
| **Shell UI** | `shell/ApplicationStage.qml`, `shell/HudPreview.qml` | QML desktop shell |
| **Widgets** | `widgets/TaskEventContract.js`, `widgets/WorkspaceModel.js` | UI components |
| **Connectors** | `connectors/browser.py`, `connectors/google_workspace.py` | External API bridges |
| **Tests** | `tests/test_control/`, `tests/test_e2e/` | Test suites |

### Architecture Flow

```
Voice Input
    ↓
Voice Daemon (voice/daemon.py)
    ↓
IPC Layer (kernel/ipc.py / voice/ipc.py)
    ↓
Kernel Agent (kernel/agent.py)
    ↓
Tool Dispatch (control/tools.py Executor)
    ↓
Hyprland Commands (ydotool, hyprctl)
    ↓
Desktop Actions
```

### Design Principles (from CLAUDE.md)

1. **Verify before asserting** - inspect files, command outputs, test results
2. **Preserve voice and security invariants** - never weaken policy/confirmation gates
3. **Keep fixes self-contained** - never mutate host OS files outside repo
4. **Validate downstream behavior** - run unit tests, behavior_gate.py, evaluate_memory.py
5. **Synchronize documentation** with normalized layout (`voice/`, `control/`, `memory/`, etc.)
6. **Protect secrets** - never commit .env files, API keys, tokens, or PII

### Files Explored (significant reads)

- `CLAUDE.md` - Master agent instructions (4.6KB)
- `control/tools.py` - Tool schemas and executor (249.0KB)
- `kernel/agent.py` - Main voice conversation agent (121.5KB)
- `skills/system_control.py` - System control skills (140.5KB)
- `memory/vault_layout.py` - Persistent memory vault (19.9KB)
- `harness/agent_orchestrator.py` - Task orchestration (61.5KB)

### Exploration Notes

- Repository is actively developed with recent commits (most files < 2 weeks old)
- Strong separation between voice-first interaction and desktop control
- Extensive use of dataclasses, typed dicts, and async/await patterns
- Comprehensive test coverage in `tests/` directory
- Configuration-driven design (config.toml.example, various .json configs)
- Integration of Omarchy (window manager) with JARVIS capabilities
