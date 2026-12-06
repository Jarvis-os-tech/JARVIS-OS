# Jarvis proactive follow-ups

This is a local background worker for one-off commitments. It does not use the microphone, the voice session, or a model to check reminders. The assistant tool `jarvis_follow_up` and the terminal command share the same SQLite state with the existing global Jarvis pause/stop settings.

## Try it in an isolated directory

From the repository root, in one terminal:

```bash
demo="$(mktemp -d)"
echo "$demo"
python3 -m kernel.proactive.followup_cli --root "$demo" add "Study terminal commands" \
  --due "$(date -Iseconds)" --checkpoint "pipes and redirects"
python3 -m kernel.proactive.followup_cli --root "$demo" tick
python3 -m kernel.proactive.followup_cli --root "$demo" inbox
python3 -m kernel.proactive.followup_cli --root "$demo" tick
```

The first tick publishes one follow-up. The second returns an empty list. Ask Jarvis to check the inbox, or use the CLI. Use `checkpoint ID "new next step"`, `snooze ID --due DATE_WITH_OFFSET`, `ack ID`, `complete ID`, or `cancel ID`. `history` shows the retained state of follow-ups, including cancelled and expired entries. Without an exact checkpoint, Jarvis asks where you stopped instead of guessing.

## Background operation

Run `python3 -m kernel.proactive.followup_cli serve` independently of voice. It checks every 15 seconds by default. Configure optional quiet hours with `--quiet-hours 22:00-07:00 --timezone Asia/Kolkata`, or set `JARVIS_FOLLOWUP_QUIET_HOURS` and `JARVIS_FOLLOWUP_TIMEZONE` for the service. A follow-up can be delivered for two hours after its due time by default; set `--grace-minutes` on creation to adjust the window.

The example `systemd/jarvis-followups.service` targets the repository's standard installed runtime. It is not installed or enabled by this change. Its desktop alerts are generic and optional; alerts require `notify-send` and a desktop notification daemon. The SQLite inbox is authoritative: the transition that makes an item visible happens once and survives a process restart; a desktop notice can be lost if the worker stops after the inbox commit, and will not be replayed. Nothing runs while the computer is off. Custom runtime locations can run the foreground command or adapt the unit. If the voice service sets `JARVIS_MEMORY_PATH` only in its private environment, set the same value for the follow-up worker or specify the shared proactive state path with `--root`.

Existing calendar and task observation are unchanged; richer connector checks, the full Omarchy inbox UI, and OS packaging are later integration work.
