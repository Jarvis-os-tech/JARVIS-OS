"""Bounded, read-only preparation with citations; untrusted text stays data."""
from __future__ import annotations

import os
import re
import stat
from dataclasses import asdict, dataclass, field
from pathlib import Path

MAX_FILES = 3
MAX_FILE_BYTES = 16 * 1024
MAX_TOTAL_BYTES = 32 * 1024
MAX_QUOTE = 240
_TAGS = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


@dataclass(frozen=True)
class PrepResult:
    status: str
    summary: str | None = None
    citations: list[dict] = field(default_factory=list)
    error: str | None = None

    def as_dict(self) -> dict:
        return asdict(self)


def _clean(text: str, limit: int = MAX_QUOTE) -> str:
    text = _TAGS.sub("", " ".join(text.split()))
    return text[:limit]


def _inside(path: Path, root: Path) -> bool:
    try:
        path.resolve(strict=True).relative_to(root.resolve(strict=True))
        return True
    except (OSError, ValueError):
        return False


def _read_regular(path: Path, limit: int) -> bytes:
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    try:
        info = os.fstat(fd)
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid():
            raise PermissionError("prep file must be a regular owner-owned file")
        with os.fdopen(fd, "rb") as stream:
            return stream.read(limit)
    except BaseException:
        try:
            os.close(fd)
        except OSError:
            pass
        raise


def prepare(goal: dict, checkpoint: str, *, folder: str | None = None) -> PrepResult:
    """Prepare a bounded next-step draft from an allowed folder only."""
    checkpoint = _clean(checkpoint or "", 1200)
    if not checkpoint:
        return PrepResult("skipped", None, [], "no checkpoint")
    if not folder:
        return PrepResult("skipped", None, [], "no preparation folder configured")
    root = Path(folder).expanduser()
    try:
        if not root.is_dir() or root.is_symlink():
            return PrepResult("failed", None, [], "preparation folder unavailable")
        root = root.resolve(strict=True)
        names = sorted(p for p in root.iterdir() if not p.name.startswith("."))
    except OSError:
        return PrepResult("failed", None, [], "preparation folder unavailable")

    keywords = {word for word in re.findall(r"[A-Za-z0-9_]{3,}", checkpoint.casefold())}
    citations: list[dict] = []
    total = 0
    errors = []
    read_files = 0
    for entry in names:
        if read_files >= MAX_FILES:
            break
        try:
            info = entry.lstat()
            if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or not _inside(entry, root):
                continue
            if info.st_uid != os.getuid():
                continue
            if total >= MAX_TOTAL_BYTES:
                break
            data = _read_regular(entry, min(MAX_FILE_BYTES, MAX_TOTAL_BYTES - total))
            read_files += 1
            total += len(data)
            text = data.decode("utf-8", errors="replace")
        except (OSError, PermissionError) as error:
            errors.append(type(error).__name__)
            continue
        lines = [line.strip() for line in text.splitlines() if line.strip()]
        if not lines:
            continue
        folded = [line.casefold() for line in lines]
        scores = [sum(1 for word in keywords if word in line) for line in folded]
        best = max(range(len(lines)), key=lambda index: (scores[index], -index))
        citations.append({"path": str(entry), "quote": _clean(lines[best]), "score": scores[best]})

    if not citations:
        if errors:
            return PrepResult("failed", None, [], "preparation files unreadable")
        return PrepResult("partial", None, [], "no readable preparation files")
    strongest = max(range(len(citations)), key=lambda index: (citations[index]["score"], -index))
    summary = _clean(citations[strongest]["quote"], 400)
    for citation in citations:
        del citation["score"]
    if errors:
        return PrepResult("partial", summary, citations, "some preparation files unreadable")
    return PrepResult("prepared", summary, citations, None)
