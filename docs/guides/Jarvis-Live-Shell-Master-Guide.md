# Jarvis Live Shell: Master Build Guide

**Deliverable:** A coding-agent specification, not a patch or installation.  
**Repository:** Jarvis-os-tech/JARVIS-OS  
**Audited base:** [`b129d029aae2ee561accd2b48bef38e0f329f20b`](https://github.com/Jarvis-os-tech/JARVIS-OS/commit/b129d029aae2ee561accd2b48bef38e0f329f20b), observed on the `JARVIS-OS` default branch. Recheck the actual checkout before editing. Source behavior below was inspected; no installed desktop, package, or VM run is claimed.

## 1. The desktop the owner wants

Log into **JARVIS Desktop** and see a solid black desktop across the whole display, with the **existing Jarvis character** centered. The **current status bar stays exactly as it is and appears by default**. Normal app windows, menus, dialogs, and the lock screen work above the desktop. The character and workspace are native, live surfaces, not an image wallpaper or a browser window pretending to be the desktop.

**One desktop presentation owner:** Jarvis owns the background and Jarvis surfaces; Hyprland still manages windows and input, and the established bar still owns the bar. One Jarvis shell instance can create several native surfaces. “Whole screen” does not mean an always-on-top fullscreen window. “Remove themes and wallpapers” means the **Jarvis session no longer loads, switches, or depends on them for its desktop**. Do not erase the user's Omarchy themes, wallpapers, config, or saved state. They remain available in the original session.

**V1 priorities:** (1) independent session, black base, existing character, original bar; (2) one verified dynamic Tasks widget through the native shell; (3) package and prove rollback. Files, Plan and Next Steps are follow-on slices. Keep existing voice, approvals, plugins and compositor behavior. Do not rebuild the voice pipeline, add a second display server/desktop environment, ship a new browser/PyQt stack, redesign the bar, delete “dead” code on sight, or build an ISO under this task.

## 2. What exists and where it is coupled

| Area | Inspect first | What the baseline shows |
| --- | --- | --- |
| Session selection | `packaging/jarvis-de.desktop`, `packaging/jarvis-de`, `bin/jarvis-de` (alias to `bin/de`) | The packaged session is selectable. In-session startup still runs the theme path. |
| Legacy launcher | `bin/de`, `bin/theme-setup`, `config/omarchy/hooks/`, `systemd/shell.service`, `shell/launch.sh` | The normal chain sets the JARVIS Omarchy theme, starts the user unit, and launches `Theme.qml`. Setup installs links and hooks rather than a self-contained new shell. |
| Native entries | `shell/Desktop.qml`, `shell/Theme.qml`, `shell/PreviewWindow.qml`, `shell/HudPreview.qml` | Desktop already enables standalone behavior. Theme enables `followOmarchyTheme` and visibility depends on the selected theme. Preview is a separate test path. These are not interchangeable. |
| Desktop rendering | `shell/CoreCanvas.qml`, `shell/ArcReactorCore.qml` | CoreCanvas already uses a background layer in standalone mode. Its default color and drawn gradient are not solid black. Reuse the existing reactor/character and voice state bindings rather than drawing a new logo. |
| Bar and Island | `shell/SessionBar.qml`, `config/omarchy/shell.json`, `shell/island/` | Standalone enables a separate SessionBar today. That is not the same as the Omarchy status bar. Dynamic Island's plugin symlink points to its actual source in `shell/island/`. Don't turn the link into a second copy or assume repo config equals the user's running configuration. |
| Widgets | `skills/domains/widgets.py`, `widgets/backend.py`, `widgets/README.md`, `shell/HudPreview.qml` | Existing code already has native widget rendering, validated payloads, revisions, saved layout and IPC. Some dispatch paths still depend on the theme or infer the running shell. |
| Package | `packaging/build-jarvis-de`, `packaging/PKGBUILD` | The package stages shell, widget, launcher, unit and Omarchy resources. Check installed paths separately from working-tree paths. |

**Use the separate native session, not another theme.** The theme overlay is useful only as a compatibility path while migrating. Rewriting the compositor or layering a fullscreen window over Omarchy would make normal windows, focus and rollback harder, with no benefit for this design.

## 3. Build order and contracts

### A. Record the real baseline before editing

Use a clean worktree/branch from the selected commit. Respect uncommitted changes. In an expendable graphical session capture the current status bar screenshot, module IDs and order, bar owner, output placement, reservation, interactions, active wallpaper owner, and display geometry. Snapshot XDG locations and existing symlink destinations without exposing private state. The screenshot and effective config are the reference for “unchanged”; don't replace them with a generic bar.

Read-only probes on the target session:

```bash
git status --short
git rev-parse HEAD
git ls-files shell widgets config/omarchy systemd packaging bin
hyprctl monitors -j
hyprctl layers -j
systemctl --user cat jarvis-shell.service
systemctl --user status jarvis-shell.service --no-pager
qs list --all --any-display --json
```

Run the Hyprland/Quickshell commands only inside a matching graphical session, using the installed tool versions. Save sanitized summaries. If the current bar's real owner cannot be identified, stop bar cutover; don't substitute SessionBar.

### B. Make Live Shell startup explicit, session-scoped, and singular

1. Reuse the existing session entry and `shell/Desktop.qml`. Give the live session an explicit marker and a canonical absolute QML entry. Pass that same entry to the actual launcher, status/palette commands, and widget routing. No theme-name gate or `omarchy theme set jarvis` in this path.
2. Start after the selected Hyprland/Wayland session is ready. Propagate the real graphical environment to the owner of the shell process. Choose one launch authority for the live shell; login hook and user service must not race or start duplicate instances. Repeated start/reload should be idempotent. Scope stop/restart to the Jarvis live session, not normal Omarchy or unrelated users/displays.
3. **Route by the active session, not discovery alone.** Make the explicit live-mode route resolve the selected Wayland display and live instance. Missing or ambiguous targets must return a clear unavailable receipt, not silently fall back to the legacy canvas or another display. Keep preview and ordinary Omarchy routes backward-compatible. The existing raw preview socket uses `$XDG_RUNTIME_DIR/jarvis-hud-preview.sock`; don't run preview and live simultaneously unless socket namespaces and state ownership are isolated. Distinguish raw preview socket frames, Quickshell widget IPC and the existing voice-control socket. Keep the widget notification bridge (`bin/widget-hud`) unless proven unused; it is not a second renderer.
4. In the Jarvis session only, don't start the wallpaper provider for the relevant outputs or stop its exact session-owned unit where applicable. Identify the provider first. Do not use blanket process kills, delete wallpaper files, or mutate global/current Omarchy config. Keep a black compositor fallback or equivalent session-local fallback so a shell crash never hides the bar or strands the session.
5. Do not call the current theme setup wholesale from the new path. Separate any required user service/plugin setup from theme switching and theme hooks. In migration, retire only verified Jarvis-owned links/hooks, record old targets, and preserve user files. Do not mutate the user's disabled-plugin choices. A theme folder intentionally deleted on the owner's machine is not reconstructed by this build.
6. Log resolved entry, mode, start/stop, output count and failures. Status must distinguish process running, compositor connection, first surface ready, and IPC ready. No raw transcripts, widget payloads, secrets or user file contents in diagnostics.

### C. Render the shell below applications

1. In live mode, make the background **opaque #000000**; do not load wallpaper images or draw a full-screen tint/gradient/dot field. Keep the existing character and its own animation. Reuse ArcReactorCore's live state bindings and standby fallback. Do not make a network or voice connection a prerequisite for drawing the desktop.
   **Center is reserved.** `shell/HudModel.js` currently tries corners or hides the character when widgets occupy its space. Keep that behavior in legacy modes if needed; in live mode keep a center safe zone, and let widget rails or overflow yield first. A window may naturally occlude the character.
2. Use a background layer per output, all edges anchored. No keyboard focus or exclusive reservation for the background; keep the empty area click-through. If retaining the character's existing click behavior, limit its input to the character hit region. Keep application windows, menus, fullscreen apps, notifications and locks above the background.
3. First verify one output. Then cover all active outputs, with one character centered on the primary output by default and black on secondary outputs. Treat output removal, output reappearance and scale/resolution changes as lifecycle events. If the designated output disappears, move the character to an available output and prove there is still only one.
4. Preserve the measured bar owner, configuration, order, geometry, styling and interaction. Decouple the standalone feature flag from the extra SessionBar loader so disabling the duplicate bar does not disable live widget, command, or lock behavior. Do not launch a duplicate tray or apply the bar's unused repo defaults over local settings. The checked-in bar sets its background to `theme`; if the running bar depends on theme colors, resolve its actual appearance once and supply only the required values through a Jarvis-session-scoped configuration. Do not ship an active theme dependency just to retain colors.

### D. Connect one dynamic widget end to end

Use one authoritative task source. Start with `harness/task_presentation.py`, which already reconciles job data and sends versioned `taskEvents` snapshots. Follow `contracts/task-event-v1.json`, `harness/task_events.py`, and `widgets/TaskEvents.js`; don't create another task database. “Na tasks chupinchu” opens a native Tasks panel. Map only structured, validated task data into the existing native renderer. Give the panel a stable ID, rows stable source IDs, and publish monotonic revisions for real changes. Same revision with different content is invalid; stale events do not overwrite or reopen. Don't confuse “received” with “visible.” An existing pin, size, position and compatible local input survive a refresh. Dismissal remains effective until explicitly reopened. No shell code, arbitrary QML, HTML, or executable strings from generated content.

The shell renders data; authoritative task status remains in its owning service. A failed data read shows stale/unavailable status instead of replacing saved state with an empty snapshot. Reuse the existing private persistence, default `~/.local/state/jarvis/widget-session/session.json`; do not wipe, migrate blindly or create a competing state file. Define one writer for a given state directory and exercise preview using isolated state. No duplicate widget store.

Borrow concepts only: [ADA's workspace renderer and event refresh](https://github.com/nazirlouis/ada-jarvis-public/blob/main/frontend/workspace.js) show how domain data updates existing views; [Mark 58's task refresh](https://github.com/FatihMakes/Mark-LVIII/blob/main/gui/window.py#L1574-L1591) shows reuse of task rows and prioritizing running work. Neither is a reason to embed its stack or copy source; Mark 58's published license is noncommercial. Prefer [Jarvis's existing workspace protocol](https://github.com/Jarvis-os-tech/JARVIS-OS/blob/b129d029aae2ee561accd2b48bef38e0f329f20b/widgets/README.md).

### E. Package and roll out without trapping the user

Validate the source checkout and the package independently. Ensure the packaged entry, Qt imports, sibling widget backend, symlink targets, and unit command all resolve within the install or intended XDG directories. Package only the required live shell assets; exclude theme/wallpaper dependencies from the live path. Keep the original Omarchy login entry. In the VM, install only after a working source smoke test; then log in explicitly to JARVIS Desktop and prove its run without the JARVIS theme folder. No deployment on the owner's machine until the build is reviewed.

**Known package and migration traps at the audited commit**
- `packaging/vm/install-init` hardcodes `/usr/lib/jarvis-de/shell/Theme.qml` for logs and palette IPC. Point both the VM launch verification and IPC checks at the canonical live entry before treating screenshots as evidence.
- `packaging/build-jarvis-de` stages a selected set of files, not the entire checkout. Check the standalone lock path, including the sibling `bin/jarvis-lock` command and its lock configuration; the audited staging list does not include them. Reuse the established lock owner, confirm the package contains every dependency it invokes, and prove lock/unlock above the shell.
- The current legacy post-boot hook calls `jarvis-de` unconditionally; the legacy theme-set hook rewrites glass-dock settings in shared Omarchy config. Do not reuse either in the new bootstrap. Gate or retire only verified migration-owned copies, with rollback.
- Do not copy `display_server/hypr/minimal.conf` or `minimal.lua` into production as-is. They contain preview-oriented behavior and window rules that would change normal app layout. Do not modify the ISO pipeline in this slice.

**Rollback:** Log out of JARVIS Desktop and select the original Omarchy session. If logout is unavailable, use a spare TTY or recovery login to stop *only* the verified Jarvis session process/unit and return to the original login. Restore only migration-managed links from their recorded targets if necessary; don't touch user wallpapers, themes or persisted widget state. Exercise rollback in the VM before changing any default login session. Keep the original session as default until the owner approves changing it.

## 4. Multi-agent implementation handoff

| Owner | Exclusive implementation area | Same-domain independent reviewer must prove |
| --- | --- | --- |
| Shell rendering agent | Desktop/CoreCanvas, reactor placement, output behavior, standalone bar loader toggle | Pure black desktop, focus/hit testing, one character, per-output lifecycle, exactly the original bar. |
| Session and packaging agent | Launchers, units, installation hooks, package manifest and rollback | Source and package use the same explicit entry; no theme toggle/global mutations; one startup; normal session unaffected. |
| Widget integration agent | Widget backend route, native task adapter, state/receipt handling | Stable identity, monotonic revisions, no duplicates, no accidental reopen/data loss, legacy preview behavior still works. |
| Validation agent | Acceptance fixtures, VM runbook and evidence | Independent runtime replay, crash/relogin/rollback, explicit reporting of unexecuted checks. |

The orchestrator owns shared contracts before parallel edits: canonical entry/mode, startup owner, status/IPC contract, output ownership and state boundary. Assign disjoint file ownership; any shared file has one named editor. For each implementation diff, spawn a separate same-domain reviewer. Reviewer lists concrete defects; owner fixes and reruns; reviewer verifies the exact new diff. No self-approval. Integrate in dependency order, then repeat end-to-end on the combined commit. No check suppression, unrelated cleanup or claims of a pass from inspection alone.

## 5. Release checks

| Test | Required evidence |
| --- | --- |
| Session without theme | JARVIS Desktop boots with the Jarvis theme and wallpapers absent in the clean test profile. Static review confirms live startup uses no theme switches. |
| Background and character | Screenshot on desktop: black beyond the character/bar/widgets; character centered on the primary display. Layer listing shows output-sized background ownership and no duplicate wallpaper provider in the Jarvis session. |
| Original bar | Before/after screenshots and effective module inventory match; workspace clicks, tray, audio and clock still work; exactly one bar reserves space. |
| Desktop usability | Open, focus, type in, switch and fullscreen a normal app; trigger a menu and lock/unlock. The black background never takes focus or covers them. |
| Output changes | Exercise a second output, mixed scaling and unplug/replug; black fills each display, bar behavior matches baseline, one character remains. Mark unsupported hardware tests as not run. |
| Widgets | Show tasks, update a task and replay an old event. One panel updates in place, position and pins persist through shell restart, stale/dismissed items do not reappear, empty data and backend outage are distinguishable. |
| Lifecycle and failure | Repeat login, start twice, exit and restart; disconnect voice; deliberately stop only the Jarvis shell inside VM. Existing bar and apps remain usable, and controlled relaunch works. |
| Non-regression and rollback | Ordinary Omarchy still loads its original bar, wallpaper and themes. Preview still starts where supported. Show a successful return to Omarchy from the package test and no unrelated configuration diff. |

**Existing verification to reuse:** Python widget dispatch, workspace, preview protocol and HUD bridge tests; native `tests/widget_canvas/tst_widgets.qml` and `tst_hud_model.qml`. Before committing a command to CI, locate the exact files with `git ls-files 'tests/*widget*'` or `git ls-files tests | grep -E 'widget|hud_model'` and use the checked-out repo's test instructions. Add tests for explicit same-display route/no fallback, single state writer and missing-theme startup. In QML, add a fixed-center live test without changing legacy docking expectations. Hosted Python CI is not a graphical-session or KVM test.

Suggested focused Python run from the audited checkout, after installing its development dependencies:

```bash
python -m pytest -q \
  tests/test_widget_workspace.py tests/test_widget_preview_protocol.py \
  tests/test_widget_hud_bridge.py tests/test_desktop_socket_ownership.py \
  tests/test_control/test_widget_tool_dispatch.py
```

Run the installed Qt 6 QML test runner against `tests/widget_canvas/` with the required QML modules. Keep build and test commands in the project runbook; these commands were not executed as part of this guide.

**VM route:** Follow `packaging/vm/README.md` on a compatible x86-64 Arch test host with KVM and the documented graphical dependencies: run `packaging/build-jarvis-de`, run `JARVIS_VM_DIR=<fresh-dir> packaging/vm/build <absolute-package-path>`, and run `packaging/vm/launch` with the same directory. The builder requires the host Arch core, extra, and Omarchy package databases. Use a disposable VM and first update the harness to target the canonical live entry. Compare screenshots of the same output, sample exposed corners/edges outside the bar and character for exact black, and compare `hyprctl layers -j` before and after. Keep the installer/boot logs, layer inventory, shell log and fresh desktop/palette screenshots. Existing VM scripts may skip screenshot capture when output files already exist, so use a fresh directory and note whether rendering was software or accelerated. For recovery, in the VM only terminate the exact live service's main process; verify a new ready PID, no duplicate layers, and preserved widget geometry.

Capture exact commit, environment, tool versions, launch method, outputs, screenshots and test outcomes. Run existing tests first to establish unrelated red checks, add fixture regressions for new contracts, then compare again. Report **pass / fail / not run** separately for static checks, headless tests, and real compositor/VM evidence.

**Done means** a clean VM can start the packaged live session with no Jarvis theme or wallpaper, render the black desktop and current bar correctly, show and update one native widget, recover from a shell restart and return to normal Omarchy. Deliver a reviewed diff, a named package, runbook, evidence and remaining limitations. No merge or laptop install is implied by this guide.

This guide was assembled from four independent read-only reviews: shell rendering, session/packaging, widget routing, and validation. The baseline was inspected in source; implementing and running the acceptance matrix remain the coding team's work.
