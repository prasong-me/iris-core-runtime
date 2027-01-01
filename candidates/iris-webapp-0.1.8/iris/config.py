from pathlib import Path
import os

ROOT = Path(__file__).resolve().parents[1]
SKILLS_DIR = ROOT / "iris" / "skills" / "definitions"
TOOLS_DIR = ROOT / "iris" / "tools" / "definitions"
WORKSPACES_DIR = Path(os.getenv("IRIS_WORKSPACES", ROOT / "workspaces"))
DATA_DIR = Path(os.getenv("IRIS_DATA", ROOT / "data"))
