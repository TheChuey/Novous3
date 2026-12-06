"""Squad Architect: design-time composition of a lead and ordered sub-agent steps.

A blueprint names a lead agent, its ordered sub-agent members and the tools each member
carries. This service checks a blueprint and applies it through the packages that own
each concern; it never runs an LLM itself:

- squad registration and patterns  -> ``orchestration.squad_registry``
- agent files, tools, allow-lists  -> ``core_engine.agent_library``
- new primary agents               -> ``core_engine.agent_management``
- registered tools                 -> ``core_engine.tool_catalog``
"""

import inspect
import json
import re
import textwrap
from pathlib import Path
from typing import Any

import yaml

from novous_steps import interface as novous_steps
from squad_skills import interface as squad_skills
from core_engine import logic_library_sources as library_sources
from core_engine.logic_core_engine import agent_library, tool_catalog
from core_engine.logic_agent_management import agent_management
from core_engine.logic_library_catalog import all_sources
from orchestration.logic_orchestration import (
    CODE_SQUAD_ID, LEAD_NOVOUS_STEPS, PROGRAMMATIC_SQUAD_STEPS, LeadPattern, SequentialPattern, skills_host,
    squad_registry,
)

# Steps Novous runs itself (no agent file, no tools): programmatic steps and, in Lead squads,
# the knowledge search.
NOVOUS_STEP_IDS = frozenset(PROGRAMMATIC_SQUAD_STEPS) | frozenset(LEAD_NOVOUS_STEPS)


def micro_ids(squad_id: str | None) -> list[str]:
    """The micro agents a squad can attach: shared ones and the squad's own."""
    from orchestration.logic_orchestration import micro_host

    try:
        return list(micro_host.definitions(squad_id or None))
    except ValueError:
        return list(micro_host.definitions(None))
# How the builder shows them (the same words as squads/pipeline_model.js NOVOUS_STEPS).
NOVOUS_STEP_INFO = {
    "questionnaire": ("Ask the user", "Novous step: asks the user the questions the Lead writes in its task "
                                      "(one per line) in a pop-up and passes the answers on."),
    "rag-retriever": ("Knowledge search", "Novous step: searches the knowledge base with the Lead’s task text "
                                         "as the query and passes the matching passages on."),
    "save-file": ("Save to file", "Novous step: saves the previous step’s full result as a .txt file in "
                                  "squad_reports/, named from the user’s request and today’s date."),
    # The standalone steps (novous_steps/) describe themselves.
    **{step_id: (module.NAME, module.SUMMARY) for step_id, module in novous_steps.STEPS.items()},
}
# The Python behind the Novous steps that are still part of LeadPattern, for "View Python code".
BUILT_IN_STEP_CODE = {
    "questionnaire": ("_ask_user", "parse_questions", "questionnaire_window"),
    "rag-retriever": ("_search_knowledge", "passages_text"),
    "save-file": ("_save_file", "last_work", "report_file_name", "plain_text"),
}
REPO_ROOT = Path(__file__).resolve().parent.parent
from squads.logic_squad_folders import (
    DEFINITION_FILE, derive_linear_pipeline, normalize_pipeline, squad_manager, validate_pipeline,
)
from squads.schemas_squad_folders import FolderAgentDraft, SquadFolderSave
from squads.schemas_squads import BlueprintValidation, SquadBlueprint, SquadMember

# Tools the workflow uses for scratchpad inspection and member handoffs.
LEAD_HANDOFF_TOOL = "read_squad_scratchpad"
MEMBER_HANDOFF_TOOL = "write_squad_scratchpad"

_KIND_BY_DEFINITION = {"prompt": "agent", "subagent": "subagent"}


class SquadArchitect:
    """Builds, validates and applies squad blueprints."""

    # --- Reading -------------------------------------------------------------------

    def get_agent_prompt(self, agent_id: str) -> str | None:
        """Return the raw prompt text for a primary agent or sub-agent."""
        clean = agent_library.normalize_agent_id(agent_id)
        definition = agent_library.definition_kind(clean)
        if definition is None:
            return None
        if definition == "prompt":
            md_path = agent_library.find_library_file(clean)
            if md_path is None:
                return None
            _, body = agent_library._read_agent_markdown(md_path)
            return body
        _, body = agent_library.parse_subagent_yaml(clean)
        return body

    def set_agent_prompt(self, agent_id: str, prompt_text: str) -> dict[str, Any]:
        """Replace the prompt body of a primary agent or sub-agent, keeping all metadata intact."""
        clean = agent_library.normalize_agent_id(agent_id)
        definition = agent_library.definition_kind(clean)
        if definition is None:
            raise FileNotFoundError(f"Agent not found: {agent_id}")
        path = agent_library._definition_file(definition, clean)
        text = path.read_text(encoding="utf-8")
        newline = "\r\n" if "\r\n" in text else "\n"
        lines = text.splitlines()
        prefix, _, layout = agent_library._split_prompt_body(definition, lines)
        body = prompt_text.splitlines()
        result = agent_library._join_prompt_body(prefix, body, layout)
        path.write_text(
            newline.join(result) + (newline if text.endswith(("\n", "\r")) else ""),
            encoding="utf-8", newline="",
        )
        return {"agent_id": clean, "saved": True}

    def describe_agent(self, agent_id: str) -> dict[str, Any] | None:
        """One node of the squad graph: identity, kind, mode, tools and delegation allow-list."""
        definition = agent_library.definition_kind(agent_id)
        if definition is None:
            return None
        assigned = agent_library.get_agent_tools(definition, agent_id)
        path = agent_library._definition_file(definition, agent_id)
        if definition == "prompt":
            profile = agent_library.load_agent_definition_from_md(agent_library.find_library_file(agent_id))
            name, description = profile.name, profile.description
        else:
            meta, _ = agent_library.parse_subagent_yaml(agent_id)
            name, description = meta.get("name") or agent_id, meta.get("description") or ""
        return {
            "id": assigned["agent_id"],
            "kind": _KIND_BY_DEFINITION[definition],
            "name": str(name),
            "description": str(description),
            "mode": assigned["mode"],
            "tools": assigned["tools"],
            "allowed_subagents": [entry["id"] for entry in assigned["subagents"]],
            "path": assigned["path"],
            "source": agent_library.definition_source(path),
            "external": not agent_library.is_builtin(path),
            "folder": agent_library.definition_folder(path),
        }

    def list_agents(self) -> list[dict[str, Any]]:
        catalog = squad_registry.list_agent_catalog()
        nodes = []
        for entry in catalog["agents"] + catalog["subagents"]:
            try:
                node = self.describe_agent(entry["id"])
            except (OSError, ValueError):
                node = None
            if node is not None:
                nodes.append(node)
        return nodes

    @staticmethod
    def library_sources() -> list[dict[str, Any]]:
        """Where agents come from (built-in folders, then extra library sources), for grouping."""
        sources, seen = [], set()
        for source in all_sources()["sources"]:
            if source["path"] in seen:
                continue
            seen.add(source["path"])
            sources.append({
                "path": source["path"],
                "name": f"{source['path']}/ (built-in)" if source["builtin"] else (source["name"] or source["path"]),
                "builtin": source["builtin"],
            })
        return sources

    def overview(self) -> dict[str, Any]:
        """Everything the Squads home screen needs in one call."""
        return {
            "squads": squad_registry.list_squads(),
            "agents": self.list_agents(),
            "tools": tool_catalog.list_tools(),
            "patterns": list(squad_registry.SQUAD_PATTERNS),
            "sources": self.library_sources(),
        }

    def get_blueprint(self, squad_id: str) -> dict[str, Any] | None:
        squad = squad_registry.get_squad(squad_id)
        if squad is None:
            return None
        return {
            "squad_id": squad["squad_id"],
            "name": squad["name"],
            "description": squad.get("description", ""),
            "pattern": squad["default_pattern"],
            "lead": self.describe_agent(squad["primary_agent"]) if squad.get("primary_agent") else None,
            "members": [self.describe_agent(member_id) for member_id in squad["subagents"]],
            "metrics": squad["metrics"],
            "dedicated_pipeline": squad["squad_id"] == CODE_SQUAD_ID,
        }

    # --- Validation ----------------------------------------------------------------

    def validate(self, blueprint: SquadBlueprint) -> BlueprintValidation:
        errors: list[str] = []
        warnings: list[str] = []
        known_tools = {meta["name"] for meta in tool_catalog.list_tools()}

        if blueprint.lead is not None:
            lead = self._describe_or_none(blueprint.lead.agent_id)
            if lead is None:
                errors.append(f"Lead agent not found: {blueprint.lead.agent_id}")
            elif lead["kind"] != "agent":
                errors.append(f"The lead must be a primary agent from library/, not a sub-agent: {lead['id']}")
        else:
            lead = None

        member_ids = [member.agent_id for member in blueprint.members]
        if len(set(member_ids)) != len(member_ids):
            errors.append("Squad members must not contain duplicates.")
        if blueprint.lead is not None and blueprint.lead.agent_id in member_ids:
            errors.append("The lead cannot also be a squad member.")
        members = {}
        for member_id in member_ids:
            node = self._describe_or_none(member_id)
            if node is None:
                errors.append(f"Member not found: {member_id}")
            elif node["kind"] != "subagent":
                errors.append(f"Squad member must be a sub-agent, not a primary agent: {member_id}")
            else:
                members[member_id] = node

        nodes_to_check = [blueprint.lead, *blueprint.members] if blueprint.lead else list(blueprint.members)
        for node_spec in nodes_to_check:
            unknown = [tool for tool in node_spec.tools or [] if tool not in known_tools]
            if unknown:
                errors.append(f"{node_spec.agent_id}: unknown tools {', '.join(unknown)}")

        if blueprint.lead_delegates:
            errors.append("Squad runs are orchestrated in order; dynamic agent delegation is disabled.")
        if blueprint.lead is None and not member_ids:
            errors.append("A squad must have at least a lead or members.")
        elif blueprint.lead is not None and not member_ids:
            warnings.append("No members: the lead will answer alone after an empty scratchpad barrier.")
        elif blueprint.lead is None:
            warnings.append("No lead agent: the last member's output will be the final answer (no synthesis step).")

        if lead is not None:
            lead_tools = self._final_tools(blueprint.lead, lead)
            if LEAD_HANDOFF_TOOL not in lead_tools:
                warnings.append(f"The lead has no {LEAD_HANDOFF_TOOL}, so it cannot read member handoffs.")
            if lead_tools and lead["mode"] != "agent":
                warnings.append("The lead is in chat mode; it will be switched to agent mode so its tools run.")
        for member_id, node in members.items():
            spec = next(m for m in blueprint.members if m.agent_id == member_id)
            tools = self._final_tools(spec, node)
            if node["kind"] == "subagent" and MEMBER_HANDOFF_TOOL not in tools:
                warnings.append(f"{member_id} has no {MEMBER_HANDOFF_TOOL}, so its result will not reach the lead.")
        return BlueprintValidation(ok=not errors, errors=errors, warnings=warnings)

    # --- Applying ------------------------------------------------------------------

    def save_blueprint(self, blueprint: SquadBlueprint) -> dict[str, Any]:
        """Register or update the squad, then write each member's tools and the lead's allow-list."""
        validation = self.validate(blueprint)
        if not validation.ok:
            raise ValueError("; ".join(validation.errors))

        pattern = squad_registry.normalize_pattern(blueprint.pattern)
        primary_agent_id = blueprint.lead.agent_id if blueprint.lead else ""
        member_ids = [member.agent_id for member in blueprint.members]
        if blueprint.squad_id:
            squad = squad_registry.update_squad(
                blueprint.squad_id,
                name=blueprint.name,
                description=blueprint.description,
                primary_agent=primary_agent_id,
                subagents=member_ids,
                default_pattern=pattern,
                max_parallel=1,
            )
            if squad is None:
                raise LookupError(f"Squad not found: {blueprint.squad_id}")
        else:
            squad = squad_registry.create_squad(
                blueprint.name, blueprint.description, primary_agent_id,
                member_ids, pattern, 1,
            )

        for spec in blueprint.members:
            if spec.tools is not None:
                self._write_tools(spec.agent_id, spec.tools)
        self._apply_lead(blueprint)
        return {
            "blueprint": self.get_blueprint(squad["squad_id"]),
            "warnings": validation.warnings,
        }

    def _apply_lead(self, blueprint: SquadBlueprint) -> None:
        """Persist explicit lead tool changes; the orchestrator controls all squad handoffs."""
        if blueprint.lead is None or blueprint.lead.tools is None:
            return
        lead = self.describe_agent(blueprint.lead.agent_id)
        tools = self._final_tools(blueprint.lead, lead)
        agent_library.set_agent_tools(
            "prompt", lead["id"], tools, mode="agent" if tools else None
        )

    @staticmethod
    def _final_tools(spec: SquadMember, node: dict[str, Any]) -> list[str]:
        return list(spec.tools) if spec.tools is not None else list(node["tools"])

    def _describe_or_none(self, agent_id: str) -> dict[str, Any] | None:
        try:
            return self.describe_agent(agent_id)
        except (OSError, ValueError):
            return None

    def _write_tools(self, agent_id: str, tools: list[str]) -> dict[str, Any]:
        kind = agent_library.definition_kind(agent_id)
        if kind is None:
            raise FileNotFoundError(f"Agent not found: {agent_id}")
        known_tools = {meta["name"] for meta in tool_catalog.list_tools()}
        unknown = [tool for tool in tools if tool not in known_tools]
        if unknown:
            raise ValueError(f"Unknown tools: {', '.join(unknown)}")
        agent_library.set_agent_tools(kind, agent_id, tools, mode="agent" if tools else None)
        return self.describe_agent(agent_id)

    def attach_tool(self, agent_id: str, tool: str) -> dict[str, Any]:
        node = self.describe_agent(agent_id)
        if node is None:
            raise FileNotFoundError(f"Agent not found: {agent_id}")
        if tool in node["tools"]:
            return node
        return self._write_tools(agent_id, [*node["tools"], tool])

    def detach_tool(self, agent_id: str, tool: str) -> dict[str, Any]:
        node = self.describe_agent(agent_id)
        if node is None:
            raise FileNotFoundError(f"Agent not found: {agent_id}")
        return self._write_tools(agent_id, [name for name in node["tools"] if name != tool])

    def create_member(self, kind: str, agent_id: str, name: str, description: str = "",
                      folder: str | None = None) -> dict[str, Any]:
        """Scaffold a new primary agent (.md) or sub-agent (.yaml) in library/<folder>/
        (default folder 'uncategorized')."""
        if kind == "agent":
            created = agent_management.scaffold_agent(agent_id, name, description, mode="agent", folder=folder)
            return self.describe_agent(created["agent_id"])
        if kind == "subagent":
            created = squad_registry.create_subagent(agent_id, name, description, folder=folder)
            return self.describe_agent(created.get("subagent_id") or agent_id)
        raise ValueError(f"Unknown member kind: {kind}")

    # --- Squad folders (library/squads/<id>/) ----------------------------------------

    DEFAULT_MODEL = "qwen2.5-coder:14b"
    _MODEL_PATTERN = re.compile(r"^[A-Za-z0-9._:/-]{1,100}$")
    # Markdown frontmatter is read by a line parser that strips quotes but does not unescape.
    _UNSAFE_LABEL = re.compile(r'["\\\r\n]')

    def list_folders(self) -> list[dict[str, Any]]:
        """Every squad folder with its registry state: what the Squad folders page lists."""
        folders = squad_manager.list_squads()
        squads = {squad["squad_id"]: squad for squad in squad_registry.list_squads()}
        builtin = squad_manager.builtin_ids()
        for entry in folders:
            squad = squads.get(entry["id"])
            entry["registered"] = squad is not None
            entry["builtin"] = entry["id"] in builtin
            entry["dedicated_pipeline"] = entry["id"] == CODE_SQUAD_ID
            entry["health"] = squad["metrics"]["last_status"] if squad else ""
            if squad and not entry["has_definition"]:
                entry.update({
                    "name": squad["name"], "description": squad.get("description", ""),
                    "pattern": squad["default_pattern"], "lead": squad.get("primary_agent", ""),
                    "members": len(squad.get("subagents", [])),
                })
        return folders

    def create_folder(self, name: str, description: str = "") -> dict[str, Any]:
        """A new, empty squad folder; refuses an id a registry-only squad already uses."""
        squad_id = squad_manager.slug(name)
        if squad_id and squad_registry.get_squad(squad_id) and not squad_manager.folder(squad_id).exists():
            raise ValueError(f"A registered squad already uses the id '{squad_id}'; choose another name.")
        return squad_manager.create_squad(name, description)

    def folder_detail(self, squad_id: str) -> dict[str, Any]:
        """A squad folder for the builder: its definition, pipeline and each node with its prompt."""
        folder = squad_manager.folder(squad_id)
        if not folder.is_dir():
            raise FileNotFoundError(f"Squad folder not found: {squad_id}")
        data = squad_manager.read_definition(squad_id) or {}
        registered = squad_registry.get_squad(squad_id)
        if data.get("pattern"):
            definition = dict(data)
        else:
            source = registered or {}
            definition = {
                "version": 1, "id": squad_id,
                "name": data.get("name") or source.get("name") or squad_id,
                "description": data.get("description", source.get("description", "")),
                "objective": "", "pattern": source.get("default_pattern", ""),
                "lead": source.get("primary_agent", ""), "members": list(source.get("subagents", [])),
            }
        lead = str(definition.get("lead") or "")
        members = [str(member) for member in definition.get("members") or []]
        stored = definition.get("pipeline")
        pipeline = normalize_pipeline(stored) if isinstance(stored, dict) else derive_linear_pipeline(members)
        nodes = {}
        with library_sources.prefer_folder(folder):
            for agent_id in [agent for agent in [lead, *members] if agent]:
                nodes[agent_id] = self._folder_node(folder, agent_id)
        return {
            "squad": {**definition, "pipeline": pipeline},
            "has_definition": bool(data.get("pattern")),
            "registered": registered is not None,
            "builtin": squad_id in squad_manager.builtin_ids(),
            "dedicated_pipeline": squad_id == CODE_SQUAD_ID,
            "pipeline_errors": validate_pipeline(pipeline, lead, members, micro_ids(squad_id), NOVOUS_STEP_IDS)
            if (lead or members) else [],
            "nodes": nodes,
            "version": squad_manager.definition_version(squad_id),
            "draft": squad_manager.read_draft(squad_id),
        }

    def step_code(self, step_id: str) -> dict[str, Any]:
        """The Python a Novous step runs, for the builder's "View Python code": a standalone step's
        module and the package modules it uses, or the LeadPattern methods of a built-in one."""
        step_id = str(step_id or "").strip()
        name = NOVOUS_STEP_INFO.get(step_id, (step_id, ""))[0]
        module = novous_steps.get(step_id)
        if module is not None:
            files = [{"path": path.relative_to(REPO_ROOT).as_posix(), "code": path.read_text(encoding="utf-8")}
                     for path in novous_steps.source_files(step_id)]
            return {"id": step_id, "name": name, "standalone": True, "files": files,
                    "note": "Standalone module: standard library only, no Novous imports, so it can be copied "
                            "out with the squad. Novous calls run() with the run's data."}
        if step_id in BUILT_IN_STEP_CODE or step_id in PROGRAMMATIC_SQUAD_STEPS:
            owner, names = (LeadPattern, BUILT_IN_STEP_CODE[step_id]) if step_id in BUILT_IN_STEP_CODE \
                else (SequentialPattern, (PROGRAMMATIC_SQUAD_STEPS[step_id],))
            parts = []
            for method in names:
                lines, start = inspect.getsourcelines(getattr(owner, method))
                parts.append(f"# {owner.__name__}.{method} (line {start})\n{textwrap.dedent(''.join(lines)).rstrip()}")
            path = Path(inspect.getsourcefile(owner)).resolve().relative_to(REPO_ROOT).as_posix()
            return {"id": step_id, "name": name, "standalone": False,
                    "files": [{"path": path, "code": "\n\n\n".join(parts) + "\n"}],
                    "note": f"Built into Novous ({owner.__name__} in {path}); it uses Novous services, so it is "
                            "not a standalone module yet."}
        raise FileNotFoundError(f"No Python code is registered for the step '{step_id}'.")

    def _folder_node(self, folder: Path, agent_id: str) -> dict[str, Any]:
        if agent_id in NOVOUS_STEP_IDS:
            name, role = NOVOUS_STEP_INFO.get(agent_id, (agent_id, ""))
            return {"id": agent_id, "kind": "programmatic", "name": name, "in_folder": False,
                    "description": role}
        node = self._describe_or_none(agent_id)
        if node is None:
            return {"id": agent_id, "missing": True}
        kind = agent_library.definition_kind(agent_id)
        path = agent_library._definition_file(kind, agent_id)
        if kind == "prompt":
            extras = agent_library.load_agent_definition_from_md(path)
            model, settings = extras.model, extras.extras
            skills = [*(settings.get("skills") or []), *(settings.get("skills_unknown") or [])]
        else:
            settings = agent_library.parse_subagent_yaml(agent_id)[0]
            model = str(settings.get("model") or "")
            skills = squad_skills.skill_ids(settings.get("skills"))
        return {
            **node, "model": model, "prompt": self.get_agent_prompt(agent_id) or "",
            "in_folder": path.parent.resolve() == folder.resolve(),
            # Tool-use settings, shown and edited in the Squad Prompt Starter's Setup tab.
            "remind_every_turn": bool(settings.get("remind_every_turn", False)),
            "tool_reminder": str(settings.get("tool_reminder") or ""),
            "require_tool_call": bool(settings.get("require_tool_call", False)),
            # Squad skills (squad_skills component), edited in the agent inspector.
            "skills": skills,
            "required_commands": [str(name) for name in settings.get("required_commands") or []
                                  if isinstance(settings.get("required_commands"), list)],
        }

    def save_folder(self, squad_id: str, draft: SquadFolderSave) -> dict[str, Any]:
        """Save the whole squad-builder draft: validate everything, write the agent files and then
        squad.json. A failure part-way restores every file this call changed or created."""
        folder = squad_manager.folder(squad_id)
        if squad_id == CODE_SQUAD_ID:
            raise ValueError("code-squad runs its own plan/build/test/fix pipeline and cannot be redefined here.")
        plan, pipeline = self._plan_folder_save(folder, draft)
        member_ids = [member.agent_id for member in draft.members]
        removed = self._removed_agents(squad_id, {draft.lead.agent_id, *member_ids})
        created: list[Path] = []
        backups: dict[Path, bytes] = {}
        created_folder = not folder.exists()
        definition_path = folder / DEFINITION_FILE
        try:
            folder.mkdir(parents=True, exist_ok=True)
            if definition_path.exists():
                backups[definition_path] = definition_path.read_bytes()
            with library_sources.prefer_folder(folder):
                for kind, agent, path, exists, source in plan:
                    if exists:
                        backups[path] = path.read_bytes()
                        self._update_agent_file(kind, path, agent)
                    elif source is not None:
                        # A renamed agent: its file is copied to the new id with every setting it has,
                        # then updated; the old file moves to the trash once squad.json is saved.
                        with path.open("xb") as handle:
                            created.append(path)
                            handle.write(source.read_bytes())
                        self._update_agent_file(kind, path, agent, set_id=True)
                    else:
                        self._create_agent_file(kind, path, agent)
                        created.append(path)
                    agent_library.set_agent_tools(kind, agent.agent_id, list(agent.tools), mode="agent")
                    self._check_agent_file(kind, path, agent)
                squad_registry._validate_definition(draft.name, draft.lead.agent_id, member_ids)
            if definition_path not in backups:
                created.append(definition_path)
            squad_manager.write_definition(squad_id, {
                "name": draft.name.strip(),
                "description": draft.description.strip(),
                "objective": draft.objective.strip(),
                "pattern": "lead",
                "lead": draft.lead.agent_id,
                "members": member_ids,
                "pipeline": pipeline,
                **({"knowledge_branch": draft.knowledge_branch.strip()} if draft.knowledge_branch.strip() else {}),
            })
        except Exception:
            for path, content in backups.items():
                path.write_bytes(content)
            for path in reversed(created):
                path.unlink(missing_ok=True)
            if created_folder and folder.is_dir() and not any(folder.iterdir()):
                folder.rmdir()
            raise
        removed_files = self._trash_removed_agents(squad_id, folder, removed)
        squad_manager.delete_draft(squad_id)  # the unsaved work is now the saved squad
        return {**self.folder_detail(squad_id), "removed_files": removed_files}

    @staticmethod
    def _removed_agents(squad_id: str, kept: set[str]) -> list[str]:
        """Agents the saved definition had (Lead or member) that this save leaves out."""
        try:
            previous = squad_manager.read_definition(squad_id) or {}
        except ValueError:
            return []
        if not previous.get("pattern"):
            return []
        before = [previous.get("lead"), *(previous.get("members") or [])]
        return [agent_id for agent_id in dict.fromkeys(before)
                if isinstance(agent_id, str) and agent_id and agent_id not in kept]

    def _trash_removed_agents(self, squad_id: str, folder: Path, removed: list[str]) -> list[dict[str, str]]:
        """Runs after squad.json is saved. Files of removed agents in this squad's folder move to
        library/.trash, except in built-in squads or while another squad still uses the agent."""
        if not removed:
            return []
        builtin = squad_id in squad_manager.builtin_ids()
        users = self._other_squad_users(squad_id)
        results = []
        for agent_id in removed:
            for path in (folder / f"{agent_id}.md", folder / f"{agent_id}.yaml"):
                if not path.is_file():
                    continue
                entry = {"agent_id": agent_id, "file": path.name}
                if builtin:
                    entry["kept"] = "built-in squads keep their agent files"
                elif agent_id in users:
                    entry["kept"] = f"squad '{users[agent_id]}' still uses it"
                else:
                    try:
                        entry["trash"] = squad_manager.trash_file(squad_id, path)
                    except (OSError, ValueError) as exc:
                        entry["kept"] = f"it could not be moved ({exc})"
                results.append(entry)
        return results

    @staticmethod
    def _other_squad_users(squad_id: str) -> dict[str, str]:
        """Agent id -> the first other squad that uses it, as Lead or member."""
        users: dict[str, str] = {}
        for squad in squad_registry.list_squads():
            if squad["squad_id"] != squad_id:
                for agent_id in [squad.get("primary_agent"), *squad.get("subagents", [])]:
                    users.setdefault(agent_id, squad["squad_id"])
        return users

    def _rename_source(self, folder: Path, kind: str, agent: FolderAgentDraft, ids: list[str]) -> tuple[Path | None, str]:
        """The saved file a renamed agent comes from, or why it cannot be renamed."""
        old_id = agent.renamed_from or ""
        squad_id = folder.name
        if not agent_management._ID_PATTERN.match(old_id):
            return None, f"'{old_id}' is not a valid agent id to rename from."
        source = folder / f"{old_id}{'.md' if kind == 'prompt' else '.yaml'}"
        if not source.is_file():
            return None, f"'{old_id}' has no file in this squad's folder, so it cannot be renamed here."
        if squad_id in squad_manager.builtin_ids():
            return None, "built-in squads keep their agent ids."
        if old_id in ids:
            return None, f"'{old_id}' is still an agent in this squad, so its file cannot be renamed."
        user = self._other_squad_users(squad_id).get(old_id)
        if user:
            return None, f"squad '{user}' also uses '{old_id}', so it keeps its id."
        return source, ""

    def _plan_folder_save(self, folder: Path, draft: SquadFolderSave) -> tuple[list[tuple], dict[str, Any]]:
        """Check the whole draft before anything is written; every problem is reported at once."""
        errors: list[str] = []
        agents = [("prompt", draft.lead), *(("subagent", member) for member in draft.members)]
        ids = [agent.agent_id for _, agent in agents]
        repeated = sorted({agent_id for agent_id in ids if ids.count(agent_id) > 1})
        if repeated:
            errors.append(f"Each agent id may appear once (the lead is not a member): {', '.join(repeated)}.")
        if not draft.name.strip():
            errors.append("Squad name is required.")
        plan = []
        renamed: set[str] = set()
        for kind, agent in agents:
            label = "Lead" if kind == "prompt" else f"Member '{agent.agent_id}'"
            if not agent_management._ID_PATTERN.match(agent.agent_id):
                errors.append(f"{label}: ids use lowercase letters, digits, '-' or '_' (max 64).")
                continue
            if not agent.name.strip():
                errors.append(f"{label}: a name is required.")
            if self._UNSAFE_LABEL.search(agent.name) or self._UNSAFE_LABEL.search(agent.description):
                errors.append(f"{label}: names and descriptions cannot contain double quotes, backslashes or line breaks.")
            if agent.model and not self._MODEL_PATTERN.match(agent.model):
                errors.append(f"{label}: '{agent.model}' is not a valid model name.")
            if len(set(agent.tools)) != len(agent.tools):
                errors.append(f"{label}: tools must not repeat.")
            if "call_subagent" in agent.tools:
                errors.append(f"{label}: call_subagent is not allowed; Novous starts squad agents itself.")
            unknown = tool_catalog.unknown_tool_names([tool for tool in agent.tools if tool != "call_subagent"])
            if unknown:
                errors.append(f"{label}: unregistered tools {', '.join(unknown)}.")
            wants_reminder = bool(agent.remind_every_turn) or bool((agent.tool_reminder or "").strip())
            if kind == "subagent" and agent.agent_id in NOVOUS_STEP_IDS:
                if agent.tools:
                    errors.append(f"{label} is a programmatic step and takes no tools.")
                if wants_reminder or agent.require_tool_call:
                    errors.append(f"{label} is a programmatic step and takes no reminder or tool settings.")
                if agent.skills:
                    errors.append(f"{label} is a programmatic step and takes no skills.")
                continue
            errors.extend(self._skill_problems(label, kind, agent))
            if agent.require_tool_call and kind == "prompt":
                errors.append(f"{label}: the Lead has no tools, so it cannot require a tool call.")
            elif agent.require_tool_call and not agent.tools and not squad_skills.skill_ids(agent.skills or []):
                # Skills count: they bring the run_skill tool.
                errors.append(f"{label}: 'Require a tool call' needs at least one tool (or a skill).")
            local = folder / f"{agent.agent_id}{'.md' if kind == 'prompt' else '.yaml'}"
            source = None
            if agent.renamed_from and agent.renamed_from != agent.agent_id:
                source, problem = self._rename_source(folder, kind, agent, ids)
                if not problem and agent.renamed_from in renamed:
                    problem = f"'{agent.renamed_from}' is renamed twice in this save."
                if problem:
                    errors.append(f"{label}: {problem}")
                    continue
                renamed.add(agent.renamed_from)
            other = (agent_library.find_subagent_file if kind == "prompt" else agent_library.find_library_file)(agent.agent_id)
            if other is not None:
                wanted = "an agent (.md)" if kind == "prompt" else "a sub-agent (.yaml)"
                errors.append(f"{label}: '{agent.agent_id}' already exists as {agent_library.display_path(other)}; "
                              f"it must be {wanted}.")
                continue
            exists = local.is_file()
            if exists and source is not None:
                errors.append(f"{label}: '{agent.agent_id}' already has a file in this squad's folder; choose another id.")
                continue
            if not exists:
                elsewhere = (agent_library.find_library_file if kind == "prompt" else agent_library.find_subagent_file)(agent.agent_id)
                if elsewhere is not None:
                    errors.append(f"{label}: id '{agent.agent_id}' is already used by "
                                  f"{agent_library.display_path(elsewhere)}; choose another id.")
                    continue
                if source is None and not (agent.prompt or "").strip():
                    errors.append(f"{label}: a new agent needs a prompt.")
            plan.append((kind, agent, local, exists, source))
        member_ids = [member.agent_id for member in draft.members]
        raw = draft.pipeline.model_dump() if draft.pipeline else derive_linear_pipeline(member_ids)
        pipeline = normalize_pipeline(raw)
        errors.extend(validate_pipeline(pipeline, draft.lead.agent_id, member_ids, micro_ids(folder.name),
                                        NOVOUS_STEP_IDS))
        if errors:
            raise ValueError("; ".join(dict.fromkeys(errors)))
        return plan, pipeline

    def _create_agent_file(self, kind: str, path: Path, agent: FolderAgentDraft) -> None:
        model = agent.model or self.DEFAULT_MODEL
        name, description = " ".join(agent.name.split()), " ".join(agent.description.split())
        body = (agent.prompt or "").strip("\n")
        if kind == "prompt":
            text = "\n".join([
                "---", f"id: {agent.agent_id}", f"name: {json.dumps(name, ensure_ascii=False)}",
                f"description: {json.dumps(description, ensure_ascii=False)}", "mode: agent",
                f"model: {json.dumps(model)}", "environment: workspace", "version: 1", "tools: []", "---",
                "", body, "",
            ])
        else:
            text = self._render_subagent(self._with_tool_settings({
                "id": agent.agent_id, "name": name, "description": description, "type": "subagent",
                "mode": "agent", "model": model, "environment": "workspace", "version": 1, "tools": [],
            }, agent), body)
        with path.open("x", encoding="utf-8", newline="") as handle:
            handle.write(text)

    def _update_agent_file(self, kind: str, path: Path, agent: FolderAgentDraft, set_id: bool = False) -> None:
        """Update name, description, model and prompt (and the id, for a renamed agent's copied file)."""
        name, description = " ".join(agent.name.split()), " ".join(agent.description.split())
        text = path.read_text(encoding="utf-8")
        if kind == "subagent":
            data = yaml.safe_load(text) or {}
            if not isinstance(data, dict):
                raise ValueError(f"Sub-agent definition must be a YAML mapping: {path.name}")
            body = str(data.pop("prompt", "") or "")
            data.update({"id": agent.agent_id, "name": name, "description": description})
            if agent.model:
                data["model"] = agent.model
            data = self._with_tool_settings(data, agent)
            prompt = body if agent.prompt is None else agent.prompt.strip("\n")
            path.write_text(self._render_subagent(data, prompt), encoding="utf-8", newline="")
            return
        newline = "\r\n" if "\r\n" in text else "\n"
        lines = text.splitlines()
        if set_id:
            start, end = agent_library._yaml_bounds("prompt", lines)
            lines = agent_library._replace_top_level_key(lines, start, end, "id", [f"id: {agent.agent_id}"])
        fields = [("name", name), ("description", description)] + ([("model", agent.model)] if agent.model else [])
        for key, value in fields:
            start, end = agent_library._yaml_bounds("prompt", lines)
            lines = agent_library._replace_top_level_key(lines, start, end, key, [f"{key}: {json.dumps(value, ensure_ascii=False)}"])
        if agent.prompt is not None:
            prefix, _, layout = agent_library._split_prompt_body("prompt", lines)
            lines = agent_library._join_prompt_body(prefix, ["", *agent.prompt.strip("\n").splitlines()], layout)
        path.write_text(newline.join(lines) + newline, encoding="utf-8", newline="")

    @staticmethod
    def _with_tool_settings(data: dict[str, Any], agent: FolderAgentDraft) -> dict[str, Any]:
        """A sub-agent's YAML with the draft's tool-use settings; a setting left as None is kept."""
        data = dict(data)
        if agent.remind_every_turn is not None:
            data["remind_every_turn"] = bool(agent.remind_every_turn)
        if agent.tool_reminder is not None:
            reminder = agent.tool_reminder.strip()
            if reminder:
                data["tool_reminder"] = reminder
            else:
                data.pop("tool_reminder", None)
        if agent.require_tool_call is not None:
            data["require_tool_call"] = bool(agent.require_tool_call)
        if agent.skills is not None:
            skills = squad_skills.skill_ids(agent.skills)
            if skills:
                data["skills"] = skills
            else:
                data.pop("skills", None)
        if agent.required_commands is not None:
            commands = [name.strip() for name in agent.required_commands if name.strip()]
            if commands:
                data["required_commands"] = commands
            else:
                data.pop("required_commands", None)
        return data

    @staticmethod
    def _skill_problems(label: str, kind: str, agent: FolderAgentDraft) -> list[str]:
        """Squad skills go on sub-agents only, each from a kind folder sub-agents may use (squad/ or
        subagents/), and each must be a skill that can run."""
        ids = squad_skills.skill_ids(agent.skills or [])
        if not ids:
            if agent.required_commands and agent.skills is not None:
                return [f"{label}: required_commands lists skill commands, but the agent has no skills."]
            return []
        if kind == "prompt":
            return [f"{label}: the Lead decides the steps and has no tools, so it cannot run skills; "
                    "give them to the sub-agent that does the work."]
        skills, unknown, refused = skills_host.find(ids, "subagent")
        problems = []
        if unknown:
            known = ", ".join(sorted(squad_skills.all_skills(skills_host.root))) or "none"
            problems.append(f"{label}: there is no skill {', '.join(unknown)} in library/skills-for-agents "
                            f"(the skills: {known}).")
        if refused:
            kinds = " or ".join(f"{item}/" for item in squad_skills.allowed_kinds("subagent"))
            problems.append(f"{label}: {', '.join(refused)} {'is' if len(refused) == 1 else 'are'} not for sub-agents; "
                            f"a sub-agent takes skills from {kinds}.")
        problems += [f"{label}: the skill {skill.id} cannot run until its problems are fixed: {'; '.join(skill.problems)}"
                     for skill in skills if skill.problems]
        if agent.required_commands and not problems:
            problems += [f"{label}: required_commands: {problem}"
                         for problem in squad_skills.command_problems(skills, agent.required_commands)]
        return problems

    @staticmethod
    def _render_subagent(meta: dict[str, Any], body: str) -> str:
        """Sub-agent YAML with the prompt as a literal block when that round-trips exactly."""
        head = yaml.safe_dump(meta, sort_keys=False, allow_unicode=True, default_flow_style=False)
        text = head + "prompt: |\n" + "".join(f"  {line}\n" if line else "\n" for line in body.splitlines())
        try:
            parsed = yaml.safe_load(text)
        except yaml.YAMLError:
            parsed = None
        if isinstance(parsed, dict) and str(parsed.get("prompt") or "").rstrip("\n") == body.rstrip("\n"):
            return text
        return yaml.safe_dump({**meta, "prompt": body}, sort_keys=False, allow_unicode=True, default_flow_style=False)

    @staticmethod
    def _check_agent_file(kind: str, path: Path, agent: FolderAgentDraft) -> None:
        """Read the written file back the way a run will load it."""
        if kind == "prompt":
            profile = agent_library.load_agent_definition_from_md(path)
            agent_id, name = profile.id, profile.name
            prompt = agent_library._read_agent_markdown(path)[1]
        else:
            data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            agent_id, name, prompt = data.get("id"), data.get("name"), data.get("prompt")
        if agent_id != agent.agent_id or name != " ".join(agent.name.split()):
            raise ValueError(f"{path.name} did not read back with the saved id and name.")
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError(f"{path.name} has no prompt after saving.")

    def delete_folder(self, name_or_id: str) -> dict[str, Any]:
        """Move a squad folder to the trash and drop its registry entry. Refused for built-in squads
        and while another squad still uses an agent stored in this folder."""
        squad_id = squad_manager.resolve(name_or_id)
        if squad_id is None:
            raise FileNotFoundError(f"Squad not found: {name_or_id}")
        if squad_id in squad_manager.builtin_ids():
            raise ValueError(f"'{squad_id}' is a built-in squad and cannot be deleted.")
        folder = squad_manager.folder(squad_id)
        users = [
            f"{squad['squad_id']} uses {agent_id}"
            for squad in squad_registry.list_squads() if squad["squad_id"] != squad_id
            for agent_id in [squad.get("primary_agent"), *squad.get("subagents", [])]
            if agent_id and ((folder / f"{agent_id}.md").is_file() or (folder / f"{agent_id}.yaml").is_file())
        ]
        if users:
            raise ValueError(f"Other squads use agents stored in '{squad_id}': {'; '.join(users)}.")
        result = squad_manager.delete_squad(squad_id)
        result["unregistered"] = squad_registry.forget(squad_id)
        return result


squad_architect = SquadArchitect()
