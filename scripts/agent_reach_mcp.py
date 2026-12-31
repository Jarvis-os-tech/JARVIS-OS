#!/usr/bin/env python3
"""Standard-compliant stdio MCP Server for Agent-Reach."""
from __future__ import annotations

import asyncio
import json
import os
import sys
from typing import Any

from connectors.agent_reach import AgentReachClient

SERVER_NAME = "agent-reach"
SERVER_VERSION = "1.0.0"

TOOLS = [
    {
        "name": "reach_read",
        "description": "Read content or discussions from a URL using Agent-Reach.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "The URL to extract content from."},
                "backend": {"type": "string", "description": "Optional specific extraction backend."}
            },
            "required": ["url"]
        }
    },
    {
        "name": "reach_search",
        "description": "Search platforms (GitHub, Reddit, YouTube, Bilibili, etc.) using Agent-Reach.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "channel": {"type": "string", "description": "Platform channel (e.g. github, reddit, youtube)."},
                "query": {"type": "string", "description": "Search query terms."},
                "limit": {"type": "integer", "description": "Maximum number of results to retrieve (default: 5)."},
                "backend": {"type": "string", "description": "Optional backend bypass."}
            },
            "required": ["channel", "query"]
        }
    },
    {
        "name": "reach_transcript",
        "description": "Extract subtitles or transcripts from video/audio URLs.",
        "inputSchema": {
            "type": "object",
            "properties": {
                "url": {"type": "string", "description": "Media URL to extract transcription from."}
            },
            "required": ["url"]
        }
    },
    {
        "name": "reach_status",
        "description": "Check connection status and channels supported by Agent-Reach.",
        "inputSchema": {
            "type": "object",
            "properties": {}
        }
    }
]

def make_jsonrpc_response(request_id: Any, result: Any = None, error: Any = None) -> dict[str, Any]:
    resp: dict[str, Any] = {"jsonrpc": "2.0", "id": request_id}
    if error is not None:
        resp["error"] = error
    else:
        resp["result"] = result
    return resp

async def handle_call_tool(client: AgentReachClient, name: str, arguments: dict[str, Any]) -> dict[str, Any]:
    if name == "reach_status":
        res = await client.status()
    elif name == "reach_read":
        res = await client.read(arguments.get("url", ""), backend=arguments.get("backend"))
    elif name == "reach_search":
        res = await client.search(
            channel=arguments.get("channel", ""),
            query=arguments.get("query", ""),
            limit=int(arguments.get("limit", 5)),
            backend=arguments.get("backend")
        )
    elif name == "reach_transcript":
        res = await client.transcript(arguments.get("url", ""))
    else:
        return {
            "content": [{"type": "text", "text": f"Unknown tool: {name}"}],
            "isError": True
        }

    return {
        "content": [
            {"type": "text", "text": res.get("text", json.dumps(res, indent=2))}
        ],
        "isError": not res.get("ok", True)
    }

async def run_server() -> None:
    client = AgentReachClient()
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader()
    protocol = asyncio.StreamReaderProtocol(reader)
    await loop.connect_read_pipe(lambda: protocol, sys.stdin)

    while True:
        line_bytes = await reader.readline()
        if not line_bytes:
            break
        line = line_bytes.decode("utf-8").strip()
        if not line:
            continue

        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            continue

        req_id = req.get("id")
        method = req.get("method")
        params = req.get("params", {})

        if method == "initialize":
            resp = make_jsonrpc_response(
                req_id,
                result={
                    "protocolVersion": "2024-11-05",
                    "capabilities": {"tools": {}},
                    "serverInfo": {"name": SERVER_NAME, "version": SERVER_VERSION}
                }
            )
        elif method == "notifications/initialized":
            continue
        elif method == "tools/list":
            resp = make_jsonrpc_response(req_id, result={"tools": TOOLS})
        elif method == "tools/call":
            tool_name = params.get("name", "")
            tool_args = params.get("arguments", {})
            tool_res = await handle_call_tool(client, tool_name, tool_args)
            resp = make_jsonrpc_response(req_id, result=tool_res)
        elif method == "ping":
            resp = make_jsonrpc_response(req_id, result={})
        else:
            resp = make_jsonrpc_response(
                req_id,
                error={"code": -32601, "message": f"Method not found: {method}"}
            )

        sys.stdout.write(json.dumps(resp) + "\n")
        sys.stdout.flush()

def main() -> None:
    asyncio.run(run_server())

if __name__ == "__main__":
    main()
