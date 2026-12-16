"""Skills feature package: desktop automation, manifests & adapters."""
from . import system_control
from .errors import SkillError
from .input_bar import TestBar
from .skills import DesktopSkills

__all__ = ["DesktopSkills", "SkillError", "TestBar", "system_control"]
