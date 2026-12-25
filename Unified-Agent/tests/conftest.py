"""Allow running pytest from either the repository root or Unified-Agent."""
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
