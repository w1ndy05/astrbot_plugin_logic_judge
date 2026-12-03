from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class LogicKnowledgeBase:
    """Versioned, provider-independent fallacy knowledge repository."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self._data: dict[str, Any] | None = None

    def load(self) -> dict[str, Any]:
        if self._data is None:
            value = json.loads(self.path.read_text(encoding="utf-8"))
            if not isinstance(value.get("categories"), list):
                raise ValueError("逻辑知识库缺少 categories 数组。")
            ids = [str(item.get("id", "")) for item in value["categories"]]
            if not all(ids) or len(ids) != len(set(ids)):
                raise ValueError("逻辑知识库存在空 ID 或重复 ID。")
            self._data = value
        return self._data

    @property
    def version(self) -> str:
        return str(self.load().get("version", "unknown"))

    def model_catalog(self) -> list[dict[str, str]]:
        return [
            {
                "id": str(item["id"]),
                "name": str(item["name"]),
                "definition": str(item["definition"]),
                "normal_case_warning": str(item.get("not_always", "")),
            }
            for item in self.load()["categories"]
        ]
