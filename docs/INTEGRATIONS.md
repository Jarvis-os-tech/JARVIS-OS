# JARVIS-OS Integrations

Snapshot date: `2026-12-27` (HEAD `7ba9deee`). Zero secret values, tokens, or API keys were read or printed for this document.

File presence is **not** live-verified authentication. `google_connection_status()` (`connectors/google_workspace.py:698-715`) checks only local file existence. It does not probe token validity, expiry, revocation, quotas, or last sync.

Related records: [SECURITY.md](SECURITY.md), [STATUS.md](STATUS.md), [KNOWN_ISSUES.md](KNOWN_ISSUES.md), and [DECISIONS.md](DECISIONS.md).

## 1. Connector and Provider Matrix

| Service | Code / Entrypoint | Auth State (2026-12-27) | Scopes / Access | Quota / 2026-12 Free-Tier Notes | `₹0` Cost Status | Setup / Gap Summary |
|---|---|---|---|---|---|---|
| Gmail | `connectors/google_workspace.py` | Local token file present (`0600`), not live-verified | `https://mail.google.com/` (over-scoped: full read/send/delete) | Subject to Google OAuth verification for restricted scope; Testing-mode tokens expire every 7 days | Yes (within quota) | Narrow to read/draft scopes if approved; add `threads.get` and incremental sync; gate `gmail_send_draft`. |
| Google Calendar | `connectors/google_workspace.py` | Local token file present (`0600`), not live-verified | `https://www.googleapis.com/auth/calendar` (full RW) | Standard Calendar API quotas (unverified live) | Yes (within quota) | Gate `calendar_delete_event` and `calendar_delete_calendar` before autonomous use. |
| Google Drive | `connectors/google_workspace.py`; `~/GoogleDrive/*` | Token file present; per-account `rclone.conf` (`0600`, 69–74 B), **unmounted** | `drive.readonly` (no write) | Standard Drive API quotas (unverified live) | Yes (within quota) | No active `rclone`/FUSE mount. Mount `~/GoogleDrive/{jarvisos,ppenchalagopi,sgjarvisos}@gmail.com` only if owner wants local sync. |
| Google Sheets | `connectors/google_workspace.py` | Uses `drive.readonly` (present in token); no dedicated `spreadsheets` scope | Read-only via `drive.readonly`; write scope absent | Standard Sheets API quotas (unverified live) | Yes (within quota) | Add dedicated `spreadsheets[.readonly]` scope during OAuth re-auth; write access needs design and approval. |
| Google Tasks | `connectors/google_workspace.py` | Local token file present (`0600`), not live-verified | `tasks` scope present | Standard Tasks API quotas (unverified live) | Yes (within quota) | Verify live token status and rate limits. |
| YouTube / Studio | None native (`composio.py:195` alias `'youtube'` only) | **Not configured**; no YouTube scope in `google_tokens.json` | None | Data API v3 default: `10,000` units/day (`videos/channels.list`=1, `search.list`=100, `captions.download`=200, `videos.insert`=1,600) | Yes (within quota) | Add native OAuth scope. CTR (`videoThumbnailImpressionsClickRate` / `video_thumbnail_impressions_ctr`) requires Reporting API bulk jobs (`channel_reach_basic_a1`/`_combined_a1`), not real-time Analytics `reports.query`. |
| vidIQ | None | **Not configured** | Read-only token or OAuth via MCP only | **No standalone public REST API.** Official MCP: `https://mcp.vidiq.com/mcp`. Free: `150` AI credits/mo (~`5` credits/lookup, ≈`30` lookups/mo). Boost ~`$19/mo` (`2,000` credits); MAX ~`$49/mo` (`6,000` credits) | Limited (`150` credits/mo) | Target MCP only; budget `≤150` credits/mo at `₹0`. Paid plans do not guarantee unrestricted API access. |
| GitHub | `connectors/github.py` (read-only); `gh` CLI | `gh` logged in as `Jarvis-os-tech` (OS keyring); `GITHUB_CLIENT_ID/SECRET` in `credentials.env` | `gh`: `gist, project, read:org, repo, workflow`. Connector is read-only | GitHub API limits unverified live | Yes | Keep private-repo push prohibited without explicit approval. |
| Composio | `connectors/composio.py` | `COMPOSIO_MCP_KEY` key name present in `credentials.env` (`0600`), not live-verified | Depends on Composio app connections | Plan/credits unverified live | Unknown | Fix `composio.py:28-36`, which mutates `os.environ` at import. |
| Gemini Live | `voice/daemon.py`, `voice/config.py:167` | **Live-connected** (`gemini-3.8-live`, `voice=Aoede`); `GOOGLE_API_KEY` overrides `GEMINI_API_KEY` | Streaming audio via `google.genai` | Free tier on `ai.google.dev` has dynamic RPM/TPM/RPD and concurrency caps. Free tier permits training on inputs/outputs. Paid Tier 1 requires prepay (typically `$5+`). | Risky (billing/privacy) | Check AI Studio live limits and free-vs-billed status. Diagnose turns 6 and 12 stalls (`8503 ms`, `7762 ms`). |
| Gemini API (text/decision) | `harness/model_routes.py:6-10`, `voice/decision_router.py` | Key names present (`.env`, `0600`), **not live-verified** for these IDs | `google.genai` `v1beta` (`aio.decisions.create`) | Same `ai.google.dev` free-tier terms and training caveat as above | Risky (billing/privacy) | Verify model IDs (`gemini-decision-1`, `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-3.6-flash`, `gemini-3.8-flash`, `gemini-4-argon`). |
| Groq | `harness/groq_tool_router.py`, `voice/os_speaker.py:178` | `GROQ_API_KEY` key name present (unquoted len `56`), **`groq` Python package missing** | Chat/tool calls (not wired in `model_routes.py`) | No CC required; org-level caps shared across keys (typical free chat ~`10` RPM / `100` RPD / `8k` TPM / `200k` TPD, model-dependent) | Yes (tight caps) | Cannot carry heavy always-on loops; expect `429` quickly. Install `groq` only if routing uses it. |
| NVIDIA NIM | `omarchy-healer` fallback chain | `NVIDIA_NIM_API_KEY_1` len `70`; **`_2..5` empty (`len=0` unquoted)** | OpenAI-compatible dev API | Fixed 1,000-credit pool phased out; dynamic caps (~`40` RPM typical). **Prototyping/dev/non-commercial only.** | Prototyping only | Remove empty `_2..5` entries causing healer fallthroughs. Stop multi-key rotation pending owner call. |
| Fish Audio | `voice/fish_speaker.py:68-278` | **Absent** (no `fish*` config, no `fish_audio_sdk`, not wired in `voice/daemon.py`) | `/v1/tts` and WS `/v1/tts/live` (`s2.1-pro`) | Plan/credits unverified | Unknown | Needs owner decision on whether to drop or wire as optional TTS. |
| OCI Always Free | None | **Not configured** | Separate cloud VPS option (Spec Sec 19) | Reduced Ampere ARM: `2` OCPUs / `12 GB` RAM, `200 GB` block storage; requires CC verification; regional capacity risk | Conditional (CC) | Gated on owner cloud-DB decision (`AT-13`). |
| Cloudflare Workers | None | **Not configured** | Edge webhook/cron option (Spec Sec 19) | `100k` req/day, `5` cron triggers, `10 ms` CPU cap (UTC) | Yes (strict limits) | Too small for Python or heavy parsing; useful only as thin relay. |
| GitHub Actions | None | `gh` has `workflow` scope; no cloud-node workflow | Scheduled jobs option (Spec Sec 19) | Public unmetered; private `2,000` min/mo; cron delays `10–60+` min | Yes (private capped) | Too jittery for `14:50` / `15:00` IST briefings. |
| AI-chat import/export | `memory/importers.py` | Local module only; **no sync UI** | Gemini/NVIDIA/assistant history | Manual export/import only (no scraping) | Yes | Spec Section 07 permits authorized API/export/manual import only. Do not automate scraping. |

## 2. Local Credential File Inventory (Names and Modes Only)

No secret values were read or printed. Unquoted key lengths come from the verifier check.

| Path | Mode / Size | Key Names Present | Notes |
|---|---|---|---|
| `/home/gopi/JARVIS-OS/.env` -> `/home/gopi/.config/jarvis-voice/.env` | `0600`, `593 B` | `GEMINI_API_KEY`, `GEMINI_API_KEY_1..3` (`len=53` unquoted), `GROQ_API_KEY` (`len=56`), `JARVIS_LIVE` (`len=1`), `NVIDIA_NIM_API_KEY_1` (`len=70`), `NVIDIA_NIM_API_KEY_2..5` (`len=0`, empty) | `voice` logs warn that both `GOOGLE_API_KEY` and `GEMINI_API_KEY` are set in its unit env. |
| `~/.config/jarvis/keys` | `0600`, `366 B` | `GEMINI_API_KEY`, `GEMINI_API_KEY_1..3`, `GROQ_API_KEY`, `JARVIS_LIVE` | Duplicate store; no OS keyring. |
| `connectors/.secrets/credentials.env` | `0600` (dir `0700`) | `COMPOSIO_MCP_KEY`, `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET`, `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Gitignored. |
| `connectors/.secrets/google_tokens.json` | `0600` | OAuth token structure; scopes `mail.google.com`, `calendar`, `drive.readonly`, `tasks` | Gitignored. Missing YouTube and Sheets scopes. |
| `~/.config/omarchy-google-drive/*/rclone.conf` | `0600`, `69–74 B` | Not inspected | Per-account configs; `~/.config/rclone/rclone.conf` absent. No active mounts. |
| `~/.config/jarvis/pairing_credentials.json` | **`0644` (world-readable)** | `auth_token` | Fix to `0600`. See [SECURITY.md](SECURITY.md). |

Absent in `~/.config/`: `gcloud`, `google-api*`, `fish*`, `groq*`, `openai*`, `anthropic*`, `nvidia*`, `mcp*`. No API/key/token env vars are exported in the interactive shell.

## 3. Key Risks and Policy Warnings

- **OAuth Testing-mode 7-day expiry:** Google Cloud projects left in Testing mode expire refresh tokens after 7 days. `google_tokens.json` records `refresh_token_expires_in=604799` from mtime `2026-12-07` (expired around `2026-12-14`), confirming the 7-day Testing window. The `https://mail.google.com/` scope is restricted and needs Google verification for Production.
- **Multi-key rotation ToS risk:** `.env` holds 4 Gemini keys (`GEMINI_API_KEY`, `_1..3`) and 5 NIM slots (`_1..5`). Code scans `_1..20` (`voice/recovery.py:16-24`, `kernel/agent.py:2358-2371`), while `connectors/api_anything.py:47-50`, `skills/skills.py:1807`, and `control/grounding.py:241` hardcode `_1/3/4/5`. Rotating separate free-tier keys can violate provider terms and trigger account suspension.
- **Free-tier training privacy warning:** On Gemini's free tier, Google may use inputs and outputs to improve its models. Sending private mail, transcripts, or screen audio on free tier creates a privacy exposure.
- **Google AI Pro credit nuance:** Public reports cite `$10/mo` Google Cloud/GDP credits claimable in AI Studio on Google AI Pro, but consumer Gemini Live app quota does **not** grant Live API quota. Claiming credits requires linking billing, which risks accidental overage if un-capped. Owner plan eligibility is unverified.
- **Missing YouTube and Sheets scopes:** Re-authorize Google OAuth only after owner approves exact minimal scopes (`gmail.readonly`, `gmail.compose` vs `mail.google.com`, `youtube.readonly`, `yt-analytics.readonly`, `spreadsheets.readonly`, etc.).
- **vidIQ MCP constraint:** Do not design around a REST API that does not exist. Use `https://mcp.vidiq.com/mcp` with strict credit tracking (`≤150/mo` free).

## 4. Not Verified Live

- Current quota counters, billing status, and Tier 1 vs free tier on `ai.google.dev`, Groq, and NVIDIA NIM.
- Google OAuth project verification status (Testing vs Production) and token expiry/revocation.
- Live model availability for `gemini-decision-1`, `gemini-3.5-flash-lite`, `gemini-3.1-flash-lite`, `gemini-3.6-flash`, `gemini-3.8-flash`, `gemini-4-argon`, and `gpt-5.6-luna`.
- Owner eligibility for Google AI Pro credits, vidIQ tier, and OCI Always Free capacity.
- Any Composio app connection or GitHub API call.

## 5. Integration Change Log

Append one entry here for every integration change (standing rule in `CLAUDE.md` and `AGENTS.md`).

### 2026-12-27 — Runtime snapshot decoupling & Quickshell panel reload
- **Exact files changed:** Created `~/.local/share/jarvis-runtime/releases/20261227-7ba9deee/` (`0700`, `release.json` commit `7ba9deee4dce`), atomically repointed `~/.local/share/jarvis-runtime/current`, reloaded `~/.config/omarchy/plugins/jarvis.widgets` via `scripts/install_widget_plugin.py --reload`, and set `~/.config/jarvis/pairing_credentials.json` to `0600`.
- **Connects to:** All 9 running `jarvis-*.service` user units (`%h/.local/share/jarvis-runtime/current`), `~/.local/bin/jarvis*` launchers, and Omarchy Quickshell `jarvis.widgets` plugin.
- **Verification:** Pass — `readlink -f ~/.local/share/jarvis-runtime/current` returned `.../releases/20261227-7ba9deee`, `jarvis-de --check` returned `{"ok":true,"engine":"jarvis-native-v1","visible":true,"release":"/home/gopi/.local/share/jarvis-runtime/releases/20261227-7ba9deee/widgets"}`, `stat -c '%a' ~/.config/jarvis/pairing_credentials.json` returned `600`, and all 9 restarted daemon PIDs (`164870`–`164920`) reported `cwd=.../releases/20261227-7ba9deee`. Note: `.venv` inside the snapshot still symlinks to `/home/gopi/JARVIS-OS/.venv`.
- **Backup / rollback:** Previous snapshots remain under `~/.local/share/jarvis-runtime/releases/` (`previous` → `20261213-091112-live-8e75601081`); repoint `current` and reload `jarvis.widgets` + user units to roll back.

### 2026-12-27 — `omarchy-healer` hardening & deduplication
- **Exact files changed:** Created `/etc/omarchy-healer/healer.env` (`0600 root:root`), locked `/opt/omarchy-healer/.env` (`0600 root:root`), stripped hardcoded `NVIDIA_*` keys from `/etc/systemd/system/omarchy-healer.service` and `/etc/systemd/user/omarchy-healer@.service`, changed both units to `0644 root:root` with `EnvironmentFile=`, and disabled/stopped `omarchy-healer@gopi.service`.
- **Connects to:** System watchdog (`multi-user.target` → `/opt/omarchy-healer/.venv/bin/omarchy-healer`) and user session (`graphical-session.target`).
- **Verification:** Pass — `stat` confirmed `700 root:root /etc/omarchy-healer`, `600 root:root /opt/omarchy-healer/.env`, `644 root:root` on both units, `0` hardcoded `nvapi-` lines in either unit, `omarchy-healer.service` `active`, and `omarchy-healer@gopi.service` `inactive`/`disabled`. Note: previously exposed `NVIDIA_NIM_API_KEY` still needs manual rotation in the NVIDIA dashboard.
- **Backup / rollback:** Timestamped root-only backups (`0600`) saved inside `/etc/omarchy-healer/*.bak.*`.

### 2026-12-27 — Policy, DAG, privileged-exec & env-redaction hardening (repo only, not yet deployed to snapshot)
- **Exact files changed:** `control/execution_policy.py`, `control/security.py`, `control/tools.py`, `control/dag_workflows.py`, `control/privileged.py`, `voice/config.py`, `control/config.py`, `tests/test_control/test_privileged_and_security.py`, `AGENTS.md`, `CLAUDE.md`.
- **Connects to:** Tool confirmation gate (`gmail_send_draft`, `calendar_delete_*`, `execute_domain_tool`), DAG execution/scheduler approval digests, lockscreen check (`omarchy-shell lock isLocked`), privileged `sudo -A`/`yay`/`setpriv` env sanitization, voice mute preservation, `allow_shell=False` default, and `GEMINI_API_KEY` vs `GOOGLE_API_KEY` loading.
- **Verification:** Pass — `202 passed in 1.81s` (isolated `HOME`/`XDG_*` pytest across `test_config`, `test_policy`, `test_privileged_and_security` incl. new regressions, `test_framework_bridge`, `test_ported_control_features`, `test_system_power_control`, `test_voice_control_boundary`, `test_reliability_release`, `test_microphone_mute_sync`). Not yet deployed to `releases/20261227-7ba9deee`.
- **Backup / rollback:** Standard `git diff` / `git checkout` on branch `JARVIS-OS` (`HEAD 7ba9deee`). Live runtime stays isolated on `releases/20261227-7ba9deee`.

### 2026-12-28 — `web_chat` multi-turn web AI control tool (repo only, not yet deployed to snapshot)
- **Exact files changed:** `control/web_chat.py` (new), `control/tools.py`, `control/skills.py`, `control/execution_policy.py`, `harness/tool_tiers.py`, `tests/test_control/test_web_chat.py` (new).
- **Connects to:** Wayland/Hyprland browser controls (`_tool_open_page`, `_tool_reveal_window`, `_tool_read_page_text`, `_tool_read_screen`, `_tool_type_text`), optional localhost-only CDP (`JARVIS_CDP_URL` via `websockets`), `control/security.py:redact_text()` secret-leak guard, `UnifiedSkills.live_declarations` (swapped `yt_brain_status` slot to stay at `<=50`; `yt_brain_status` remains in `CORE_TOOLS` and discoverable via `execute_domain_tool`), `SLOW_TOOLS`, and `0600` session store at `${XDG_STATE_HOME:-~/.local/state}/jarvis/web_chat_sessions.json`.
- **Verification:** Pass — `128 passed in 1.35s` (isolated `HOME`/`XDG_*` pytest across `test_web_chat.py`, `test_voice_tool_catalog.py`, `test_policy.py`, and `test_privileged_and_security.py`), `git diff --check` clean. Not yet deployed to live snapshot `releases/20261227-7ba9deee`, and not yet tested live against Chrome/Gemini/ChatGPT/Claude tabs.
- **Backup / rollback:** Standard `git diff` / `git checkout` on branch `JARVIS-OS`; remove `control/web_chat.py` and `tests/test_control/test_web_chat.py`. Live runtime remains isolated on `releases/20261227-7ba9deee`.

### 2026-12-28 — Deployed `20261228-webchat` snapshot to live JARVIS runtime
- **Exact files changed:** Created `~/.local/share/jarvis-runtime/releases/20261228-webchat/` (`0700`, cloned from `20261227-7ba9deee`) overlaying `control/web_chat.py`, `control/tools.py`, `control/skills.py`, `control/execution_policy.py`, `control/security.py`, `harness/tool_tiers.py`, and `connectors/google_workspace.py` (required by `control/skills.py`'s `APPROVAL_TOOLS` import); updated `release.json`, repointed `previous` → `20261227-7ba9deee` and `current` → `20261228-webchat`, and restarted all 9 active `jarvis-*.service` units.
- **Connects to:** `jarvis-voice.service` (`PID 227469`), `jarvis-monitor`, `jarvis-os-bridge`, `jarvis-awareness`, `jarvis-api-agent`, `jarvis-cli-agent`, `jarvis-followups`, `jarvis-statusd`, `jarvis-widgets`, and Hyprland Chrome windows via `web_chat`.
- **Verification:** Pass — pre-swap smoke test printed `SMOKE_OK live_count=50 web_chat_live=True`, all 9 restarted units are `active` with `cwd=.../releases/20261228-webchat`, `jarvis-voice` connected to `gemini-3.8-live` (`Aoede`) with PipeWire AEC `links_verified=True`, and live `web_chat(action='list')` returned `ok=True` listing Chrome window `address:0x55debe733120` on workspace `4`. Not yet live-tested for `send`/`ask` against a chat tab.
- **Backup / rollback:** Repoint `~/.local/share/jarvis-runtime/current` back to `~/.local/share/jarvis-runtime/previous` (`releases/20261227-7ba9deee`) and restart the 9 user units.

### 2026-12-28 — Deployed `20261228-webchat-v2` (composer auto-focus + natural voice routing)
- **Exact files changed:** `control/web_chat.py`, `voice/daemon.py` (`build_instruction`), `tests/test_control/test_web_chat.py`. Built `~/.local/share/jarvis-runtime/releases/20261228-webchat-v2/` (`0700`, cloned from `20261228-webchat`), repointed `previous` → `20261228-webchat` and `current` → `20261228-webchat-v2`, and restarted `jarvis-voice.service`.
- **Connects to:** `jarvis-voice.service` (`PID 235751`), Gemini Live system prompt (`WEB AI CHAT ROUTING`), and Hyprland browser composer focus (`_tool_click_text` placeholder hints + `[role="textbox"]` in CDP selector).
- **Verification:** Pass — `129 passed in 1.26s` (isolated pytest), pre-swap smoke test `SMOKE_OK routing=True live_count=50`, `jarvis-voice.service` `active` with `cwd=.../releases/20261228-webchat-v2`, connected to `gemini-3.8-live` (`Aoede`) with PipeWire AEC `links_verified=True`. Earlier live turn 3 on `20261228-webchat` completed `web_chat` (OCR fallback, `1075` chars captured in `web_chat_sessions.json`). `send`/`ask` composer focus not yet exercised live against an active chat tab.
- **Backup / rollback:** Repoint `current` to `previous` (`releases/20261228-webchat`) and restart `jarvis-voice.service`.

### 2026-12-28 — Deployed `20261228-webchat-v3` (platform-agnostic active-tab default)
- **Exact files changed:** `control/web_chat.py`, `control/tools.py` (`WEB_CHAT_SCHEMA`), `voice/daemon.py` (`WEB CHAT ROUTING`). Built `~/.local/share/jarvis-runtime/releases/20261228-webchat-v3/` (`0700`, cloned from `20261228-webchat-v2`), repointed `previous` → `20261228-webchat-v2` and `current` → `20261228-webchat-v3`, and restarted `jarvis-voice.service`.
- **Connects to:** `jarvis-voice.service` (`PID 241258`), Gemini Live prompt (`PLATFORM-AGNOSTIC` routing), and any open browser window (`platform="active"` default) using the simple loop: find input bar → type & Enter → wait → select all & read reply.
- **Verification:** Pass — `129 passed in 2.57s` (isolated pytest), pre-swap smoke test `SMOKE_OK platform_agnostic=True live_count=50`, `jarvis-voice.service` `active` with `cwd=.../releases/20261228-webchat-v3` and connecting to `gemini-3.8-live` (`Aoede`). End-to-end live `ask` test against an open browser chat not yet run by this session.
- **Backup / rollback:** Repoint `current` to `previous` (`releases/20261228-webchat-v2`) and restart `jarvis-voice.service`.

### 2026-12-28 — P1 execution safety deployed and pushed (`0cd7b96a29`)
- **Runtime files:** `connectors/{api_service,google_workspace}.py`, `control/{__main__,dag_workflows,execution_policy,privileged,security,skills,tools}.py`, `kernel/ipc.py`, `voice/daemon.py`, `harness/release_manager.py`. `current` → `releases/20261228-p1-0cd7b96a29`; `release.json` records the inherited local web-chat overlay separately from the GitHub revision.
- **Connects to:** The voice control socket, Google approval receipts, workflow journal and user services. Restart workers before the `jarvis-session` check. No voice configuration changes.
- **Verification:** Initial session-check race triggered automatic rollback. After the ordering fix, 476 focused checks on the clean export and 273 on the combined runtime passed. Both passed 311 behavior checks and four memory checks. Health verified nine worker processes, both oneshots, API and voice socket ownership, mute preservation and the visible native panel. The deployed battery → uptime workflow matched sysfs, rejected replay and stale approvals. Local evidence: `verify/p1-0cd7b96a29/`. `git ls-remote` confirmed the pushed `JARVIS-OS` branch.
- **Rollback:** `previous` → `releases/20261228-webchat-v3`; use `scripts/release.py rollback` from the P1 checkout when idle.
