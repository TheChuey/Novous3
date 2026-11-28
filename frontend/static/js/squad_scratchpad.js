import { Api } from './api.js';
import { appendMarkdown } from './markdown.js';
import { buildStandaloneHtml, setupScratchpadReader } from './scratchpad_reader.js';
import { attachScratchpadSwitcher } from './scratchpad_switcher.js';
import {
  buildCalls, callLabel, gaugeSegments, mergeEntries, parseJson, usageKey,
} from './squad_context_model.js';

// One squad scratchpad dialog at a time; opening another (e.g. for a new run) replaces it.
let openDialog = null;

async function request(path, options) {
  const response = await fetch(`/api/agent-memory/squad-scratchpads${path}`, options);
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(body.detail || `Request failed (${response.status})`);
  }
  return response.json();
}

function renderEntries(target, entries) {
  target.replaceChildren();
  if (!entries.length) {
    target.textContent = 'No entries match this selection.';
    return;
  }
  for (const entry of entries) {
    const card = document.createElement('details');
    card.className = 'codebuilder-scratchpad-entry';
    card.dataset.kind = entry.kind;
    card.dataset.readerItem = '';
    card.open = true;
    const heading = document.createElement('summary');
    heading.textContent = `${entry.author} · ${entry.kind} · ${entry.title}`;
    const meta = document.createElement('p');
    meta.className = 'text-muted small';
    meta.textContent = `${new Date(entry.created_at).toLocaleString()}${entry.truncated ? ' · content truncated' : ''}`;
    const body = document.createElement('div');
    body.className = 'prompt-rich-markdown';
    appendMarkdown(body, entry.content);
    card.append(heading, meta, body);
    target.append(card);
  }
}

function markdown(run, entries) {
  const lines = [`# Squad scratchpad: ${run.squad_id}`, '', `- Run: ${run.run_id}`,
    `- Status: ${run.status}`, `- Request: ${run.query}`, ''];
  for (const entry of entries) {
    lines.push(`## ${entry.title}`, '', `- Agent: ${entry.author}`, `- Type: ${entry.kind}`,
      `- Time: ${entry.created_at}`, ...(entry.truncated ? ['- Content truncated'] : []),
      '', entry.content, '');
  }
  return lines.join('\n');
}

// --- Context window view (Lead runs) -------------------------------------------------------

const fmt = value => Number(value || 0).toLocaleString();

function el(tag, className = '', text) {
  const node = document.createElement(tag);
  if (className) node.className = className;
  if (text !== undefined && text !== null) node.textContent = String(text);
  return node;
}

function liveText(usage) {
  return `Live · round ${usage.round}: ${fmt(usage.estimated_tokens)} tokens (${usage.percent}% of ${fmt(usage.num_ctx)})`;
}

function renderGauge(call, usage) {
  const context = call.context || {};
  const wrap = el('div', 'sp-ctx-gauge');
  const bar = el('div', 'sp-ctx-bar');
  bar.setAttribute('role', 'img');
  bar.setAttribute('aria-label', `Context window about ${context.percent ?? 0}% used, including the reply reserve`);
  const keys = el('p', 'sp-ctx-keys small');
  for (const segment of gaugeSegments(context)) {
    const label = segment.name.replace('_', ' ');
    const part = el('span', `sp-ctx-seg sp-ctx-seg-${segment.name}`);
    part.style.width = `${segment.percent}%`;
    part.title = `${label}: ${fmt(segment.tokens)} tokens`;
    bar.append(part);
    const key = el('span', 'sp-ctx-key');
    key.append(el('span', `sp-ctx-swatch sp-ctx-seg-${segment.name}`), document.createTextNode(` ${label} ${fmt(segment.tokens)}`));
    keys.append(key);
  }
  const measured = call.measured ? ` · measured prompt ${fmt(call.measured)}` : '';
  wrap.append(bar, keys, el('p', 'sp-ctx-legend small',
    `Estimated ${fmt(context.estimated_tokens)} tokens sent; ${context.percent ?? 0}% of ${fmt(context.num_ctx)} with the reply reserve${measured}`));
  const live = el('p', 'sp-ctx-live small', usage ? liveText(usage) : '');
  live.dataset.liveKey = usageKey(call.agent, call.kind === 'member' ? call.taskId : '');
  live.hidden = !usage || call.status !== 'running';
  wrap.append(live);
  return wrap;
}

function renderSections(call) {
  const box = el('div', 'sp-ctx-sections');
  const context = call.context;
  if (!context) {
    box.append(el('p', 'text-muted', 'This context entry could not be read.'));
    return box;
  }
  const system = el('details', 'sp-ctx-section');
  system.append(el('summary', '', `System prompt · ${fmt(context.segments?.system)} tokens`),
    el('pre', 'sp-ctx-pre', context.system_prompt || '(not recorded)'));
  box.append(system);
  for (const section of context.sections || []) {
    const item = el('details', `sp-ctx-section${section.changed ? ' is-changed' : ''}`);
    item.open = call.kind !== 'lead' || Boolean(section.changed);
    const summary = el('summary', '', `${section.name.replace(/:$/, '')} · ${fmt(section.tokens)} tokens `);
    if (call.kind === 'lead' && call.context?.sections?.some(row => 'changed' in row)) {
      summary.append(el('span', `badge sp-ctx-flag${section.changed ? ' badge-warning' : ''}`, section.changed ? 'changed' : 'unchanged'));
    }
    item.append(summary, el('pre', 'sp-ctx-pre', section.text));
    box.append(item);
  }
  if (context.truncated) box.append(el('p', 'small text-warning', 'Long sections were shortened to fit the scratchpad.'));
  return box;
}

function markdownBlock(text) {
  const body = el('div', 'prompt-rich-markdown');
  appendMarkdown(body, text);
  return body;
}

function renderOutcome(call) {
  const box = el('div', 'sp-ctx-outcome');
  if (call.kind === 'lead') {
    box.append(el('h4', '', 'Lead decision'));
    if (!call.decisions.length) box.append(el('p', 'text-muted', 'Waiting for the Lead…'));
    for (const item of call.decisions) {
      const decision = item.decision || {};
      const head = decision.timed_out ? 'Decision timed out'
        : decision.action === 'delegate' ? `Delegate → ${decision.agent}`
        : decision.action === 'finish' ? `Finish (${decision.outcome})` : 'Unreadable decision';
      const card = el('article', `sp-ctx-decision ${item.valid ? 'is-valid' : 'is-rejected'}`);
      card.append(el('h5', '', `${item.valid ? '' : 'Rejected · '}${head}${item.attempt ? ` · attempt ${item.attempt}` : ''}`));
      if (item.error) card.append(el('p', 'sp-ctx-error', item.error));
      const rows = [['Assessment', decision.assessment], ['Task', decision.task],
        ['Expected output', decision.expected_output], ['Note', decision.note], ['Reply', decision.raw]];
      const list = el('dl');
      for (const [label, value] of rows) {
        if (value) list.append(el('dt', '', label), el('dd', '', value));
      }
      if (list.childElementCount) card.append(list);
      box.append(card);
    }
  } else if (call.kind === 'member') {
    if (call.task) box.append(el('h4', '', 'Task from the Lead'), el('pre', 'sp-ctx-pre', call.task.content));
    box.append(el('h4', '', call.result ? `Result (${call.status.replace('_', ' ')})` : 'Result'));
    box.append(call.result ? markdownBlock(call.result.content) : el('p', 'text-muted', 'Working…'));
  } else {
    box.append(el('h4', '', 'Final answer'));
    box.append(call.answer ? markdownBlock(call.answer.content) : el('p', 'text-muted', 'Writing the final answer…'));
  }
  return box;
}

function renderContextView(target, { entries, selected, usage, onSelect }) {
  target.replaceChildren();
  const calls = buildCalls(entries);
  if (!calls.length) {
    target.append(el('p', 'text-muted', 'No context entries in this run. Lead squad runs record what every model call was given.'));
    return null;
  }
  const chosen = calls.find(call => call.entryId === selected) || calls.at(-1);
  const layout = el('div', 'sp-ctx');
  const timeline = el('ol', 'sp-ctx-timeline');
  timeline.setAttribute('aria-label', 'Model calls in this run');
  for (const call of calls) {
    const item = el('li');
    const button = el('button', `sp-ctx-call${call === chosen ? ' is-selected' : ''}`);
    button.type = 'button';
    button.dataset.call = call.entryId;
    button.dataset.status = call.status;
    button.setAttribute('aria-current', call === chosen ? 'true' : 'false');
    button.append(el('span', 'sp-ctx-call-label', callLabel(call)),
      el('span', 'sp-ctx-call-status', call.status.replace('_', ' ')));
    button.addEventListener('click', () => onSelect(call.entryId));
    item.append(button);
    timeline.append(item);
  }
  const detail = el('section', 'sp-ctx-detail');
  const context = chosen.context || {};
  detail.append(el('h3', '', callLabel(chosen)),
    el('p', 'text-muted small', `${chosen.agent} · ${context.model || 'model unknown'} · window ${fmt(context.num_ctx)} tokens`),
    renderGauge(chosen, usage.get(usageKey(chosen.agent, chosen.kind === 'member' ? chosen.taskId : ''))),
    renderSections(chosen),
    renderOutcome(chosen));
  layout.append(timeline, detail);
  target.append(layout);
  return chosen.entryId;
}

/**
 * Open a recoverable, run-scoped squad scratchpad. While the chosen run is running, it follows
 * the run live; `view: 'context'` opens on the Context window (what each model call was given).
 * Without a preferred run, `squadId` opens on that squad's newest run.
 */
export async function openSquadScratchpad(preferredRun = '', { view: initialView = 'entries', squadId = '' } = {}) {
  openDialog?.close();
  const dialog = document.createElement('dialog');
  openDialog = dialog;
  dialog.className = 'squad-scratchpad-dialog reader-dialog';
  dialog.innerHTML = `
    <header class="squad-scratchpad-header"><h2>Squad scratchpad <span class="badge badge-success sp-live-badge" data-role="live" hidden>Live</span></h2>
      <button type="button" class="cb-btn" data-action="close">Close</button></header>
    <p class="text-muted small">Each run keeps its own scratchpad. Closing preserves it in the Run dropdown for later.</p>
    <div class="squad-scratchpad-controls">
      <label>Run <select class="form-select" data-role="run"></select></label>
      <label>Agent <select class="form-select" data-role="author"><option value="">All agents</option></select></label>
      <label>Type <select class="form-select" data-role="kind"><option value="">All types</option>
        <option>plan</option><option>code</option><option>test</option><option>fix</option>
        <option>summary</option><option>note</option>
        <option>context</option><option>decision</option><option>task</option><option>result</option></select></label>
      <div class="sp-view-toggle" role="group" aria-label="View">
        <button type="button" class="cb-btn" data-view="entries">Entries</button>
        <button type="button" class="cb-btn" data-view="context">Context window</button>
      </div>
      <label class="sp-follow" data-role="follow-label"><span><input type="checkbox" data-role="follow" checked> Follow newest call</span></label>
      <button type="button" class="cb-btn" data-action="refresh">Refresh</button>
      <button type="button" class="cb-btn" data-action="print">Print / Save PDF</button>
      <button type="button" class="cb-btn cb-btn-danger" data-action="clear">Clear notepad</button>
      <button type="button" class="cb-btn cb-btn-danger" data-action="clear-squad"
              title="Delete every saved notepad of the selected run's squad; other squads keep theirs">Clear all squad notepads</button>
    </div>
    <div data-role="reader"></div>
    <p data-role="status" role="status" aria-live="polite"></p>
    <div class="squad-scratchpad-content" data-role="content"></div>
    <details class="squad-scratchpad-note"><summary>Add a note</summary>
      <label>Title <input class="form-input" data-role="title" maxlength="200"></label>
      <label>Note <textarea class="form-input" data-role="note" maxlength="20000" rows="3"></textarea></label>
      <button type="button" class="cb-btn" data-action="note">Add note</button>
    </details>`;
  document.body.append(dialog);
  const select = dialog.querySelector('[data-role="run"]');
  const author = dialog.querySelector('[data-role="author"]');
  const kind = dialog.querySelector('[data-role="kind"]');
  const content = dialog.querySelector('[data-role="content"]');
  const status = dialog.querySelector('[data-role="status"]');
  const liveBadge = dialog.querySelector('[data-role="live"]');
  const followBox = dialog.querySelector('[data-role="follow"]');
  const followLabel = dialog.querySelector('[data-role="follow-label"]');
  let run = null;
  let displayed = [];
  let view = initialView === 'context' ? 'context' : 'entries';
  let selectedCall = null;
  let stream = null;
  let fetchTimer = null;
  const usage = new Map();
  const reader = setupScratchpadReader({
    content, toolbar: dialog.querySelector('[data-role="reader"]'),
    prefsKey: 'novous.squad.scratchpad.', title: 'Squad scratchpad',
    getMarkdown: () => markdown(run, displayed), filenameBase: 'novous-squad-scratchpad',
    onError: error => { status.textContent = `Could not save: ${error.message}`; },
  });
  const squadControls = dialog.querySelector('.squad-scratchpad-controls');
  attachScratchpadSwitcher({
    toolbar: dialog.querySelector('.squad-scratchpad-header'),
    content,
    nativeControls: squadControls ? [squadControls] : [],
    currentStore: 'squad',
    onRestore: () => loadRuns().catch(err => { status.textContent = err.message; }),
    // The header's Clear clears the selected run's notepad, like "Clear notepad".
    onNativeClear: () => clearNotepad().catch(err => { status.textContent = `Could not clear: ${err.message}`; }),
  });
  const clearSquadButton = dialog.querySelector('[data-action="clear-squad"]');
  let runList = [];

  dialog.addEventListener('close', () => {
    stopLive();
    if (openDialog === dialog) openDialog = null;
    dialog.remove();
  });

  // --- Live following ----------------------------------------------------------------------
  function stopLive() {
    clearTimeout(fetchTimer);
    stream?.close();
    stream = null;
    liveBadge.hidden = true;
  }

  function startLive() {
    if (!run || run.status !== 'running' || stream?.runId === run.run_id) return;
    stopLive();
    const runId = run.run_id;
    const source = new EventSource(`/api/orchestration/stream/${encodeURIComponent(runId)}`);
    source.runId = runId;
    stream = source;
    liveBadge.hidden = false;
    source.addEventListener('telemetry', message => {
      const event = parseJson(message.data);
      if (!event || !run || run.run_id !== runId) return;
      if (event.event_type === 'SCRATCHPAD_ENTRY') {
        clearTimeout(fetchTimer);
        fetchTimer = setTimeout(fetchNew, 150);
      } else if (event.event_type === 'CONTEXT_USAGE') {
        const data = event.data || {};
        const key = usageKey(data.agent_id, data.task_id);
        usage.set(key, data);
        content.querySelectorAll(`[data-live-key="${CSS.escape(key)}"]`).forEach(line => {
          line.textContent = liveText(data);
        });
      } else if (event.event_type === 'RUN_COMPLETE') {
        stopLive();
        loadRun().catch(error => { status.textContent = `Could not reload: ${error.message}`; });
      }
    });
    source.addEventListener('error', () => {
      if (source.readyState === EventSource.CLOSED && stream === source) {
        stream = null;
        liveBadge.hidden = true;
      }
    });
  }

  async function fetchNew() {
    if (!run) return;
    const runId = run.run_id;
    try {
      const data = await request(`/${encodeURIComponent(runId)}?after_version=${run.version || 0}`);
      if (!run || run.run_id !== runId) return;
      run = { ...data, entries: mergeEntries(run.entries, data.entries) };
      refreshAuthors();
      render();
    } catch (error) {
      status.textContent = `Could not fetch new entries: ${error.message}`;
    }
  }

  // --- Loading and rendering ---------------------------------------------------------------
  async function loadRuns() {
    const data = await request('');
    runList = data.runs;
    select.replaceChildren();
    for (const item of data.runs) {
      select.add(new Option(`${item.squad_id} · ${item.status} · ${item.run_id}`, item.run_id));
    }
    let notice = '';
    if ([...select.options].some(option => option.value === preferredRun)) {
      select.value = preferredRun;
    } else if (squadId) {
      // Runs are listed newest first.
      const own = data.runs.find(item => item.squad_id === squadId);
      if (own) select.value = own.run_id;
      else notice = `${squadId} has no runs yet (Test run starts one)${select.value ? '; showing the newest run' : ''}.`;
      squadId = '';  // only on opening: Refresh keeps the run chosen in the list
    }
    if (!select.value) {
      run = null;
      content.textContent = 'No squad scratchpads are available.';
      status.textContent = notice;
      showSquadButton();
      return;
    }
    await loadRun();
    if (notice) status.textContent += ` · ${notice}`;
  }
  function refreshAuthors() {
    const previous = author.value;
    author.replaceChildren(new Option('All agents', ''));
    for (const name of [...new Set(run.entries.map(entry => entry.author))].sort()) {
      author.add(new Option(name, name));
    }
    author.value = [...author.options].some(option => option.value === previous) ? previous : '';
  }
  /** "Clear all <squad> notepads" names the selected run's squad. */
  function showSquadButton() {
    clearSquadButton.disabled = !run;
    clearSquadButton.textContent = run ? `Clear all ${run.squad_id} notepads` : 'Clear all squad notepads';
  }
  async function loadRun() {
    run = await request(`/${encodeURIComponent(select.value)}`);
    showSquadButton();
    refreshAuthors();
    render();
    if (run.status === 'running') startLive();
    else stopLive();
  }
  function render() {
    if (!run) return;
    displayed = run.entries.filter(entry =>
      (!author.value || entry.author === author.value) && (!kind.value || entry.kind === kind.value));
    if (view === 'context') {
      const detail = content.querySelector('.sp-ctx-detail');
      const keepScroll = detail && content.querySelector('.sp-ctx-call.is-selected')?.dataset.call === selectedCall
        ? detail.scrollTop : 0;
      if (followBox.checked && stream) selectedCall = null;  // newest call
      selectedCall = renderContextView(content, {
        entries: run.entries, selected: selectedCall, usage,
        onSelect: entryId => {
          selectedCall = entryId;
          followBox.checked = false;
          render();
        },
      });
      const fresh = content.querySelector('.sp-ctx-detail');
      if (fresh && keepScroll) fresh.scrollTop = keepScroll;
    } else {
      renderEntries(content, displayed);
    }
    reader.refresh();
    dialog.querySelectorAll('[data-view]').forEach(button =>
      button.setAttribute('aria-pressed', String(button.dataset.view === view)));
    followLabel.hidden = view !== 'context';
    status.textContent = `${run.total} entries · ${run.status} · ${run.query}`;
  }
  function fullHtml() {
    const full = document.createElement('div');
    renderEntries(full, run.entries);
    return buildStandaloneHtml(`Squad scratchpad: ${run.squad_id} · ${run.run_id}`, full, 0.95);
  }
  async function clearNotepad() {
    if (!run) throw new Error('Select a run first.');
    if (!confirm('Clear this notepad? The entries will be permanently removed.')) return;
    await request(`/${encodeURIComponent(run.run_id)}?expected_version=${run.version || 0}`, { method: 'DELETE' });
    const cleared = run.squad_id;
    await loadRuns();
    status.textContent = `Notepad cleared (${cleared} · ${run ? 'now showing the newest run' : 'no runs left'}).`;
  }
  /** Delete every saved notepad of the selected run's squad (runs still running are kept). */
  async function clearSquadNotepads() {
    if (!run) throw new Error('Select a run first.');
    const squad = run.squad_id;
    const count = runList.filter(item => item.squad_id === squad).length;
    if (!confirm(`Delete all ${count} saved notepad${count === 1 ? '' : 's'} of ${squad}? Other squads keep theirs, `
      + 'and runs still running are kept. This cannot be undone.')) return;
    const result = await request(`?squad_id=${encodeURIComponent(squad)}`, { method: 'DELETE' });
    preferredRun = '';
    await loadRuns();
    status.textContent = `Deleted ${result.cleared} notepad${result.cleared === 1 ? '' : 's'} of ${squad}`
      + `${result.running ? `; ${result.running} still running ${result.running === 1 ? 'was' : 'were'} kept` : ''}.`;
  }
  dialog.addEventListener('cancel', () => { dialog.close(); });
  dialog.addEventListener('click', async event => {
    const viewButton = event.target.closest('[data-view]');
    if (viewButton) {
      view = viewButton.dataset.view;
      render();
      return;
    }
    const action = event.target.closest('button')?.dataset.action;
    if (!action) return;
    try {
      if (action === 'close') { dialog.close(); return; }
      if (action === 'refresh') { preferredRun = select.value; await loadRuns(); }
      if (action === 'clear') await clearNotepad();
      if (action === 'clear-squad') await clearSquadNotepads();
      if (!run && !['close', 'refresh', 'clear', 'clear-squad'].includes(action)) throw new Error('Select a run first.');
      if (action === 'print') {
        const popup = window.open('', '_blank');
        if (!popup) throw new Error('The browser blocked the print window. Allow pop-ups and try again.');
        popup.document.open();
        popup.document.write(fullHtml());
        popup.document.close();
        popup.focus();
        popup.print();
      }
      if (action === 'note') {
        const title = dialog.querySelector('[data-role="title"]');
        const note = dialog.querySelector('[data-role="note"]');
        if (!title.value.trim() || !note.value.trim()) throw new Error('Enter a title and note.');
        await request(`/${encodeURIComponent(run.run_id)}/notes`, {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ title: title.value.trim(), content: note.value.trim() }),
        });
        title.value = ''; note.value = '';
        await loadRun();
      }
    } catch (error) {
      if (error.name !== 'AbortError') status.textContent = `Scratchpad: ${error.message}`;
    }
  });
  select.addEventListener('change', () => {
    stopLive();
    usage.clear();
    selectedCall = null;
    loadRun().catch(error => { status.textContent = `Could not load scratchpad: ${error.message}`; });
  });
  followBox.addEventListener('change', () => { if (followBox.checked) render(); });
  author.addEventListener('change', render);
  kind.addEventListener('change', render);
  dialog.showModal();
  try { await loadRuns(); } catch (error) { status.textContent = `Could not load scratchpads: ${error.message}`; }
}
