"""Open a page in a headless browser and report what it really does. Shared, identical, by the css-validation and
javascript-validation skills (a test keeps the two copies the same).

Two parts:
- render(request) runs in the skill's own Python: it finds a Python that has Playwright (this one, else the base
  interpreter of a virtual environment), runs this file there in its own process with a clean environment and a
  time limit, and returns the result as a dict. It never raises: a problem comes back as {"problem": "..."}.
- Run as a script (python _render.py <request.json>), it does the browser work and prints one JSON line.

A request is {"page": "<path of index.html>", "tasks": [...]}; each task is one of
  {"kind": "layout", "widths": [375, 768, 1280], "root_vars": ["--np-bg"]}
  {"kind": "behaviour", "name": "<name>", "viewport": 1280, "source": "<async function (h) { ... }>"}
  {"kind": "screenshot", "width": 1280, "height": 900, "path": "<png>", "max_height": 2400}
and the answer is {"tasks": [one result per task], "console": [...], "page_errors": [...], "failed": [...],
"started": "<data-np-started of the first load>"}.
"""
import json
import os
import re
import subprocess
import sys
import tempfile
from pathlib import Path

TIME_LIMIT = 90
KEEP = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATH", "PATHEXT", "LOCALAPPDATA", "APPDATA", "TEMP", "TMP", "USERPROFILE",
        "HOME", "PLAYWRIGHT_BROWSERS_PATH", "XDG_CACHE_HOME", "DISPLAY")


# --- the caller's side ------------------------------------------------------------------------------------------
def _has_playwright(python: str, env: dict) -> bool:
    try:
        done = subprocess.run([python, "-I", "-c", "import playwright.sync_api"], capture_output=True, env=env,
                              timeout=30)
        return done.returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def browser_python(env: dict) -> str:
    """A Python that can import Playwright, or ""."""
    for python in dict.fromkeys([sys.executable, getattr(sys, "_base_executable", "") or ""]):
        if python and Path(python).is_file() and _has_playwright(python, env):
            return python
    return ""


def render(request: dict) -> dict:
    env = {name: os.environ[name] for name in KEEP if os.environ.get(name)}
    python = browser_python(env)
    if not python:
        return {"problem": "Playwright is not installed for this Python or its base Python, so the page cannot be "
                           "opened in a browser"}
    with tempfile.TemporaryDirectory(prefix="novous-render-") as folder:
        path = Path(folder) / "request.json"
        path.write_text(json.dumps(request), encoding="utf-8")
        try:
            done = subprocess.run([python, "-I", str(Path(__file__).resolve()), str(path)], capture_output=True,
                                  text=True, encoding="utf-8", errors="replace", env=env, timeout=TIME_LIMIT)
        except subprocess.TimeoutExpired:
            return {"problem": f"the browser did not finish within {TIME_LIMIT} seconds"}
    for line in reversed(done.stdout.splitlines()):
        if line.startswith("{"):
            try:
                return json.loads(line)
            except ValueError:
                break
    tail = (done.stderr or done.stdout).strip().splitlines()[-1:] or ["no output"]
    return {"problem": f"the browser helper failed: {tail[0][:300]}"}


# --- the browser's side -----------------------------------------------------------------------------------------
HELPERS = """
const h = {
  $: (selector, scope) => (scope || document).querySelector(selector),
  $$: (selector, scope) => Array.from((scope || document).querySelectorAll(selector)),
  visible: (element) => !!element && element.getClientRects().length > 0 && getComputedStyle(element).visibility !== "hidden",
  key: (element, key) => element.dispatchEvent(new KeyboardEvent("keydown", { key: key, bubbles: true, cancelable: true })),
  type: (element, text) => { element.value = text; element.dispatchEvent(new Event("input", { bubbles: true })); },
  wait: (ms) => new Promise((resolve) => setTimeout(resolve, ms)),
  text: (element) => (element ? element.textContent.replace(/\\s+/g, " ").trim() : ""),
};
"""


def _headless_shell() -> str:
    roots = [os.environ.get("PLAYWRIGHT_BROWSERS_PATH", ""),
             str(Path(os.environ.get("LOCALAPPDATA", "")) / "ms-playwright") if os.environ.get("LOCALAPPDATA") else "",
             str(Path.home() / ".cache" / "ms-playwright"), str(Path.home() / "Library" / "Caches" / "ms-playwright")]
    found = []
    for root in filter(None, roots):
        for folder in Path(root).glob("chromium_headless_shell-*"):
            number = re.search(r"-(\d+)$", folder.name)
            for exe in folder.rglob("chrome-headless-shell*"):
                if exe.is_file() and exe.suffix in ("", ".exe") and number:
                    found.append((int(number.group(1)), str(exe)))
    return max(found)[1] if found else ""


def _launch(playwright):
    try:
        return playwright.chromium.launch()
    except Exception as first:
        shell = _headless_shell()
        if not shell:
            raise RuntimeError(f"no browser for Playwright: {str(first).splitlines()[0]}")
        return playwright.chromium.launch(executable_path=shell)


def _work(request: dict) -> dict:
    from playwright.sync_api import sync_playwright

    url = Path(request["page"]).resolve().as_uri()
    answer = {"tasks": [], "console": [], "page_errors": [], "failed": [], "started": None}

    def watch(page):
        page.on("console", lambda message: answer["console"].append(message.text[:300]) if message.type == "error" else None)
        page.on("pageerror", lambda error: answer["page_errors"].append(str(error)[:300]))
        page.on("requestfailed", lambda req: answer["failed"].append(req.url[:300]))

    with sync_playwright() as playwright:
        browser = _launch(playwright)
        try:
            for task in request["tasks"]:
                kind = task["kind"]
                if kind == "layout":
                    result = {"kind": kind, "widths": []}
                    for width in task["widths"]:
                        context = browser.new_context(viewport={"width": width, "height": 900})
                        page = context.new_page()
                        watch(page)
                        page.goto(url, wait_until="load")
                        page.wait_for_timeout(150)
                        if answer["started"] is None:
                            answer["started"] = page.evaluate("document.documentElement.getAttribute('data-np-started')")
                        result["widths"].append(page.evaluate("""(names) => ({
                            overflow: document.documentElement.scrollWidth - document.documentElement.clientWidth,
                            sheets: Array.from(document.styleSheets).map((sheet) => sheet.href || ""),
                            font: getComputedStyle(document.body).fontFamily,
                            vars: Object.fromEntries(names.map((name) => [name, getComputedStyle(document.documentElement).getPropertyValue(name).trim()])),
                            widest: Array.from(document.querySelectorAll("body *")).filter((el) => {
                              const box = el.getBoundingClientRect(); return box.right > document.documentElement.clientWidth + 1;
                            }).slice(0, 3).map((el) => el.tagName.toLowerCase() + (el.className ? "." + String(el.className).split(" ").join(".") : "")),
                        })""", task.get("root_vars") or []) | {"width": width})
                        context.close()
                    answer["tasks"].append(result)
                elif kind == "behaviour":
                    context = browser.new_context(viewport={"width": task.get("viewport", 1280), "height": 900})
                    page = context.new_page()
                    watch(page)
                    page.goto(url, wait_until="load")
                    page.wait_for_timeout(150)
                    if answer["started"] is None:
                        answer["started"] = page.evaluate("document.documentElement.getAttribute('data-np-started')")
                    try:
                        outcome = page.evaluate(f"async () => {{ {HELPERS} const test = ({task['source']}); return await test(h); }}")
                    except Exception as error:  # the test's own script failed
                        outcome = {"ok": False, "problem": f"the check could not run: {str(error).splitlines()[0][:200]}"}
                    answer["tasks"].append({"kind": kind, "name": task["name"], **(outcome or {"ok": False, "problem": "no answer"})})
                    context.close()
                elif kind == "screenshot":
                    context = browser.new_context(viewport={"width": task["width"], "height": task["height"]})
                    page = context.new_page()
                    watch(page)
                    page.goto(url, wait_until="load")
                    page.wait_for_timeout(300)
                    height = min(page.evaluate("document.documentElement.scrollHeight"), task.get("max_height", 2400))
                    page.set_viewport_size({"width": task["width"], "height": max(height, task["height"])})
                    page.screenshot(path=task["path"], full_page=False)
                    answer["tasks"].append({"kind": kind, "path": task["path"], "height": height})
                    context.close()
        finally:
            browser.close()
    return answer


if __name__ == "__main__":
    try:
        result = _work(json.loads(Path(sys.argv[1]).read_text(encoding="utf-8")))
    except Exception as error:  # reported to the caller as a problem, never a crash
        result = {"problem": f"{type(error).__name__}: {str(error).splitlines()[0][:300] if str(error) else ''}"}
    print(json.dumps(result))
