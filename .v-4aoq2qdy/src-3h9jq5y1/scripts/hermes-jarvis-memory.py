#!/usr/bin/env python3
"""Use the existing scoped Jarvis memory MCP server from Hermes."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from memory.mcp_server import main

if __name__ == '__main__':
    raise SystemExit(main())
