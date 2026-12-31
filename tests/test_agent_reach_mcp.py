"""Tests for Agent-Reach Universal MCP Server."""
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

repo_root = Path(__file__).resolve().parent.parent
repo_mcp_bin = repo_root / "scripts" / "agent_reach_mcp.py"
home_mcp_bin = Path.home() / ".local/bin/agent-reach-mcp"

if repo_mcp_bin.is_file():
    MCP_BIN = repo_mcp_bin
    MCP_CMD = [sys.executable, str(repo_mcp_bin)]
elif home_mcp_bin.is_file():
    MCP_BIN = home_mcp_bin
    MCP_CMD = [str(home_mcp_bin)]
else:
    MCP_BIN = None
    MCP_CMD = []

pytestmark = pytest.mark.skipif(MCP_BIN is None, reason="agent-reach-mcp not installed")

def test_mcp_initialize():
    proc = subprocess.Popen(
        MCP_CMD,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )
    req = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "initialize",
        "params": {
            "protocolVersion": "2024-11-05",
            "capabilities": {},
            "clientInfo": {"name": "test", "version": "1.0"}
        }
    }
    stdout, _stderr = proc.communicate(input=json.dumps(req) + "\n", timeout=5)
    assert proc.returncode == 0
    resp = json.loads(stdout.strip())
    assert resp["id"] == 1
    assert "result" in resp
    assert resp["result"]["serverInfo"]["name"] == "agent-reach"

def test_mcp_tools_list():
    proc = subprocess.Popen(
        MCP_CMD,
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True
    )
    req = {"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}
    stdout, _stderr = proc.communicate(input=json.dumps(req) + "\n", timeout=5)
    assert proc.returncode == 0
    resp = json.loads(stdout.strip())
    assert resp["id"] == 2
    tools = resp["result"]["tools"]
    tool_names = [t["name"] for t in tools]
    assert "reach_read" in tool_names
    assert "reach_search" in tool_names
    assert "reach_transcript" in tool_names
    assert "reach_status" in tool_names
