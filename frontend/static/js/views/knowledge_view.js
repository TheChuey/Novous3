/**
 * Knowledge tab: every knowledge source with its counts (the knowledge TOC), the documents and
 * actions of the source being viewed, and the shared background indexing job.
 *
 * Viewing a source never changes the default source; "Make default" does. Every per-source
 * action names its branch explicitly, so any source can be browsed and managed.
 */
import { Api } from '../api.js';
import { AppState } from '../shell.js';
import { ragWarningNodes } from '../rag_warnings.js';
import { loadKnowledgeCoverage, renderKnowledgeTree } from '../knowledge_tree.js';

const ACTIVE_JOB = ['queued', 'running', 'pausing', 'stopping'];
const BLOCKING_JOB = ['queued', 'running', 'pausing', 'paused', 'stopping', 'awaiting_decision'];
const STOPPABLE_JOB = ['queued', 'running', 'pausing', 'paused', 'awaiting_decision'];
const JOB_LABELS = {
  queued: 'Starting',
  running: 'Indexing',
  pausing: 'Pausing after current file',
  stopping: 'Stopping after current file',
  stopped: 'Stopped',
  awaiting_decision: 'Waiting for your choice',
  paused: 'Paused',
  completed: 'Complete',
  completed_with_skips: 'Complete (some files skipped)',
  completed_with_errors: 'Complete with errors',
  unavailable: 'Folder unavailable',
  failed: 'Failed',
  idle: 'Waiting to start'
};
const JOB_BADGES = {
  queued: ['Indexing', 'badge-accent'],
  running: ['Indexing', 'badge-accent'],
  pausing: ['Pausing', 'badge-warning'],
  stopping: ['Stopping', 'badge-warning'],
  paused: ['Paused', 'badge-warning'],
  awaiting_decision: ['Needs a choice', 'badge-warning']
};
const DEFAULT_TIP = 'Agents and searches use the default source when no branch is named.';
const RUNNING_REFRESH_MS = 10000;

function node(tag, className = '', text = '') {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  return element;
}

function button(label, className = 'btn btn-sm', title = '') {
  const element = node('button', className, label);
  element.type = 'button';
  if (title) element.title = title;
  return element;
}

function plural(count, word) {
  const value = Number(count) || 0;
  return `${value} ${word}${value === 1 ? '' : 's'}`;
}

function isRunning(status) {
  return ACTIVE_JOB.includes(status) || status === 'awaiting_decision';
}

export function renderKnowledgeView(container) {
  container.innerHTML = `
    <div class="sq-page kn-page">
      <header class="sq-page-head">
        <div>
          <h2>Knowledge</h2>
          <p class="text-muted">Browse every knowledge source and its indexed documents, and manage indexing.</p>
          <p class="small text-muted" data-role="rag-connection" role="status" aria-live="polite"></p>
        </div>
        <div class="root-management-actions kn-head-actions">
          <button class="btn" type="button" data-role="rag-start"
            title="Start RAG-Memory (knowledge tools work again)">Start RAG</button>
          <button class="btn btn-danger" type="button" data-role="rag-stop"
            title="Stop RAG-Memory; a running scan pauses and resumes on the next start">Stop RAG</button>
          <button class="btn" type="button" data-role="open-manager"
            title="Open the RAG-Memory Manager window on this computer">Open RAG Manager</button>
        </div>
      </header>

      <section class="card kn-indexing" aria-labelledby="kn-indexing-title">
        <div class="kn-section-head">
          <h3 id="kn-indexing-title">Indexing</h3>
          <div class="root-management-actions">
            <button class="btn btn-sm" type="button" data-job="pause">Pause</button>
            <button class="btn btn-sm btn-danger" type="button" data-job="stop">Stop indexing</button>
            <button class="btn btn-sm" type="button" data-job="resume">Resume</button>
          </div>
        </div>
        <p class="small" data-role="job" role="status" aria-live="polite">Loading indexing status…</p>
        <div class="root-management-actions kn-schedule">
          <label class="small" for="kn-resume-at">Resume a paused scan at</label>
          <input id="kn-resume-at" class="form-input" type="datetime-local">
          <button class="btn btn-sm" type="button" data-job="schedule">Schedule resume</button>
        </div>
        <div class="root-management-actions kn-error-actions" data-role="error-actions" hidden>
          <span class="small">Retry this file, skip only it, or skip all remaining errors?</span>
          <button class="btn btn-sm" type="button" data-job="error-retry">Retry this file</button>
          <button class="btn btn-sm" type="button" data-job="error-skip">Skip this file</button>
          <button class="btn btn-sm btn-danger" type="button" data-job="error-skip-all">Skip all remaining errors</button>
        </div>
      </section>

      <p class="small kn-status" data-role="status" role="status" aria-live="polite"></p>

      <div class="kn-layout">
        <section class="card kn-sources" aria-labelledby="kn-sources-title">
          <div class="kn-section-head">
            <h3 id="kn-sources-title">Sources</h3>
            <button class="btn btn-sm" type="button" data-role="refresh"
              title="Reload sources, documents and indexing status">Refresh</button>
          </div>
          <p class="small text-muted">Pick a source to see its documents and actions.</p>
          <ul class="kn-source-list" data-role="sources" aria-label="Knowledge sources">
            <li class="text-muted small">Loading sources…</li>
          </ul>
          <details class="ov-add-source" data-role="add-panel">
            <summary>Add a knowledge source</summary>
            <form class="kn-form" data-role="add-source">
              <label class="small" for="knowledge-name">Source name</label>
              <input id="knowledge-name" class="form-input" name="name" type="text" required
                placeholder="Business decisions">
              <label class="small" for="knowledge-path">Folder to index</label>
              <textarea id="knowledge-path" class="form-input root-path-input" name="path" rows="2" required
                placeholder="E:\\Documents\\Knowledge"></textarea>
              <button class="btn btn-primary" type="submit">Save knowledge source</button>
            </form>
          </details>
        </section>

        <section class="card kn-detail" data-role="detail" aria-label="Selected knowledge source">
          <p class="text-muted">Loading…</p>
        </section>
      </div>
    </div>`;

  const page = container.querySelector('.kn-page');
  const $ = selector => page.querySelector(selector);
  const sourceList = $('[data-role="sources"]');
  const detail = $('[data-role="detail"]');
  const status = $('[data-role="status"]');
  const jobStatus = $('[data-role="job"]');
  const resumeAtInput = $('#kn-resume-at');
  const errorActions = $('[data-role="error-actions"]');
  const addPanel = $('[data-role="add-panel"]');

  let sources = [];
  let viewedSourceId = null;
  let frame = null; // Live references into the detail panel of the viewed source.
  let job = { status: 'idle' };
  let documentsToken = 0;
  let lastSourcesRefresh = 0;
  let refreshing = false;

  function showStatus(message, kind = 'muted') {
    status.textContent = message;
    status.className = `small kn-status text-${kind}`;
  }

  const sourceById = id => sources.find(source => source.id === id);
  const defaultSourceId = () => sources.find(source => source.selected)?.id || null;

  /** RAG-Memory moves the default on add, restore and delete; say so when it happened. */
  function defaultChangeNote(beforeId) {
    const now = sources.find(source => source.selected);
    return now && now.id !== beforeId ? ` "${now.name}" is now the default source.` : '';
  }

  // --- RAG-Memory service (the standalone app) ----------------------------------------------

  const connectionLine = $('[data-role="rag-connection"]');
  const startButton = $('[data-role="rag-start"]');
  const stopButton = $('[data-role="rag-stop"]');
  const openManagerButton = $('[data-role="open-manager"]');

  function showConnection(info) {
    const target = info.target || {};
    const where = (info.health && info.health.home) || target.url || '';
    let text;
    if (info.connected) {
      text = `RAG-Memory: ${target.name || 'connected'} · ${where}`
        + (info.stops_with_novous ? ' · stops when Novous stops' : '');
    } else if (info.stopped_by_user) {
      text = 'RAG-Memory is stopped. Click Start RAG to start it.';
    } else {
      text = `RAG-Memory is not connected (${info.problem || target.url || 'unknown'}).`;
    }
    connectionLine.textContent = text;
    connectionLine.className = `small text-${info.connected ? 'muted' : 'danger'}`;
    startButton.disabled = info.connected || !info.can_control;
    stopButton.disabled = !info.connected || !info.can_control;
  }

  function refreshConnection() {
    return Api.getRagConnection().then(showConnection).catch(() => { connectionLine.textContent = ''; });
  }

  stopButton.addEventListener('click', async () => {
    if (!confirm('Stop RAG-Memory? Knowledge tools stop working until you click Start RAG. '
      + 'A scan in progress pauses and resumes on the next start.')) return;
    stopButton.disabled = true;
    showStatus('Stopping RAG-Memory…');
    try {
      const result = await Api.stopRagService();
      showConnection(result.connection);
      showStatus('RAG-Memory is stopping. It stays off until you click Start RAG.', 'success');
      setTimeout(refreshConnection, 4000);
    } catch (error) {
      showStatus(`Could not stop RAG-Memory: ${error.message}`, 'danger');
      refreshConnection();
    }
  });

  startButton.addEventListener('click', async () => {
    startButton.disabled = true;
    showStatus('Starting RAG-Memory… (this can take a few seconds)');
    try {
      const result = await Api.startRagService();
      showConnection(result.connection);
      showStatus('RAG-Memory is running.', 'success');
      await refreshAll();
    } catch (error) {
      showStatus(`Could not start RAG-Memory: ${error.message}`, 'danger');
      refreshConnection();
    }
  });

  openManagerButton.addEventListener('click', async () => {
    openManagerButton.disabled = true;
    try {
      await Api.openRagManager();
      showStatus('RAG-Memory Manager is opening in its own window.', 'success');
    } catch (error) {
      showStatus(`Could not open the RAG-Memory Manager: ${error.message}`, 'danger');
    } finally {
      setTimeout(() => { openManagerButton.disabled = false; }, 2000);
    }
  });

  // --- Sources (the knowledge TOC) ----------------------------------------------------------

  function jobBadge(source) {
    if (job.base_id !== source.id) return null;
    const badge = JOB_BADGES[job.status];
    return badge ? node('span', `badge ${badge[1]}`, badge[0]) : null;
  }

  function sourceRow(source) {
    const item = node('li');
    const row = button('', 'kn-source');
    row.dataset.sourceId = source.id;
    row.title = source.path;
    if (source.id === viewedSourceId) row.setAttribute('aria-current', 'true');
    const head = node('span', 'kn-source-head');
    head.append(node('span', 'kn-source-name', source.name));
    if (source.selected) head.append(node('span', 'badge badge-success', 'Default'));
    const running = jobBadge(source);
    if (running) head.append(running);
    row.append(head, node('span', 'small text-muted',
      `${plural(source.documents, 'doc')} · ${plural(source.chunks, 'chunk')}`));
    const problems = [];
    if (!source.exists) problems.push('folder unavailable');
    if (source.warnings?.length) problems.push(plural(source.warnings.length, 'warning'));
    if (problems.length) row.append(node('span', 'small text-warning', `⚠ ${problems.join(' · ')}`));
    item.append(row);
    return item;
  }

  function renderSourceList() {
    const focused = sourceList.contains(document.activeElement) ? document.activeElement.dataset.sourceId : null;
    sourceList.replaceChildren();
    const active = sources.filter(source => source.active);
    const archived = sources.filter(source => !source.active);
    active.forEach(source => sourceList.append(sourceRow(source)));
    if (archived.length) {
      sourceList.append(node('li', 'kn-source-group small text-muted', `Archived (${archived.length})`));
      archived.forEach(source => sourceList.append(sourceRow(source)));
    }
    if (!sources.length) {
      sourceList.append(node('li', 'text-muted small', 'No knowledge sources yet. Add one below.'));
    }
    if (focused) sourceList.querySelector(`[data-source-id="${CSS.escape(focused)}"]`)?.focus();
  }

  async function loadSources() {
    const data = await Api.getRagBases();
    sources = data.bases || [];
    lastSourcesRefresh = Date.now();
    if (!sourceById(viewedSourceId)) {
      viewedSourceId = (sources.find(source => source.selected && source.active)
        || sources.find(source => source.active) || sources[0])?.id || null;
    }
    renderSourceList();
  }

  sourceList.addEventListener('click', event => {
    const row = event.target.closest('[data-source-id]');
    if (!row) return;
    if (row.dataset.sourceId !== viewedSourceId) viewSource(row.dataset.sourceId);
    // One-column layout (narrow window): the details sit below the list, so bring them into view.
    if (window.matchMedia('(max-width: 900px)').matches) detail.scrollIntoView({ behavior: 'smooth', block: 'start' });
  });

  $('[data-role="add-source"]').addEventListener('submit', async event => {
    event.preventDefault();
    const form = event.currentTarget;
    const data = new FormData(form);
    const submit = form.querySelector('[type="submit"]');
    submit.disabled = true;
    const defaultBefore = defaultSourceId();
    try {
      const added = await Api.addRagBase(String(data.get('name')).trim(), String(data.get('path')).trim());
      form.reset();
      viewedSourceId = added.id;
      await loadSources();
      await showViewed({ rebuild: true });
      showStatus(`Saved "${added.name}" for ${added.path}.${defaultChangeNote(defaultBefore)} `
        + 'Click Index this source to index its folder.', 'success');
    } catch (error) {
      showStatus(`Could not save source: ${error.message}`, 'danger');
    } finally {
      submit.disabled = false;
    }
  });

  // --- The viewed source: details, actions, documents, add text ------------------------------

  function frameKey(source) {
    return [source.id, source.name, source.active, source.selected, source.exists, source.path].join('|');
  }

  function viewSource(id) {
    viewedSourceId = id;
    renderSourceList();
    showViewed({ rebuild: true });
  }

  async function showViewed({ rebuild = false } = {}) {
    const source = sourceById(viewedSourceId);
    if (!source) {
      frame = null;
      detail.replaceChildren(node('p', 'text-muted', sources.length
        ? 'Pick a source on the left to see its documents.'
        : 'No knowledge sources yet. Open "Add a knowledge source" to create the first branch.'));
      return;
    }
    if (rebuild || !frame || frame.key !== frameKey(source)) buildFrame(source);
    await loadDocuments();
  }

  function buildFrame(source) {
    // Keep what the user typed when the same source is redrawn (e.g. after a rename).
    const previous = frame && frame.sourceId === source.id ? frame : null;
    const readOnly = !source.active;

    const head = node('div', 'kn-detail-head');
    const badges = node('span', 'kn-badges');
    head.append(node('h3', '', source.name), badges);

    const where = node('p', 'small text-muted kn-path',
      `${source.path}${source.exists ? '' : ' (folder unavailable)'}`
      + (source.cloud_provider ? ` · ${source.cloud_provider} folder: online-only files are downloaded before indexing` : ''));

    const idLine = node('div', 'kn-id small');
    const idCode = node('code', '', source.id);
    const copy = button('Copy', 'btn btn-sm btn-ghost', 'Copy the branch ID');
    copy.addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(source.id);
        showStatus('Branch ID copied.', 'success');
      } catch (_) {
        const range = document.createRange();
        range.selectNodeContents(idCode);
        const selection = window.getSelection();
        selection.removeAllRanges();
        selection.addRange(range);
        showStatus('Branch ID selected: press Ctrl+C to copy it.');
      }
    });
    idLine.append(node('span', 'text-muted', 'Branch ID'), idCode, copy);

    const parts = [head, where, idLine];
    if (readOnly) {
      parts.push(node('p', 'small text-warning',
        'This source is archived. Its index is kept and agents can still search it. Restore it to index or change it.'));
    }
    const warnings = node('div', 'kn-warnings');
    const summary = node('p', 'kn-summary', 'Loading documents…');

    const actions = node('div', 'root-management-actions kn-actions');
    const buttons = {
      makeDefault: button(source.selected ? 'Default source' : 'Make default', 'btn btn-sm', DEFAULT_TIP),
      index: button('Index this source', 'btn btn-sm btn-primary', 'Index new and changed files in this folder'),
      open: button('Open folder', 'btn btn-sm', 'Open this folder on this computer'),
      rename: button('Rename'),
      archive: button(source.active ? 'Archive' : 'Restore', 'btn btn-sm',
        source.active ? 'Stop indexing this source and stop using it as the default; its folder and index are kept'
          : 'Make this source active again with its saved index'),
      clear: button('Clear index', 'btn btn-sm btn-danger', 'Remove everything indexed from this source; files on disk stay'),
      remove: button('Delete branch', 'btn btn-sm btn-danger', 'Delete this source and its index; the folder and files stay')
    };
    Object.entries({
      makeDefault: 'default', index: 'index', open: 'open', rename: 'rename',
      archive: source.active ? 'archive' : 'restore', clear: 'clear', remove: 'delete'
    }).forEach(([key, action]) => {
      buttons[key].addEventListener('click', () => sourceAction(action, source.id));
      actions.append(buttons[key]);
    });

    // Folder tree: every file in the folder with its subfolder, indexed or not and why.
    const treeState = previous?.treeState || {};
    const docsHead = node('div', 'kn-docs-head');
    const filter = node('input', 'form-input kn-filter');
    filter.type = 'search';
    filter.placeholder = 'Filter by name or folder';
    filter.setAttribute('aria-label', `Filter files in ${source.name}`);
    filter.value = treeState.filter || '';
    filter.addEventListener('input', () => {
      treeState.filter = filter.value;
      renderFiles();
    });
    docsHead.append(node('h4', '', 'Folder contents'), filter);
    const tree = node('div', 'kn-tree');
    tree.setAttribute('aria-label', `Files in ${source.name}`);
    tree.append(node('p', 'small text-muted', 'Checking the folder…'));

    const addText = node('details', 'kn-add-text');
    addText.open = previous?.addText.open || false;
    const form = node('form', 'rag-add-form');
    const titleInput = node('input', 'form-input');
    titleInput.type = 'text';
    titleInput.required = true;
    titleInput.placeholder = 'Text title (the same title replaces it)';
    titleInput.setAttribute('aria-label', 'Text title');
    titleInput.value = previous?.titleInput.value || '';
    const textInput = node('textarea', 'form-input');
    textInput.rows = 5;
    textInput.required = true;
    textInput.placeholder = 'Text to add to this source';
    textInput.setAttribute('aria-label', 'Text to add');
    textInput.value = previous?.textInput.value || '';
    const addButton = node('button', 'btn btn-sm btn-primary', 'Add text');
    addButton.type = 'submit';
    const addRow = node('div', 'root-management-actions');
    addRow.append(addButton);
    form.append(
      node('p', 'small text-muted', 'Saved as a document in this source; agents can search it once it is added.'),
      titleInput, textInput, addRow);
    form.addEventListener('submit', event => {
      event.preventDefault();
      addTextToSource(source.id);
    });
    addText.append(node('summary', '', 'Add text to this source'), form);

    parts.push(warnings, summary, actions, docsHead, tree, addText);
    detail.replaceChildren(...parts);
    frame = {
      sourceId: source.id, key: frameKey(source), badges, warnings, summary, tree, treeState, filter,
      addText, titleInput, textInput, addButton, buttons, coverage: null
    };
    applyJobState();
  }

  async function loadDocuments() {
    const target = frame;
    if (!target) return;
    const token = ++documentsToken;
    try {
      const overview = await Api.getRagDocuments(target.sourceId);
      const coverage = await loadKnowledgeCoverage(target.sourceId, overview);
      if (token !== documentsToken || frame !== target) return;
      target.coverage = coverage;
      target.warnings.replaceChildren(...ragWarningNodes(overview.warnings));
      const types = Object.entries(overview.types || {})
        .sort((a, b) => b[1] - a[1])
        .map(([type, total]) => `${type} ${total}`).join(', ');
      target.summary.textContent = `${plural(overview.documents, 'document')} · ${plural(overview.chunks, 'chunk')}`
        + (types ? ` · ${types}` : '');
      target.summary.className = 'kn-summary';
      renderFiles();
    } catch (error) {
      if (token !== documentsToken || frame !== target) return;
      target.summary.textContent = `Could not load documents: ${error.message}`;
      target.summary.className = 'kn-summary text-danger';
    }
  }

  function renderFiles() {
    const target = frame;
    if (!target?.coverage) return;
    renderKnowledgeTree(target.tree, {
      coverage: target.coverage,
      readOnly: !sourceById(target.sourceId)?.active,
      onRemove: removeDocument,
      state: target.treeState
    });
  }

  async function removeDocument(file, control) {
    const target = frame;
    if (!confirm(`Remove "${file.name}" from the index? The file on disk is not touched.`)) return;
    control.disabled = true;
    try {
      await Api.deleteRagDocument(file.path, target.sourceId);
      showStatus(`Removed ${file.name} from the index.`, 'success');
      await loadSources();
      await showViewed();
    } catch (error) {
      showStatus(`Could not remove ${file.name}: ${error.message}`, 'danger');
      control.disabled = false;
    }
  }

  async function addTextToSource(sourceId) {
    const target = frame;
    const source = sourceById(sourceId);
    if (!target || !source?.active) return;
    const title = target.titleInput.value.trim();
    const text = target.textInput.value;
    if (!title || !text.trim()) return;
    target.addButton.disabled = true;
    showStatus('Embedding text…');
    try {
      const result = await Api.addRagText(title, text, sourceId);
      target.titleInput.value = '';
      target.textInput.value = '';
      showStatus(`Added "${title}" to "${source.name}" (${plural(result.chunks, 'chunk')}).`, 'success');
      await loadSources();
      await showViewed();
    } catch (error) {
      showStatus(`Could not add text: ${error.message}`, 'danger');
    } finally {
      applyJobState();
    }
  }

  const ACTION_TEXT = {
    default: 'make it the default source', index: 'start indexing', open: 'open the folder',
    rename: 'rename the source', archive: 'archive the source', restore: 'restore the source',
    clear: 'clear the index', delete: 'delete the branch'
  };

  async function sourceAction(action, sourceId) {
    const source = sourceById(sourceId);
    if (!source) return;
    const defaultBefore = defaultSourceId();
    Object.values(frame?.buttons || {}).forEach(control => { control.disabled = true; });
    try {
      if (action === 'default') {
        await Api.selectRagBase(source.id);
        await loadSources();
        showStatus(`"${source.name}" is now the default source.`, 'success');
      } else if (action === 'index') {
        const started = await Api.reindexRag(source.id);
        renderJob(started);
        if (started.status === 'paused') {
          showStatus('The previous scan is still paused. Resume it to finish the remaining files.', 'warning');
        } else if (['queued', 'running'].includes(started.status)) {
          showStatus(`Indexing "${source.name}".`, 'success');
        } else {
          showStatus(`The scan was not started (status: ${started.status}).`, 'warning');
        }
      } else if (action === 'open') {
        await Api.openRagBaseFolder(source.id);
        showStatus(`Opened the folder for "${source.name}".`, 'success');
      } else if (action === 'rename') {
        const name = prompt('New knowledge source name:', source.name);
        if (name === null || !name.trim()) return;
        await Api.renameRagBase(source.id, name);
        await loadSources();
        showStatus(`Renamed the source to "${name.trim()}".`, 'success');
      } else if (action === 'archive') {
        if (!confirm(`Archive "${source.name}"? Its folder and index are kept, and agents can still search it.`)) return;
        await Api.archiveRagBase(source.id);
        await loadSources();
        showStatus(`Archived "${source.name}".`, 'success');
      } else if (action === 'restore') {
        await Api.restoreRagBase(source.id);
        await loadSources();
        showStatus(`Restored "${source.name}" with its saved folder and index.${defaultChangeNote(defaultBefore)}`, 'success');
      } else if (action === 'clear') {
        if (!confirm(`Clear the saved index for "${source.name}"? The folder and its files stay.`)) return;
        const result = await Api.clearRagIndex(source.id);
        await loadSources();
        showStatus(`Cleared ${plural(result.removed, 'indexed document')} from "${source.name}".`, 'success');
      } else if (action === 'delete') {
        if (!confirm(`Delete "${source.name}" and its index? The branch is removed, but the folder and its files stay.`)) return;
        const result = await Api.deleteRagBase(source.id);
        await loadSources();
        showStatus(`Deleted "${result.name}" and ${plural(result.documents_removed, 'indexed document')}. `
          + `The folder was not touched.${defaultChangeNote(defaultBefore)}`, 'success');
      }
      await showViewed();
    } catch (error) {
      showStatus(`Could not ${ACTION_TEXT[action]}: ${error.message}`, 'danger');
    } finally {
      applyJobState();
    }
  }

  // --- Indexing job (one at a time, shared by all sources) -----------------------------------

  function applyJobState() {
    const state = job.status;
    const active = ACTIVE_JOB.includes(state);
    $('[data-job="pause"]').disabled = !active || state === 'pausing';
    $('[data-job="stop"]').disabled = !STOPPABLE_JOB.includes(state);
    $('[data-job="resume"]').disabled = !['paused', 'unavailable', 'failed'].includes(state);
    $('[data-job="schedule"]').disabled = state !== 'paused';
    resumeAtInput.disabled = state !== 'paused';
    errorActions.hidden = state !== 'awaiting_decision';
    errorActions.querySelectorAll('button').forEach(control => { control.disabled = state !== 'awaiting_decision'; });

    const source = frame && sourceById(frame.sourceId);
    if (!source) return;
    const readOnly = !source.active;
    const blocks = BLOCKING_JOB.includes(state);
    const { buttons } = frame;
    buttons.makeDefault.disabled = source.selected || readOnly;
    buttons.index.disabled = readOnly || active || state === 'awaiting_decision';
    buttons.open.disabled = !source.exists;
    buttons.rename.disabled = false;
    buttons.archive.disabled = false;
    buttons.clear.disabled = blocks || readOnly;
    buttons.remove.disabled = blocks && state !== 'paused' && job.base_id === source.id;
    frame.addButton.disabled = readOnly;
    frame.titleInput.disabled = readOnly;
    frame.textInput.disabled = readOnly;

    frame.badges.replaceChildren();
    if (source.selected) frame.badges.append(node('span', 'badge badge-success', 'Default'));
    if (readOnly) frame.badges.append(node('span', 'badge badge-warning', 'Archived'));
    const running = jobBadge(source);
    if (running) frame.badges.append(running);
  }

  function renderJob(nextJob) {
    const previous = job;
    job = nextJob || { status: 'idle' };
    AppState.ragScanJob = job;
    const name = sourceById(job.base_id)?.name
      || (sources.length && job.base_id ? 'A deleted source' : job.base_name) || 'Knowledge source';
    const progress = `${job.completed || 0}/${job.discovered || 0} file(s) checked · `
      + `${job.indexed || 0} indexed · ${job.unchanged || 0} unchanged · `
      + `${job.skipped?.length || 0} skipped · ${job.errors?.length || 0} errors`;
    const current = job.current ? ` — ${job.current}${job.phase ? ` (${job.phase})` : ''}` : '';
    const firstError = job.errors?.[0];
    const problem = job.pending_error
      ? ` — Needs your choice: ${job.pending_error.path} — ${job.pending_error.error}`
      : job.errors?.length
        ? `; ${job.errors.length} error(s), e.g. ${firstError.path || ''} — ${firstError.error || 'see the RAG-Memory log'}`
        : '';
    const resumeAt = job.resume_at ? ` · Resumes ${new Date(job.resume_at).toLocaleString()}` : '';
    const warnings = job.warnings?.length ? ` ⚠ ${job.warnings.map(warning => warning.message).join(' ')}` : '';
    jobStatus.textContent = job.status === 'idle'
      ? 'Index status: Waiting to start.'
      : `${name}: ${JOB_LABELS[job.status] || job.status} — ${progress}${problem}${resumeAt}${current}${warnings}`;
    jobStatus.className = `small ${
      warnings && ['completed', 'completed_with_skips'].includes(job.status) ? 'text-warning'
        : ['completed', 'completed_with_skips', 'running', 'queued'].includes(job.status) ? 'text-success'
          : ['paused', 'pausing', 'awaiting_decision'].includes(job.status) ? 'text-warning'
            : ['failed', 'completed_with_errors', 'unavailable'].includes(job.status) ? 'text-danger'
              : 'text-muted'
    }`;
    $('[data-job="resume"]').textContent = job.base_id && ['paused', 'unavailable', 'failed'].includes(job.status)
      ? `Resume ${name}` : 'Resume';

    applyJobState();
    if (previous.status !== job.status || previous.base_id !== job.base_id) renderSourceList();
    // New counts and documents: when a scan ends or pauses, and every few seconds while it runs.
    if (isRunning(previous.status) && !isRunning(job.status)) {
      refreshData({ documents: true });
    } else if (isRunning(job.status) && Date.now() - lastSourcesRefresh > RUNNING_REFRESH_MS) {
      refreshData({ documents: job.base_id === viewedSourceId });
    }
  }

  async function refreshData({ documents }) {
    if (refreshing) return;
    refreshing = true;
    try {
      await loadSources();
      if (documents || !frame || frame.key !== frameKey(sourceById(viewedSourceId) || {})) await showViewed();
    } catch (_) {
      // The next poll tries again; the job line already shows connection problems.
    } finally {
      refreshing = false;
    }
  }

  async function refreshJob() {
    try {
      renderJob(await Api.getRagScan());
    } catch (error) {
      jobStatus.textContent = `Could not load indexing status: ${error.message}`;
      jobStatus.className = 'small text-danger';
    }
  }

  page.querySelectorAll('[data-job]').forEach(control => control.addEventListener('click', async () => {
    const action = control.dataset.job;
    if (action.startsWith('error-') && !job.pending_error) return;
    control.disabled = true;
    try {
      if (action === 'pause') {
        renderJob(await Api.pauseRagScan());
        showStatus('Indexing pauses after the current file finishes.', 'success');
      } else if (action === 'stop') {
        renderJob(await Api.stopRagScan());
        showStatus('Indexing stops after the current file finishes.', 'success');
      } else if (action === 'resume') {
        renderJob(await Api.resumeRagScan());
        showStatus('Indexing resumed.', 'success');
      } else if (action === 'schedule') {
        if (!resumeAtInput.value) {
          showStatus('Choose a time to resume indexing.', 'danger');
          return;
        }
        const when = new Date(resumeAtInput.value);
        await Api.scheduleRagResume(when.toISOString());
        showStatus(`Indexing resumes at ${when.toLocaleString()} while RAG-Memory is running.`, 'success');
      } else {
        const decision = { 'error-retry': 'retry', 'error-skip': 'skip', 'error-skip-all': 'skip_all' }[action];
        renderJob(await Api.decideRagScanError(decision));
        showStatus(
          decision === 'retry' ? 'Retrying the failed file.'
            : decision === 'skip' ? 'Skipped this file; you are asked again if another file fails.'
              : 'Skipping all remaining file errors automatically.',
          'success'
        );
      }
    } catch (error) {
      showStatus(`Could not ${action.replace('error-', '').replace('-', ' ')}: ${error.message}`, 'danger');
    } finally {
      await refreshJob();
    }
  }));

  const suggestedResume = new Date(Date.now() + 60 * 60 * 1000);
  suggestedResume.setMinutes(suggestedResume.getMinutes() - suggestedResume.getTimezoneOffset());
  resumeAtInput.value = suggestedResume.toISOString().slice(0, 16);

  // --- Loading and refreshing -----------------------------------------------------------------

  async function refreshAll() {
    await loadSources();
    await showViewed();
    await refreshJob();
  }

  $('[data-role="refresh"]').addEventListener('click', async event => {
    const control = event.currentTarget;
    control.disabled = true;
    try {
      refreshConnection();
      await refreshAll();
      showStatus('Sources, documents and indexing status refreshed.');
    } catch (error) {
      showStatus(`Could not refresh: ${error.message}`, 'danger');
    } finally {
      control.disabled = false;
    }
  });

  refreshConnection();
  loadSources()
    .then(() => {
      addPanel.open = !sources.length;
      return showViewed();
    })
    .then(refreshJob)
    .catch(error => {
      showStatus(`Could not load knowledge sources: ${error.message}`, 'danger');
      detail.replaceChildren(node('p', 'text-muted', 'Knowledge sources are unavailable. Check the RAG-Memory line above.'));
      refreshJob();
    });

  // The tab container is reused by other views, so stop polling once this page is replaced.
  const interval = setInterval(() => {
    if (!page.isConnected) {
      clearInterval(interval);
      return;
    }
    refreshJob();
  }, 1500);
}
