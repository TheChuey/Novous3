"""Agent scaffolding and metadata management for the Core Engine."""

import re
from pathlib import Path

from core_engine.logic_core_engine import AGENT_MD_TEMPLATE, agent_library, parse_yaml_frontmatter


class AgentManagementService:
    """Create, edit and delete agent definitions stored in the shared library."""

    _ID_PATTERN = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$")

    DEFAULT_TOOLS = [
        "calculator",
        "read_file",
        "write_file",
        "map_files",
        "project_status",
        "read_chat_scratchpad",
        "write_chat_scratchpad",
        "get_knowledge_catalog",
        "search_knowledge_branch",
        "list_knowledge_branch_documents",
        "read_knowledge_branch_document",
    ]

    CODEBUILDER_DEFAULT_TOOLS = [
        "calculator",
        "read_file",
        "write_file",
        "map_files",
        "run_python_code",
        "send_code_to_editor",
        "run_code_in_editor",
        "read_coding_scratchpad",
        "write_coding_scratchpad",
        "get_knowledge_catalog",
        "search_knowledge_branch",
        "list_knowledge_branch_documents",
        "read_knowledge_branch_document",
    ]

    @staticmethod
    def render_scaffold_prompt(
        name: str,
        description: str = "",
        mode: str = "chat",
        environment: str = "workspace",
        environment_name: str = "",
    ) -> str:
        """Render the prompt body used by ``scaffold_agent`` without writing a file."""
        environment_name = " ".join(str(environment_name or "").split())[:64]
        purpose = description.strip() or (
            f"Serve as the {name.strip()} for the {environment_name or environment} environment."
        )
        purpose += " Act strategically toward that goal and always deliver a clear, structured result."
        agent_template = AGENT_MD_TEMPLATE
        if environment == "codebuilder":
            agent_template = AGENT_MD_TEMPLATE.replace(
                "Novous workspace agent",
                "Novous CodeBuilder agent",
            )
            if mode == "agent":
                agent_template += """

## codebuilder editor workflow
Whenever you provide or revise Python code, call `send_code_to_editor` with the complete code so it is placed in the active Monaco editor. Also include a fenced `python` code block in your reply so the user can review it and send it manually if needed. When the user asks to run the code, send any changed code first, then call `run_code_in_editor`.
"""
        return agent_template.format(name=name.strip(), purpose=purpose)

    def render_prompt_starter_definition(self) -> dict:
        """Render the Novous Generic Prompt as the default, editable agent definition."""
        name = "[AGENT NAME]"
        metadata = {
            "id": "[AGENT ID]",
            "name": name,
            "description": "",
            "mode": "agent",
            "model": "qwen2.5-coder:14b",
            "squad": "",
            "tools": [],
            "environment": "workspace",
            "environment_name": "",
            "version": 1,
        }
        frontmatter = self._render_frontmatter(metadata)
        frontmatter = frontmatter.replace("id: [AGENT ID]", 'id: "[AGENT ID]"')
        frontmatter = frontmatter.replace("name: [AGENT NAME]", 'name: "[AGENT NAME]"')
        lines = frontmatter.splitlines()
        lines.insert(len(lines) - 1, "tools: []")
        frontmatter = "\n".join(lines) + "\n"
        body = (
            f"\n# {name}\n\n"
            "## Role\n[ROLE]\n\n"
            "## Purpose\n[PURPOSE]\n\n"
            "## Responsibilities\n[RESPONSIBILITIES]\n\n"
            "## Execution Instructions\n[EXECUTION INSTRUCTIONS]\n\n"
            "## Boundaries\n[BOUNDARIES]\n\n"
            "## Communication\n[COMMUNICATION]\n"
        )
        return {"prompt": frontmatter + body}

    def _validate_id(self, agent_id: str, environment: str = "workspace") -> str:
        agent_id = agent_id.strip().lower()
        if not self._ID_PATTERN.match(agent_id):
            raise ValueError(
                "agent_id must be lowercase letters, digits, '-' or '_', starting alphanumeric, max 64 chars."
            )
        if environment not in agent_library.AGENT_ENVIRONMENTS:
            raise ValueError(f"Unknown agent environment: {environment}")
        return agent_id

    def _agent_library_path(self, agent_id: str, folder: str | None = None) -> Path:
        """Where a new agent is written: library/<folder>/<id>.md (default folder 'uncategorized')."""
        return agent_library.folder_path(folder) / f"{agent_id}.md"

    def _render_frontmatter(self, meta: dict) -> str:
        lines = ["---"]
        for key in ["id", "name", "description", "mode", "model", "squad", "environment", "environment_name",
                    "version", "max_tool_rounds", "remind_every_turn", "tool_reminder", "require_tool_call"]:
            if key not in meta:
                continue
            value = meta[key]
            if value in (None, ""):
                continue
            if key == "tools":
                continue
            if isinstance(value, (bool, int, float)):
                lines.append(f"{key}: {value}")
            else:
                lines.append(f"{key}: {value}")
        if "tools" in meta and meta["tools"]:
            lines.append("tools:")
            for tool in meta["tools"]:
                lines.append(f"  - {tool}")
        if "skills" in meta and meta["skills"]:
            lines.append("skills:")
            for skill in meta["skills"]:
                if isinstance(skill, dict):
                    for skill_name, config in skill.items():
                        lines.append(f"  - {skill_name}:")
                        if isinstance(config, dict):
                            for nested_key, nested_value in config.items():
                                lines.append(f"      {nested_key}: {nested_value}")
                else:
                    lines.append(f"  - {skill}")
        lines.append("---")
        return "\n".join(lines) + "\n"

    def _read_agent_file(self, path: Path) -> tuple[dict, str]:
        if not path.exists():
            return {}, ""
        text = path.read_text(encoding="utf-8")
        if not text.startswith("---"):
            return {}, text.strip("\n")
        lines = text.splitlines()
        if not lines or lines[0].strip() != "---":
            return {}, text.strip("\n")
        end_index = None
        for idx in range(1, len(lines)):
            if lines[idx].strip() == "---":
                end_index = idx
                break
        if end_index is None:
            return {}, text.strip("\n")
        frontmatter = parse_yaml_frontmatter(text)
        body = "\n".join(lines[end_index + 1:]).strip("\n")
        return frontmatter, body

    def scaffold_agent(
        self,
        agent_id: str,
        name: str,
        description: str = "",
        mode: str = "chat",
        squad: str = "",
        environment: str = "workspace",
        environment_name: str = "",
        folder: str | None = None,
    ) -> dict:
        """Create a single-file agent definition in library/<folder>/<agent_id>.md
        (default folder 'uncategorized')."""
        agent_id = self._validate_id(agent_id, environment)
        environment_name = " ".join(str(environment_name or "").split())[:64]
        if not name.strip():
            raise ValueError("Agent name must not be empty.")

        library_path = self._agent_library_path(agent_id, folder)
        existing = agent_library.find_library_file(agent_id)
        if library_path.exists() or existing is not None:
            where = agent_library.display_path(existing if existing else library_path)
            raise ValueError(f"Agent already exists in library: {agent_id} ({where})")

        library_path.parent.mkdir(parents=True, exist_ok=True)

        meta = {
            "id": agent_id,
            "name": name.strip(),
            "description": description.strip(),
            "mode": mode if mode in ("chat", "agent") else "chat",
            "model": "qwen2.5-coder:14b",
            "squad": squad.strip(),
            "tools": (
                list(self.CODEBUILDER_DEFAULT_TOOLS if environment == "codebuilder" else self.DEFAULT_TOOLS)
                if mode == "agent" else []
            ),
            "environment": environment,
            "environment_name": environment_name,
            "version": 1,
        }

        markdown = self.render_scaffold_prompt(
            name, description, mode, environment, environment_name
        )
        rendered = self._render_frontmatter(meta) + "\n" + markdown + "\n"
        library_path.write_text(rendered, encoding="utf-8")

        return {
            "created": True,
            "agent_id": agent_id,
            "path": agent_library.display_path(library_path),
            "folder": agent_library.definition_folder(library_path),
            "environment": environment,
            "environment_name": environment_name,
            "agent": meta,
        }

    def delete_agent(self, agent_id: str, environment: str = "workspace") -> dict:
        agent_id = self._validate_id(agent_id, environment)
        library_path = agent_library.find_library_file(agent_id)
        if library_path is not None and not agent_library.is_builtin(library_path):
            raise ValueError(
                f"Agent '{agent_id}' lives in an extra library folder ({agent_library.display_path(library_path)}). "
                "Delete the file there, or remove its folder from library/library_paths.json."
            )
        if library_path is not None and library_path.is_file():
            metadata, _ = self._read_agent_file(library_path)
            if metadata.get("environment", "workspace") != environment:
                raise FileNotFoundError(f"Agent not found in {environment}: {agent_id}")
            library_path.unlink()
            return {
                "deleted": True,
                "agent_id": agent_id,
                "environment": environment,
                "path": agent_library.display_path(library_path),
            }
        raise FileNotFoundError(f"Agent not found in {environment}: {agent_id}")

    def save_agent_meta(self, agent_id: str, meta: dict) -> dict:
        """Persist edited agent metadata while preserving the markdown body."""
        agent_id = self._validate_id(agent_id)
        library_path = agent_library.find_library_file(agent_id)
        if library_path is None:
            raise FileNotFoundError(f"Agent not found: {agent_id}")

        existing_data, body = self._read_agent_file(library_path)
        if existing_data.get("environment", "workspace") != "workspace":
            raise FileNotFoundError(f"Agent not found in workspace: {agent_id}")
        merged = dict(existing_data)
        merged.update(meta)
        merged["id"] = agent_id
        library_path.write_text(
            self._render_frontmatter(merged) + "\n" + body.strip("\n") + "\n",
            encoding="utf-8",
        )
        return {"saved": True, "agent": merged, "path": agent_library.display_path(library_path)}

    def agents_for_squad(self, squad: str) -> list[dict]:
        """Return primary workspace agents assigned to one squad."""
        agents = []
        for file in agent_library.library_files().values():
            frontmatter, _ = self._read_agent_file(file)
            if (
                frontmatter.get("environment", "workspace") == "workspace"
                and frontmatter.get("squad", "") == squad
            ):
                agents.append({**frontmatter, "path": agent_library.display_path(file)})
        return agents


agent_management = AgentManagementService()
