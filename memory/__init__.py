"""Sovereign memory engine for JARVIS OS."""
from __future__ import annotations

from .bridge import MemoryBridge, MemoryError
from .chunking import ChunkConfig, chunk_text
from .config import Config, MemoryConfig, load_config
from .embeddings import (
    DeterministicFakeEmbeddingProvider,
    EmbeddingError,
    EmbeddingProvider,
    GeminiEmbeddingProvider,
    OllamaEmbeddingProvider,
    StaticEmbeddingProvider,
)
from .importers import SiblingSessionImporter
from .knowledge import KnowledgeStore
from .paths import DEFAULT_CONFIG_DIR, get_config_dir
from .scanner import InjectionScanner
from .service_facade import UniversalMemoryService
from .skills import DesktopSkills, MemorySkills, SkillError
from .staleness_detector import (
    ClarificationRequest,
    KeyCollisionDetector,
    OsRealityDetector,
    StalenessIssue,
    TemporalDecayDetector,
    TtlDetector,
    add_pending_clarification,
    get_pending_clarifications,
    resolve_clarification,
    scan_memory_staleness,
)
from .store import Fact, LocalFactStore
from .vector_store import VectorStore

__all__ = [
    "DEFAULT_CONFIG_DIR",
    "ChunkConfig",
    "ClarificationRequest",
    "Config",
    "DesktopSkills",
    "DeterministicFakeEmbeddingProvider",
    "EmbeddingError",
    "EmbeddingProvider",
    "Fact",
    "GeminiEmbeddingProvider",
    "InjectionScanner",
    "KeyCollisionDetector",
    "KnowledgeStore",
    "LocalFactStore",
    "MemoryBridge",
    "MemoryConfig",
    "MemoryError",
    "MemorySkills",
    "OllamaEmbeddingProvider",
    "OsRealityDetector",
    "SiblingSessionImporter",
    "SkillError",
    "StalenessIssue",
    "StaticEmbeddingProvider",
    "TemporalDecayDetector",
    "TtlDetector",
    "UniversalMemoryService",
    "VectorStore",
    "add_pending_clarification",
    "chunk_text",
    "get_config_dir",
    "get_pending_clarifications",
    "load_config",
    "resolve_clarification",
    "scan_memory_staleness",
]
