import json
from pathlib import Path
from typing import Any

class Registry:
    def __init__(self, skills_dir: Path, tools_dir: Path):
        self.skills = self._load(skills_dir)
        self.tools = self._load(tools_dir)
        self._validate_references()

    @staticmethod
    def _load(directory: Path) -> dict[str, dict[str, Any]]:
        directory.mkdir(parents=True, exist_ok=True)
        items: dict[str, dict[str, Any]] = {}
        for path in sorted(directory.glob("*.json")):
            data = json.loads(path.read_text(encoding="utf-8"))
            key = data.get("id")
            if not isinstance(key, str) or not key.strip():
                raise ValueError(f"Registry manifest requires a non-empty id: {path}")
            if key in items:
                raise ValueError(f"Duplicate registry id: {key}")
            items[key] = data
        return items

    def _validate_references(self) -> None:
        for skill_id, skill in self.skills.items():
            tool_id = skill.get("tool_id")
            if tool_id not in self.tools:
                raise ValueError(f"Skill {skill_id} references unknown tool: {tool_id}")

    def capabilities(self) -> dict[str, Any]:
        return {
            "skills": [dict(item) for item in self.skills.values()],
            "tools": [dict(item) for item in self.tools.values()],
        }
