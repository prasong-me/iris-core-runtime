import sys
from pathlib import Path

# Keep the runtime's canonical package at the repository root on the import path.
REPOSITORY_ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(REPOSITORY_ROOT))
