#!/bin/bash
set -eu
cd "$(dirname "$0")"
exec python3 -IB render.py system.png "What’s slowing down my laptop?" <<'JSON'
[
  ["chart", "CPU load", {"labels":["10:00","10:05","10:10","10:15","10:20","10:25"],
    "values":[21,38,29,57,84,68],"unit":"%"}],
  ["view", "System snapshot", {"layout":{"type":"row","children":[
    {"type":"metric","label":"Memory","value":"7.4 GB"},
    {"type":"metric","label":"CPU","value":"68%"},
    {"type":"metric","label":"Battery","value":"81%"}]}}],
  ["progress", "Video export", {"text":"72% complete   ·   About 4 minutes left","value":72,"maximum":100}],
  ["table", "Top processes", {"columns":["Process","CPU","Memory"],
    "rows":[["Encoder","46%","2.8 GB"],["Browser","12%","1.9 GB"],["Editor","6%","840 MB"],["Other","4%","1.9 GB"]]}]
]
JSON
