"""Tool Creation Wizard drafts and the per-tool title field."""

from core_engine.logic_core_engine import ToolCatalog, tool_catalog
from test_environment.logic_tool_drafts import ToolDraftStore


def test_draft_round_trip_save_get_list_delete(tmp_path, monkeypatch):
    store = ToolDraftStore()
    monkeypatch.setattr(store, "PATH", tmp_path / "tool_drafts.json")

    saved = store.save_draft("draft-1", {"name": "my_tool", "title": "My Tool", "step": 2})
    assert saved["draft_id"] == "draft-1"
    assert saved["name"] == "my_tool"
    assert "updated_at" in saved

    fetched = store.get_draft("draft-1")
    assert fetched["title"] == "My Tool"
    assert fetched["step"] == 2

    summaries = store.list_drafts()
    assert len(summaries) == 1
    assert summaries[0]["draft_id"] == "draft-1"
    assert summaries[0]["name"] == "my_tool"

    # Overwriting an existing draft upserts rather than duplicating it.
    store.save_draft("draft-1", {"name": "my_tool", "title": "My Tool", "step": 4})
    assert len(store.list_drafts()) == 1
    assert store.get_draft("draft-1")["step"] == 4

    result = store.delete_draft("draft-1")
    assert result["deleted"] is True
    assert store.list_drafts() == []


def test_get_missing_draft_raises(tmp_path, monkeypatch):
    store = ToolDraftStore()
    monkeypatch.setattr(store, "PATH", tmp_path / "tool_drafts.json")
    try:
        store.get_draft("does-not-exist")
        assert False, "expected FileNotFoundError"
    except FileNotFoundError:
        pass


def test_title_field_reads_legacy_bare_string_entries(tmp_path, monkeypatch):
    path = tmp_path / "tool_prompts.json"
    path.write_text('{"ask_user_window": "Ask the user a question."}', encoding="utf-8")
    monkeypatch.setattr(ToolCatalog, "PROMPT_DESCRIPTIONS_PATH", path)

    assert tool_catalog.prompt_text("ask_user_window") == "Ask the user a question."
    assert tool_catalog.title_text("ask_user_window") is None


def test_set_tool_title_upgrades_legacy_entry_without_losing_the_prompt(tmp_path, monkeypatch):
    path = tmp_path / "tool_prompts.json"
    path.write_text('{"ask_user_window": "Ask the user a question."}', encoding="utf-8")
    monkeypatch.setattr(ToolCatalog, "PROMPT_DESCRIPTIONS_PATH", path)
    tool_catalog.load_tools()
    assert "ask_user_window" in tool_catalog.registry

    tool_catalog.set_tool_title("ask_user_window", "Ask User")

    assert tool_catalog.title_text("ask_user_window") == "Ask User"
    assert tool_catalog.prompt_text("ask_user_window") == "Ask the user a question."

    tool_catalog.set_tool_title("ask_user_window", "")
    assert tool_catalog.title_text("ask_user_window") is None
    assert tool_catalog.prompt_text("ask_user_window") == "Ask the user a question."
