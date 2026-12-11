"""LinkedIn Department for JARVIS OS.
Self-contained multi-agent organization dedicated exclusively to LinkedIn strategy, copy, QA, and growth.
"""

from .config import LinkedInConfig, config
from .department import LinkedInDepartment, ReviewPackage, linkedin_dept
from .nim_client import NIMClient, NIMResponse, nim_client

__all__ = [
    "LinkedInConfig",
    "LinkedInDepartment",
    "NIMClient",
    "NIMResponse",
    "ReviewPackage",
    "config",
    "linkedin_dept",
    "nim_client",
]
