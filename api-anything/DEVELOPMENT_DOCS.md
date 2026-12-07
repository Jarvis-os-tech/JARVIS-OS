# Internet Intelligence Department — Development Documentation

**Source:** User prompt + JARVIS OS codebase audit
**Status:** Active development
**Target:** JARVIS OS `department_agents/api_agent/`

---

## 1. Role and Objective

Build a production-ready **Internet Intelligence Department** inside JARVIS OS, powered by API Anything. Enable JARVIS to autonomously discover internet data sources, learn website API operations, create reusable custom API integrations, execute them, and maintain them over time.

**Key constraint:** Upgrade the existing `department_agents/api_agent/` — do not create a competing department.

---

## 2. Existing Codebase Integration Points

| Component | Location | Notes |
|-----------|----------|-------|
| API Agent Department | `department_agents/api_agent/` | Exists — audit and upgrade |
| Memory Department | `department_agents/memory/` | Reuse memory infrastructure |
| Agent Orchestrator | `harness/agent_orchestrator.py` | Use existing orchestration |
| Orchestration Domain | `skills/domains/orchestration.py` | Department registration |
| Memory System | `memory/` | Extend for shared memory namespaces |
| API Anything Python Client | `~/Projects/api-anything/python/src/api_anything/client.py` | HTTP client for `api-anything serve` |
| API Anything Connector | `connectors/api_anything.py` | JARVIS async wrapper (Unix socket) |
| API Anything Service | `connectors/api_service.py` | Local Unix socket service with deadlines |

---

## 3. Hierarchical Agent Architecture

```
JARVIS Prime Orchestrator
    |
    Internet Intelligence Department Orchestrator
        |
        |-- Discovery Agent
        |-- API Learning Agent
        |-- Execution Agent
        |-- Verification Agent
        |-- Maintenance Agent
        |-- Monitoring Agent
        |
        Shared Infrastructure
        |-- API Anything Engine (Python client + Unix socket service)
        |-- Persistent API Registry
        |-- Shared Memory Interface
        |-- Security and Permission Manager
        |-- Task and Event System
```

---

## 4. Specialist Responsibilities

| Agent | Responsibility | API Anything Tools |
|-------|---------------|-------------------|
| **Discovery Agent** | Discover websites, official APIs, existing integrations, available operations | `find()`, `operations()`, `sites()` |
| **API Learning Agent** | Learn permitted operations via API Anything, generate reusable specs | `learn()`, `propose` (via blueprint) |
| **Execution Agent** | Execute verified integrations, handle pagination, caching, structured data | `call()`, `batch()`, `write()` |
| **Verification Agent** | Validate integrations, response schemas, data relevance, reliability | `call()` (read-only), custom validation |
| **Maintenance Agent** | Detect broken integrations, repair, reverify, version history | `learn()` (repair/heal), registry updates |
| **Monitoring Agent** | Scheduled checks, change detection, proactive events to JARVIS | Scheduler + `call()` + event system |

**Rule:** Use deterministic workers for operations not requiring LLM reasoning.

---

## 5. API Anything Integration

### Python Client (`~/Projects/api-anything/python/src/api_anything/client.py`)

Key methods:
- `health()` — server health check
- `sites()` — list available sites
- `operations(site)` — list operations for a site
- `find(query)` — search for operations
- `call(site, op, args, ...)` — execute read operation
- `write(site, op, args, ...)` — execute write operation
- `batch(calls, ...)` — batch execution
- `job(job_id)` — check job status
- `result(cursor)` — get results
- `learn(...)` — learn new operation
- `tools()` / `run_tool()` — MCP tool interface

### Existing JARVIS Integration

- **`connectors/api_anything.py`** — Async functions: `search()`, `list_operations()`, `call_operation()`, `propose_blueprint()`, `learn_and_activate()` — all route through `_request()` → Unix socket
- **`connectors/api_service.py`** — `ApiService` class, Unix socket at `$XDG_RUNTIME_DIR/jarvis-api-agent/control.sock`, deadlines per operation, `serve()` entrypoint
- **`skills/domains/api_anything.py`** — Skill adapters for the 5 tools

### Integration Strategy

1. Use existing Unix socket service for production (already integrated with JARVIS skills)
2. Use Python client directly for internal department operations (more control, batch, job monitoring)
3. Manage service lifecycle: start/stop with department, health checks
4. Pin API Anything version via `package.json` / `pyproject.toml`

---

## 6. Autonomous Execution Workflow

```
1. Understand request + retrieve relevant memory
2. Search persistent registry for verified integration
3. Reuse if available
4. Otherwise, discover authorized data source / existing API Anything operation
5. Learn new permitted operation when necessary
6. Verify integration before registering
7. Execute operation + validate result
8. Update memory + registry metadata
9. Return structured results to JARVIS
```

**Failure handling:** Classify failure → bounded retries/repair → reverify → update registry → escalate unrecoverable to JARVIS

---

## 7. Persistent API Registry

Each integration record:
- Website, domain, operation, unique identifier
- Input/output schemas (from API Anything `Operation` spec)
- API Anything specification reference (site name + operation name)
- Authentication/permission requirements
- Verification status + source provenance
- Version, health status, usage history
- Failure and repair history (from API Anything `heals.jsonl`)

**Requirements:** Survive restarts, reusable across tasks, deduplication, versioning, health tracking, repair, rollback. **Reuse API Anything's native spec storage** (`~/.api-anything/sites/`, `heals.jsonl`, `state.json`, `calls.jsonl`).

**Registry layer responsibilities:**
- Deduplication across JARVIS tasks
- Health scoring (success rate, recency, heal count)
- Version tracking (API Anything spec version + JARVIS registry version)
- Repair history linking to `heals.jsonl`
- Intelligent routing (pick best operation for a query)

---

## 8. Centralized Shared Memory

```
shared_memory/
    prime_orchestrator/
    departments/
        internet_intelligence/
            orchestrator/
            discovery/
            learning/
            execution/
            verification/
            maintenance/
            monitoring/
        other_departments/
```

### Permission Hierarchy

| Role | Own Memory | Subordinate Memory | Other Agent Memory |
|------|------------|-------------------|-------------------|
| JARVIS Prime Orchestrator | Full | Full (all depts) | Full |
| Department Orchestrator | Full | Full (own dept) | Authorized read-only |
| Specialist Agent | Full | N/A | Authorized read-only |

**Full access = read, create, update, delete**

**Security:** Folder structure ≠ security boundary. Enforce via centralized Memory Manager with trusted identities, ACL, audit logs, version history, recovery. Never store secrets in shared memory.

---

## 9. Autonomy and Security

- Auto-execute legitimate public read-only ops without repeated approval
- Require authorization for: authenticated access, private/sensitive data, payments, state-changing ops
- Write ops disabled by default (`allow_writes: false`)
- Never bypass paywalls, auth, CAPTCHA, MFA, access restrictions

**Implement:**
- Least-privilege execution + permission enforcement
- Prompt-injection protection
- SSRF + network destination validation
- Input/output/spec validation
- Secure browser session isolation
- Rate limits, timeouts, bounded retries (API Anything has pacing/cool-downs)
- Secret redaction + audit logging
- Treat website content/API responses as untrusted data

---

## 10. Event-Driven and Resource-Efficient Execution

**Activation triggers:**
- JARVIS Prime Orchestrator delegation
- Other departments via JARVIS
- Scheduled monitoring tasks
- Integration failures/maintenance events

**Contracts:** Task identity, objective, permission scope, inputs, status, results, source references, errors

**Features:** Progress reporting, cancellation, persistent scheduling, restart recovery

**Model routing:** Use JARVIS model router for reasoning; deterministic for registry lookups, API execution, validation, scheduling, memory access

---

## 11. Department Organization

```
department_agents/api_agent/
    __init__.py              # Exports (existing)
    department.py            # Department base (existing) → upgrade to Orchestrator
    agents.py                # Current 4 agents (existing) → replace with 6 specialists
    orchestrator.py          # NEW: Department Orchestrator
    agents/
        __init__.py
        discovery.py         # NEW
        learning.py          # NEW
        execution.py         # NEW
        verification.py      # NEW
        maintenance.py       # NEW
        monitoring.py        # NEW
    engine/
        __init__.py
        api_anything_adapter.py  # NEW: unified interface (Python client + Unix socket)
    registry/
        __init__.py
        api_registry.py      # NEW: registry layer on API Anything storage
    memory/
        __init__.py
        shared_memory.py     # NEW: namespaced memory with permissions
    security/
        __init__.py
        permissions.py       # NEW: permission enforcement
    tasks/
        __init__.py
        contracts.py         # NEW: task/result contracts
        scheduler.py         # NEW: persistent scheduling
    tests/
        __init__.py
        test_orchestrator.py
        test_agents.py
        test_registry.py
        test_memory.py
        test_security.py
        test_integration.py
```

**Adapt to existing repository conventions.** Keep mutable runtime data in dedicated persistent storage — never commit credentials, private memory, browser sessions, or runtime databases to Git.

---

## 12. Implementation Order

| Phase | Description | Status |
|-------|-------------|--------|
| 1 | **Repository Audit:** Understand existing implementations, identify reusable components, compatibility issues, baseline tests | ✅ Complete |
| 2 | **Department Foundation:** Hierarchical orchestration, specialist roles, task contracts, JARVIS integration | 🔄 Next |
| 3 | **API Anything Integration:** Unified adapter (Python client + Unix socket), service lifecycle | ⏳ Pending |
| 4 | **API Lifecycle:** Verification, persistent registration, intelligent routing, reuse, recovery | ⏳ Pending |
| 5 | **Shared Memory:** Agent namespaces, approved permission hierarchy | ⏳ Pending |
| 6 | **Proactive Monitoring:** Scheduling, change detection, event delivery | ⏳ Pending |
| 7 | **Production Hardening:** Security validation, resource optimization, testing, documentation | ⏳ Pending |

---

## 13. Acceptance Criteria

- [ ] JARVIS delegates internet tasks to Department Orchestrator
- [ ] Specialists coordinate autonomously within responsibilities
- [ ] New website operations can be learned, verified, stored, reused
- [ ] Integrations and monitoring tasks survive restarts
- [ ] Broken integrations repaired or safely escalated
- [ ] Shared memory permissions correctly enforced
- [ ] Proactive monitoring generates meaningful events
- [ ] Routine operations avoid unnecessary LLM calls
- [ ] Security boundaries tested and enforced
- [ ] Existing JARVIS functionality remains operational

**Tests required:** Unit, integration, end-to-end, permission, security, persistence, failure-recovery

---

## 14. Current State Analysis (from audit)

### Existing API Agent Department (`department_agents/api_agent/`)

**Files:**
- `__init__.py` — exports `APIAgentDepartment`, `AGENTS`, `AGENT_BY_TOOL`, `AGENT_NAMES`
- `department.py` — `APIAgentDepartment` class with `handles()` and `execute()` methods (dispatch-only)
- `agents.py` — 4 `APIAgent` dataclasses:
  1. **API Blueprint Agent** — `api_anything_propose`
  2. **API Reverse Engineering Agent** — `api_anything_learn`
  3. **API Execution Agent** — `api_anything_call`
  4. **Omarchy API Daemon** — all 5 tools (`search`, `list_operations`, `call`, `propose`, `learn`)

**Tools covered:** `api_anything_search`, `api_anything_list_operations`, `api_anything_call`, `api_anything_propose`, `api_anything_learn`

**Test:** `tests/test_api_agent_department.py` — verifies registration, tool coverage, dispatch

### Skills Integration (`skills/domains/api_anything.py`)

**Adapters:** `_adapter_api_anything_search`, `_adapter_api_anything_list_operations`, `_adapter_api_anything_call`, `_adapter_api_anything_propose`, `_adapter_api_anything_learn`, `_adapter_integration_service_status`

**Connector:** `connectors/api_anything.py` — async functions for search, list_operations, call_operation, propose_blueprint, learn_and_activate (all via Unix socket)

**Service:** `connectors/api_service.py` — Unix socket-based local service with deadlines, `ApiService` class, `serve()` entrypoint

### Department Registration

- Not yet registered in `skills/skills.py` (only `CLIAgentDepartment` imported at line 1027)
- `AGENT_NAMES` imported in `skills/domains/orchestration.py` for `list_system_agents`

---

## 15. Gap Analysis

| Requirement | Current State | Gap |
|-------------|---------------|-----|
| Department Orchestrator | Basic `APIAgentDepartment` (dispatch-only) | Full orchestration: planning, delegation, coordination, progress tracking, failure recovery, memory management |
| 6 Specialist Agents | 4 agents (Blueprint, Reverse Eng, Execution, Daemon) | Need: Discovery, Learning, Execution, Verification, Maintenance, Monitoring as separate specialists |
| Persistent API Registry | None (API Anything has native spec storage) | Registry layer with deduplication, versioning, health tracking, repair history |
| Shared Memory Namespaces | Basic memory system exists | Hierarchical namespaces with permission enforcement |
| Security/Permission Manager | Basic skill allowlist | Least-privilege, SSRF protection, prompt-injection protection, secret redaction |
| Proactive Monitoring | None | Scheduler, change detection, event delivery |
| Task Contracts | None | Structured task/result contracts with identity, scope, status, results, errors |

---

## 16. Next Steps (Immediate)

1. **Implement Department Orchestrator** (`orchestrator.py`) with hierarchical delegation
2. **Implement 6 specialist agents** in `agents/` with clear tool ownership
3. **Build API Anything Adapter** (`engine/api_anything_adapter.py`) unifying Python client + Unix socket
4. **Build API Registry** (`registry/api_registry.py`) layer on API Anything's native storage
5. **Extend memory system** with namespaces and permissions
6. **Add security layer** with permission enforcement
7. **Implement monitoring scheduler** with change detection
8. **Write comprehensive tests** for all components