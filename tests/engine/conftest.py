"""Lets the tests, and the new processes that the checker starts, import `broken_games`."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).parent))
