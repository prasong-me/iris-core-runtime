"""Web regression runs on ordinary repository CI (existing Node setup)."""
import subprocess
from pathlib import Path


def test_existing_web_receipt_recovery():
    root = Path(__file__).resolve().parents[1]
    for filename in ("app.js", "command.js", "service-worker.js", "dispatch-readback.js"):
        subprocess.run(["node", "--check", str(root / "web" / filename)], check=True)
    subprocess.run(["node", str(root / "tests/test_web_owner_readback.mjs"), str(root)], check=True)
