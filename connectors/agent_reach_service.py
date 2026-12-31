"""Local REST bridge to the canonical Agent-Reach CLI."""
from __future__ import annotations

import asyncio
import json
import os
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel, Field

SERVICE_NAME = "agent-reach"
CHANNELS = (
    "bilibili", "v2ex", "github", "youtube", "web", "xiaohongshu", "xueqiu",
    "boss", "xiaoyuzhou", "linkedin", "reddit", "twitter", "facebook", "instagram",
)
EXECUTABLE = os.environ.get("AGENT_REACH_EXECUTABLE", "agent-reach")
app = FastAPI(title=SERVICE_NAME)


class SearchRequest(BaseModel):
    channel: str
    query: str = Field(min_length=1)
    limit: int = Field(default=5, ge=1, le=100)
    timeout: float = Field(default=30, gt=0, le=1800)
    backend: str | None = None


class ReadRequest(BaseModel):
    url: str = Field(min_length=1)
    timeout: float = Field(default=30, gt=0, le=1800)
    backend: str | None = None


class TranscriptRequest(BaseModel):
    url: str = Field(min_length=1)
    timeout: float = Field(default=60, gt=0, le=1800)


async def _run(*args: str, timeout: float) -> dict[str, Any]:
    try:
        process = await asyncio.create_subprocess_exec(
            EXECUTABLE, *args, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await asyncio.wait_for(process.communicate(), timeout=timeout)
    except FileNotFoundError as exc:
        raise HTTPException(503, detail="Agent-Reach CLI is not installed") from exc
    except asyncio.TimeoutError as exc:
        process.kill()
        await process.wait()
        raise HTTPException(504, detail="Agent-Reach CLI timed out") from exc
    try:
        payload = json.loads(stdout)
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise HTTPException(502, detail="Agent-Reach CLI returned invalid JSON") from exc
    if process.returncode:
        error = payload.get("error", {}) if isinstance(payload, dict) else {}
        raise HTTPException(502, detail=error.get("message") or stderr.decode(errors="replace")[:500])
    if not isinstance(payload, dict):
        raise HTTPException(502, detail="Agent-Reach CLI returned a non-object response")
    return payload


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "service": SERVICE_NAME, "pid": os.getpid()}


@app.get("/channels")
def channels() -> dict[str, Any]:
    # This catalog matches the canonical upstream's declared channel registry.
    return {"ok": True, "channels": [{"name": name} for name in CHANNELS]}


@app.post("/search")
async def search(request: SearchRequest) -> dict[str, Any]:
    if request.channel not in CHANNELS:
        raise HTTPException(404, detail=f"Unknown Agent-Reach channel: {request.channel}")
    args = [request.channel, "search", request.query, "--limit", str(request.limit), "--timeout", str(request.timeout)]
    if request.backend:
        args.extend(("--backend", request.backend))
    return await _run(*args, timeout=request.timeout)


@app.post("/read")
async def read(request: ReadRequest) -> dict[str, Any]:
    args = ["read", request.url, "--timeout", str(request.timeout)]
    if request.backend:
        args.extend(("--backend", request.backend))
    return await _run(*args, timeout=request.timeout)


@app.post("/transcript")
async def transcript(request: TranscriptRequest) -> dict[str, Any]:
    return await _run("youtube", "subtitle", request.url, "--timeout", str(request.timeout), timeout=request.timeout)
