"""Compatibility shim redirecting voice.echo_cancel to voice.echo."""
import sys

import voice.echo

sys.modules[__name__] = voice.echo
from voice.echo import *
