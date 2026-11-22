"""Persistence for in-progress, unpromoted tools authored in the Tool Creation Wizard.

A draft survives navigating away from the wizard and can be resumed later. It is
deleted once its tool is promoted, or when the user explicitly discards it.
"""

import json
import threading
from datetime import datetime, timezone
from pathlib import Path


class ToolDraftStore:
    """Atomic JSON-backed CRUD for Tool Creation Wizard drafts, keyed by draft id."""

    PATH = Path(__file__).resolve().parent.parent / "tools" / "data" / "tool_drafts.json"
    _lock = threading.Lock()

    def _read_all(self) -> dict[str, dict]:
        try:
            data = json.loads(self.PATH.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def _write_all(self, drafts: dict[str, dict]) -> None:
        self.PATH.parent.mkdir(parents=True, exist_ok=True)
        temp_path = self.PATH.with_suffix(".tmp")
        temp_path.write_text(json.dumps(drafts, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        temp_path.replace(self.PATH)

    def list_drafts(self) -> list[dict]:
        """Summaries (id, name, title, step, updated_at), newest first."""
        drafts = self._read_all()
        summaries = [
            {
                "draft_id": draft_id,
                "name": draft.get("name", ""),
                "title": draft.get("title", ""),
                "step": draft.get("step", 0),
                "updated_at": draft.get("updated_at", ""),
            }
            for draft_id, draft in drafts.items()
        ]
        summaries.sort(key=lambda entry: entry["updated_at"], reverse=True)
        return summaries

    def get_draft(self, draft_id: str) -> dict:
        draft = self._read_all().get(draft_id)
        if draft is None:
            raise FileNotFoundError(f"Draft '{draft_id}' was not found.")
        return {"draft_id": draft_id, **draft}

    def save_draft(self, draft_id: str, data: dict) -> dict:
        """Create or overwrite a draft's full state (autosave)."""
        if not draft_id or not isinstance(draft_id, str):
            raise ValueError("A draft id is required.")
        with self._lock:
            drafts = self._read_all()
            drafts[draft_id] = {**data, "updated_at": datetime.now(timezone.utc).isoformat()}
            self._write_all(drafts)
        return {"draft_id": draft_id, **drafts[draft_id]}

    def delete_draft(self, draft_id: str) -> dict:
        with self._lock:
            drafts = self._read_all()
            existed = drafts.pop(draft_id, None) is not None
            if existed:
                self._write_all(drafts)
        return {"draft_id": draft_id, "deleted": existed}


tool_drafts = ToolDraftStore()
