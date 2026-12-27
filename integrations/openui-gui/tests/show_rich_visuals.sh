#!/bin/bash
set -eu
cd "$(dirname "$0")"
exec python3 -IB render.py planning.png "Help me plan the design review." <<'JSON'
[
  ["choices", "Find a time", {"prompt":"Three slots work for everyone. Which one?",
    "items":[{"label":"Today at 3:30 PM","detail":"30 minutes  ·  Before stand-up"},
             {"label":"Tomorrow at 10:00 AM","detail":"45 minutes  ·  First meeting of the day"},
             {"label":"Tomorrow at 2:00 PM","detail":"30 minutes  ·  After lunch"}]}],
  ["list", "Before the call", {"items":[{"label":"Share the latest prototype","done":true},
    {"label":"Collect feedback from engineering"},{"label":"Check keyboard navigation"}]}],
  ["text", "Review goal", {"text":"Decide which navigation layout to ship and who will follow up on accessibility."}],
  ["form", "Add an agenda item", {"fields":[{"id":"topic","label":"Discussion topic",
    "placeholder":"What else should we cover?"}],"submit":"Add to agenda"}]
]
JSON
