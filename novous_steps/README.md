# Novous steps

This component checks what models produce, using plain Python. Novous imports **`novous_steps.interface`** and nothing else. The component never imports Novous: Novous passes in whatever the component needs.

## Modules

| Module | What it holds |
| --- | --- |
| `contract.py` | The data each side passes: `StepInput`, `StepOutput`, `ToolResult`, `ToolSpec`, `ToolCall`, `Verdict` and `BridgeRun`. It also holds the error policy `POLICY`. |
| `toolspec.py` | Reads what a tool promises from its signature and docstring: allowed values (`source: wikipedia (…), wikidata (…)`) and the return shape (`Returns JSON: {query, results: [{title, url}], error?}`). |
| `checks.py` | Three deterministic checks. Each returns a `Verdict`:<br>• `check_input`: the arguments match the docstring;<br>• `check_output`: the output matches the documented shape;<br>• `check_claims`: a model's quotes, links and numbers are in the real output. |
| `bridge.py` | The micro agent ↔ Python exchange (`run_micro_tool`) and Python steps under the policy (`run_step`). |
| `interface.py` | The only entry point. |
| `steps/` | Built-in pipeline steps: Check citations, Build references, and their shared citation code (`citations.py`). |

## The bridge: a micro agent and Python

The micro agent sends only two JSON messages. Each is forced by a JSON schema:

```
{"tool": "<name>", "args": {...}}          run this tool
{"answer": "...", "quotes": ["..."]}       my answer, and the exact words of the result it rests on
```

Python replies with one message shape:

```
{"status": "pass" | "fail", "problems": [...], "result": "<tool output, capped>"}
```

`run_micro_tool(task, specs, ask, call_tool)` runs these steps in order:

1. Ask for a tool call.
2. Check its input.
3. Call the tool.
4. Check the output.
5. Ask for the answer.
6. Check the answer's claims.

When a check fails, its problems go back to the micro agent and it tries again. The result is a `BridgeRun`: a verdict, the answer, the tool call and a trace of every step.

Novous's side is `StepsHost` in `orchestration/logic_orchestration.py`. It provides:
- `ask`: an Ollama call with a JSON schema;
- `call_tool`: the tool catalog;
- `spec`: a tool's docstring and signature.

To try the bridge, send a request to `POST /api/orchestration/micro/tool-check` with a body like `{"task": "...", "tools": ["factual_lookup"], "model": "optional"}`.

## Error policy, in one place for now

`contract.POLICY = {"attempts": 2, "on_exhausted": "error"}`

- **`fail`**: a check found problems that another attempt may fix.
- **`error`**: every attempt failed, or something broke, such as bad JSON or a tool or step that raised.
- **A Python step** that raises is retried. A step that returns `ok=False` is not retried: the work failed, and the squad's own loop sends it back.

Later, the micro agents component will pass its own policy for each micro agent or script.

## The rule: standalone

Modules here import only the Python standard library and each other, never Novous code. `tests/test_novous_steps.py` checks the whole package. This means the package, the squad folders and a small host can later be copied out as a standalone system.

## Adding a pipeline step

1. Add a module in `steps/` that defines:
   - `STEP_ID` and `NAME`;
   - `ROLE`, the line the Lead reads;
   - `SUMMARY`, the line the builder shows;
   - `KIND`, either `"check"` or `"rewrite"`;
   - `run(step: StepInput) -> StepOutput`.

   It imports the contract with `from ..contract import …`.
2. Optionally, add `brief(tool_results)` and `BRIEF_TITLE`, and `PROBLEMS_TITLE`.
3. Register the step in `STEPS` in `interface.py`.
4. Add the step to `NOVOUS_STEPS` in `frontend/static/js/squads/pipeline_model.js`, so it can be added from the builder.

The builder's **View Python code** button shows the step's module and every package module it imports.

## Tests

- `tests/test_novous_steps.py`: the citation steps and the standalone rule.
- `tests/test_novous_steps_bridge.py`: the docstring reader, the checks, the bridge, the policy and the route.
