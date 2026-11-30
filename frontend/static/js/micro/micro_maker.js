/**
 * Micro agent maker: write or edit a micro agent definition in YAML, starting from the generic
 * template (library/micro_agents/_template.yaml). Validate shows the server's problems and the filled
 * prompt; Test runs it once on a pasted result; Save writes it to the shared library or to the squad's
 * own micro/ folder (micro_agents component, /api/orchestration/micro/agents).
 */
import { Api } from '../api.js';
import { esc } from '../shell.js';
import { openMicroToolCode } from './code_view.js';

const STEP_NAMES = {
  python_decides: 'Python decides without the model',
  python_runs_tool: 'Python runs a micro tool (always_run)',
  ask_tool: 'Micro agent picks a tool for evidence', check_input: 'Python checks the tool arguments',
  call_tool: 'The tool runs', check_output: 'Python checks the tool output',
  ask_answer: 'Micro agent answers', check_answer: 'Python checks the answer',
  ask_call: 'Micro agent picks a tool', check_claims: 'Python checks the quotes',
};
const badge = status => `<span class="mt-badge mt-${{ pass: 'ok', fail: 'warn', error: 'bad', unclear: 'info' }[status] || 'info'}">${esc(status)}</span>`;
const pre = value => `<pre>${esc(typeof value === 'string' ? value : JSON.stringify(value, null, 2))}</pre>`;

function traceHtml(result) {
  const items = result.items.map(item => `<li>${badge(item.status)} <strong>${esc(item.label)}</strong>
      ${item.reason ? `— ${esc(item.reason)}` : ''}${item.quotes?.length ? `<div class="small text-muted">quotes: ${item.quotes.map(q => `“${esc(q)}”`).join(', ')}</div>` : ''}
      ${item.problems?.length ? `<ul class="mt-problems">${item.problems.map(p => `<li>${esc(p)}</li>`).join('')}</ul>` : ''}</li>`).join('');
  const steps = result.trace.map(step => `<li class="mt-node mt-${step.step.startsWith('check') || step.step === 'python_decides' ? 'py' : step.step === 'call_tool' ? 'run' : 'llm'}">
      <div class="mt-node-head"><span class="mt-actor">${esc(step.item || '')}</span><strong>${esc(STEP_NAMES[step.step] || step.step)}</strong>
        ${step.status ? badge(step.status) : ''}<span class="small text-muted">#${step.attempt}</span></div>
      ${step.sent ? step.sent.filter(m => m.role !== 'system').map(m => `<div class="mt-sent"><span class="small text-muted">Python → micro agent</span>${pre(m.content)}</div>`).join('') : ''}
      ${step.reply ? `<div class="mt-sent"><span class="small text-muted">Micro agent → Python</span>${pre(step.reply)}</div>` : ''}
      ${step.output ? `<div class="mt-sent"><span class="small text-muted">Tool output</span>${pre(step.output)}</div>` : ''}
      ${step.reason ? `<p class="small">${esc(step.reason)}</p>` : ''}
      ${step.error ? `<p class="small text-danger">${esc(step.error)}</p>` : ''}
      ${step.problems?.length ? `<ul class="mt-problems">${step.problems.map(p => `<li>${esc(p)}</li>`).join('')}</ul>` : ''}</li>`).join('');
  return `<div class="mt-verdict">${badge(result.status)} <span class="small text-muted">${esc(result.name)} · ${result.seconds}s</span></div>
    <ul class="mm-items">${items}</ul>${result.text ? `<span class="small text-muted">Edited text</span>${pre(result.text)}` : ''}
    <h4 class="mt-trace-title">Step by step</h4><ol class="mt-flow">${steps}</ol>`;
}

/**
 * Open the maker inside ``host``. ``microId``: edit a saved one (else start from the template);
 * ``squadId``: the squad whose own micro/ folder can hold it; ``onSaved(detail)`` after a save.
 */
export async function openMicroMaker(host, { microId = '', squadId = '', onSaved = () => {} } = {}) {
  if (host.querySelector('.mm-dialog')) return;
  const dialog = document.createElement('dialog');
  dialog.className = 'sf-tool-dialog mm-dialog';  // sf-tool-dialog: the builder's click handler ignores it
  dialog.setAttribute('aria-label', 'Micro agent maker');
  dialog.innerHTML = `<header class="sf-tool-dialog-head"><h3>${microId ? `Micro agent: ${esc(microId)}` : 'New micro agent'}</h3>
      <span class="small text-muted">One job, its own 0–2 tools, one item at a time; Python checks every answer.</span>
      <span class="sf-spacer"></span><button class="btn btn-sm" type="button" data-role="close">Close</button></header>
    <div class="mm-body">
      <section class="mm-editor">
        <label class="small" for="mm-yaml">Definition (YAML)</label>
        <textarea id="mm-yaml" class="form-control mm-yaml" spellcheck="false">Loading…</textarea>
        <div class="mt-actions">
          <button class="btn btn-sm" type="button" data-role="validate">Validate</button>
          <select class="form-select mm-scope" data-role="scope" aria-label="Where to save">
            <option value="">Save to the shared library</option>
            ${squadId ? `<option value="${esc(squadId)}">Save in this squad only</option>` : ''}
          </select>
          <button class="btn btn-sm btn-primary" type="button" data-role="save">Save</button>
        </div>
        <p class="small mm-status" data-role="status" aria-live="polite"></p>
      </section>
      <section class="mm-side">
        <div class="mt-tabs" role="tablist">
          <button type="button" role="tab" data-tab="prompt" aria-selected="true">Prompt it gets</button>
          <button type="button" role="tab" data-tab="test" aria-selected="false">Test</button>
        </div>
        <div data-pane="prompt" class="mm-pane"><p class="small text-muted">Validate to see the filled prompt.</p></div>
        <div data-pane="test" class="mm-pane" hidden>
          <label class="small" for="mm-work">A result to check (what a sub-agent might reply)</label>
          <textarea id="mm-work" class="form-control" rows="5">The first working transistor was invented in 1950 by John Bardeen at Bell Labs.</textarea>
          <label class="small" for="mm-task">Task (for finders and code reviewers; optional)</label>
          <input id="mm-task" class="form-control" type="text">
          <button class="btn btn-sm btn-primary" type="button" data-role="test">Run test</button>
          <div data-role="test-result" class="mm-result" aria-live="polite"></div>
        </div>
      </section>
    </div>`;
  host.append(dialog);
  dialog.addEventListener('close', () => dialog.remove());
  dialog.querySelector('[data-role="close"]').addEventListener('click', () => dialog.open && dialog.close());
  dialog.showModal();
  const $ = selector => dialog.querySelector(selector);
  const yaml = $('#mm-yaml');
  const say = (text, kind = '') => { $('[data-role="status"]').innerHTML = text; $('[data-role="status"]').className = `small mm-status ${kind ? `text-${kind}` : ''}`; };

  try {
    if (microId) {
      const detail = await Api.getMicroAgent(microId, squadId);
      yaml.value = detail.yaml;
      $('[data-role="scope"]').value = detail.scope === 'squad' ? squadId : '';
    } else {
      yaml.value = (await Api.getMicroTemplate()).yaml;
    }
  } catch (error) {
    yaml.value = '';
    say(`Could not load: ${esc(error.message)}`, 'danger');
  }

  $('[data-pane="prompt"]').addEventListener('click', event => {
    const button = event.target.closest('[data-code]');
    if (button) openMicroToolCode(dialog, button.dataset.code);
  });

  dialog.querySelector('.mt-tabs').addEventListener('click', event => {
    const tab = event.target.closest('[data-tab]');
    if (!tab) return;
    dialog.querySelectorAll('.mt-tabs [data-tab]').forEach(t => t.setAttribute('aria-selected', String(t === tab)));
    dialog.querySelectorAll('[data-pane]').forEach(pane => { pane.hidden = pane.dataset.pane !== tab.dataset.tab; });
  });

  async function validate() {
    const result = await Api.validateMicroAgent(yaml.value);
    const tools = (result.tools || []).map(tool => `<li><code>${esc(tool.name)}</code>
        ${tool.micro ? `<span class="badge badge-accent">${esc(tool.category)}</span>` : '<span class="badge">catalog tool</span>'}
        ${tool.always_run ? '<span class="small">runs every time (Python)</span>' : '<span class="small text-muted">the model may pick it</span>'}
        ${tool.micro ? `<button class="btn btn-sm" type="button" data-code="${esc(tool.name)}">View Python code</button>` : ''}</li>`).join('');
    $('[data-pane="prompt"]').innerHTML = (tools ? `<div class="small text-muted">Its tools</div><ul class="mm-tools">${tools}</ul>` : '')
      + (result.prompt ? pre(result.prompt) : '<p class="small text-muted">No prompt until the problems are fixed.</p>');
    const lines = [...result.problems.map(p => `<li class="text-danger">${esc(p)}</li>`), ...result.warnings.map(w => `<li class="text-warning">${esc(w)}</li>`)];
    say(result.ok ? `Valid.${lines.length ? `<ul>${lines.join('')}</ul>` : ''}` : `<ul>${lines.join('')}</ul>`, result.ok ? 'success' : '');
    return result;
  }
  $('[data-role="validate"]').addEventListener('click', () => validate().catch(error => say(esc(error.message), 'danger')));
  $('[data-role="save"]').addEventListener('click', async () => {
    try {
      const result = await validate();
      if (!result.ok) return;
      const id = (yaml.value.match(/^id:\s*([a-z0-9-]+)/m) || [])[1];
      const scope = $('[data-role="scope"]').value;
      const saved = await Api.saveMicroAgent(id, yaml.value, scope || null);
      say(`Saved <code>${esc(saved.id)}</code> ${scope ? 'in this squad' : 'to the shared library'}.`, 'success');
      onSaved(saved);
    } catch (error) {
      say(`Could not save: ${esc(error.message)}`, 'danger');
    }
  });
  $('[data-role="test"]').addEventListener('click', async () => {
    const out = $('[data-role="test-result"]');
    out.innerHTML = '<p class="small text-muted">Running… a local model can take a minute.</p>';
    $('[data-role="test"]').disabled = true;
    try {
      const result = await Api.testMicroAgent({ yaml: yaml.value, squad_id: squadId || null,
        work: $('#mm-work').value, task: $('#mm-task').value });
      out.innerHTML = traceHtml(result);
    } catch (error) {
      out.innerHTML = `<p class="small text-danger">${esc(error.message)}</p>`;
    } finally {
      $('[data-role="test"]').disabled = false;
    }
  });
}
