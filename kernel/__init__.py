"""Core package for JARVIS OS."""
import importlib as _importlib

import kernel as kernel

_importlib.import_module(f"{__name__}.env")  # Ensure .env is loaded on package import
