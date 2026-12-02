# JARVIS OS — Repository Structure Analysis

## Overview
JARVIS OS is a voice-first, persistent memory personal AI operating system for Linux and Omarchy. It organizes capabilities into 10 normalized top-level pillars.

## Repository Layout (Top-Level)

```
JARVIS-OS/
├── voice/                     # Human Interaction Engine & Voice Core
├── control/                   # Sovereign Desktop Control & Actuation
├── memory/                    # Sovereign 4-Tier Memory Vault
├── kernel/                    # Linux Kernel Driver & Self-Healing
├── harness/                   # Multi-Agent Orchestration & StateGraph
├── shell/                     # User Interface & Desktop Shells
├── widgets/                   # Generative UI Cards & Native Widgets
├── connectors/                # External App & Service Connectors
├── department_agents/         # Autonomous Specialized Departments
├── bin/                       # Normalized Executable CLI Binaries
├── skills/                    # Core skills and domain modules
├── tests/                     # Comprehensive Pytest Test Suites
├── packaging/                 # Arch Linux & Distribution Packaging
├── scripts/                   # System Maintenance & Verification Scripts
├── config/                    # Configuration files
├── knowledge-base/            # Lessons, guides, and documentation
├── skills/manifests/          # Skill configuration JSON files
├── OMARCHY-PROMPT-STYLE-GUIDE.md
├── AGENTS.md
├── CLAUDE.md
├── LICENSE
├── PROVENANCE.json
└── README.md
```

## Detailed Pillar Descriptions

### 1. Human Interaction Engine & Voice Core (`voice/`)
- **Ambient Acoustic Ear**: PipeWire audio capture (16 kHz PCM, 20 ms frames) with Silero VAD turn gating
- **Cactus-Needle Local Command Router**: Offline speech recognizer for desktop commands (<200ms)
- **Situational Conversational Acknowledgements**: Dynamic spoken acknowledgements (`On it`, `Looking into that`)
- **Duplex Cloud Streaming**: Gemini Live WebSocket session with Auto-VAD
- **Fish Audio Hybrid Synthesis**: Gemini Live + Fish Audio s2.1-pro for TTS
- **Playback Fencing & Interruption**: Audio buffer halts on speech detection

### 2. Sovereign Desktop Control & Actuation (`control/`)
- **Wayland Actuators**: `wlr-virtual`/`uinput` for keyboard typing, modifier chords, pointer navigation
- **Hyprland Window Management**: Workspace switching, window focus, tiling, minimization, process lifecycle
- **Natural Language Parsing Worker**: Translates speech phrases into desktop actuator commands
- **Safety & Execution Policy**: Denied shell patterns, confirmation words, dry-run preview
- **Action Evidence Collector**: Telemetry recording timestamps, parameters, verification receipts, failures
- **Semantic Browser Decision Loop**: High-speed (~200ms) Gemini Decision 1 browser loop

### 3. Sovereign 4-Tier Memory Vault (`memory/`)
- **SQLite WAL Ledger & Graph Engine**: ACID-compliant knowledge base with FTS5 BM25 search
- **Bitemporal Cognitive Modeling**: Tracks memories across Valid Time and Transaction Time
- **Hybrid RRF Retrieval**: BM25 + dense vector embeddings (RRF)
- **Taxonomy & Categorization**: Preferences, workflow habits, technical context, entities, temporal notes
- **Obsidian Vault Sync**: Bidirectional sync with Obsidian markdown vaults
- **MCP Interface**: Exposes memory tools via Model Context Protocol (stdio)

### 4. Linux Kernel Driver & Autonomous Self-Healing (`kernel/`)
- **`/dev/jarvis` Kernel Interface**: Character device and sysfs subsystem (`/sys/class/misc/jarvis`)
- **Zero-Model-Call Hardware Repair**: Monitors audio streams, auto-unmutes inputs, restores volume, reloads PipeWire (<100ms)
- **Systemd User Unit Auto-Recovery**: Detects failed units, resets, clears locks, bounded restarts
- **Proactive Resource Pruning**: Intercepts disk pressure/high memory, prunes temporary audio cache

### 5. Multi-Agent Orchestration & StateGraph (`harness/`)
- **Typed StateGraph**: Stateful cyclic graphs with supervisor routing, checkpointing, critique feedback loops
- **Hermes Gateway Worker**: Background subagent execution with heartbeat monitoring
- **Hermes API Server**: FastAPI REST interface for agent delegation
- **Task Event Lifecycle**: Standardized UI event contracts (start, progress, milestone, receipt, completion)
- **Desktop Presentation Cards**: Rich notification widgets

### 6. Quickshell Sci-Fi Desktop Shell (`shell/`, `bin/de`)
- **Native Wayland Desktop**: Custom Quickshell for Hyprland and Omarchy
- **Arc Reactor Core & Telemetry**: CPU, GPU, memory, network telemetry with acoustic waveform
- **Application Stage & Command Palette**: Desktop entry staging, workspace vaults, spotlight search
- **Execution Airlock**: Visual quarantine dialog for destructive/privileged commands
- **3D Micro-Drone Companion**: Three.js WebGL micro-drone (7 states, 220×220 window, 25 FPS eye-tracking)

### 7. Generative UI Cards & Native Widgets (`widgets/`)
- **Generative UI Architecture**: QML view engine compiling JSON payloads into native desktop widgets
- **Card Archetypes**: KPI `metric` cards, interactive `checklist` tasks, one-click `action` buttons, validated `required-form` inputs, signed historical line charts

### 8. Specialized Autonomous Departments (`department_agents/`)
- **LinkedIn Department**: 12-agent fleet (NVIDIA NIM) for content planning, hooks, review, publishing
- **YouTube Production Department**: Scriptwriting, title ideation, thumbnail scoring, SEO, description generation
- **API Agent Department**: API integration, OpenAPI/JSON schema validation, safe HTTP payload generation
- **CLI Agent Department**: Sandboxed terminal execution, command generation, exit-code validation

### 9. Connectors & External Integrations (`connectors/`)
- **Composio Bridge**: GitHub, Google Workspace, Slack, Jira integration
- **Agent Reach Connector**: Multi-platform content reader/search (Reddit, YouTube, GitHub, Twitter/X, Bilibili, Xiaohongshu)
- **API-Anything Bridge**: REST/GraphQL connector for conversational requests

### 10. Bootable Arch Linux Live ISO & KVM Packaging (`packaging/`)
- **Standalone Bootable ISO**: `jarvis-welcome-x86_64.iso` verified in KVM
- **Hyprland Auto-Launch**: Launches into Hyprland with `jarvis-core`, `jarvis-hud`, `omarchy-bar`, `omarchy-dynamic-island`
- **VM/KVM Test Harness**: Virtual machine test environments

## Key Supporting Directories

### `skills/` - Core Skill Modules
- `skills.py`: Main skills file allowinglist Omarchy desktop skills for Gemini Live voice agent
- `system_control.py`: System control operations
- `browser_decision.py`: Browser decision loop
- Domain-specific modules in `skills/domains/`: agent_reach, api_anything, github, linkedin, memory, orchestration, widgets, workspace, youtube_production
- `omarchy_skill.py`: Compact routing plus on-demand bundled Omarchy topic guides

### `harness/` - Agent Orchestration
- `state_graph.py`: Typed StateGraph & cyclic feedback loops
- `agent_orchestrator.py`: Agent orchestration
- `desktop_execution.py`: Desktop agent orchestrator
- `durable_hermes.py`: Durable Hermes gateway worker
- `evolution.py`: Evolution manager
- `task_events.py`: Task event lifecycle contracts

### `config/` - Configuration
- `config.toml.example`: Example configuration
- `monitoring.json`: Monitoring settings
- `omarchy/`: Omarchy-specific config
- `greetd/`: Greet display manager config

### `tests/` - Comprehensive Test Suites (~2,200+ tests)
- `test_control/`: Control system tests
- `test_skills/`: Skills tests
- `test_memory/`: Memory vault tests
- `test_hie_*`: Human Interaction Engine tests
- `test_voice_*`: Voice core tests
- `test_orchestration/`: Orchestration tests
- `test_proactive/`: Proactive tests
- `test_native_widget_cards/`: Widget tests
- Many more specialized test suites

## Critical Conventions & Policies

1. **Correctness first, then maintainability** - Delete deadweight; prefer boring code
2. **Never allocate or copy if not needed** - Performance-conscious
3. **Unexpected repo changes are the user's** - Adapt, don't check just to confirm
4. **Final output may use LaTeX math and color** for formatting
5. **Ponytail mode active** - Lazy senior developer: smallest change that fully solves the task

## Important Files & Their Roles

- `README.md`: Comprehensive system architecture and subsystem documentation
- `omarchy_skill.py`: Omarchy desktop skill routing and guides
- `skills.py`: Core skills allowlist for voice agent
- `control/tools.py`: Desktop actuators and tool execution engine
- `harness/state_graph.py`: State graph management
- `memory/db.py`: Zero-RAM SQLite driver
- `kernel/jarvis_dev.py`: `/dev/jarvis` ioctl & sysfs interface
- `voice/daemon.py`: Voice loop and state orchestrator
- `bin/cli`: Unified system CLI (`jarvis`)

## Skill Routing Hierarchy (from omarchy_skill.py)

Preferred order for desktop controls:
1. `system_control:` - reads state, acts, verifies in one call
2. `hypr_query` - before targeted window operations
3. `hypr_dispatch` - workspaces/windows and launch_app
4. `omarchy_cli` - without leading 'omarchy'
5. `system_query` - current facts
6. `omarchy_help(topic=commands)` - discover routes
7. `command_details` - exact arguments
8. `workspace_back` - 'go back' after switch

For Omarchy guides: themes, Hyprland, plugins/bar, hooks, capture, crash diagnosis, user configuration.