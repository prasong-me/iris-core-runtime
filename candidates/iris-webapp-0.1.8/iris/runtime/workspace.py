from pathlib import Path
import re

class WorkspaceManager:
    def __init__(self, root: Path):
        self.root = root
        self.root.mkdir(parents=True, exist_ok=True)

    def for_task(self, task_id: str) -> Path:
        safe_id = re.sub(r"[^a-zA-Z0-9_-]", "_", task_id)
        path = (self.root / safe_id).resolve()
        if self.root.resolve() not in path.parents:
            raise ValueError("Invalid workspace path")
        path.mkdir(parents=True, exist_ok=True)
        return path
