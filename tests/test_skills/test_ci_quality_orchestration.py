import ast
import asyncio
import inspect
import textwrap
from types import SimpleNamespace

import pytest

from skills.domains.orchestration import OrchestrationDomain, OrchestrationError
from skills.errors import SkillError


def test_delegate_team_translates_error_with_one_handler():
    def rejected(*_args):
        raise OrchestrationError("team unavailable")

    domain = OrchestrationDomain()
    domain._agent_orchestrator = SimpleNamespace(delegate_team=rejected)
    with pytest.raises(SkillError, match="team unavailable"):
        asyncio.run(domain._adapter_delegate_team("goal", [{"prompt": "work"}], "/tmp"))

    adapter = ast.parse(textwrap.dedent(inspect.getsource(OrchestrationDomain._adapter_delegate_team)))
    handlers = [
        handler
        for handler in ast.walk(adapter)
        if isinstance(handler, ast.ExceptHandler)
        and isinstance(handler.type, ast.Name)
        and handler.type.id == "OrchestrationError"
    ]
    assert len(handlers) == 1
