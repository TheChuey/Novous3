# Agent library

One folder for every prompt: primary agents are `.md` files, sub-agents are `.yaml` files.

- `squads/<squad>/` - the lead and members of one squad.
- `agents/<name>/` - a standalone agent plus the sub-agents it calls.
- `uncategorized/` - anything not filed yet (new prompts are saved here by default).

Ids are global. A sub-agent may be copied into every folder that uses it; when an agent
or squad runs, the copy in its own folder is used first ("nearest copy wins"). Add a
comment at the top of each copy saying who uses it.

Extra folders anywhere on disk can be added in `library_paths.json` (Inventory -> Sources).
