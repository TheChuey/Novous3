/**
 * Knowledge folder tree: every file of a knowledge source grouped by its folder and subfolders,
 * each with its index status: indexed (type · chunks), or not indexed and why. Built from
 * RAG-Memory's folder report (/api/rag/coverage); with an older RAG-Memory it falls back to the
 * indexed documents only. Used by the Knowledge tab and the Chat Console's Knowledge TOC.
 */
import { Api } from './api.js';

// In the index (searchable) versus not in it.
const IN_INDEX = new Set(['indexed', 'changed', 'gone', 'added_text']);
const NOT_INDEXED = new Set(['pending', 'failed', 'skipped', 'unsupported', 'too_large', 'google_link', 'no_text']);
const CHIPS = {
  changed: ['Changed', ''],
  gone: ['Not in folder', ''],
  pending: ['Not indexed yet', ''],
  no_text: ['No text', 'badge-warning'],
  failed: ['Failed', 'badge-danger'],
  skipped: ['Skipped', 'badge-warning'],
  unsupported: ['Not supported', 'badge-warning'],
  too_large: ['Too large', 'badge-warning'],
  google_link: ['Google link', 'badge-warning']
};
const ADDED_TEXT = '\u0000added-text';

function node(tag, className = '', text = '') {
  const element = document.createElement(tag);
  if (className) element.className = className;
  if (text) element.textContent = text;
  return element;
}

function plural(count, word) {
  return `${count} ${word}${count === 1 ? '' : 's'}`;
}

/** A folder report built from the indexed documents only (no folder check possible). */
export function coverageFromOverview(overview, note) {
  const root = String(overview.path || '').replace(/\\/g, '/').replace(/\/+$/, '');
  const files = (overview.files || []).map(file => {
    const manual = file.type === 'manual';
    const path = String(file.path || '');
    const inside = root && path.toLowerCase().startsWith(`${root.toLowerCase()}/`);
    const relative = manual ? file.name : (inside ? path.slice(root.length + 1) : path);
    const cut = relative.lastIndexOf('/');
    return {
      path,
      relative,
      folder: manual || cut < 0 ? '' : relative.slice(0, cut),
      name: manual ? file.name : relative.slice(cut + 1),
      type: file.type,
      chunks: file.chunks,
      status: manual ? 'added_text' : 'indexed',
      reason: ''
    };
  });
  return { ...overview, files, folder_checked: false, fallback_note: note };
}

/** The folder report for a source, or the indexed documents when this RAG-Memory has no report. */
export async function loadKnowledgeCoverage(baseId, overview = null) {
  try {
    return await Api.getRagCoverage(baseId);
  } catch (_) {
    const documents = overview || await Api.getRagDocuments(baseId);
    return coverageFromOverview(documents,
      'This RAG-Memory cannot check the folder for files it missed; showing indexed documents only.');
  }
}

function buildTree(files) {
  const root = { name: '', path: '', folders: new Map(), files: [] };
  const added = { name: 'Added text', path: ADDED_TEXT, folders: new Map(), files: [] };
  files.forEach(file => {
    if (file.status === 'added_text') {
      added.files.push(file);
      return;
    }
    let folder = root;
    (file.folder ? file.folder.split('/') : []).forEach((part, index, parts) => {
      if (!folder.folders.has(part)) {
        folder.folders.set(part, { name: part, path: parts.slice(0, index + 1).join('/'), folders: new Map(), files: [] });
      }
      folder = folder.folders.get(part);
    });
    folder.files.push(file);
  });
  if (added.files.length) root.folders.set(ADDED_TEXT, added);
  return root;
}

function folderStats(folder, matches) {
  let total = 0;
  let missed = 0;
  let shown = 0;
  const visit = item => {
    item.files.forEach(file => {
      total += 1;
      if (NOT_INDEXED.has(file.status)) missed += 1;
      if (matches(file)) shown += 1;
    });
    item.folders.forEach(visit);
  };
  visit(folder);
  return { total, missed, shown };
}

function sortedFolders(folder) {
  return [...folder.folders.values()].sort((a, b) => {
    if (a.path === ADDED_TEXT || b.path === ADDED_TEXT) return a.path === ADDED_TEXT ? 1 : -1;
    return a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' });
  });
}

function summaryText(files, coverage) {
  const onDisk = files.filter(file => !['added_text', 'gone'].includes(file.status)).length;
  const indexed = files.filter(file => ['indexed', 'changed'].includes(file.status)).length;
  const missed = files.filter(file => NOT_INDEXED.has(file.status)).length;
  const added = files.filter(file => file.status === 'added_text').length;
  const gone = files.filter(file => file.status === 'gone').length;
  const parts = coverage.folder_checked
    ? [`${plural(onDisk, 'file')} in the folder`, `${indexed} indexed`, `${missed} not indexed`]
    : [`${plural(files.length - added, 'indexed document')}`];
  if (added) parts.push(`${added} added as text`);
  if (gone) parts.push(`${gone} no longer in the folder`);
  return parts.join(' · ');
}

/**
 * Render the tree into ``container``. ``state`` (kept by the caller) remembers the show filter,
 * the filter text and folders the user opened or closed, so refreshes keep the user's place.
 */
export function renderKnowledgeTree(container, { coverage, readOnly = false, onRemove = null, state = {} }) {
  state.show = state.show || 'all';
  state.filter = state.filter || '';
  state.folders = state.folders || new Map();
  const files = coverage.files || [];
  const query = state.filter.trim().toLowerCase();
  const filtering = Boolean(query) || state.show !== 'all';
  const matches = file => (!query || `${file.relative} ${file.name}`.toLowerCase().includes(query))
    && (state.show === 'all'
      || (state.show === 'indexed' && IN_INDEX.has(file.status))
      || (state.show === 'missed' && NOT_INDEXED.has(file.status)));

  const scroller = container.querySelector('.kt-tree');
  const scroll = scroller ? scroller.scrollTop : 0;
  container.replaceChildren();
  container.classList.add('kt');

  // Header: what is in the folder, a show filter, expand and collapse.
  const head = node('div', 'kt-head');
  head.append(node('p', 'kt-summary small', summaryText(files, coverage)));
  const controls = node('div', 'kt-controls');
  const show = node('div', 'cb-segmented kt-show');
  show.setAttribute('role', 'group');
  show.setAttribute('aria-label', 'Show files');
  const missedCount = files.filter(file => NOT_INDEXED.has(file.status)).length;
  const indexedCount = files.filter(file => IN_INDEX.has(file.status)).length;
  [['all', `All ${files.length}`], ['indexed', `Indexed ${indexedCount}`], ['missed', `Not indexed ${missedCount}`]]
    .forEach(([value, label]) => {
      const button = node('button', '', label);
      button.type = 'button';
      button.setAttribute('aria-pressed', String(state.show === value));
      if (value === 'missed' && !coverage.folder_checked) button.disabled = true;
      button.addEventListener('click', () => {
        state.show = value;
        renderKnowledgeTree(container, { coverage, readOnly, onRemove, state });
      });
      show.append(button);
    });
  const expand = node('button', 'btn btn-sm', 'Expand all');
  const collapse = node('button', 'btn btn-sm', 'Collapse all');
  expand.type = collapse.type = 'button';
  controls.append(show, expand, collapse);
  head.append(controls);
  container.append(head);
  const notes = [];
  if (!coverage.folder_checked) {
    notes.push(coverage.fallback_note || 'The folder is unavailable, so missed files cannot be checked; showing indexed documents only.');
  }
  if (coverage.truncated) notes.push('This folder is very large; only the first files are listed.');
  notes.forEach(text => container.append(node('p', 'kt-note small text-muted', text)));

  const tree = node('div', 'kt-tree');
  const root = buildTree(files);

  function fileRow(file) {
    const item = node('li', 'kt-file');
    item.dataset.status = file.status;
    const line = node('div', 'kt-file-line');
    const name = node('span', 'kt-file-name', file.name);
    name.title = file.status === 'added_text' ? `Added text: ${file.name}` : file.path;
    line.append(name);
    if (CHIPS[file.status]) {
      const [label, tone] = CHIPS[file.status];
      line.append(node('span', `badge kt-chip ${tone}`.trim(), label));
    }
    if (IN_INDEX.has(file.status) || file.status === 'no_text') {
      line.append(node('span', 'kt-file-meta small text-muted',
        file.status === 'added_text' ? plural(file.chunks || 0, 'chunk') : `${file.type} · ${plural(file.chunks || 0, 'chunk')}`));
    } else {
      line.append(node('span', 'kt-file-meta small text-muted', file.type));
    }
    if (onRemove && (IN_INDEX.has(file.status) || file.status === 'no_text')) {
      const remove = node('button', 'btn btn-sm btn-danger', 'Remove');
      remove.type = 'button';
      remove.title = 'Remove from the index; the file on disk is not touched';
      remove.setAttribute('aria-label', `Remove ${file.name} from the index`);
      remove.disabled = readOnly;
      remove.addEventListener('click', () => onRemove(file, remove));
      line.append(remove);
    }
    item.append(line);
    if (file.reason) {
      const tone = ['failed'].includes(file.status) ? 'text-danger'
        : NOT_INDEXED.has(file.status) && file.status !== 'pending' ? 'text-warning' : 'text-muted';
      item.append(node('p', `kt-reason small ${tone}`, file.reason));
    }
    return item;
  }

  function fillFolder(target, folder) {
    const shownFiles = folder.files
      .filter(matches)
      .sort((a, b) => a.name.localeCompare(b.name, undefined, { numeric: true, sensitivity: 'base' }));
    if (shownFiles.length) {
      const list = node('ul', 'kt-files');
      shownFiles.forEach(file => list.append(fileRow(file)));
      target.append(list);
    }
    sortedFolders(folder).forEach(child => {
      const stats = folderStats(child, matches);
      if (filtering && !stats.shown) return;
      const details = node('details', 'kt-folder');
      details.dataset.path = child.path;
      const defaultOpen = filtering || stats.missed > 0;
      details.open = !filtering && state.folders.has(child.path) ? state.folders.get(child.path) : defaultOpen;
      const summary = node('summary', 'kt-folder-head');
      summary.append(node('span', 'kt-folder-name', child.name));
      const meta = [plural(stats.total, child.path === ADDED_TEXT ? 'text' : 'file')];
      if (filtering) meta.push(`${stats.shown} shown`);
      if (coverage.folder_checked && child.path !== ADDED_TEXT) {
        meta.push(stats.missed ? `⚠ ${stats.missed} not indexed` : 'all indexed');
      }
      summary.append(node('span', `kt-folder-meta small ${stats.missed ? 'text-warning' : 'text-muted'}`, meta.join(' · ')));
      details.append(summary);
      const body = node('div', 'kt-folder-body');
      fillFolder(body, child);
      details.append(body);
      // Remember only what differs from the default, and never the forced-open state while filtering.
      details.addEventListener('toggle', () => {
        if (filtering) return;
        if (details.open === defaultOpen) state.folders.delete(child.path);
        else state.folders.set(child.path, details.open);
      });
      target.append(details);
    });
  }

  fillFolder(tree, root);
  if (!tree.childElementCount) {
    tree.append(node('p', 'text-muted small', files.length ? 'No files match.' : 'This folder has no files.'));
  }
  container.append(tree);
  tree.scrollTop = scroll;

  const setAll = open => tree.querySelectorAll('details.kt-folder').forEach(details => { details.open = open; });
  expand.addEventListener('click', () => setAll(true));
  collapse.addEventListener('click', () => setAll(false));
}
