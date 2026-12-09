"""Sync configured memory to Obsidian without opening a voice connection."""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from config import load_config
from memory.bridge import MemoryBridge

memory = MemoryBridge(load_config().memory)
try:
    print(json.dumps(memory.sync_obsidian(), indent=2))
finally:
    memory.close()
