"""Lets the tests, and the new processes that the checker starts, import the helpers here."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
