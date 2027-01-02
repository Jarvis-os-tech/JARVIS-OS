"""Resolve owner-local timezones without pinning a geographic default."""
from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError


def valid_timezone(name: str) -> bool:
    try:
        ZoneInfo(name)
    except (TypeError, ValueError, ZoneInfoNotFoundError):
        return False
    return True


def default_timezone() -> str:
    """Use OWNER_TIMEZONE, then the system IANA zone, and finally UTC."""
    configured = os.getenv("OWNER_TIMEZONE")
    if configured:
        if not valid_timezone(configured):
            raise ValueError("OWNER_TIMEZONE must be a valid IANA timezone")
        return configured

    try:
        target = Path("/etc/localtime").resolve(strict=True)
        marker = "/zoneinfo/"
        if marker in str(target):
            zone = str(target).split(marker, 1)[1]
            if valid_timezone(zone):
                return zone
    except OSError:
        pass

    try:
        zone = Path("/etc/timezone").read_text(encoding="ascii").strip()
        if valid_timezone(zone):
            return zone
    except (OSError, UnicodeError):
        pass

    local_key = getattr(datetime.now().astimezone().tzinfo, "key", None)
    return local_key if local_key and valid_timezone(local_key) else "UTC"
