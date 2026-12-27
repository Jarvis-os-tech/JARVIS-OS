## Task Complete: Python3 Consolidation in bin/cli ✓

The repeated python3 selection blocks in `bin/cli` have been consolidated into a single conditional using `XDG_DATA_HOME` and `JARVIS_LIVE`, with fallback priority:
1. `$XDG_DATA_HOME/$JARVIS_LIVE/jarvis-runtime/venv/bin/python`
2. `$SCRIPT_DIR/.venv/bin/python`
3. `python3`

**5 commands now use the consolidated `PYTHON` variable:**
- `pair`, `connect`, `platforms`, `history`, `memory`

**Verification**: All commands tested and working correctly. No remaining callers depend on the removed patterns.
