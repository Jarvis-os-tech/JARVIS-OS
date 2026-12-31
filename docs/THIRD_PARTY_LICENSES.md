# JARVIS-OS Third-Party Licenses and Provenance

Snapshot date: `2026-12-27` (HEAD `7ba9deee`). This register records only verified provenance and flags every missing source or license record. It is not legal advice.

Related records: [SECURITY.md](SECURITY.md), [KNOWN_ISSUES.md](KNOWN_ISSUES.md), and [INTEGRATIONS.md](INTEGRATIONS.md).

## 1. Repository and vendored code

| Component | Path / Origin | Version / Revision | License | Status / Notes |
|---|---|---|---|---|
| JARVIS-OS | `Jarvis-os-tech/JARVIS-OS` | `7ba9deee4dce` (branch `JARVIS-OS`) | `MIT` (`LICENSE`: `omarchy-voice contributors`) | Verified from `LICENSE` and `git rev-parse`. |
| Upstream control port | `wombatoperator/omarchy-voice` | `8ef9d6094cff87ad88903481de2b6b4e942c4e86` | `MIT` (copyright 2026 omarchy-voice contributors) | Cited in `PROVENANCE.json`; MIT license retained in `LICENSE`. |
| Ported audio symbols (3) | `Oma Jarvis/voice/pma/engines/openai_realtime/realtime.py` (`frame_level`, `Speaker`, `_terminate`) | Line hashes recorded in `PROVENANCE.json` | Unstated in `PROVENANCE.json` | **Unverified / Missing Provenance:** confirm license of `Oma Jarvis` source. |
| Omarchy runtime guides | `control/omarchy_guides/` | Copied `2026-10-31` | Local Omarchy skill reference docs | `control/omarchy_guides/PROVENANCE.md` marks these as runtime reference docs, not executable code. |
| Three.js (vendored) | `shell/ada/frontend/vendor/three/` | `r170` | `MIT` (copyright 2010–2024 three.js authors) | Verified from `shell/ada/frontend/vendor/three/LICENSE`. Currently unwired from live Quickshell desktop. |
| Arch package metadata | `packaging/PKGBUILD:7`, `README.md:154`, `packaging/build-jarvis-de:16` | `pkgrel=13` (stale vs dist `-14`) | `PKGBUILD` declares `('MIT' 'Apache-2.0' 'CC-BY-4.0')`; `README.md:154` cites `Apache-2.0 | CC-BY-4.0`; `build-jarvis-de:16` cites Founder OS (Adam M. Adamek) | **3-way license conflict:** reconcile `LICENSE` (`MIT`), `README.md`, `PKGBUILD`, and Founder OS notice. |

## 2. Section 04 reference repositories

2026-12-28: the owner requested cloning and building the original Section 04 references. Isolated shallow checkouts are under `.jarvis-references/`, excluded from this repository and the installed runtime. Source inspection is not redistribution approval. No external code or assets were copied into JARVIS.

| Repository | Revision | Root license | Stack / OS | Inspected | Build and reuse limits |
|---|---|---|---|---|---|
| [BUADive](https://github.com/AliSharjeell/BUADive) | `408c3e9c046f` | MIT | Rust / Python / Linux Wayland + Hyprland | `docs/linux.md`, `docs/hyprland-shortcuts.md`, `scripts/install-linux.sh`, `LICENSE` | **Selected (`D-05`)** for lightweight native computer use reference (`hyprctl`, `grim`, AT-SPI, Wayland virtual input). Shallow-cloned into `.jarvis-references/BUADive`; requires `gtk-layer-shell` (and `wmctrl` for X11) if built locally. No upstream binaries or sources ship in JARVIS. |
| [NVIDIA NOCA](https://github.com/NVIDIA/NOCA/tree/0807956d52a0da2664259973ceb5d1e9122dd00f) (historical, superseded by BUADive) | `0807956d52a0` | Apache-2.0 | Python / Linux X11 target | `controllers/README.md`, `computer_controller` OpenAPI v1, `LICENSE`, `NOTICE` | Superseded by BUADive for Omarchy/Hyprland. JARVIS code retains `control/noca*.py` until migrated. No upstream binaries, Python sources or dependencies ship in JARVIS. |
| [OpenSky](https://github.com/saadkamal/opensky) (historical, superseded by BUADive) | `84ee4f2b6bd3` | MIT | Electron | `app/input-guard.js`, `app/wayland.js`: compare against intended pointer position and stop when focus changes | 34 input/Wayland tests passed. Packaged app sources as ASAR; not an executable Electron distribution. |
| [Roamies](https://github.com/KenKaiii/Roamies) | `ce779ad68899` | AGPL-3.0 | Tauri / GTK | `showcase/tauri/src-tauri/src/bin/roamies-overlay.rs` (layer-shell input regions, multi-monitor safe-area mapping), `showcase/roamies/agent-cards.js` (live step-trail card, collision-aware placement, reduced-motion/state cues), `README.md` (placement modes, region walkthroughs, routines, token drawer) | Node sidecar bundled in isolation. Ideas/architecture only ([DESIGN_SYSTEM.md](DESIGN_SYSTEM.md)); zero code or assets in JARVIS. |
| [Jarvis-I](https://github.com/Kennycen/Jarvis-I) | `685cecc2be0a` | AGPL-3.0 | Node | `agent/src/memory/store.mjs` (serialized atomic writes, `.bak`/`.corrupt-<ts>` recovery, folded-turn archive, ephemeral screenshot marker), `README.md` (4 control modes, fixed-rule gate, step/slider visuals) | Agent bundle including phone page built in isolation. Ideas/architecture only ([DESIGN_SYSTEM.md](DESIGN_SYSTEM.md)); zero code or assets in JARVIS. |
| [ITACHI](https://github.com/techgptoffical/ITACHI) | `63225c27faaa` | MIT (`NOTICE.md` excludes name & eye design) | .NET 10 for Windows | `src/Itachi.Core/Store/Memory.cs` (correction lineage), `src/Itachi.Service/Explain.cs` (progressive explainer cards, `guide.at`/`guide.rest` voice pointer, multilingual tab navigation), `src/Itachi.Spatial/Panel.cs` (shared frame, `Touches` hit-test list, `Edge()` adaptive contrast, `"Demo data"` badge), `src/Itachi.Shell/Render/OverlayWindow.cs` (Windows composition) | Pattern-only reference for Quickshell/QML ([DESIGN_SYSTEM.md](DESIGN_SYSTEM.md)). Cross-compiled `Itachi.Shell.csproj` using isolated SDK 10.0.405 with Windows targeting; no Windows runtime trial. |
| [JARVIS-OS](https://github.com/Jarvis-os-tech/JARVIS-OS) | `0cd7b96a299b` | MIT at upstream root | Python / Omarchy | `control/tasks.py`: SQLite ownership and non-replay | Matched starting HEAD. Root license and README attribution differ; retain all notices pending reconciliation. |

## 3. Runtime assets, models, fonts, audio, and external CDN

| Asset / Dependency | Location | Provenance / License Status | Notes |
|---|---|---|---|
| Voice acknowledgements and clips (`.pcm`) | `voice/assets/` (`19` `ack_*.pcm`, `4` `filler_*.pcm`, `reply_waiting.pcm`, `reply_unavailable.pcm`, `standby_entered.pcm`) | **Unverified / Missing Provenance** | `acknowledgements.json` tags English `gemini-Aoede` clips; no source/terms file verifies redistribution rights. |
| UI sound effects (`.wav`) | `voice/assets/sounds/{complete,notice,standby,wake}.wav` | **Unverified / Missing Provenance** | `bin/voice-toggle` plays `wake.wav` and `standby.wav`; `complete.wav` and `notice.wav` are unreferenced. Confirm creator/license or replace. |
| `voiceorbs` / AuraFieldOrbit | `shell/orbit/AuraFieldOrbit.qml:3` | **Partial (`MIT` claimed, no rev/file)** | File header cites `amunozdev/voiceorbs (MIT)`, but upstream revision and full `LICENSE` text are missing. |
| Fonts: `Inter`, `JetBrainsMono Nerd Font`, `iA Writer Quattro V` | System/shell font references | **Unverified / Missing Provenance** | Confirm system package vs bundled font licenses (and verify Telugu fallback font, which is not configured yet). |
| `model-viewer.min.js` (CDN) | `widgets/inspector/viewer.html:76` (`4.0.0`) | **Unverified / Missing Provenance** | Pinned to `4.0.0` from external Google CDN at runtime; lacks local mirror, SRI hash, and notice. |
| `vosk-model-small-en-us-0.15` (`68M`) | Local cache | Unaudited locally | Standard Vosk model. Record exact upstream license and checksum before packaging. |
| `openwakeword` (`hey_jarvis_v0.1.onnx`) | Python package / cache (`openwakeword==0.4.0` in `requirements.txt`) | Unaudited locally | Package pinned, but model file license and origin are absent from the repo. |
| `Cactus-Compute/{cactus,whistle}` (`2.1M` / `17M`) | `~/.cache/cactus/`, HF cache | Unaudited locally | Confirm upstream licenses and offline redistribution terms. |
| `faster-whisper-base` stub (`2.6M`) | HF cache | Unaudited locally | Stub only (`faster_whisper` package not installed). |
| `libjarvis_aec_ftz_x86_64.so` | `~/.cache/jarvis/` | **Unverified / Missing Provenance** | Confirm source repo, build flags, and license. |
| `jarvis.ko.zst` (`/dev/jarvis`) | Loaded kernel module (in-tree GPL) | Source not inspected | Verify exact source path and GPL compliance outside this repo. |
| Python / npm packages | `.venv/` (`705M`), `requirements.txt` | Unaudited (no `pip-licenses` / SBOM run) | Generate an SBOM after pinning `requirements.txt`. |
| Cloud APIs (Gemini, Groq, NVIDIA NIM, Fish Audio, Composio) | Remote endpoints | Service ToS (not bundled) | Free-tier terms restrict commercial use (NIM) and allow training (Gemini free tier). See [INTEGRATIONS.md](INTEGRATIONS.md). |

## 4. Not verified

- Full dependency and redistribution audit of BUADive crates and helper scripts if built/bundled later.
- Full SBOM / license scan of installed Python, Rust, Qt, and Node packages.
- Provenance of `.pcm`, `.wav`, `Oma Jarvis` audio symbols, `libjarvis_aec_ftz_x86_64.so`, and installed fonts.
