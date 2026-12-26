# Omarchy to JARVIS Voice OS Roadmap

**Status:** Product direction and implementation sequence; no phase is signed off by this document.
**Product authority:** [`/home/gopi/Jarvis/docs/prd.md`](../../Jarvis/docs/prd.md).
**Target:** Convert the owner's existing Omarchy desktop into a reliable, voice-first JARVIS experience. Omarchy remains the operating system and session platform.

## Product goal

JARVIS is the voice and intelligence layer on the Omarchy desktop the owner already uses. Voice is the preferred interaction for routine work; the owner can interrupt it, see what it did, and continue using normal applications, keyboard controls, and recovery paths when JARVIS or a provider is unavailable.

“Convert Omarchy” means a reversible integration with its existing session, theme, supported plugin, user-configuration, and service mechanisms. It does **not** mean replacing Omarchy, installing another compositor or login manager, or making a new kernel or operating-system image. Standalone boot media and ISO work are not product goals.

## Non-goals

- Building, publishing, or installing a standalone JARVIS ISO.
- Replacing Omarchy's SDDM, UWSM, Hyprland, Quickshell session, lock, notification, or authentication ownership.
- Editing package-owned files under `/usr/share/omarchy/` or forking Omarchy as a prerequisite.
- Making agents, autonomous system administration, vision, or new widgets prerequisites for the first voice release.
- Treating service presence, model confidence, a command exit code, or a worker receipt as proof that an action succeeded.

A later distribution may provide signed, reversible packages for the existing Omarchy host. Packaging supports installation and updates; it does not turn the product into a separate distribution.

## Invariants

1. **Keep Omarchy recoverable.** Add or configure JARVIS through supported user configuration, theme, plugin, hook, and service interfaces. Preserve the regular Omarchy login, applications, shell, lock, keyboard recovery, and a path to disable JARVIS.
2. **One owner per facility.** Omarchy continues to own the session and its base shell services. JARVIS must not start a competing compositor, shell, notification server, lock screen, authentication agent, or audio capture daemon.
3. **One voice transport.** OMA remains the owner of microphone capture, playback, and echo cancellation. JARVIS provides the interaction and task layer; no second listener or browser audio path is allowed.
4. **Truthful state and evidence.** Distinguish configured resources, live service health, permitted capability, and verified outcome. Read back effects from the owning application or OS.
5. **Standing permissions.** Actions run only inside owner-configured grants established outside the task. There are no runtime approval prompts. If a grant or technical precondition is missing, stale, or ambiguous, block the action and explain why. A task, model, worker, or memory cannot create or widen a grant.
6. **Privacy and local recovery.** Mute, lock, logout, suspend, provider loss, and source revocation fail closed. Do not silently upload private context or move a private task to a cloud provider to ease local resource pressure.
7. **Evidence before release claims.** Test the actual Omarchy host for desktop, audio, resource, outage, and recovery behavior. A VM or passing unit tests do not prove physical voice behavior.

## Omarchy integration surfaces

These are ownership boundaries to inspect during implementation, not claims that every feature is currently installed or verified. The supported extension point must be checked against the installed Omarchy version before use.

| Surface | JARVIS integration rule |
|---|---|
| Layer 1: Kernel & `/dev/jarvis` ABI | If present, verify `/dev/jarvis`, `jarvis.h`, and `99-jarvis.rules`. Kernel changes are not required for voice integration. |
| Layer 2: Bootloader, Initramfs & Splash | Limine, mkinitcpio, and Plymouth remain Omarchy-owned. JARVIS changes do not alter boot settings. |
| Layer 3: Display Manager & Session Entry | Preserve SDDM, UWSM, and the existing wayland-sessions entry. Do not add a competing login manager. |
| Layer 4: OS Identity & Branding | Preserve Omarchy identity and `os-release` update ownership; JARVIS theme branding is an app/theme choice. |
| Layer 5: Compositor & Window Management | Extend the active Hyprland Lua bootstrap (`bootstrap.lua`) and user configuration through supported mechanisms; preserve focus and workspace behavior. |
| Layer 6: Desktop Shell, Bar, OSD & Launcher | Use the existing Quickshell process and supported plugin configuration such as `shell.json`; do not launch a second shell. |
| Layer 7: Theming & Retinting | Verify `omarchy-theme-set`, `themed`, and `.tpl` behavior; use supported theme selection/hooks without editing package-owned files. |
| Layer 8: Audio, Dictation & Voice | Preserve PipeWire and WirePlumber ownership. OMA owns capture/playback; coordinate dictation rather than adding another listener. |
| Layer 9: System/User Daemons & Supervision | Use correctly scoped user services and existing service ownership. No duplicate healer, shell, voice, or event collector. |
| Layer 10: Security, Policy, Firewall & Storage | Preserve UFW, Polkit, Snapper, and LUKS boundaries. JARVIS grants never authorize changes to OS policy. |
| Layer 11: Updates, Migrations & Provisioning | Use Omarchy's supported `omarchy-update` and provisioning/recovery paths. JARVIS updates must be additive and reversible. |

## Existing source areas

Implementation should reuse the repository's existing owners; these paths do not imply that a capability is integrated or release-ready:

`voice/`, `control/`, `memory/`, `kernel/`, `harness/`, `shell/`, `widgets/`, `connectors/`, `department_agents/`, `skills/`, `skill_manifests/`, `filesystem/`, `learning/`, `youtube_brain/`, `display_server/`, `bin/`, `systemd/`, `scripts/`, `config/`, `contracts/`, and `packaging/`.

Check dated findings in [`docs/ISSUE_INVENTORY.md`](ISSUE_INVENTORY.md) against the current source before treating them as open defects. The inventory and historical audits are evidence records, not current host state.

## Delivery sequence

The PRD defines user-visible acceptance. This roadmap groups implementation dependencies; it does not replace the PRD's V1 and E1–E6 tests.

### Phase 0: Baseline, ownership, and rollback

**Dependencies:** None.
**Verification Criteria:** The host/session/service/audio baseline and source revision are recorded; the active Omarchy extension points are checked; a safe JARVIS disable/revert path is demonstrated without changing package-owned Omarchy files.

Inventory current versions, config, services, voice ownership, desktop facilities, and existing tests. Preserve unrelated user changes. Use the target laptop as the voice acceptance host. Do not change its live desktop, audio, boot settings, or permissions as part of this documentation plan.

### Phase 1: Omarchy-native shell integration

**Dependencies:** Phase 0.
**Verification Criteria:** Theme/mode changes show exactly one JARVIS surface when selected and none when deselected; normal applications, Omarchy shell services, lock, keyboard recovery, and saved microphone consent remain unchanged.

Integrate the native JARVIS presentation through the existing Quickshell session and supported theme/plugin/user configuration. Avoid a second compositor, shell, bar, notification server, lock screen, or Polkit agent. JARVIS hiding must not mute or unmute the voice service, erase projects, or cancel previously authorized durable work.

### Phase 2: Reliable real-time voice

**Dependencies:** Phase 1.
**Verification Criteria:** PRD V1-B through V1-D pass on the target laptop: offline login and private setup, real mute/local-wake/live distinctions, interruption, mixed Telugu/English, device changes, network loss, lock, suspend, and restart without duplicate listeners or replayed audio.

Keep OMA as the only capture/playback/echo-cancellation owner. Retain the current activation method until the local wake path passes acoustic tests. Never dispatch from provisional transcript text. Measure the actual physical audio path; a cloud session or VM is not hardware evidence.

### Phase 3: Shared conversation and task contract

**Dependencies:** Phase 2.
**Verification Criteria:** Voice, typing, and native cards address the same versioned task; reconnects provide a current snapshot followed by ordered updates; stale turns cannot dispatch or overwrite newer state.

Reuse the existing task/runtime owners. Keep display events separate from commands. Persist only permitted state and evidence. Reconcile an uncertain result before retrying; a disconnected voice session is not task cancellation.

### Phase 4: Scoped desktop actions and verification

**Dependencies:** Phase 3.
**Verification Criteria:** PRD E1–E6 pass for the named battery, project, window, grant, reconnect, mute/lock, and theme-switch workflows. Writes bind to the exact target and revision; fresh independent readback establishes success; blocked and uncertain outcomes cause no duplicate side effects.

Use typed actions and preconfigured standing grants across voice, chat, widgets, APIs, schedules, and workers. There are no per-action approval prompts. Missing grants, changed targets, stale revisions, or unknown preconditions block dispatch. Keep forbidden actions forbidden. Never let a model or worker grant itself authority.

### Phase 5: Projects, memory, and bounded delegation

**Dependencies:** Phase 4.
**Verification Criteria:** An explicitly selected project can resume from a sourced checkpoint; cross-project reads/writes are denied without scope; edits are revision-safe and recoverable; delegated work shares task IDs, grants, deadlines, budgets, cancellation, and independent verification.

Keep temporary conversation context, durable knowledge, and execution evidence distinct. Provide inspect, cite, edit, export, and forget controls. Delegation is optional, bounded, and not a prerequisite for the first voice release.

### Phase 6: Proactive features and optional modalities

**Dependencies:** Phase 5.
**Verification Criteria:** Each enabled reminder, vision, connector, or adaptive interface has a specific consent/scope, resource budget, expiry, stop control, offline behavior, and tested failure path; none expands permissions or blocks routine voice controls.

Prefer accessibility data and explicit selections to screenshots. Treat visible content as untrusted input. Add hardware-dependent gestures only after local calibration and safe release behavior are proven. Defer background work under memory, battery, or thermal pressure without silently changing data-disclosure scope.

### Phase 7: Host hardening and maintainable distribution

**Dependencies:** Phase 6.
**Verification Criteria:** The installed Omarchy integration passes outage, cancellation, restart, lock/suspend, update, rollback, removal, and different-user/XDG-root checks. The normal Omarchy session and owner data remain usable and recoverable. Physical voice evidence is recorded on approved hardware.

Measure idle and active resource costs on the target laptop. Package only if packaging makes the installed host safer to update and recover. Packages must be additive and signed where supported; tests run in isolated roots. Do not require an offline package mirror, disk installer, kernel replacement, or standalone image for the voice-OS release.

## First-release acceptance

V1 is complete only when the PRD's V1-A through V1-D pass on the owner's laptop:

- Cold login and theme changes leave exactly one JARVIS surface when selected and none when deselected; normal Omarchy apps, lock, and keyboard recovery remain usable.
- Offline login works without a provider key. Setup does not expose credentials and distinguishes local wake from live cloud streaming.
- A live conversation remains responsive beside ordinary applications. Interruption stops old speech; speaker audio does not issue commands; mute blocks capture.
- Network loss, shell restart, device changes, lock, and suspend recover without duplicate listeners, replayed speech, restart loops, or overriding the saved microphone choice.

No claim of “voice OS” readiness follows from the shell drawing, a green service indicator, a VM boot, or a successful test command alone. Publish the exact revision, test conditions, failures, and physical-device evidence.

## Change and recovery rules

- Do not change the live desktop, audio configuration, system services, boot settings, or permissions as part of a documentation or planning update.
- Before an implementation change, inspect the installed Omarchy version and the owning package/user interface; historical host notes are not current facts.
- Prefer per-user configuration and supported extension points. If a required feature needs package-owned changes, stop and redesign around a supported interface rather than editing `/usr/share/omarchy/` in place.
- Test installation, update, rollback, and removal in isolated user/XDG roots first. Preserve projects, credentials, voice preferences, and Omarchy settings.
- Keep action policy, authentication, and confirmation behavior aligned with the PRD. No roadmap phase authorizes an action or weakens an existing security or voice boundary.

## Historical documents

[`JARVIS-OS-CUTOVER-ROADMAP.md`](JARVIS-OS-CUTOVER-ROADMAP.md), [`OMARCHY-OVERRIDE-REQUIREMENTS.md`](OMARCHY-OVERRIDE-REQUIREMENTS.md), and [`DEPLOYMENT-AND-VM-VALIDATION.md`](DEPLOYMENT-AND-VM-VALIDATION.md) preserve earlier standalone/ISO proposals and historical audits. They are not active implementation plans. Recheck their dated host observations before reuse.
