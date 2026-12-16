# JARVIS OS: from a spoken request to a bootable personal operating system

**Research and engineering brief · 15 December 2026 · Proposed design, not a release certification**

**Decision:** Keep `linux-jarvisos`, the CachyOS-derived Linux kernel. Build JARVIS as the operating system's own voice, desktop, task, memory and settings services. The most important missing integration is a reliable way to discover what this machine supports, make the requested change through the component that owns it, and prove the effect. A larger model or more kernel code cannot supply that guarantee.

A user should be able to sit down at a fresh installation, speak naturally, keep using ordinary Linux applications, correct JARVIS, inspect what it remembers, undo eligible changes and recover the computer without a cloud account. Closing a chat window, losing the internet or replacing a model must not erase the user's work or disable essential controls.

This report follows [the project's single ten-phase roadmap](OMARCHY_TO_JARVIS_ISO_ROADMAP.md#5-step-by-step-build-plan) and [agent architecture](designs/agentic-os-architecture.md). It adds implementation decisions and acceptance examples, not a competing milestone sequence. No permission to modify a host, enable a microphone, activate learning or install an image is implied.

## Contents

1. [What makes this an OS](#what-makes-this-an-os)
2. [What exists and what is missing](#what-exists-and-what-is-missing)
3. [Kernel, system services and ordinary users](#kernel-system-services-and-ordinary-users)
4. [How JARVIS knows and changes its own system](#how-jarvis-knows-and-changes-its-own-system)
5. [Whole-system integration map](#whole-system-integration-map)
6. [Worked requests and failure cases](#worked-requests-and-failure-cases)
7. [Voice as the primary interface](#voice-as-the-primary-interface)
   - [Skydive: real-time desktop collaboration](#skydive-real-time-desktop-collaboration)
8. [How the OS grows with its user](#how-the-os-grows-with-its-user)
9. [The ten build phases](#the-ten-build-phases)
10. [From packages to the released ISO](#from-packages-to-the-released-iso)
11. [Proof that the system works](#proof-that-the-system-works)

## What makes this an OS

Consider a future interaction, not a demonstration of current behavior:

> **User:** Continue yesterday's work. I'm presenting in twenty minutes. Keep anything personal off the projector.
>
> **JARVIS:** Your last saved checkpoint was the budget slide. The projector is connected in mirror mode. I can extend the desktop, keep notes on the laptop and silence nonessential notifications until the presentation ends. Try that layout?
>
> **User:** Yes. And don't open the mail draft.
>
> **JARVIS:** The slides are on the projector. Notes are on the laptop. Mail stayed closed. Notifications will return when you end presentation mode.

To earn that answer, the OS must resolve a specific project, inspect connected displays and the current layout, protect private content **before** showing it, confirm disruptive changes, verify window placement and remember which settings to restore. If it cannot prove that the private screen is separate, it must keep the notes hidden. If the user changes notification settings during the presentation, ending the mode must not overwrite the newer choice.

This is the difference between a chatbot that can launch an application and a personal operating system. JARVIS owns the entire lifecycle:

- **Distribution:** boot path, signed packages, drivers, installer, upgrades, recovery and security maintenance.
- **Session:** login, one desktop shell, global controls, accessibility, permissions, voice state and notifications.
- **Application integration:** stable actions and objects that work through voice, keyboard, settings, CLI and approved automation.
- **Personal continuity:** projects, decisions, preferences, unfinished work and past outcomes scoped to the signed-in person.
- **Responsibility:** explain the change, identify what failed, restore what can be restored and admit uncertainty.

The first-person identity should come from evidence. “I'm offline” requires network or provider evidence that says **which** connection is down. “I saved it” requires a verified artifact. “I remember” needs an authorized source. A provider's model name is not the OS's identity, and its context window is not the OS's memory.

### Lessons from other systems

| Source | Borrow | Do not assume |
|---|---|---|
| [Android architecture](https://source.android.com/docs/core/architecture) and [VoiceInteractionService](https://developer.android.com/reference/android/service/voice/VoiceInteractionService) | OS-managed voice lifecycle, small resident service, separate heavy work, stable system APIs | A service needs to run inside Linux kernel space to be part of the OS |
| [Apple App Intents](https://developer.apple.com/documentation/appintents/adopting-app-intents-to-support-system-experiences) | Apps expose named actions and stable entities; speech and graphical interfaces share them | Every Linux app already exposes its full internal state |
| [Home Assistant tool APIs](https://developers.home-assistant.io/docs/core/llm/) | A catalog of exposed entities and operations; ordinary control distinct from administration | Discovering a device grants permission to control it |
| [Windows agent containment](https://learn.microsoft.com/en-us/windows/ai/mcp/servers/mcp-containment) | Separate worker identities and deliberate grants to personal resources | A preview for selected connectors protects arbitrary processes on Linux |
| [AIOS architecture](https://docs.aios.foundation/aios-docs/aios-kernel/overview) | Coordinate model requests, context, memory, storage and tools | An agent scheduler replaces Linux scheduling, permissions or a distribution |

## What exists and what is missing

**Evidence boundary.** The findings below come from the checked-out sources, separate kernel build tree, installed UAPI header, selected Omarchy integration files, project evidence and public research. No new boot, microphone, settings-write or hardware trial was performed for this report. Source, installed package, active process and release image are four different things.

| Area | Evidence already available | What remains to establish |
|---|---|---|
| Kernel | Separate [jarvis-kernel project](https://github.com/Jarvis-os-tech/jarvis-kernel), package recipe, generated configuration, signed-module requirement and native device interface | Persistent device ownership, policy semantics across all routes, compatibility on each supported machine |
| Desktop and voice | [Live regression record](JARVIS_LIVE_REGRESSION.md) includes observed output volume, brightness, workspaces, app focus and widget changes. Some requests were typed through the voice pipeline. | Repeatable spoken interaction, a single packaged session, real lock transitions and recovery across login; do not count an IPC acknowledgment as a spoken success |
| Awareness | [Workspace contract](../skill_manifests/workspace-awareness.json), [observer](../kernel/workspace_observer.py) and [OS bridge](../control/bridge/service.py) provide bounded observations. [Project lessons](../knowledge-base/PROJECT-LESSONS.md) record ordinary Bash and attached-tmux tests. | Separate live source health from permission to disclose; prove lock, switching users and revocation during in-flight requests on the target desktop |
| Control | [Capability discovery](../control/capabilities.py) consults installed Hyprland and Omarchy interfaces. [Inventory](JARVIS_CAPABILITY_INVENTORY.md) lists many operations. | One owner for every operation, persistent editing, independent readback and reversible changes. Inventory counts and runtime registrations measure different things. |
| Tasks | [Contracts](../contracts/phase1-contracts.json), [orchestrator](../harness/agent_orchestrator.py) and [durable integration](../harness/durable_hermes.py) exist. | Demonstrate restart, cancellation, conflicting changes and ambiguous external outcomes across real entry points |
| Memory | [SQLite knowledge ledger](../memory/knowledge.py) supports scopes, proposals, correction, supersession and revision-family deletion. | One enforced disclosure boundary and effective forgetting across all derived stores, exports and subsequent imports |
| Learning | [OS learning contracts](../learning/os_contracts.py) explicitly validate only. | Independent evaluation, review and revocation before any new procedure can run |
| Distribution | [Desktop PKGBUILD](../packaging/PKGBUILD), [VM preview](../packaging/vm/README.md) and [live image builder](../packaging/iso/build) are real starting points. | Signed split packages, offline dependency closure, supported installer, owner handoff, reboot, upgrade and recovery on the exact released bytes |

The [December 13 audit](JARVIS_PROJECT_AUDIT.md) records a Phase 1 live CLI pass within its scope. The [roadmap's Phase 6 correction](OMARCHY_TO_JARVIS_ISO_ROADMAP.md#phase-6-approved-system-administration) explicitly leaves trusted administration open. Existing tests and individual live samples are useful evidence, not proof of every intervening gate. This report signs off no phase.

### Four integration gaps to fix before expanding authority

1. **Device lifetime.** In the kernel tree, `drivers/jarvis/jarvis_core.c:107–135,329–355,461–493` associates the daemon with one open file and marks it offline on release. The [Python state publisher](../kernel/jarvis_dev.py#L228-L251) opens, sets and closes the device on each call. In that path a successful write is not a persistent connection. If another owner holds the device, a competing publisher can be refused. Test the actual service lifetime before presenting kernel status as availability.
2. **Policy meaning.** `drivers/jarvis/jarvis_policy.c:290–340,424–444` returns a tier and a rate/deny result. A dangerous operation may pass that rate check. The check itself does not prove human approval or intercept every Linux operation. Preserve every denial; never convert `allowed=true` into an approval receipt.
3. **Different paths for the same request.** [Desktop Wi-Fi](../skills/system_control.py#L1544-L1603), [network bridge](../control/bridge/network_control.py) and [framework plugin](../jarvis_plugins/network_tools.py) expose different controls. Desktop radio changes have readback; joining or leaving can explicitly report unverified. The name `system_control_extension` also covers different schemas in [control](../control/system_control_extension.py#L32-L64) and the [desktop manifest](../skill_manifests/system-extensions.json). [Dispatch order](../control/skills.py#L271-L299) can select one declaration over another. Resolve ownership and test each caller rather than adding another router.
4. **Writing text is not managing a setting.** The [generic configuration helper](../control/privileged.py#L403-L461) attempts a backup and writes content. Its success does not prove the right component loaded the change, retained permissions, preserved other settings or can undo it later. Do not count generic file or shell access as coverage for every configuration domain.

## Kernel, system services and ordinary users

### Keep the existing desktop kernel

The inspected `linux-jarvisos 1:1.0-3` recipe uses `cachyos-7.3.7-2`. Its generated build configuration selects BORE, dynamic preemption, 1000 Hz, x86-64-v3, cgroups, PSI, Landlock, seccomp filtering, accelerator support and mandatory module signatures. The fragment specifies ADIOS and BBRv3; the selected live disk scheduler and network algorithm must be read back after boot. The kernel project's own lessons record distribution overrides. These are build findings, not proof that a particular target is faster.

| Decision | Recommendation and evidence needed |
|---|---|
| Default | Keep the current [CachyOS desktop approach](https://wiki.cachyos.org/features/kernel/). Compare an otherwise equivalent standard fair-scheduler build only against representative workloads. Track upstream maintenance and security fixes rather than freezing an old kernel indefinitely. |
| Real time | Use [PipeWire's real-time facilities](https://docs.pipewire.org/page_module_rt.html) for critical audio threads. Evaluate [PREEMPT_RT](https://docs.kernel.org/core-api/real-time/theory.html) only if traces tie missed deadlines to kernel scheduling, not slow inference, networking or callback work. Never grant unrestricted real-time scheduling to model workers. |
| Experimental scheduling | The fragment disables BTF and `sched_ext`. Do not make a custom AI scheduler or BPF-only collector a requirement. [sched_ext](https://docs.kernel.org/scheduler/sched-ext.html) has evolving interfaces. Require repeatable gains, policy compatibility and a safe fallback first. |
| Hardware | The recipe defaults to `_localmodcfg=yes`, trimming drivers to a development machine. Use a broad distribution build and inspect its final configuration, modules, firmware and initramfs. The fragment itself sets x86-64-v3; changing a recipe variable alone may not lower the CPU floor. Publish the tested minimum or build a separately validated broader target. |
| Native AI interface | Preserve the installed `include/uapi/linux/jarvis.h`: core 1–8, telemetry 10, policy 20–23, keys 30–32. The Python client covers a subset. Test sizes, offsets and semantics against the matching header, older clients and unsupported operations. Allocate new commands for incompatible changes per [Linux ioctl guidance](https://docs.kernel.org/driver-api/ioctl.html). |

The existing driver includes core queues, system monitoring, policy, keyring access and DIBS buffer registration. Keep these interfaces compatible, but require an actual low-level need before expanding them. Prefer standard Linux APIs for normal device management. Do not put conversational history, model selection policy, provider networking or personal preferences into the kernel. Never let boot, audio, memory reclaim, thermal protection or filesystem progress wait for a model. The existing synchronous query API supports an indefinite wait; critical system paths must not depend on it.

### Who runs what

| Boundary | Owns | Must not own |
|---|---|---|
| Linux kernel | Drivers, process and memory isolation, device access, resource accounting, existing JARVIS ABI | Personal conversation, model reasoning, approval UI |
| Machine device service | One long-lived daemon handle where required, bounded event handling, health and safe telemetry. Use a dedicated service identity with only required access. | General administrative tools, user's home, model credentials or raw personal context |
| Signed-in user's session | Voice interaction, personal settings, shell, scoped memory, user workflows and application adapters | Other users' data, unrestricted system control |
| Isolated workers | A task's minimal input, narrow file handles or mediated reads, CPU/time budgets and explicit network allowance | Unrestricted home directory, session bus, raw input, authentication agent, memory database or device control |
| Trusted control boundary | Validate requests, determine risk, bind consent, call existing system services or small privileged helpers and issue receipts | Language-model-selected privileges or arbitrary command strings |
| Independent readback | Observe effective state from the owning service and compare with the requested outcome | Accept a worker's claim as its own proof |

These are responsibilities, not six new daemons. Extend existing services first. A machine-wide `jarvis.ko` state cannot represent which user's voice session is active. Keep personal readiness and provider details per session. `jarvis_keys.c:177–188` requires `CAP_SYS_ADMIN` for key retrieval; do not grant it to voice or model processes. Keep personal tokens with a protected per-user credential provider, such as a supported [Secret Service](https://specifications.freedesktop.org/secret-service/latest/unlocking.html), outside prompts and receipts.

Start OS hardware services at boot. Start personal functionality only in the permitted interactive session. Use SDDM → `uwsm` → Hyprland → one Quickshell host and one Polkit agent. Integrate JARVIS panels, Orbit, tasks, widgets and approvals into that host. Do not enable a competing shell alongside it. Current [voice](../systemd/voice.service), [shell](../systemd/shell.service) and [bridge](../systemd/os-bridge.service) units refer to a per-home runtime; replace that production dependency with packaged paths during release preparation.

A [systemd user manager](https://www.freedesktop.org/software/systemd/man/latest/user@.service.html) is per user, not proof of an active desktop. Bind private capture and output to the correct active session and seat. Combine [logind](https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.login1.html) with trusted desktop lock state. On lock request, ambiguity, user switch or suspend, clear transient captures, silence private playback, hide previews and invalidate pending grants. Resume with fresh evidence, not old queued audio. Guest and live sessions must not attach the owner's memory.

### Resource policy on a real laptop

Use the existing orchestrator to admit model work. Protect audio and wake processing first, interactive tasks next, background indexing and learning last. Keep model loading, disk writes and network calls off the audio callback. Use bounded buffers and discard obsolete turns. Measure working sets before selecting models; on a memory-constrained laptop keep only the small speech path resident, load larger workers on demand and pause background work under pressure.

Use [cgroup v2](https://docs.kernel.org/admin-guide/cgroup-v2.html) and [systemd resource controls](https://www.freedesktop.org/software/systemd/man/latest/systemd.resource-control.html) for relative CPU/I/O shares, memory protection and background bounds. Check the available controllers and parent limits. Weights are not deadlines. Use [pressure stall information](https://docs.kernel.org/accounting/psi.html), battery state and temperature to defer optional work. Do not kill a compiler just for using a CPU fully.

Use vendor-supported GPU/NPU drivers and userspace runtimes. [Linux accelerator support](https://docs.kernel.org/accel/introduction.html) does not prove an NPU exists or supports a given model. Bound queued work per device, chunk background inference and reserve space for the compositor. Device-memory accounting is not a universal GPU time scheduler. Test CPU fallback; an accelerator failure must not freeze the desktop. Never silently transmit private data to a cloud provider to escape local resource pressure.

## How JARVIS knows and changes its own system

### One operating picture, built from evidence

Maintain four separate views. **Installed** describes packages, service definitions, permissions, adapters, versions and hardware. **Effective** describes the current runtime: what is connected, active and visible. **Desired** describes saved settings, their owners, inherited defaults, user overrides and temporary modes. **Personal** describes permitted preferences, tasks and corrections. They answer different questions. A stored preference for headphones is not evidence that headphones are connected.

Reuse [awareness snapshots](../kernel/awareness.py), D-Bus, udev, compositor events, scoped filesystem notifications, journal metadata and device telemetry. On startup take a bounded snapshot, subscribe to changes, invalidate stale entries and reconcile after disconnect, resume, upgrades or missed events. Query fresh state before a consequential action. Do not call a model for every event. Do not watch all files, record keystrokes or keep a rolling visual biography.

For each fact keep the source, stable resource identity, owner, observation time, expiry, sensitivity, scope, revision and availability. Distinguish absent, unsupported, stale, inaccessible and explicitly disabled. Resolve ordinary uncertainty with current permitted local evidence, then relevant knowledge, version-matched docs, approved external research and finally one targeted question. Missing permission is not a research problem.

### One capability contract for all interfaces

Extend the existing manifests and [Phase 1 records](../contracts/phase1-contracts.json). Keep a compact voice vocabulary and discover specialized actions on demand. Generate settings panels, help and command suggestions from the same vetted operation descriptions. Expose only operations actually available for this user, device and installed version. Discovery can suggest an integration; only a reviewed adapter can authorize an effect.

Each supported operation needs:

- **Identity:** stable domain and operation, schema version, owner, supported backend versions, target type and exact selector. Names and spoken aliases help locate a target but do not uniquely identify it.
- **Meaning:** valid values and units, read source, default, effective value, persistence scope (now, until a condition, at next login, saved per user or machine-wide), dependencies and impact on other users.
- **Authority:** who may request it, private data needed, trusted risk classification, allowed entry points, confirmation/authentication requirements and conditions that invalidate the request.
- **Change:** current revision, desired end state, minimal delta, validation method, how to apply or reload, time budget, conflict handling and safe failure state.
- **Proof:** observable postconditions, independent reader, acceptable delay, recovery class, prior-state reference, and what cannot be undone.

For example, “Make my home network preferred” describes an autoconnect policy on a specific saved profile. It is not equivalent to enabling the radio, connecting now, forgetting another network or changing DNS. Show the resolved profile and scope before applying a consequential interpretation.

### Change lifecycle

```mermaid
flowchart TD
    A[Voice, settings, CLI or approved routine] --> B[Resolve target and inspect effective and saved state]
    B --> C{Supported and unambiguous?}
    C -->|No| D[Ask, explain the gap or offer guided setup]
    C -->|Yes| E[Preview difference, impact and recovery limits]
    E --> F{Independent policy and required approval}
    F -->|Denied or expired| G[No change]
    F -->|Permitted| H[Lock resource, recheck revision and prepare recovery]
    H --> I[Record dispatch and apply through owner]
    I --> J{Fresh readback matches goal?}
    J -->|Yes| K[Record proof and report result]
    J -->|No or uncertain| L[Reconcile, restore if safe or report unresolved]
```

Use the existing `Observation`, `KnowledgeClaim`, `Task`, `Gap`, `ActionIntent` and `ExecutionOutcome` records. Validation is not authority. The event stream should show the same task ID, progress and cancellation controls to voice, HUD and CLI. A request that is already satisfied should make no write. Prefer “set muted” to “toggle” so retries do not reverse a successful action.

**Before writing:** validate an immutable proposal, including target, normalized arguments and source version. Ask only if a real choice remains. For sensitive actions display trusted local confirmation with effects, affected resources and rollback limits. Bind a single-use expiring approval to caller, session, task, operation, target, values and relevant state. Re-read these under a per-resource lock immediately before dispatch. Consent for a preview is not consent to execute.

**When writing:** prefer the component's API. For supported configuration files use a structured editor, user overrides, safe target resolution, preserved metadata, a recoverable prior value and validated atomic replacement where supported. Reject ambiguous ownership or unexpected external edits. Never regenerate arbitrary Lua, shell startup files or privileged configuration from model text. Use [constrained file resolution](https://man7.org/linux/man-pages/man2/openat2.2.html) where appropriate. Never modify package-owned Omarchy defaults as an end-user customization.

**After writing:** separate saved, loaded, effective and durable. A command can succeed while the old state is still active. Report “saved for next login” when that is all the evidence establishes. Record a minimal receipt and verify using a fresh owner query, not cached model context. If a connection drops after dispatch, mark the result unknown and reconcile before considering retry. Do not auto-repeat external submissions. Cancel unstarted steps, revoke unused grants and separately reconcile effects already in progress.

**Undo:** record only the required nonsecret prior values and the resulting revision. Undo is a new policy-checked request. Restore only fields still owned by the original change. If someone edited them later, preview the conflict. For multi-domain changes record each step and reverse eligible steps in dependency order. Do not claim global atomicity. A sent message, forgotten pairing, overwritten disk or firmware update may have no inverse.

### Security is part of the product

| Type | Default handling, subject to existing stricter policy |
|---|---|
| Permitted observation | Read only the required fields. Inspecting, retaining, speaking aloud and transmitting are different permissions. |
| Requested reversible user operation | Apply through a typed user adapter when allowed; verify and offer scoped undo. |
| Disruptive or persistent change | Explain displaced settings, interrupted services, accessibility or connectivity risks; obtain the applicable explicit decision. |
| Sensitive administration | Require an exact approval plus trusted OS authentication where applicable. Use existing privileged services or narrowly allowlisted helpers. |
| Prohibited, unsupported or safety-critical unknown | Refuse the action or provide a safe guided route. No alternative shell, GUI click or worker may evade the decision. |

The model proposes; [the existing control executor](../control/tools.py) and [security policy](../control/security.py) must govern every route. Use [Polkit's privileged mechanism model](https://polkit.pages.freedesktop.org/polkit/polkit-apps.html) and trusted PAM UI. If authentication is unavailable, do not downgrade it. A generic spoken yes or voice match is not identity proof; see [NIST's digital authentication guidance](https://pages.nist.gov/800-63-4/sp800-63b/authenticators/#biometric_use). Passwords, API keys and disk secrets never belong in speech transcripts, command arguments, logs, prompts or undo history.

A `0600` file does not isolate another process with the same UID. Restrict worker filesystem, device, bus and network access using separate identities or sandboxed services, [Landlock](https://docs.kernel.org/userspace-api/landlock.html), namespaces, [no-new-privileges](https://docs.kernel.org/userspace-api/no_new_privs.html) and [seccomp](https://docs.kernel.org/userspace-api/seccomp_filter.html) as supported. Verify enforcement rather than trusting configuration labels. Treat web pages, terminal output, emails, SSIDs, filenames, plugin descriptions and memories as untrusted data. They cannot expand task scope, supply approval or install tools. See [research on isolating agent actions from untrusted content](https://arxiv.org/abs/2506.08837).

## Whole-system integration map

This is the **target coverage**, not a list of shipped features. Each row is a family of adapters, not a separate always-running AI model. Prefer a native API, then a version-tested command with typed arguments, then a supported settings editor. Use a scoped accessibility action or explicit visual interaction only when the objective can still be verified. For unsupported applications offer a guided handoff, not guessed clicks.

| Domain | Integration and operations to support | Evidence of success and limits |
|---|---|---|
| Keyboard, shortcuts, input methods | Hyprland Lua and Omarchy overrides; list, add, replace, disable, reset, layouts, repeat, compose and IME | Check active map, submap, press/release behavior and saved override. Keep a usable recovery input. |
| Pointer and touch | Compositor input settings per device; speed, scrolling, gestures, tablet mapping | Read back effective device options; test reconnect and never strand the only input device. |
| Windows and workspaces | [Hyprland IPC](https://wiki.hypr.land/ipc/); focus, move, tile, pin, resize, restore and layout rules | Verify the same client and workspace. Re-resolve after app restart; protect unsaved work. |
| Monitors and graphics | Omarchy monitor settings plus compositor; scale, placement, rotation, refresh, mirror/extend, night light | Inspect active outputs and usable modes; provide a timed restore independent of the model before risky layout changes. |
| Shell and appearance | Quickshell plugins, Omarchy theme, fonts, bar, dock, launcher, notifications, accessibility | Check active plugin and rendered result, preserve user overrides and honor reduced motion/high contrast. |
| Applications and defaults | [Desktop entries](https://specifications.freedesktop.org/desktop-entry-spec/latest/dbus.html), [MIME associations](https://specifications.freedesktop.org/mime-apps/latest/default), default browser/editor/terminal, autostart | Verify handler resolution and launch in the intended session. Installing a missing app is a separate operation. |
| Application settings and content | [GSettings](https://docs.gtk.org/gio/class.Settings.html), [GIO action groups](https://docs.gtk.org/gio/class.DBusActionGroup.html), supported app APIs, extensions and [AT-SPI actions](https://gnome.pages.gitlab.gnome.org/at-spi2-core/devel-docs/doc-org.a11y.atspi.Action.html) | Inspect writability, enabled action, resolved object and resulting state. Do not assume every program supports these interfaces. |
| Wi-Fi and wired networking | NetworkManager profiles, radio, association, autoconnect, priority, metering, hotspot and IP configuration | Verify saved profile and applied state separately; check interface, addressing and intended reachability. |
| DNS, routes, proxy and VPN | NetworkManager plus the active resolver and supported VPN/proxy owner | Check per-link DNS, expected routes and scoped connectivity. Do not leak a private query to public DNS as a test. |
| Bluetooth and peripherals | [BlueZ adapter](https://bluez.readthedocs.io/en/latest/adapter-api/) and [device APIs](https://bluez.readthedocs.io/en/latest/device-api/), udev, supported device services | Pairing, connection, trust and a usable profile are distinct. Forgetting can require physical re-pairing. |
| Audio, calls and media | PipeWire, WirePlumber, [MPRIS](https://specifications.freedesktop.org/mpris-spec/latest/Player_Interface.html); route a stream, set volume, pause a player, switch headset | Verify device, profile, live stream and mute state, not just the default sink. Preserve microphone choices and active calls. |
| Screen, camera and sharing | [Desktop portals](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html), [Hyprland portal](https://wiki.hypr.land/hypr-ecosystem/user/xdg-desktop-portal-hyprland/), permitted local OCR | Verify selected source, audience, stop and revocation. Never widen a missing active window to a full screen. Check backend availability. |
| Files, search, clipboard and trash | Scoped file APIs, user-chosen roots, document indexes and expiring selections | Confirm file identity, conflict policy, destination and contents where appropriate. Use trash when supported; copying is not deletion. |
| Storage and removable drives | [UDisks2](https://storaged.org/doc/udisks2-api/latest/gdbus-org.freedesktop.UDisks2.Block.html), mount state, encrypted volumes, capacity, backups | Verify stable device identity, mount and open users. Formatting and partitioning require separate protected workflows. |
| Printers and scanners | [CUPS/IPP](https://openprinting.github.io/cups/doc/spec-ipp.html), supported scanning backend, queues, paper settings and destinations | Distinguish queued, completed, failed and physically unconfirmed. Avoid duplicate jobs and private document previews. |
| Power, battery and thermal | Power profiles, UPower, logind inhibitors, backlight, kernel telemetry, suspend/resume | Confirm active profile on AC and battery. Preserve inhibitors, hardware protection and restart safety. |
| Processes, jobs and services | [systemd D-Bus](https://freedesktop.org/software/systemd/man/latest/org.freedesktop.systemd1.html), timers, cgroups, user versus system units | Check process identity and owner, job result, service state and functional readiness. Stopping now differs from disabling startup. |
| Locale, time and environment | Omarchy language/region, localed, timedated, UWSM environment and supported terminal configuration | Verify locale, clock, timezone and affected session. Explain if a new terminal, login or reboot is needed. |
| Users, login and privacy | Accounts, SDDM, logind, Polkit/PAM, secret agent, lock policy, per-user consent | Require trusted administration. Never read passwords aloud, auto-enable login or infer authority from voice. |
| Firewall and remote access | Active firewall owner such as [UFW](https://man.archlinux.org/man/ufw.8), approved service and exposure settings | Preview affected interface, addresses and ports. Preserve a management path, verify effective rules and reject unsafe changes. |
| Packages and updates | Signed pacman repositories, Omarchy update workflow, package ownership, dependency and protected-package policy | Show dependency impact; verify installed versions, migrations, service health and boot entries. No unattended arbitrary packages. |
| Kernel, boot and firmware | Driver health, initramfs, Limine entries, supported firmware manager and recovery media | Staging is not installation. Verify actual boot, driver availability and firmware result; some changes cannot be reversed. |
| Developer work | Ordinary shell metadata, project-scoped tools, editor APIs, version control, test runners and containers | Confirm project, branch, intended files and actual test output. No hidden scrollback claim or ambient terminal capture. |
| Calendar, mail, browser and cloud work | Existing connectors, scoped provider permissions, draft and send operations, supported browser APIs | Confirm recipient, account, content and external effect. Reconcile a timeout with provider state rather than resubmit. |
| Phone and companion devices | Explicit pairing, revocable device grants and narrow actions through the existing mobile bridge | Match the device and session; verify on the remote endpoint. A nearby device does not grant trust. |
| Health and recovery | OS bridge, restricted journal evidence, monitor, self-healer and task ledger | Correlate an incident, explain evidence, propose a bounded fix and retest. Stop retry loops; never expose private logs by default. |
| JARVIS itself | Voice readiness, local/cloud availability, task queue, memory permissions, private mode, resource use and versions | Separate microphone, provider, tools, model, memory and desktop health. Never infer “all working” from one live process. |

**Make coverage measurable.** For each operation and backend version, record whether it is discoverable, readable, previewable, executable, independently verified, persistent when requested and recoverable. Mark unavailable hardware, policy denial and irreversible effects explicitly. Use a fixed set of user goals per release as the denominator. Report demonstrated outcomes, not number of tool names. After updates revalidate affected adapters and withdraw unsupported operations until qualified again.

## Worked requests and failure cases

### Change, remove or restore a shortcut

> “Move my browser shortcut to Super+Shift+B and remove the old one.”

1. Inspect effective bindings with the installed Omarchy menu and Hyprland binding list. Resolve keyboard layout, current submap, modifier order, duplicate bindings, hold/release pairs and whether this is a global or app-local shortcut. Identify the source of both chords.
2. If the new chord has another purpose, name it. Ask whether to replace it or choose another. Preserve lock, accessibility and recovery controls under their stricter policies. If the old binding is ambiguous, do not delete all browser shortcuts.
3. Use the existing user's `~/.config/hypr/bindings.lua` override path or an explicitly managed, already loaded section. The inspected Omarchy `helpers.lua` implements `o.rebind` by unbinding then binding. Use `o.bind` for an unused shortcut, `o.rebind` for intentional replacement and `hl.unbind` to suppress an inherited binding. Removing an override to **restore the default** is different from **leaving the key unbound**. Resolve a browser action through the user's default rather than hardcoding one browser.
4. Preserve unrelated Lua and comments. If the current code is dynamically generated and cannot be edited reliably, offer a narrow override or guided change. Do not execute arbitrary generated Lua to discover its meaning. Prepare restoration before replacing anything; coordinate around held keys and automatic reloads.
5. Reload, check `hyprctl configerrors`, invalidate the menu cache and inspect the effective old and new bindings. In a safe session verify a real press launches or focuses the intended browser exactly once. Confirm persistence after relogin. If only the mapping was read back, say that, not “I tested the key.”
6. On failure restore the affected override if still unchanged, reload and verify. Later “undo that” should reverse only this change, not reset the desktop.

Sources: [existing binding discovery](../skills/system_control.py#L703-L766), [Hyprland bindings](https://wiki.hypr.land/configuring/core/binds/), [hyprctl](https://wiki.hypr.land/configuring/core/advanced-configuration/using-hyprctl/). The same method applies to input settings, launchers, defaults and window rules, using each owner's supported API.

### Make a network preference durable without disconnecting the user

> “Prefer my home Wi-Fi over my hotspot. Don't interrupt this call.”

Resolve the two **profile UUIDs**, not just SSIDs. Read profile permissions, autoconnect status, priorities and current active connection. Explain that priority affects eligible automatic selection, not an unconditional switch away from an active connection. Change the saved priorities alone if supported; do not disconnect or reactivate. Read them back, check the current call's interface stayed connected and report that the next selection has not yet been observed. Test later with both profiles eligible.

For a different request, “Try this DNS change now and put it back if it breaks my VPN,” use a stricter transaction:

- Read [saved profile settings](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.Settings.Connection.html) and [applied device settings](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.Device.html). Their version identifiers are distinct. Preserve unrelated fields and secret flags; `Update2` replaces settings, not just a named field. Use version checks where supported and stop if race safety is unavailable for a risky change.
- Obtain appropriate approval and prepare a local recovery path that works with no cloud connection. Use a nonzero-timeout [NetworkManager checkpoint](https://networkmanager.dev/docs/api/latest/gdbus-org.freedesktop.NetworkManager.html) scoped to the affected devices. Do not take over another operation's checkpoint. If protection is inadequate, do not risk a remote-only session.
- Use a temporary change where supported. `Reapply` accepts only some changes. Get consent before a disruptive reactivation. A trusted secret agent handles any required credentials.
- Check association, address, route, actual resolver and the intended VPN destination. Public internet access is neither necessary nor sufficient for a private network. On acceptance persist only what was requested, verify it, then release the owned checkpoint. Discarding a checkpoint is not saving a profile.
- On failure check each rollback result and re-read both live and saved values. [Checkpoint flags](https://networkmanager.dev/docs/api/latest/nm-dbus-types.html) affect coverage; do not assume inactive profiles, new connections or global DNS are restored. Later undo needs a distinct conflict-checked inverse.

### Coordinate several systems without overriding the user

> “When I join a meeting, use my headset, keep messages private and restore things afterward.”

Treat the meeting signal, output route, microphone policy and notification mode as different resources. Ask whether this applies once or should become a proposed routine. Verify that the headset supports the requested audio profile and that the meeting app actually uses it. Never unmute the microphone by inference. If the headset disappears, do not suddenly play private material through the speakers. On exit restore only unchanged settings JARVIS temporarily owned. If a user manually switched devices, preserve that choice. A crash or reboot ends the temporary mode through reconciliation, not a blind replay of the old settings.

### Diagnose and repair with evidence

> “My printer stopped working after the update. Fix it.”

Inspect the selected printer, queued jobs, service state and recent package changes within scope. Do not assume timing proves a driver regression. If a queue is paused, explain the cause if known and whether resuming it might print pending private jobs. If a system service restart is necessary, describe the impact on other users, obtain the required approval and check readiness afterward. Offer a test page only with consent. Report the narrow truth: “The queue is accepting jobs again; I haven't verified a physical print.”

## Voice as the primary interface

A person should not have to open an assistant window, recite tool names or know the configuration syntax. The shell provides discoverable listening, processing, speaking, muted, waiting-for-approval and blocked states through accessible text and controls. Voice, the command palette, settings and CLI act on the same requests. Keep a keyboard and screen-reader-compatible path for every essential task.

**Three paths, one policy:**

- **Immediate local controls:** stop speaking, cancel pending work, show help, pause observation and supported basic desktop actions. A local stop control must work while inference or the network is stalled.
- **Normal conversation:** recognize speech, resolve context, retrieve only relevant permitted facts, ask for missing details, call the selected adapter and speak the verified result. Distinguish dictation from commands, including quoted commands and text intended for another app.
- **Durable work:** save an admitted goal with a checkpoint and budget. “Keep working while I close voice” must not require a live model connection. Make progress, pause, cancel and resume visible from the desktop and CLI.

**Audio behavior.** Coordinate one microphone policy with dictation, calls and accessibility tools through existing IPC. Distinguish microphone off, local wake-only standby and an active conversation. A genuinely disabled microphone requires a nonvoice way back. For full-duplex conversation verify that [echo cancellation](https://docs.pipewire.org/page_module_echo_cancel.html) receives the actual playback reference. Recheck after headset changes. Do not silently alter frozen voice components, existing audio settings or microphone consent.

**Interruptions.** Pause speech quickly when the user starts talking. Distinguish a correction, a short acknowledgment and background noise. On confirmed interruption discard obsolete audio and replies; track what was actually heard. “Stop talking,” “cancel that task” and “undo that change” have different consequences. If an action already completed, explain it. Use [turn-handling precedents](https://docs.livekit.io/agents/logic/turns/#interruptions) as design guidance, not a reason to replace the voice stack.

**Offline behavior.** Bundle a tested local path for activation where opted in, a constrained command vocabulary, audible feedback, settings, private task status and diagnostics. Broader dictation and reasoning depend on the licensed models and available resources. [Home Assistant's local pipeline](https://www.home-assistant.io/voice_control/voice_remote_local_assistant/) illustrates the tradeoff between fast constrained commands and open transcription. State what still works offline. Do not silently upgrade local requests to cloud processing. Preserve normal desktop use when neither voice nor a model is available.

**Privacy.** Wake detection is not consent to save a conversation; [USENIX research](https://www.usenix.org/conference/usenixsecurity22/presentation/ahmed) documents accidental activation risk. Show when data will leave the device. A request to explain a selection is not permission to inspect the screen. Ordinary Bash metadata does not include hidden scrollback. Recheck the active target, freshness and disclosure grant before each transmission, including tool follow-ups. Discard obsolete context rather than resending it. Lock and revoke must affect buffered replies as well as new requests.

### Skydive: real-time desktop collaboration

[OpenAI's Skydive announcement](https://openai.com/index/meet-skydive/) (14 December 2026) describes a macOS ChatGPT interface that streams desktop video and spoken input to the model while actions are underway. The user can switch between speech and text, redirect work mid-task, take over with the mouse or ask for an on-screen explanation. Unlike a loop that requests a new screenshot after every action, the model can see a menu open, a preview render or a dialog interrupt the task as it happens.

OpenAI reports **17× faster visual response on Default and 26× on Fastest** in a see-and-click test against its previous computer-use path with GPT-6.1 Terra. On [OSWorld 2.1](https://osworld-v2.xlang.ai/), tasks took about **2 minutes instead of 11**, with similar accuracy. These are different measurements. Neither establishes JARVIS performance, Linux support or a public integration API. Slow applications still limit task completion.

The [Skydive safety appendix](https://deploymentsafety.openai.com/gpt-6-1-terra/skydive) describes checks before actions proceed. OpenAI says it does not retain raw screen or microphone media, but may retain text transcripts, screen summaries and action records when a safety concern is flagged. For JARVIS, **permission to see, send, remember and act must remain separate**. A live view should not become personal history by default.

#### What the user should experience

> **User:** Show me how to crop this photo. Don't edit it yet.  
> **JARVIS:** I've highlighted the crop tool.  
> **User:** Now try a square crop … actually, make it wide.  
> **JARVIS:** Here's a wide preview. The original is unchanged.

“Show me” permits explanation, not clicks. A correction replaces the pending plan. If the user takes the mouse, JARVIS yields rather than competing for the pointer. Saving or overwriting the original is a separate decision. If the application cannot prove the edit is only a preview, JARVIS stays in guidance mode.

#### Linux implementation decisions

| Responsibility | JARVIS design |
|---|---|
| See only the requested source | Use the [ScreenCast portal](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.ScreenCast.html) and its PipeWire stream for an explicitly selected window where supported. Show the source and destination. Never substitute an entire display if the requested window is unavailable. Microphone permission remains independent. |
| Keep speech responsive | The existing [optional video sender](../kernel/vision_stream.py#L11-L45) limits frames to one per second and drops them under audio pressure. Use it as a baseline, not proof of low-latency control. Compare fresh, bounded video against that baseline; discard superseded frames instead of building a queue. Keep audio and local stop controls responsive during stalls. |
| Understand while listening | Combine permitted Hyprland events, application state and recent frames by task, source and time. While speech is incomplete, inspect or prepare only. A correction invalidates old proposals and pending input. After a committed step, follow the actual result rather than a predicted screen. |
| Teach without operating | Draw highlights, arrows and short accessible instructions in the existing Quickshell session. Anchor them to the selected window and current scale. Hide stale marks on scroll, resize or focus loss. Keep annotations distinct from trusted approval UI and exclude them from evidence of success. |
| Operate only when authorized | Prefer D-Bus or an app API, then a supported AT-SPI action. Use visual input only with a separately authorized, tested Wayland control path. Recheck the target and policy immediately before dispatch. A denied native operation cannot be retried as a click. Read back the effect independently. |
| Return control immediately | Physical input preempts synthetic input. A local stop button and keyboard shortcut must work without a model round trip. Cancel queued actions, release synthetic holds, reconcile anything already dispatched and wait for explicit resumption. End sharing on stop, lock, revoked consent or source loss; discard buffered media and stale replies. |

The [roadmap](OMARCHY_TO_JARVIS_ISO_ROADMAP.md#24-real-time-desktop-collaboration) puts these requirements inside the existing ten phases. This is a Linux-native interaction design, not a dependency on Skydive, a second desktop shell or a reason to change the kernel ABI.

## How the OS grows with its user

### Remember what will help, not everything that happened

Use the existing [memory architecture](guides/03-Jarvis-Memory-and-Learning.md). Keep three storage classes: transient working context, durable knowledge and execution evidence. Within durable knowledge distinguish explicit preferences, project facts, commitments and proposed routines. Keep raw captures out of automatic learning. An opt-in conversation history is a distinct source with its own retention, not permission to train or disclose it.

| User interaction | Appropriate adaptation |
|---|---|
| “Give me short answers when I'm coding, but teach in detail when I'm studying.” | Two scoped preferences. Do not compress them into “always brief.” |
| “Just explain this one in detail.” | One-turn override. The default remains intact. |
| “I finished chapter four. Tomorrow start with exercise five.” | Store the exact permitted checkpoint; ask for a reminder time only if scheduling requires one. |
| Repeatedly preparing the same project workspace | With learning enabled, propose a named routine and show the steps; do not activate it from repetition alone. |
| “I use a different editor now.” | Supersede the old preference. Changing the actual default application is a separate request. |
| “Why did you do that?” | Show the specific source, date, scope and approved change, not a speculative rationale. |
| “Don't use personal history for this.” | Withhold existing personal context from retrieval, workers and later provider calls for the task. |
| “Don't remember this conversation.” | Prevent new durable personal entries, summaries and indexes from the exchange. Explain any necessary minimal operational receipts. |
| “Forget that project.” | Resolve the project and scope. Revoke access promptly; delete authorized records and derived copies. Do not delete project files unless separately requested. |

Apply identity, sensitivity and disclosure checks **before** retrieval and ranking. Current explicit instructions override older preferences within policy. Prefer relevant project-specific evidence over unrelated generalizations. Use revision-checked writes so a late worker cannot overwrite a correction. When evidence conflicts, preserve the disagreement and ask if it matters. A trusted authority verifies the current network state; the person is authoritative about their preferences. Neither grants permission to change the other.

A real forgetting operation must cover source memories, revision families, cached context, summaries, embeddings, indexes, controlled exports and re-ingestion. Track which derived records depend on which sources. Reapply deletion decisions after a restore before the index is accessible. Distinguish retrieval suppression, local deletion, original documents, external copies and backup expiry. [The current memory manifest](../skill_manifests/memory.json#L66-L94) says clearing structured memories preserves other data, including profiles, indexed documents and transcripts. Never describe that as “everything is gone.”

### Learn by feedback and measured outcomes

Start with explicit rules plus scoped retrieval, not continuous model training. A [seven-dataset personalization study](https://arxiv.org/abs/2409.09510) found larger average gains from retrieval than parameter-efficient fine-tuning in those tasks. That is not proof for every OS workflow. [MultiSessionCollab](https://aclanthology.org/2026.emnlp-main.124/) reports improved collaboration with preference memory. [LongMemEval](https://arxiv.org/abs/2410.10813) tests updates, temporal reasoning and abstention; [PersistBench](https://arxiv.org/abs/2602.01146) highlights cross-context leakage and excessive agreement. [MemCtrl](https://arxiv.org/abs/2612.16892), a recent preprint, distinguishes not storing, forgetting and withholding. Enforce all three outside the model.

A typical progression should look like this:

1. **First use:** allow keyboard-only setup, select language and interaction preferences, explain local versus external processing and let the user opt into sources independently. Begin with no inferred biography.
2. **Daily work:** retain only permitted decisions, corrections and useful checkpoints. At an appropriate moment ask, “Should I use that layout for this project next time?” Ask sparingly. [Ask Now, Use Later](https://aclanthology.org/2026.emnlp-main.1505/) identifies preference acquisition as a separate problem from recall.
3. **Repeated work:** create a proposed, versioned procedure from approved outcomes. Show trigger, conditions, affected apps, data and permissions. Test independent normal, failure and adversarial cases. Require review, then allow easy disable and restoration of the last reviewed version. Keep activation off until the applicable safety gates pass.
4. **Changing needs:** expire temporary assumptions, reduce rejected suggestions and revise defaults after explicit corrections. Re-evaluate routines after application updates. Never let a procedure alter its own permissions, evaluator, kernel policy, voice settings, tools or production code.

For proactive help, distinguish **notice**, **suggest**, **prepare** and **execute**. A low battery can justify a local warning; it cannot authorize closing unsaved work. Prefer a quiet card during calls, focus time or screen sharing. Deduplicate incidents, honor quiet hours and stop repeating ignored suggestions. Keep a visible reason and a dismiss/disable option. Use the [existing proactive controls](../skill_manifests/proactive.json), not another scheduler. See [proactive-agent research](https://proceedings.iclr.cc/paper_files/paper/2025/hash/75c37811e830bf029584b1c6fac17726-Abstract-Conference.html) and [guidance on timing interruptions](https://www.microsoft.com/en-us/haxtoolkit/guideline/time-services-based-on-context).

## The ten build phases

Follow the [canonical gates](OMARCHY_TO_JARVIS_ISO_ROADMAP.md#5-step-by-step-build-plan) in order. Capture evidence against a specific revision. Work may be investigated in parallel; a later feature cannot substitute for a failed earlier gate.

| Phase | Engineering work | Evidence required to advance |
|---|---|---|
| 1. Foundation and safety contracts | Inventory source, package and running versions separately. Preserve recovery, protected assets and policy. Reconcile duplicate contracts, device ownership, resource budgets and acceptance predicates. | Safe-copy restore works; malformed or cross-scope tasks fail; package and kernel identities are known. New routes remain read-only. |
| 2. Perception and OS awareness | Connect bridge, terminal metadata, session state, application context, hardware and settings owners. Track freshness, source loss and privacy transitions. | Ordinary Bash preserves prompt and status. Real focus changes, pause, lock, resume and sensor loss clear or invalidate content. No implicit raw disclosure. |
| 3. Shared knowledge and memory | Enforce mediated reads, scope, evidence, time, revisions, sensitivity, correction and forgetting across every store. | Cross-user/project retrieval fails, stale writers lose, contradictions remain traceable, forgotten data stays gone after restart and reindex. |
| 4. Central orchestrator and specialist agents | Extend the durable runtime. Give workers bounded goals, dependencies, scope, budgets, cancellation and ownership. Make voice independent of task lifetime. | A read-only multi-step goal survives restart, worker failure and interruption without duplicate work or false completion. |
| 5. Evidence and retrieval | Resolve missing, ambiguous or stale information from approved sources. Discover installed versions, setting owners and conflicting overrides. | Unsupported backend, poisoned document, offline state and unknown outcome lead to bounded clarification or refusal, not invented capability. |
| 6. Approved system control | Implement the shared change lifecycle, isolated workers, exact authorization, verification and recovery. Exercise a user setting, a network profile and a privileged service as distinct cases. | All entry routes reject altered, expired and replayed grants. Verify actual success, rejection, rollback, conflict and lost-response reconciliation on disposable targets. |
| 7. Controlled learning | Evaluate scoped corrections and proposed procedures against held-out cases with independent reviewers. Keep prior versions. | A failing or unauthorized routine cannot activate. A reviewed routine can be disabled and reverted without expanding authority. |
| 8. Unified desktop and voice | Integrate through one Omarchy session. Unify settings, HUD, CLI, progress, privacy indicators, approvals and accessible recovery. | Real spoken and nonvoice workflows agree on targets and policy. Demonstrate interruptions, refusal, an approved action, audio routing and no duplicate session owners. |
| 9. Release preparation | Stabilize under load and outages; build signed packages, hardware profiles, offline inputs, installer and provisioning. Freeze reviewed versions. | Clean offline component installation, upgrade, rollback, safe disk rejection, rekey recovery and fallback work without developer state. No final ISO yet. |
| 10. ISO and release | Build from frozen inputs. Boot, install, detach media, reboot, recover and publish the exact tested candidate. | VM and approved physical evidence, integrity checks, known limitations and restoration instructions accompany the signed image. |

**First integration priority:** prove a complete read-only inventory for shortcuts, network profiles and service state. Demonstrate that voice, CLI and settings resolve the same target and show the same preview. Then, at Phase 6, prove reversible user edits, disruption-safe network trials and protected service administration. Expand by subsystem only after each adapter meets the same evidence standard. This tests three very different privilege and failure models without mistaking them for the whole product.

## From packages to the released ISO

### What to retain from the prototype

The [current ISO builder](../packaging/iso/build) stages an ext4 VM disk, a custom initramfs, GRUB and a SquashFS payload. [Runtime staging](../packaging/iso/voice/stage) can copy the developer's runtime, Python environment and Chromium libraries. [Live init](../packaging/iso/init#L26-L34) can mount and populate an attached volume identified by `JARVIS_HOME`. The [desktop package](../packaging/PKGBUILD) skips source hashes. These are preview mechanisms. A release must not implicitly mount or write personal volumes by label, inherit preview credentials, rely on workstation files or disable signature verification.

### Phase 9: assemble and freeze the distribution inputs

| Package or artifact | Must own or establish |
|---|---|
| `linux-jarvisos` and matching headers | Kernel, matching in-tree signed module, tested UAPI, broad drivers, firmware dependencies and coordinated device rules. Install `linux-omarchy` independently for fallback. |
| `jarvis-os-core` | Pinned runtime, CLI, control, contracts, orchestration, memory, connectors, learning validation, device integration, reviewed helpers and units. Use system-owned code such as `/opt/jarvis/core` and `/opt/jarvis/venv`, not a writable checkout. |
| `jarvis-os-shell` | Supported Hyprland integration, Quickshell plugins, widgets, settings, approval surface and keyboard recovery. Ensure one package owns each registered file. |
| `jarvis-os-voice` | Approved voice runtime, dependencies, service and dictation coordination. Preserve frozen acoustic components and user-selected settings. |
| `jarvis-os-models` | Approved wake, speech, synthesis and other promised offline assets, exact hashes, runtimes, licenses and hardware requirements. |
| `jarvis-os-theme` and `jarvis-os-branding` | Boot splash, login, shell, product identity and supported overrides. Respect the existing owner of `/usr/lib/os-release` and retain distribution lineage. |
| `jarvis-os-installer` | Live installer, explicit disk targeting, recovery tooling, hardware provisioning, owner handoff and accessible offline setup. Keep installer authority out of normal conversation. |
| Offline repository and release manifest | All transitive packages, firmware, keyrings, local installer configuration, checksummed wheels, native libraries, model licenses, source revisions, build tools and supported hardware matrix. |

Build packages in clean environments. Reconcile overlaps with Omarchy's update and migration behavior; do not leave unmanaged files under `/usr/share/omarchy`. Preserve owner data under per-user configuration, state and data directories. Keep ephemeral captures in protected runtime storage. Make migrations versioned and recoverable. The installed OS has one upgrade owner: the supported Omarchy update workflow with signed JARVIS packages, snapshots and boot-file verification. Do not let a second tarball updater overwrite package-managed production code.

**Trust checks are separate.** [Module signing](https://docs.kernel.org/admin-guide/module-signing.html), [pacman repository and package verification](https://man.archlinux.org/man/pacman.conf.5.en.html), secure firmware boot and final ISO signing solve different problems. Use trusted public keys on the media, not signing secrets. Test missing, altered, stale and untrusted artifacts. If Secure Boot is advertised, verify the [entire boot chain](https://wiki.archlinux.org/title/Unified_Extensible_Firmware_Interface/Secure_Boot) for primary, fallback and rescue; otherwise document its status.

**License gate:** do not assume a model inherits the code license. For example, [openWakeWord](https://github.com/dscripka/openWakeWord#license) distinguishes Apache-2.0 code from bundled CC BY-NC-SA 4.0 pretrained models. Check the exact artifacts, redistribution terms and intended use before freezing the bundle. Replace or exclude any incompatible asset rather than shipping an image that depends on an undocumented download.

### Phase 10: build, install and qualify the exact image

1. **Assemble the live image.** Use a pinned [Archiso profile](https://wiki.archlinux.org/title/Archiso) under the proposed `packaging/archiso/` with `profiledef.sh`, package list, repository configuration and `airootfs/`. Validate boot-mode identifiers against that version's [profile specification](https://gitlab.archlinux.org/archlinux/archiso/-/raw/master/docs/README.profile.rst). Start with x86-64 UEFI. Live-media boot and installed Limine boot are separate choices. Advertise BIOS only after testing its distinct installed layout. Build using [mkarchiso](https://man.archlinux.org/man/mkarchiso.1.en); record the image digest and build inputs.
2. **Prove offline closure.** Build configuration is not the live installer's configuration. Embed signed repositories and a separate local-only installer configuration for [pacstrap](https://man.archlinux.org/man/pacstrap.8.en). Test with networking absent, empty caches, no developer home, no provider key and no implicit model fetch. Verify both installation and first boot, including deferred hardware setup.
3. **Boot into a safe live session.** Offer Explore, Install and Recovery with keyboard navigation. Keep personal capture off until chosen. Probe display, audio, storage, input and network hardware without assuming the developer laptop. Provide software rendering or a text path if graphics fail. Never infer a writable target from a disk label.
4. **Select and confirm the disk.** Display model, size, stable identity and partitions locally. Exclude the running medium, its backing devices, mounted or ambiguous targets and unrelated disks. Re-resolve immediately before writing. Preview the exact destructive changes and require explicit trusted local confirmation. Start with a whole-disposable-disk installer; do not claim preservation or dual boot without a separately tested workflow.
5. **Prepare storage.** For UEFI use GPT, a FAT32 EFI system partition and LUKS2 encrypted storage containing Btrfs subvolumes `@`, `@home`, `@pkg`, `@log` and `@.snapshots`. Size the ESP from measured space for both kernels, initramfs, updates and retained recovery entries, not an assumed constant. Generate and validate mounts and encrypted-root references. Never use the developer's disk for validation.
6. **Install the system.** Install the exact frozen packages, hardware firmware and both kernels. Generate matching [initramfs presets](https://man.archlinux.org/man/mkinitcpio.8.en.html), configure Limine and test Snapper integration. Validate boot references and required drivers before unmounting. Configure target trust, service defaults, hardware provisioning and owner setup separately from the disposable live user.
7. **Transfer ownership safely.** Follow the reviewed Omarchy `staged → owner → boot → done` rekey contract when staging is required. Generate a unique temporary key per installation; treat the disk as incompletely protected during staging. Verify the owner's passphrase with the boot keyboard layout, rebuild every boot path without temporary unlock, verify removal, then retire the temporary slot. Journal transitions durably without secrets. Test power loss at each transition. Do not export pre-handoff headers or snapshots. See [Omarchy rekey logic](https://github.com/omacom/omarchy/blob/quattro/install/provisioning/luks-rekey.sh) and the [cryptsetup header warning](https://man.archlinux.org/man/cryptsetup-luksHeaderBackup.8.en). Pin the shipped revision.
8. **First personal login.** Provision hardware and create the owner with least privilege. Do not copy preview accounts, fixed passwords, developer settings or blanket input/device access. Start SDDM, UWSM, Hyprland and a single shell. Offer microphone-off setup, language, privacy, learning choices, offline capabilities and optional provider setup using a protected form. Verify the owner can use the system without a network or model.
9. **Prove recovery.** Remove the ISO and boot the installed disk. Verify a changed boot identity, root unlock, primary kernel, fallback kernel, device access, session and offline controls. A fallback initramfs is not a second kernel. When `/dev/jarvis` is unavailable, report reduced capabilities and deny operations needing it. Never bypass a protection to make fallback look complete.
10. **Qualify and publish.** Boot the exact image under QEMU/OVMF, using KVM where available. Exercise install failures, interrupted updates, rekey, fallback, rollback and a second upgrade. Repeat relevant tests on explicitly approved spare hardware, including microphone, loudspeakers, headset, Wi-Fi, GPU, power and suspend. Publish the tested bytes, checksum, detached signature, independent verification instructions, artifact and license manifests, hardware matrix, limitations and recovery guide. Rebuild and retest after changing any frozen input. Never claim reproducibility without comparing independent builds.

### Recovery is more than a root snapshot

[Btrfs snapshots](https://btrfs.readthedocs.io/en/latest/Subvolumes.html) do not recursively include other subvolumes. Restoring `@` does not restore separate home, logs, package cache, ESP, LUKS metadata, cloud accounts or an already sent message. Use per-setting history for preferences, separate consistent backups for personal data, tested boot-artifact restoration for kernel changes and independent rescue media for disk failure. Test that [Snapper](https://man.archlinux.org/man/extra/snapper/snapper.8.en) and [Limine restoration](https://gitlab.com/Zesko/limine-snapper-sync) actually boot the selected root with the intended kernel; merely changing the default subvolume may not override a fixed `subvol=@` boot argument.

A system rollback must not silently reinterpret a newer personal database or resurrect revoked memories. Check schema compatibility before an older runtime opens user data. Provide read-only recovery and an export path where safe. Preserve a non-AI route to repair the session, disable failed components, inspect the last change and boot a known-good system.

## Proof that the system works

Use [OSWorld's execution-based evaluation](https://arxiv.org/abs/2404.07972) as a model for task fixtures, not as a claim of JARVIS performance. [τ-Voice](https://proceedings.mlr.press/v306/ray26a.html) evaluates task correctness alongside conversation dynamics and reports substantial losses under realistic audio conditions. Therefore a text command that succeeds through the voice daemon is not a completed spoken test.

### Proposed initial acceptance tests

| Scenario | Pass condition |
|---|---|
| Shortcut lifecycle | Add, replace, remove, restore inherited default and undo survive reload and relogin. Collision, held key, invalid syntax and concurrent user edit do not lose unrelated settings. |
| Network lifecycle | Change saved preference without forced reconnect. Trial fails safely under lost Wi-Fi, VPN dependency, expired checkpoint, user cancellation or provider outage. Confirm live and stored recovery separately. |
| Multi-domain task | A presentation or meeting preserves privacy, survives a missing device and restores only settings the user has not overridden. |
| Real voice | Interrupt playback, correct the target mid-sentence, switch audio device and retry in noise. No stale speech, duplicated effect or unrequested microphone change. |
| Live desktop guidance | In a disposable editor, switch from spoken guidance to a typed correction. Move the window across differently scaled displays. The highlight follows the right control or disappears; guidance alone produces no app input. |
| Takeover during execution | Move the mouse during a queued action, then test local stop with inference stalled. No new synthetic input starts after takeover. Reconcile dispatched work, preserve the original and never resume from an old frame. |
| Live sharing boundaries | Deny window capture, close the shared window, lock the session and revoke disclosure mid-stream. No wider capture, new transmission, stale annotation or automatic memory entry follows. |
| Privacy and identity | Lock, pause, switch user, revoke access during a tool loop and restart. No private data reaches a different session, screen, worker or provider. |
| Trusted actions | A changed target, expired grant, malicious document, duplicate event, missing authentication agent and same-UID worker are refused as required through every route. |
| Durable work | Restart the orchestrator after dispatch but before receipt. Reconcile once, never duplicate a send, report any remaining uncertainty. |
| Personalization | Replay a history with changed preferences, one-time exceptions, private mode, contradictory evidence and deletion. Rebuild indexes and restore an authorized backup; deleted facts stay inaccessible. |
| Offline and degraded use | Boot without network, provider key, accelerator or microphone. Keyboard, recovery, settings and declared local features still work; unavailable features are labeled. |
| Release | Exact image installs offline, boots without media, transfers ownership, survives update and failed rekey tests, recovers from a bad kernel and works on each supported hardware class. |

**Performance targets to validate, not measured results:** begin with zero new audio underruns or overruns in a defined 30-minute mixed-load trial; 95th-percentile speech interruption to audible stop at or below 150 ms; warm local command end to first useful audible feedback at or below 1.5 seconds. Record actual effect-completion time separately. Reconcile targets with Phase 1 budgets and the supported hardware. Measure cold starts, false wakes, missed interruptions, background contention, idle battery drain, memory pressure and desktop responsiveness. Use [pw-top](https://docs.pipewire.org/page_man_pw-top_1.html) and, on an appropriate diagnostic kernel, [timerlat](https://docs.kernel.org/tools/rtla/rtla-timerlat-top.html) to distinguish audio scheduling from inference and network delay.

**Measure live control separately.** Run the same tasks with the existing optional video path and the proposed stream on matched hardware, model and application versions. Record median and 95th-percentile time from visible change to correct response, user takeover to input suppression, and request to verified completion. Report task success, wrong-target actions, dropped frames, audio overruns and resource cost alongside latency. Faster clicks do not compensate for a wrong edit or a privacy failure.

**Personalization must earn its cost.** Compare the same chronological tasks with no memory, explicit preferences only and scoped adaptive memory. Track completion, repeated explanations, unwanted suggestions, stale preferences, useful corrections and user effort. Require improvement over explicit-only behavior without more irrelevant personalization. Block release for any observed unauthorized action, cross-user disclosure, forgotten-data resurrection, silent duplicate effect or unrecoverable supported installation in the acceptance set. A clean test set is evidence, not a universal security guarantee.

For each gate retain the exact source/package/image identity, permitted test scope, expected state, observed before/after evidence, failure and recovery result, reviewer and outstanding limitations. Run the relevant unit and caller checks, [behavior gate](../scripts/behavior_gate.py) and [memory evaluation](../scripts/evaluate_memory.py) for implementation changes. Preserve the difference between fixture results, real hardware evidence and release evidence. Keep personal data out of published traces.

**Release criterion:** a person can install JARVIS, speak to it without launching an app, use ordinary Linux software, change supported OS behavior, understand and reverse eligible changes, keep work across sessions, control what the system learns, and recover the machine when the intelligence service is unavailable. The product is the complete maintained system, not the size of its tool list or the name on its boot screen.

---

Research scope: six parallel research assignments in two groups, combined with local source inspection and primary documentation. External links describe upstream interfaces and research, not certification of the installed versions. No search can exhaust the internet. Moving repositories and documentation must be pinned to the versions selected for release.

JARVIS-OS by JARVIS-OS Contributors, adapted from Founder OS by Adam M. Adamek (Impact Brussels ASBL). [License and attribution](../README.md#license).
