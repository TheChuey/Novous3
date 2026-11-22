/**
 * Tool dialog: view a registered tool's source, edit custom tool code, and change the
 * prompt description agents see. Opened from the Inventory's tool catalog.
 */
import { Api } from './api.js';
import { copyText, enableTabIndent, renderCodeLines } from './code_view.js';

let dialog = null;
let state = { tool: null, details: null, options: {} };

function el(id) {
  return dialog.querySelector(`#${id}`);
}

function setMessage(text, cls = 'text-muted small') {
  el('tool-dialog-msg').textContent = text;
  el('tool-dialog-msg').className = cls;
}

function previewPrompt(text) {
  const details = state.details;
  if (!details) return;
  const wording = text.trim().replace(/\s+/g, ' ') || details.docstring;
  const parts = [`### ${details.name}`];
  if (wording) parts.push(wording);
  if (details.parameters && details.parameters.length > 0) {
    parts.push('', 'Parameters:');
    for (const p of details.parameters) {
      const label = p.required ? `${p.name} (required)` : p.name;
      let desc = p.description || '';
      if (!p.required && p.default && desc && !desc.includes(`Default ${p.default}`)) {
        desc += ` Default ${p.default}.`;
      }
      parts.push(desc ? `- ${label}: ${desc}` : `- ${label}`);
    }
  }
  el('tool-dialog-prompt-preview').textContent = parts.join('\n');
}

function setCodeEditing(editing) {
  el('tool-dialog-editor').classList.toggle('hidden', !editing);
  el('tool-dialog-code').classList.toggle('hidden', editing);
  el('tool-dialog-edit').classList.toggle('hidden', editing);
  el('tool-dialog-save-code').classList.toggle('hidden', !editing);
  el('tool-dialog-cancel-code').classList.toggle('hidden', !editing);
}

function showDetails(details) {
  el('tool-dialog-title').textContent = details.name;
  el('tool-dialog-meta').textContent =
    `${details.path} · ${details.name}${details.signature}${details.custom ? '' : ' · built in'}`;
  el('tool-dialog-file').textContent = details.path;
  el('tool-dialog-code').innerHTML = renderCodeLines(details.source.replace(/\r\n?/g, '\n'));
  el('tool-dialog-editor').value = details.source;
}

async function saveCode() {
  const name = state.details.name;
  const button = el('tool-dialog-save-code');
  button.disabled = true;
  try {
    await Api.updateTool(name, el('tool-dialog-editor').value);
    [state.tool, state.details] = await Promise.all([Api.getWorkbenchTool(name), Api.getToolDetails(name)]);
    showDetails(state.details);
    setCodeEditing(false);
    setMessage(`Saved ${name} to ${state.details.path}.`, 'text-success small');
    state.options.onChanged?.(name);
  } catch (err) {
    setMessage(`Could not save code: ${err.message}`, 'text-danger small');
  } finally {
    button.disabled = false;
  }
}

async function savePrompt(text) {
  const name = state.details.name;
  try {
    const saved = await Api.saveToolPrompt(name, text);
    state.details.prompt_description = saved.prompt_description;
    el('tool-dialog-prompt').value = saved.prompt_description;
    previewPrompt(saved.prompt_description);
    const count = saved.refreshed_agents.length;
    setMessage(`Saved. Updated ${count} agent prompt${count === 1 ? '' : 's'} that use ${name}.`, 'text-success small');
  } catch (err) {
    setMessage(`Could not save prompt description: ${err.message}`, 'text-danger small');
  }
}

function build() {
  dialog = document.createElement('dialog');
  dialog.className = 'scratchpad-dialog tool-workbench-dialog';
  dialog.setAttribute('aria-labelledby', 'tool-dialog-title');
  dialog.innerHTML = `
    <div class="scratchpad-dialog-head">
      <div>
        <h2 id="tool-dialog-title">Tool</h2>
        <p id="tool-dialog-meta" class="text-muted small"></p>
      </div>
      <div class="root-management-actions">
        <button type="button" class="btn btn-sm" id="tool-dialog-copy">Copy</button>
        <button type="button" class="btn btn-sm btn-primary" id="tool-dialog-use">Test in Workbench</button>
        <button type="button" class="btn btn-sm" id="tool-dialog-close" aria-label="Close">Close</button>
      </div>
    </div>
    <div class="code-editor">
      <div class="code-editor-bar">
        <span class="code-editor-file" id="tool-dialog-file"></span>
        <button type="button" class="btn btn-sm" id="tool-dialog-edit">Edit code</button>
        <button type="button" class="btn btn-sm btn-primary hidden" id="tool-dialog-save-code">Save code</button>
        <button type="button" class="btn btn-sm hidden" id="tool-dialog-cancel-code">Cancel</button>
      </div>
      <div class="code-view" id="tool-dialog-code" tabindex="0" aria-label="Tool function source"></div>
      <textarea id="tool-dialog-editor" class="tool-workbench-editor tool-dialog-editor hidden" spellcheck="false" aria-label="Edit tool function source"></textarea>
    </div>
    <p class="text-muted small">Built-in tools that rely on module-level imports or objects may fail on Direct Python Test, but asking the LLM to use the tool works for every tool. Built-in code is read-only; only the prompt description below can be changed for them.</p>
    <section class="tool-prompt-pane" aria-labelledby="tool-dialog-prompt-title">
      <h3 id="tool-dialog-prompt-title">Prompt description</h3>
      <p class="text-muted small">This wording is added to agent prompts and to the function schema the LLM sees when the tool is attached. Keep the docstring in the code describing how the tool works; use this to say when and how an agent should call it. Leave it empty to use the docstring. If this tool is one half of a write/read pair, name the paired tool and require a read-back to verify the write before relying on it.</p>
      <textarea id="tool-dialog-prompt" class="form-input tool-prompt-input" rows="3" maxlength="2000" aria-label="Prompt description"></textarea>
      <div class="text-muted small">Text injected into prompts</div>
      <pre id="tool-dialog-prompt-preview" class="tool-workbench-output"></pre>
      <div class="tool-prompt-actions">
        <button type="button" class="btn btn-sm" id="tool-dialog-prompt-reset">Reset to docstring</button>
        <button type="button" class="btn btn-sm btn-primary" id="tool-dialog-prompt-save">Save prompt description</button>
        <span id="tool-dialog-msg" class="small" aria-live="polite"></span>
      </div>
    </section>`;
  document.body.appendChild(dialog);
  enableTabIndent(el('tool-dialog-editor'));

  el('tool-dialog-edit').addEventListener('click', () => {
    el('tool-dialog-editor').value = state.details.source;
    setCodeEditing(true);
    el('tool-dialog-editor').focus();
  });
  el('tool-dialog-cancel-code').addEventListener('click', () => {
    el('tool-dialog-editor').value = state.details.source;
    setCodeEditing(false);
    setMessage('');
  });
  el('tool-dialog-save-code').addEventListener('click', saveCode);
  el('tool-dialog-prompt').addEventListener('input', event => previewPrompt(event.target.value));
  el('tool-dialog-prompt-save').addEventListener('click', () => savePrompt(el('tool-dialog-prompt').value));
  el('tool-dialog-prompt-reset').addEventListener('click', () => {
    el('tool-dialog-prompt').value = '';
    savePrompt('');
  });
  el('tool-dialog-copy').addEventListener('click', event => {
    if (state.tool) copyText(state.tool.source, event.currentTarget);
  });
  el('tool-dialog-use').addEventListener('click', () => {
    const name = state.details?.name;
    dialog.close();
    if (name) state.options.onUse?.(name);
  });
  el('tool-dialog-close').addEventListener('click', () => dialog.close());
}

/**
 * Open the dialog for a registered tool.
 * options.onChanged(name): custom tool code was saved.
 * options.onUse(name): "Test in Workbench" was clicked (the button is hidden without it).
 */
export async function openToolDialog(name, options = {}) {
  if (!dialog) build();
  const [tool, details] = await Promise.all([Api.getWorkbenchTool(name), Api.getToolDetails(name)]);
  state = { tool, details, options };
  showDetails(details);
  setCodeEditing(false);
  el('tool-dialog-edit').disabled = !details.custom;
  el('tool-dialog-edit').title = details.custom ? '' : 'Built-in tools are read-only';
  el('tool-dialog-use').hidden = !options.onUse;
  el('tool-dialog-prompt').value = details.prompt_description;
  previewPrompt(details.prompt_description);
  setMessage('');
  dialog.showModal();
}
