"""Puts the shared scripts directory on sys.path (after this package, so local module names win)."""
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1]
if str(SCRIPTS) not in sys.path:
    sys.path.append(str(SCRIPTS))
