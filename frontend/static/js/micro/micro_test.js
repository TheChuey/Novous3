/**
 * Test a micro agent: one micro agent picks a tool, Python checks the call against the tool's
 * docstring and the answer against the real result (novous_steps bridge).
 *
 * - Test conditions: saved tasks with their expected input (tool, arguments) and output (answer,
 *   verdict), one file per tool in library/micro_tests/. A run is compared with its condition.
 * - Flow: each run step by step: what Python sent the micro agent, what it replied, each check,
 *   the tool call, and the expected-vs-actual comparison.
 * - Compare runs: every run of this session in one table.
 * - Docstrings: each tool's real docstring next to what Python reads from it.
 *
 * Standalone on purpose: the Squad folders builder opens it today, and the micro agents component
 * can open the same dialog later.
 */
import { Api } from '../api.js';
import { esc } from '../shell.js';

const STEPS = {
  ask_call: { actor: 'Micro agent', title: 'picks a tool' },
  check_input: { actor: 'Python', title: 'checks the arguments against the docstring' },
  call_tool: { actor: 'Tool', title: 'runs' },
  check_output: { actor: 'Python', title: 'checks the output against the documented shape' },
  ask_answer: { actor: 'Micro agent', title: 'answers and quotes the result' },
  check_claims: { actor: 'Python', title: 'checks the quotes against the real result' },
};
const DEFAULT_TOOLS = ['factual_lookup'];
const SHOW_CHARS = 1500;

const short = value => {
  const text = typeof value === 'string' ? value : JSON.stringify(value, null, 2);
  return text.length > SHOW_CHARS ? `${text.slice(0, SHOW_CHARS)}…` : text;
};
const badge = (status, label = status) =>
  `<span class="mt-badge mt-${{ pass: 'ok', fail: 'warn', error: 'bad' }[status] || 'info'}">${esc(label)}</span>`;
const fold = text => String(text ?? '').normalize('NFKD').replace(/[̀-ͯ]/g, '').toLowerCase().replace(/\s+/g, ' ');
const pre = text => `<pre>${esc(short(text))}</pre>`;

// --- The flow of one run ------------------------------------------------------------------------

function sentHtml(sent = []) {
  return sent.map(message => {
    const label = { system: 'System prompt', user: 'Python → micro agent', assistant: 'Earlier reply' }[message.role] || message.role;
    const body = pre(message.content);
    return message.role === 'system'
      ? `<details class="mt-sent"><summary class="small text-muted">${label}</summary>${body}</details>`
      : `<div class="mt-sent"><span class="small text-muted">${label}</span>${body}</div>`;
  }).join('');
}

function expectedNote(step, expect) {
  if (!expect) return '';
  if (step.step === 'ask_call' && (expect.tool || Object.keys(expect.args || {}).length)) {
    const reply = step.reply || {};
    const rows = [];
    if (expect.tool) rows.push(['tool', expect.tool, reply.tool, expect.tool === reply.tool]);
    for (const [name, wanted] of Object.entries(expect.args || {})) {
      const got = (reply.args || {})[name];
      rows.push([`args.${name} contains`, wanted, got ?? '(not given)', got != null && fold(got).includes(fold(wanted))]);
    }
    return compareTable('Expected input', rows);
  }
  if (step.step === 'ask_answer' && expect.answer_contains?.length) {
    const answer = step.reply?.answer || '';
    return compareTable('Expected output', expect.answer_contains.map(wanted =>
      ['answer contains', wanted, answer || '(none)', fold(answer).includes(fold(wanted))]));
  }
  return '';
}

function compareTable(title, rows) {
  return `<div class="mt-expect"><span class="small text-muted">${title}</span>
    <table class="mt-cmp"><tr><th></th><th>Expected</th><th>Actual</th><th></th></tr>
      ${rows.map(([what, want, got, ok]) => `<tr><td>${esc(what)}</td><td>${esc(short(want))}</td><td>${esc(short(got))}</td>
        <td>${ok ? '✓' : '✗'}</td></tr>`).join('')}</table></div>`;
}

function flowNode(step, expect) {
  const info = STEPS[step.step] || { actor: '', title: step.step };
  const kind = info.actor === 'Python' ? 'py' : info.actor === 'Tool' ? 'run' : 'llm';
  const parts = [];
  if (step.sent) parts.push(sentHtml(step.sent));
  if (step.reply) parts.push(`<div class="mt-sent"><span class="small text-muted">Micro agent → Python</span>${pre(step.reply)}</div>`);
  if (step.args && step.step === 'call_tool') parts.push(`<div class="mt-sent"><span class="small text-muted">Arguments</span>${pre(step.args)}</div>`);
  if (step.output) parts.push(`<div class="mt-sent"><span class="small text-muted">Tool output</span>${pre(step.output)}</div>`);
  if (step.error) parts.push(`<p class="small text-danger">${esc(step.error)}</p>`);
  if (step.problems?.length) parts.push(`<ul class="mt-problems">${step.problems.map(p => `<li>${esc(p)}</li>`).join('')}</ul>`);
  if (step.status === 'pass' && kind === 'py') parts.push('<p class="small text-muted">No problems.</p>');
  parts.push(expectedNote(step, expect));
  return `<li class="mt-node mt-${kind}">
      <div class="mt-node-head"><span class="mt-actor">${esc(info.actor)}</span><strong>${esc(info.title)}</strong>
        ${step.status ? badge(step.status) : ''}</div>${parts.join('')}</li>`;
}

function flowHtml(run) {
  if (!run) return '<p class="small text-muted">Run a task, or pick a run in Compare runs.</p>';
  const nodes = [];
  let last = null;
  for (const step of run.trace) {
    const phase = step.step.startsWith('ask_answer') || step.step === 'check_claims' ? 'answer' : 'call';
    if (last && step.attempt > 1 && (step.step === 'ask_call' || step.step === 'ask_answer') && last.attempt < step.attempt) {
      nodes.push(`<li class="mt-retry">↺ Sent back with the problems: attempt ${step.attempt}</li>`);
    } else if (last && last.phase === 'call' && phase === 'answer') {
      nodes.push('<li class="mt-retry mt-next">The tool call passed: now the answer</li>');
    }
    nodes.push(flowNode(step, run.expect));
    last = { ...step, phase };
  }
  const exp = run.expectation;
  return `<div class="mt-run-head">
      <div><span class="small text-muted">Task</span><p class="mt-answer">${esc(run.task)}</p></div>
      <div class="mt-run-meta">${badge(run.status, `verdict: ${run.status}`)}
        ${exp ? badge(exp.status === 'pass' ? 'pass' : 'fail', exp.status === 'pass' ? 'matches test condition' : 'differs from test condition') : ''}
        <span class="small text-muted">${esc(run.model)} · ${run.attempts} attempt${run.attempts === 1 ? '' : 's'} · ${run.seconds}s ·
          policy: ${run.policy.attempts} attempts, then ${esc(run.policy.on_exhausted)}</span></div></div>
    <ol class="mt-flow">${nodes.join('')}
      <li class="mt-node mt-end"><div class="mt-node-head"><span class="mt-actor">Result</span><strong>${esc(run.status)}</strong></div>
        <span class="small text-muted">Answer</span><p class="mt-answer">${esc(run.answer || '(none)')}</p>
        ${run.problems.length ? `<ul class="mt-problems">${run.problems.map(p => `<li>${esc(p)}</li>`).join('')}</ul>` : ''}
        ${exp ? `<span class="small text-muted">Test condition</span>${exp.problems.length
          ? `<ul class="mt-problems">${exp.problems.map(p => `<li>${esc(p)}</li>`).join('')}</ul>`
          : '<p class="small">Everything expected was met.</p>'}` : ''}
      </li></ol>`;
}

// --- Compare runs -------------------------------------------------------------------------------

function compareHtml(runs, current) {
  if (!runs.length) return '<p class="small text-muted">No runs yet in this session.</p>';
  return `<table class="mt-table"><thead><tr><th>#</th><th>Test</th><th>Tool call</th><th>Answer</th><th>Verdict</th>
      <th>Test condition</th><th>Tries</th><th>Time</th></tr></thead><tbody>
    ${runs.map((run, index) => `<tr data-run="${index}" class="${index === current ? 'mt-current' : ''}" tabindex="0" title="Show this run's flow">
      <td>${index + 1}</td><td>${esc(run.caseName || run.task)}</td>
      <td><code>${esc(run.call ? `${run.call.tool}(${Object.entries(run.call.args || {}).map(([k, v]) => `${k}=${JSON.stringify(v)}`).join(', ')})` : '—')}</code></td>
      <td>${esc(short(run.answer || '—').slice(0, 160))}</td><td>${badge(run.status)}</td>
      <td>${run.expectation ? badge(run.expectation.status === 'pass' ? 'pass' : 'fail', run.expectation.status === 'pass' ? 'met' : `${run.expectation.problems.length} differ`) : '—'}</td>
      <td>${run.attempts}</td><td>${run.seconds}s</td></tr>`).join('')}</tbody></table>`;
}

// --- Docstrings: what the tool says next to what Python reads -----------------------------------

function shapeHtml(shape) {
  if (!shape) return '<p class="small text-muted">No "Returns JSON: {…}" in the docstring, so only an empty output fails.</p>';
  const rows = Object.entries(shape).map(([key, field]) => {
    const inner = field.items ? `<ul>${Object.entries(field.items).map(([k, f]) =>
      `<li><code>${esc(k)}</code>${f.optional ? ' <span class="text-muted">optional</span>' : ''}</li>`).join('')}</ul>` : '';
    return `<li><code>${esc(key)}</code>${field.is_list ? ' list' : ''}${field.optional ? ' <span class="text-muted">optional</span>' : ''}${inner}</li>`;
  });
  return `<ul class="mt-shape">${rows.join('')}</ul>`;
}

function specHtml(spec) {
  const params = Object.entries(spec.params).map(([name, info]) => `<tr><td><code>${esc(name)}</code></td>
      <td>${info.required ? 'required' : 'optional'}</td><td>${info.choices.length ? esc(info.choices.join(', ')) : '<span class="text-muted">any text</span>'}</td></tr>`).join('');
  return `<section class="mt-spec"><h4><code>${esc(spec.signature)}</code></h4>
    <div class="mt-spec-cols">
      <div><span class="small text-muted">Docstring (what the tool says)</span>${pre(spec.docstring || '(no docstring)')}</div>
      <div><span class="small text-muted">What Python reads from it</span>
        <table class="mt-cmp"><tr><th>Argument</th><th></th><th>Allowed values</th></tr>${params}</table>
        <span class="small text-muted">Output it must return</span>${shapeHtml(spec.returns)}</div>
    </div></section>`;
}

// --- The dialog ---------------------------------------------------------------------------------

export async function openMicroToolTest(host, { models = [], defaultModel = 'Novous default' } = {}) {
  if (host.querySelector('.mt-dialog')) return;
  const state = { runs: [], current: -1, tab: 'flow', specs: {}, cases: {} };
  const dialog = document.createElement('dialog');
  dialog.className = 'sf-tool-dialog mt-dialog';  // sf-tool-dialog: the builder's click handler ignores it
  dialog.setAttribute('aria-label', 'Test a micro agent');
  dialog.innerHTML = `<header class="sf-tool-dialog-head"><h3>Test a micro agent</h3>
      <span class="small text-muted">A micro agent runs one tool; Python checks the call and the answer.</span>
      <span class="sf-spacer"></span>
      <button class="btn btn-sm" type="button" data-role="close">Close</button></header>
    <div class="mt-body">
      <form class="mt-form" data-role="form">
        <label class="small" for="mt-task">Task</label>
        <textarea id="mt-task" class="form-control" rows="2" maxlength="2000" required>Find the year the transistor was invented</textarea>
        <label class="small" for="mt-model">Model</label>
        <select id="mt-model" class="form-select"><option value="">Default (${esc(defaultModel)})</option>
          ${models.map(model => `<option value="${esc(model)}">${esc(model)}</option>`).join('')}</select>
        <div class="small mt-tools-head">Tools it may use <span class="text-muted">(up to 8)</span></div>
        <input class="form-control" type="text" data-role="filter" placeholder="Filter tools" aria-label="Filter tools">
        <div class="mt-tools" data-role="tools"><span class="small text-muted">Loading tools…</span></div>

        <fieldset class="mt-fieldset"><legend class="small">Test condition (optional)</legend>
          <label class="small" for="mt-exp-tool">Expected tool</label>
          <select id="mt-exp-tool" class="form-select"><option value="">Any</option></select>
          <label class="small" for="mt-exp-args">Expected arguments contain <span class="text-muted">(one per line: name: text)</span></label>
          <textarea id="mt-exp-args" class="form-control" rows="2" placeholder="query: transistor"></textarea>
          <label class="small" for="mt-exp-answer">Answer must contain <span class="text-muted">(one per line)</span></label>
          <textarea id="mt-exp-answer" class="form-control" rows="2" placeholder="1947"></textarea>
          <label class="small" for="mt-exp-status">Expected verdict</label>
          <select id="mt-exp-status" class="form-select"><option value="">Any</option>
            <option value="pass">pass</option><option value="fail">fail</option><option value="error">error</option></select>
        </fieldset>
        <div class="mt-actions">
          <button class="btn btn-primary" type="submit" data-role="run">Run</button>
          <button class="btn btn-sm" type="button" data-role="save-case" title="Save the task and the test condition for the expected tool (or the first ticked tool)">Save as test condition</button>
        </div>
        <div class="mt-cases-head small"><strong>Saved test conditions</strong><span class="sf-spacer"></span>
          <button class="btn btn-sm" type="button" data-role="run-all">Run all</button></div>
        <div class="mt-cases" data-role="cases"></div>
        <p class="small mt-status" data-role="status" aria-live="polite"></p>
      </form>
      <section class="mt-main">
        <div class="mt-tabs" role="tablist">
          <button type="button" role="tab" data-tab="flow" aria-selected="true">Flow</button>
          <button type="button" role="tab" data-tab="compare" aria-selected="false">Compare runs</button>
          <button type="button" role="tab" data-tab="docs" aria-selected="false">Docstrings</button>
        </div>
        <div class="mt-pane" data-role="pane" aria-live="polite"></div>
      </section>
    </div>`;
  host.append(dialog);
  dialog.addEventListener('close', () => dialog.remove());
  dialog.querySelector('[data-role="close"]').addEventListener('click', () => dialog.open && dialog.close());
  dialog.showModal();

  const $ = selector => dialog.querySelector(selector);
  const toolsBox = $('[data-role="tools"]');
  const pane = $('[data-role="pane"]');
  const say = (text, kind = '') => { const el = $('[data-role="status"]'); el.textContent = text; el.className = `small mt-status ${kind ? `text-${kind}` : ''}`; };
  const checkedTools = () => [...toolsBox.querySelectorAll('input:checked')].map(input => input.value);

  async function specOf(tool) {
    if (!state.specs[tool]) state.specs[tool] = await Api.getMicroToolSpec(tool);
    return state.specs[tool];
  }

  async function render() {
    dialog.querySelectorAll('.mt-tabs [data-tab]').forEach(tab => tab.setAttribute('aria-selected', String(tab.dataset.tab === state.tab)));
    if (state.tab === 'flow') pane.innerHTML = flowHtml(state.runs[state.current]);
    if (state.tab === 'compare') pane.innerHTML = compareHtml(state.runs, state.current);
    if (state.tab === 'docs') {
      const tools = checkedTools();
      if (!tools.length) { pane.innerHTML = '<p class="small text-muted">Tick a tool to see its docstring.</p>'; return; }
      pane.innerHTML = '<p class="small text-muted">Loading…</p>';
      try {
        const specs = await Promise.all(tools.map(specOf));
        if (state.tab === 'docs') pane.innerHTML = specs.map(specHtml).join('');
      } catch (error) {
        pane.innerHTML = `<p class="small text-danger">Could not load a docstring: ${esc(error.message)}</p>`;
      }
    }
  }

  // The test condition in the form <-> an object.
  function readExpect() {
    const args = {};
    for (const line of $('#mt-exp-args').value.split('\n')) {
      const at = line.indexOf(':');
      if (at > 0 && line.slice(at + 1).trim()) args[line.slice(0, at).trim()] = line.slice(at + 1).trim();
    }
    const expect = {
      tool: $('#mt-exp-tool').value || undefined, args,
      answer_contains: $('#mt-exp-answer').value.split('\n').map(s => s.trim()).filter(Boolean),
      status: $('#mt-exp-status').value || undefined,
    };
    const empty = !expect.tool && !Object.keys(args).length && !expect.answer_contains.length && !expect.status;
    return empty ? null : expect;
  }
  function writeCase(testCase) {
    $('#mt-task').value = testCase.task;
    toolsBox.querySelectorAll('input').forEach(input => { input.checked = testCase.tools.includes(input.value); });
    syncExpectedTools();
    const expect = testCase.expect || {};
    $('#mt-exp-tool').value = expect.tool || '';
    $('#mt-exp-args').value = Object.entries(expect.args || {}).map(([k, v]) => `${k}: ${v}`).join('\n');
    $('#mt-exp-answer').value = (expect.answer_contains || []).join('\n');
    $('#mt-exp-status').value = expect.status || '';
  }
  function syncExpectedTools() {
    const select = $('#mt-exp-tool');
    const keep = select.value;
    select.innerHTML = '<option value="">Any</option>' + checkedTools().map(tool => `<option value="${esc(tool)}">${esc(tool)}</option>`).join('');
    select.value = checkedTools().includes(keep) ? keep : '';
  }

  // Saved test conditions, for every ticked tool.
  async function loadCases() {
    const tools = checkedTools();
    await Promise.all(tools.filter(tool => !state.cases[tool]).map(async tool => {
      try { state.cases[tool] = (await Api.getMicroTests(tool)).cases || []; } catch { state.cases[tool] = []; }
    }));
    const rows = tools.flatMap(tool => (state.cases[tool] || []).map((testCase, index) => ({ tool, index, testCase })));
    $('[data-role="cases"]').innerHTML = rows.length ? rows.map(({ tool, index, testCase }) => `<div class="mt-case">
        <span class="mt-case-name" title="${esc(testCase.task)}">${esc(testCase.name)}</span><code class="small">${esc(tool)}</code>
        <button class="btn btn-sm" type="button" data-case="load" data-tool="${esc(tool)}" data-index="${index}">Load</button>
        <button class="btn btn-sm" type="button" data-case="run" data-tool="${esc(tool)}" data-index="${index}">Run</button>
        <button class="btn btn-sm" type="button" data-case="delete" data-tool="${esc(tool)}" data-index="${index}" title="Delete this test condition">✕</button>
      </div>`).join('') : '<p class="small text-muted">None for the ticked tools yet.</p>';
  }

  async function runOne(task, tools, expect, caseName = '') {
    say(`Running "${caseName || task}"… a local model can take a minute.`);
    const run = await Api.runMicroToolCheck({ task, tools, model: $('#mt-model').value || null, expect });
    run.caseName = caseName;
    state.runs.push(run);
    state.current = state.runs.length - 1;
    return run;
  }

  async function busy(work) {
    dialog.querySelectorAll('.mt-form button').forEach(button => { button.disabled = true; });
    try { await work(); } catch (error) { say(`Could not run: ${error.message}`, 'danger'); } finally {
      dialog.querySelectorAll('.mt-form button').forEach(button => { button.disabled = false; });
    }
  }

  try {
    const data = await Api.getTools();
    const tools = (Array.isArray(data) ? data : data.tools || []).slice().sort((a, b) => a.name.localeCompare(b.name));
    toolsBox.innerHTML = tools.map(tool => {
      const about = Array.isArray(tool.description) ? tool.description[0] : (tool.description || '');
      return `<label class="mt-tool" title="${esc(about)}"><input type="checkbox" value="${esc(tool.name)}"
          ${DEFAULT_TOOLS.includes(tool.name) ? 'checked' : ''}> <code>${esc(tool.name)}</code></label>`;
    }).join('');
  } catch (error) {
    toolsBox.innerHTML = `<span class="small text-danger">Could not load tools: ${esc(error.message)}</span>`;
  }
  syncExpectedTools();
  await loadCases();
  render();

  toolsBox.addEventListener('change', () => { syncExpectedTools(); loadCases(); if (state.tab === 'docs') render(); });
  $('[data-role="filter"]').addEventListener('input', event => {
    const term = event.target.value.trim().toLowerCase();
    toolsBox.querySelectorAll('.mt-tool').forEach(label => { label.hidden = Boolean(term) && !label.textContent.toLowerCase().includes(term); });
  });
  dialog.querySelector('.mt-tabs').addEventListener('click', event => {
    const tab = event.target.closest('[data-tab]');
    if (tab) { state.tab = tab.dataset.tab; render(); }
  });
  pane.addEventListener('click', event => {
    const row = event.target.closest('tr[data-run]');
    if (row) { state.current = Number(row.dataset.run); state.tab = 'flow'; render(); }
  });

  $('[data-role="form"]').addEventListener('submit', event => {
    event.preventDefault();
    const task = $('#mt-task').value.trim();
    const tools = checkedTools();
    if (!task || !tools.length || tools.length > 8) { say('Write a task and tick 1 to 8 tools.', 'danger'); return; }
    busy(async () => {
      const run = await runOne(task, tools, readExpect());
      state.tab = 'flow';
      say(`Done: ${run.status}${run.expectation ? `, test condition ${run.expectation.status === 'pass' ? 'met' : 'not met'}` : ''}.`);
      render();
    });
  });

  $('[data-role="save-case"]').addEventListener('click', () => busy(async () => {
    const task = $('#mt-task').value.trim();
    const tools = checkedTools();
    const expect = readExpect();
    if (!task || !tools.length) { say('Write a task and tick a tool first.', 'danger'); return; }
    if (!expect) { say('Fill in at least one expected value first.', 'danger'); return; }
    const tool = expect.tool || tools[0];
    const name = prompt('Name this test condition:', task.slice(0, 60));
    if (!name) return;
    const cases = [...(state.cases[tool] || []).filter(c => c.name !== name), { name: name.trim(), task, tools, expect }];
    state.cases[tool] = (await Api.saveMicroTests(tool, cases)).cases;
    await loadCases();
    say(`Saved "${name}" for ${tool} (library/micro_tests/${tool}.json).`, 'success');
  }));

  $('[data-role="cases"]').addEventListener('click', event => {
    const button = event.target.closest('[data-case]');
    if (!button) return;
    const { tool } = button.dataset;
    const testCase = state.cases[tool]?.[Number(button.dataset.index)];
    if (!testCase) return;
    if (button.dataset.case === 'load') { writeCase(testCase); say(`Loaded "${testCase.name}".`); }
    if (button.dataset.case === 'run') busy(async () => {
      const run = await runOne(testCase.task, testCase.tools, testCase.expect, testCase.name);
      state.tab = 'flow';
      say(`"${testCase.name}": ${run.status}, test condition ${run.expectation?.status === 'pass' ? 'met' : 'not met'}.`);
      render();
    });
    if (button.dataset.case === 'delete' && confirm(`Delete the test condition "${testCase.name}"?`)) busy(async () => {
      state.cases[tool] = (await Api.saveMicroTests(tool, state.cases[tool].filter(c => c !== testCase))).cases;
      await loadCases();
      say(`Deleted "${testCase.name}".`);
    });
  });

  $('[data-role="run-all"]').addEventListener('click', () => busy(async () => {
    const all = checkedTools().flatMap(tool => state.cases[tool] || []);
    if (!all.length) { say('There are no saved test conditions for the ticked tools.', 'danger'); return; }
    let met = 0;
    for (const [index, testCase] of all.entries()) {
      say(`Running ${index + 1} of ${all.length}: "${testCase.name}"…`);
      const run = await runOne(testCase.task, testCase.tools, testCase.expect, testCase.name);
      met += run.expectation?.status === 'pass' ? 1 : 0;
      state.tab = 'compare';
      render();
    }
    say(`Ran ${all.length} test condition${all.length === 1 ? '' : 's'}: ${met} met, ${all.length - met} not met.`);
  }));
}
