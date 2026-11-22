/**
 * Folder picker for new prompts: choose where in library/ a new agent (.md) or sub-agent
 * (.yaml) is saved, or create and name a new folder. Files can be moved later; ids are
 * global, so moving never breaks a reference.
 *
 *   const folder = await chooseLibraryFolder({ suggested: 'squads/planning', what: 'planner.md' });
 *   if (folder === null) return;   // cancelled
 */
import { Api } from './api.js';

const DEFAULT_FOLDER = 'uncategorized';
const SEGMENT = /^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$/;
const PARENTS = [
  ['squads', 'squads/ — one folder per squad'],
  ['agents', 'agents/ — an agent and the sub-agents it calls'],
  ['', 'library/ (top level)'],
];

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;',
  }[c]));
}

/** "squads/rag-squad" -> its group ("squads"), for grouping the list. */
function groupOf(path) {
  const top = path.split('/')[0];
  return top === 'squads' || top === 'agents' ? top : 'other';
}

function countLabel(folder) {
  const parts = [];
  if (folder.agents) parts.push(`${folder.agents} agent${folder.agents === 1 ? '' : 's'}`);
  if (folder.subagents) parts.push(`${folder.subagents} sub-agent${folder.subagents === 1 ? '' : 's'}`);
  return parts.join(' · ') || 'empty';
}

/** Turn a typed name into a folder segment (spaces -> '-', drop other characters). */
export function folderSegment(name) {
  return String(name || '').trim().toLowerCase().replace(/\s+/g, '-').replace(/[^a-z0-9_-]/g, '').slice(0, 64);
}

/**
 * Ask where to save a new prompt. Resolves to a relative folder under library/
 * (e.g. 'squads/planning'), or null when cancelled.
 * options.suggested: folder to preselect (created on save if it does not exist yet).
 * options.what: what is being created, for the dialog title (e.g. "planner.md").
 */
export async function chooseLibraryFolder({ suggested = '', what = 'the new prompt' } = {}) {
  let folders = [];
  try {
    folders = (await Api.getLibraryFolders()).folders || [];
  } catch (_) {
    folders = [{ path: DEFAULT_FOLDER, agents: 0, subagents: 0 }];
  }
  // The suggested folder is offered even before it exists.
  if (suggested && !folders.some(folder => folder.path === suggested)) {
    folders.push({ path: suggested, agents: 0, subagents: 0, pending: true });
  }
  // Group folders ("squads", "agents") that only hold subfolders are not useful targets.
  const choices = folders.filter(folder =>
    folder.pending || folder.agents || folder.subagents || folder.path.includes('/') || !['squads', 'agents'].includes(folder.path));
  const initial = suggested || DEFAULT_FOLDER;

  const dialog = document.createElement('dialog');
  dialog.className = 'scratchpad-dialog folder-picker';
  dialog.setAttribute('aria-labelledby', 'folder-picker-title');
  const groups = [['squads', 'Squads'], ['agents', 'Agent groups'], ['other', 'Other']]
    .map(([id, label]) => [label, choices.filter(folder => groupOf(folder.path) === id)])
    .filter(([, items]) => items.length);
  dialog.innerHTML = `
    <form method="dialog" class="folder-picker-form">
      <div class="scratchpad-dialog-head">
        <div>
          <h2 id="folder-picker-title">Save ${esc(what)} in…</h2>
          <p class="text-muted small">Choose a folder in <code>library/</code>, or create a new one. You can move the file later.</p>
        </div>
      </div>
      <div class="folder-picker-list" role="radiogroup" aria-label="Library folder">
        ${groups.map(([label, items]) => `
          <fieldset class="folder-picker-group">
            <legend>${esc(label)}</legend>
            ${items.map(folder => `
              <label class="folder-picker-option">
                <input type="radio" name="folder" value="${esc(folder.path)}" ${folder.path === initial ? 'checked' : ''}>
                <code>library/${esc(folder.path)}/</code>
                <span class="text-muted small">${folder.pending ? 'new' : esc(countLabel(folder))}</span>
              </label>`).join('')}
          </fieldset>`).join('')}
        <fieldset class="folder-picker-group">
          <legend>New folder</legend>
          <label class="folder-picker-option">
            <input type="radio" name="folder" value="__new__">
            <span>Create a new folder</span>
          </label>
          <div class="folder-picker-new" hidden>
            <label class="small">In
              <select class="form-select" name="parent" aria-label="Parent folder">
                ${PARENTS.map(([value, label]) => `<option value="${value}">${esc(label)}</option>`).join('')}
              </select>
            </label>
            <label class="small">Folder name
              <input class="form-input" name="new-name" type="text" maxlength="64" placeholder="planning-squad" autocomplete="off">
            </label>
            <p class="small text-muted" data-role="preview"></p>
          </div>
        </fieldset>
      </div>
      <p class="small text-danger" data-role="error" role="alert" hidden></p>
      <div class="root-management-actions folder-picker-actions">
        <button type="button" class="btn" value="cancel" data-act="cancel">Cancel</button>
        <button type="submit" class="btn btn-primary" value="ok">Save here</button>
      </div>
    </form>`;
  document.body.appendChild(dialog);

  const form = dialog.querySelector('form');
  const newBox = dialog.querySelector('.folder-picker-new');
  const nameInput = dialog.querySelector('[name="new-name"]');
  const parentSelect = dialog.querySelector('[name="parent"]');
  const preview = dialog.querySelector('[data-role="preview"]');
  const error = dialog.querySelector('[data-role="error"]');

  const newFolderPath = () => {
    const segment = folderSegment(nameInput.value);
    return segment ? [parentSelect.value, segment].filter(Boolean).join('/') : '';
  };
  const refresh = () => {
    const creating = form.elements.folder.value === '__new__';
    newBox.hidden = !creating;
    const path = newFolderPath();
    preview.textContent = path ? `Will create library/${path}/` : 'Type a name for the new folder.';
    error.hidden = true;
  };
  form.addEventListener('change', refresh);
  nameInput.addEventListener('input', () => {
    form.elements.folder.value = '__new__';
    refresh();
  });
  refresh();

  return new Promise(resolve => {
    let result = null;
    dialog.querySelector('[data-act="cancel"]').addEventListener('click', () => dialog.close());
    form.addEventListener('submit', event => {
      const choice = form.elements.folder.value;
      if (choice === '__new__') {
        const path = newFolderPath();
        if (!path || !path.split('/').every(segment => SEGMENT.test(segment))) {
          event.preventDefault();
          error.textContent = 'Give the new folder a name made of letters, digits, "-" or "_".';
          error.hidden = false;
          nameInput.focus();
          return;
        }
        result = path;
      } else {
        result = choice || DEFAULT_FOLDER;
      }
    });
    dialog.addEventListener('close', () => {
      dialog.remove();
      resolve(result);
    });
    dialog.showModal();
    (form.querySelector('input[name="folder"]:checked') || nameInput).focus();
  });
}
