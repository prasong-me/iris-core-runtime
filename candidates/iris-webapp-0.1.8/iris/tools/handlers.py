from pathlib import Path
from typing import Any

def echo(payload: dict[str, Any], workspace: Path) -> dict[str, Any]:
    message = str(payload.get("message", ""))
    output_file = workspace / "echo.txt"
    output_file.write_text(message, encoding="utf-8")
    return {"message": message, "artifact": str(output_file.name)}
