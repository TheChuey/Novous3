/**
 * The Agent Scratchpad: sub-agent results, retrieved evidence, recent file reads and the latest
 * workspace map (scratchpadMemory), plus a chat session's own entries.
 *
 * Shared by the Chat Console's "Chat & test controls" panel and the Squad folders page, which both
 * offer the same three actions: View, Save (.md) and Clear.
 *
 *   const pad = createAgentScratchpad({ host, getChatSessionId, notify });
 *   pad.open();          // View Scratchpad
 *   pad.save(event);     // Save Scratchpad (click handler: disables its button while saving)
 *   pad.clear(event);    // Clear Scratchpad (asks first)
 */
import { Api } from './api.js';
import { appendMarkdown } from './markdown.js';
import { setupScratchpadReader } from './scratchpad_reader.js';
import { attachScratchpadSwitcher } from './scratchpad_switcher.js';

/** Saved sub-agent results, oldest first, including the latest one if history lacks it. */
function scratchpadSubagentHistory(memory) {
  const subagentHistory = Array.isArray(memory.subagent_history)
    ? [...memory.subagent_history]
    : [];
  const latestSubagent = memory.latest_subagent_result;
  if (
    latestSubagent
    && typeof latestSubagent === 'object'
    && Object.keys(latestSubagent).length
    && !subagentHistory.some(entry => entry.updated_at === latestSubagent.updated_at)
  ) {
    subagentHistory.push(latestSubagent);
  }
  return subagentHistory;
}

export function formatScratchpadMarkdown(memory) {
  const lines = ['# Agent Scratchpad', '', `Exported: ${new Date().toLocaleString()}`, ''];
  const subagentHistory = scratchpadSubagentHistory(memory);

  lines.push('## Sub-agent Results', '');
  if (!subagentHistory.length) {
    lines.push('No sub-agent results are currently saved.', '');
  } else {
    subagentHistory.slice().reverse().forEach((entry, index) => {
      const payload = entry.payload && typeof entry.payload === 'object'
        ? entry.payload
        : {};
      lines.push(
        `### ${index === 0 ? 'Latest: ' : ''}${entry.subagent_id || 'Unknown sub-agent'}`,
        '',
        `- **Status:** ${entry.status || 'unknown'}`,
        `- **Task type:** ${entry.task_type || 'unspecified'}`
      );
      if (entry.updated_at) lines.push(`- **Updated:** ${entry.updated_at}`);
      if (payload.query) lines.push(`- **Query:** ${String(payload.query).replace(/\r?\n/g, ' ')}`);
      if (payload.knowledge_branch_name) {
        lines.push(`- **Knowledge branch:** ${payload.knowledge_branch_name}`);
      }
      if (payload.knowledge_branch_id) {
        lines.push(`- **Knowledge branch ID:** ${payload.knowledge_branch_id}`);
      }
      if (payload.error) lines.push(`- **Error:** ${payload.error}`);
      if (payload.skipped_incompatible_chunks) {
        lines.push(`- **Skipped incompatible vectors:** ${payload.skipped_incompatible_chunks}`);
      }

      const RETRIEVAL_KEYS = ['query', 'knowledge_branch_name', 'knowledge_branch_id', 'error',
        'skipped_incompatible_chunks', 'results'];
      const extraPayload = Object.fromEntries(
        Object.entries(payload).filter(([key]) => !RETRIEVAL_KEYS.includes(key))
      );
      if (typeof entry.payload === 'string' && entry.payload.trim()) {
        lines.push('', '```', entry.payload, '```');
      } else if (Object.keys(extraPayload).length) {
        lines.push('', '```json', JSON.stringify(extraPayload, null, 2), '```');
      }

      const results = Array.isArray(payload.results) ? payload.results : [];
      if (results.length) {
        lines.push('', `#### Retrieved passages (${results.length})`, '');
        results.forEach((result, resultIndex) => {
          lines.push(`##### ${resultIndex + 1}. ${result.path || 'Retrieved passage'}`);
          if (result.score !== undefined && Number.isFinite(Number(result.score))) {
            lines.push('', `- **Relevance:** ${Number(result.score).toFixed(4)}`);
          }
          if (result.chunk_index !== undefined) {
            lines.push(`- **Chunk:** ${result.chunk_index}`);
          }
          lines.push('', '###### Passage', '');
          const content = String(result.content || '');
          const longestFence = Math.max(
            0,
            ...Array.from(content.matchAll(/`+/g), match => match[0].length)
          );
          const fence = '`'.repeat(Math.max(3, longestFence + 1));
          lines.push(fence, content || '(No passage text returned.)', fence, '');
        });
      } else {
        lines.push('', entry.status === 'nothing_found'
          ? 'Retrieval completed without relevant passages.'
          : 'No retrieved passages were saved.', '');
      }
      if (index < subagentHistory.length - 1) lines.push('---', '');
    });
  }

  const reads = Array.isArray(memory.read_history)
    ? memory.read_history
    : (memory.latest_read ? [memory.latest_read] : []);
  lines.push('## Recent File Reads', '');
  if (!reads.length) {
    lines.push('No file reads are currently saved.', '');
  } else {
    reads.forEach((entry, index) => {
      if (index) lines.push('---', '');
      lines.push(`### ${entry.path || 'Unknown file'}`, '');
      if (entry.updated_at) lines.push(`- **Read at:** ${entry.updated_at}`);
      if (entry.request) lines.push(`- **Request:** ${String(entry.request).replace(/\r?\n/g, ' ')}`);
      lines.push('', '#### Contents', '');
      const content = String(entry.content || '');
      const longestFence = Math.max(
        0,
        ...Array.from(content.matchAll(/`+/g), match => match[0].length)
      );
      const fence = '`'.repeat(Math.max(3, longestFence + 1));
      lines.push(fence, content, fence, '');
    });
  }

  lines.push('## Latest Workspace Map', '');
  if (memory.latest_map?.tree) {
    lines.push(`Requested path: ${memory.latest_map.requested_path || 'Workspace root'}`, '');
    const renderNode = (node, depth = 0) => {
      const indent = '  '.repeat(depth);
      (node.children || []).forEach(child => {
        const label = child.type === 'directory' ? `**${child.name}/**` : child.name;
        lines.push(`${indent}- ${label}${child.path ? ` — \`${child.path}\`` : ''}`);
        if (child.type === 'directory') renderNode(child, depth + 1);
      });
    };
    lines.push(`- **${memory.latest_map.tree.name || 'Workspace'}/**`);
    renderNode(memory.latest_map.tree);
    lines.push('');
  } else {
    lines.push('No workspace map is currently saved.', '');
  }

  return lines.join('\n');
}

// --- Dialog rendering ------------------------------------------------------------------------

function scratchpadSection(title, count) {
  const section = document.createElement('section');
  section.className = 'scratchpad-section';
  const heading = document.createElement('h3');
  heading.textContent = count === undefined ? title : `${title} (${count})`;
  section.appendChild(heading);
  return section;
}

function emptyNote(text) {
  const empty = document.createElement('p');
  empty.className = 'text-muted';
  empty.textContent = text;
  return empty;
}

function renderSubagentEntry(entry, open) {
  const payload = entry.payload && typeof entry.payload === 'object' ? entry.payload : {};
  const details = document.createElement('details');
  details.className = 'scratchpad-read';
  details.dataset.readerItem = '';
  details.open = open;
  const summary = document.createElement('summary');
  const statusValue = String(entry.status || 'unknown');
  const status = document.createElement('span');
  status.className = `badge ${statusValue === 'success' ? 'badge-success' : statusValue === 'error' ? 'badge-danger' : 'badge-warning'}`;
  status.textContent = statusValue;
  const timestamp = entry.updated_at ? new Date(entry.updated_at).toLocaleString() : '';
  const label = document.createElement('span');
  label.textContent = [entry.subagent_id || 'Unknown sub-agent', entry.task_type || '', timestamp]
    .filter(Boolean).join(' · ');
  summary.append(status, ' ', label);
  details.appendChild(summary);

  if (payload.query) {
    const query = document.createElement('p');
    query.className = 'scratchpad-result-query';
    query.textContent = `Query: ${payload.query}`;
    details.appendChild(query);
  }
  if (payload.knowledge_branch_name) {
    const branch = document.createElement('p');
    branch.className = 'text-muted small';
    branch.textContent = `Knowledge branch: ${payload.knowledge_branch_name}`;
    details.appendChild(branch);
  }
  if (payload.error) {
    const error = document.createElement('p');
    error.className = 'text-danger';
    error.textContent = payload.error;
    details.appendChild(error);
  }

  const results = Array.isArray(payload.results) ? payload.results : [];
  // Payloads from other sub-agents and from write_agent_scratchpad have their own keys
  // (for example "answers" and "summary"); show them instead of claiming nothing was saved.
  const RETRIEVAL_KEYS = new Set(['query', 'knowledge_branch_name', 'error', 'results']);
  const extra = entry.payload && typeof entry.payload === 'object'
    ? Object.fromEntries(Object.entries(entry.payload).filter(([key]) => !RETRIEVAL_KEYS.has(key)))
    : entry.payload;
  const hasExtra = typeof extra === 'string' ? extra.trim() !== '' : !!extra && Object.keys(extra).length > 0;
  if (!results.length && hasExtra) {
    const content = document.createElement('pre');
    content.className = 'scratchpad-payload';
    content.textContent = typeof extra === 'string' ? extra : JSON.stringify(extra, null, 2);
    details.appendChild(content);
    return details;
  }
  if (!results.length) {
    details.appendChild(emptyNote(statusValue === 'nothing_found'
      ? 'Retrieval completed; no relevant passages were found.'
      : statusValue === 'error'
        ? 'Retrieval failed. See the error above.'
        : 'No retrieved passages were saved.'));
    return details;
  }
  const count = document.createElement('p');
  count.className = 'text-muted small';
  count.textContent = `${results.length} retrieved passage${results.length === 1 ? '' : 's'}`;
  details.appendChild(count);
  results.forEach((result, index) => {
    const passage = document.createElement('details');
    passage.className = 'scratchpad-read scratchpad-result';
    passage.open = open && index === 0;
    const passageSummary = document.createElement('summary');
    const score = Number.isFinite(Number(result.score))
      ? ` · relevance ${Number(result.score).toFixed(3)}`
      : '';
    passageSummary.textContent = `${index + 1}. ${result.path || 'Retrieved passage'}${score}`;
    const excerpt = document.createElement('pre');
    excerpt.textContent = result.content || '';
    passage.append(passageSummary, excerpt);
    details.appendChild(passage);
  });
  return details;
}

function renderChatScratchpadEntries(entries) {
  const section = scratchpadSection('Current chat entries', entries.length);
  if (!entries.length) {
    section.appendChild(emptyNote('No entries are saved in this chat.'));
    return section;
  }
  entries.forEach((entry, index) => {
    const details = document.createElement('details');
    details.className = 'scratchpad-read';
    details.dataset.readerItem = '';
    details.open = index === 0;
    const summary = document.createElement('summary');
    const timestamp = entry.created_at ? new Date(entry.created_at).toLocaleString() : '';
    summary.textContent = [entry.author || 'Unknown agent', entry.title || '', timestamp]
      .filter(Boolean).join(' · ');
    const content = document.createElement('div');
    content.className = 'prompt-rich-markdown';
    appendMarkdown(content, String(entry.content || ''));
    details.append(summary, content);
    section.appendChild(details);
  });
  return section;
}

/** The workspace map as a folder tree; clicking a file opens it in the editor (onOpen runs first). */
function createScratchpadTreeNode(node, onOpen, isRoot = false) {
  const list = document.createElement('ul');
  list.className = 'scratchpad-tree-list';
  (node.children || []).forEach(child => {
    const item = document.createElement('li');
    if (child.type === 'directory') {
      const details = document.createElement('details');
      const summary = document.createElement('summary');
      summary.textContent = `📁 ${child.name}`;
      details.append(summary, createScratchpadTreeNode(child, onOpen));
      item.appendChild(details);
    } else {
      const openFile = document.createElement('button');
      openFile.type = 'button';
      openFile.className = 'scratchpad-file-link';
      openFile.textContent = `📄 ${child.name}`;
      openFile.title = child.path;
      openFile.addEventListener('click', () => {
        if (document.getElementById('app')) {
          window.dispatchEvent(new CustomEvent('novous:open-editor', {
            detail: { path: child.path, managedFile: true }
          }));
        } else {
          const params = new URLSearchParams({ path: child.path, managed: '1' });
          window.location.assign(`/editor?${params}`);
        }
        onOpen();
      });
      item.appendChild(openFile);
    }
    list.appendChild(item);
  });
  if (isRoot) {
    const root = document.createElement('details');
    root.open = true;
    const summary = document.createElement('summary');
    summary.textContent = `📁 ${node.name || 'Workspace'}`;
    root.append(summary, list);
    return root;
  }
  return list;
}

/**
 * Build the Agent Scratchpad dialog inside `host` and return its three actions.
 *
 * @param {Object}   options
 * @param {Element}  options.host               Where the dialog lives; it goes when the host's page is replaced.
 * @param {Function} [options.getChatSessionId] The chat session whose own entries to show, or '' for none.
 * @param {Function} [options.notify]           Shows a one-line outcome of Save and Clear to the user.
 * @param {string}   [options.prefsKey]         localStorage prefix for the reader's text size.
 */
export function createAgentScratchpad({
  host, getChatSessionId = () => '', notify = () => {}, prefsKey = 'novous2.chat.scratchpad.',
}) {
  const dialog = document.createElement('dialog');
  dialog.className = 'scratchpad-dialog reader-dialog';
  dialog.innerHTML = `
    <div class="scratchpad-dialog-head">
      <div>
        <h2>Agent Scratchpad</h2>
        <p class="text-muted small">Sub-agent results, retrieved evidence, recent file reads, and the latest workspace map. Drag the bottom-right corner to resize.</p>
      </div>
      <div class="root-management-actions">
        <button type="button" class="btn btn-sm" data-scratchpad-refresh>Refresh</button>
        <button type="button" class="btn btn-sm" data-scratchpad-close aria-label="Close">Close</button>
      </div>
    </div>
    <div data-scratchpad-toolbar></div>
    <p class="small text-danger" data-scratchpad-status role="status" hidden></p>
    <div class="scratchpad-content" data-scratchpad-content></div>`;
  host.appendChild(dialog);
  const content = dialog.querySelector('[data-scratchpad-content]');
  const statusLine = dialog.querySelector('[data-scratchpad-status]');
  const toolbar = dialog.querySelector('[data-scratchpad-toolbar]');

  function showStatus(message) {
    statusLine.textContent = message;
    statusLine.hidden = false;
  }

  const reader = setupScratchpadReader({
    content,
    toolbar,
    prefsKey,
    title: 'Agent Scratchpad',
    filenameBase: 'novous-agent-scratchpad',
    getMarkdown: async () => formatScratchpadMarkdown(await Api.getAgentScratchpad()),
    onError: error => showStatus(error.message),
  });

  /** chatEntries is null when there is no chat session (its section is left out). */
  function render(memory, chatEntries = null) {
    content.replaceChildren();
    const chatSection = chatEntries ? renderChatScratchpadEntries(chatEntries) : null;
    const subagents = scratchpadSubagentHistory(memory).reverse();
    const reads = Array.isArray(memory.read_history)
      ? memory.read_history
      : (memory.latest_read ? [memory.latest_read] : []);

    const subagentSection = scratchpadSection('Sub-agent results', subagents.length);
    if (!subagents.length) subagentSection.appendChild(emptyNote('No sub-agent results are saved.'));
    subagents.forEach((entry, index) => subagentSection.appendChild(renderSubagentEntry(entry, index === 0)));

    const readsSection = scratchpadSection('Recent file reads', reads.length);
    if (!reads.length) readsSection.appendChild(emptyNote('No file reads are saved.'));
    [...reads].reverse().forEach((entry, index) => {
      const details = document.createElement('details');
      details.className = 'scratchpad-read';
      details.dataset.readerItem = '';
      details.open = index === 0;
      const summary = document.createElement('summary');
      const timestamp = entry.updated_at ? new Date(entry.updated_at).toLocaleString() : '';
      summary.textContent = [entry.path || 'Unknown file', timestamp].filter(Boolean).join(' · ');
      const request = document.createElement('p');
      request.className = 'text-muted small';
      request.textContent = entry.request ? `Request: ${entry.request}` : 'No request context.';
      const body = document.createElement('pre');
      body.textContent = entry.content || '';
      details.append(summary, request, body);
      readsSection.appendChild(details);
    });

    const mapSection = scratchpadSection('Latest workspace map');
    if (memory.latest_map?.tree) {
      const path = document.createElement('p');
      path.className = 'text-muted small';
      path.textContent = memory.latest_map.requested_path || 'Workspace root';
      const tree = document.createElement('div');
      tree.className = 'scratchpad-tree';
      tree.dataset.readerItem = '';
      tree.appendChild(createScratchpadTreeNode(memory.latest_map.tree, () => dialog.close(), true));
      mapSection.append(path, tree);
    } else {
      mapSection.appendChild(emptyNote('No workspace map is saved.'));
    }

    const sections = [
      ...(chatSection ? [[`Current chat entries (${chatEntries.length})`, chatSection]] : []),
      [`Sub-agent results (${subagents.length})`, subagentSection],
      [`File reads (${reads.length})`, readsSection],
      ['Workspace map', mapSection],
    ];
    const nav = document.createElement('nav');
    nav.className = 'reader-nav';
    nav.setAttribute('aria-label', 'Scratchpad sections');
    sections.forEach(([label, section]) => {
      const jump = document.createElement('button');
      jump.type = 'button';
      jump.textContent = label;
      jump.addEventListener('click', () => section.scrollIntoView({ behavior: 'smooth', block: 'start' }));
      nav.appendChild(jump);
    });
    content.append(nav, ...sections.map(([, section]) => section));
    reader.refresh();
  }

  async function load() {
    statusLine.hidden = true;
    content.textContent = 'Loading scratchpad…';
    try {
      const sessionId = getChatSessionId();
      const [memory, chatScratchpad] = await Promise.all([
        Api.getAgentScratchpad(),
        sessionId ? Api.getChatScratchpad(sessionId) : null,
      ]);
      render(memory, chatScratchpad ? chatScratchpad.entries || [] : null);
    } catch (error) {
      content.textContent = `Could not load scratchpad: ${error.message}`;
    }
  }

  async function open() {
    dialog.showModal();
    await load();
  }

  dialog.querySelector('[data-scratchpad-close]').addEventListener('click', () => dialog.close());
  dialog.querySelector('[data-scratchpad-refresh]').addEventListener('click', load);

  attachScratchpadSwitcher({
    toolbar,
    content,
    nativeControls: [],
    currentStore: 'chat',
    onRestore: load,
    onNativeClear: async () => {
      const sessionId = getChatSessionId();
      if (sessionId) {
        if (!confirm("Clear this chat's scratchpad entries? This cannot be undone.")) return;
        await Api.clearChatScratchpad(sessionId);
      } else {
        if (!confirm('Clear all saved sub-agent results, file reads, and workspace maps? This cannot be undone.')) return;
        await Api.clearAgentScratchpad();
      }
      await load();
      showStatus('Scratchpad cleared.');
    },
  });

  async function save(event) {
    const button = event?.currentTarget;
    if (button) button.disabled = true;
    try {
      const memory = await Api.getAgentScratchpad();
      const date = new Date().toISOString().slice(0, 10);
      await Api.saveMarkdown(
        formatScratchpadMarkdown(memory),
        `novous-agent-scratchpad-${date}.md`
      );
    } catch (error) {
      if (error.name === 'AbortError') return;
      notify(`Could not save scratchpad: ${error.message}`, 'danger');
    } finally {
      if (button) button.disabled = false;
    }
  }

  async function clear(event) {
    if (!window.confirm('Clear all saved sub-agent results, file reads, and workspace maps? This cannot be undone.')) return;
    const button = event?.currentTarget;
    if (button) button.disabled = true;
    try {
      await Api.clearAgentScratchpad();
      if (dialog.open) await load();
      notify('Agent scratchpad cleared.');
    } catch (error) {
      notify(`Could not clear scratchpad: ${error.message}`, 'danger');
    } finally {
      if (button) button.disabled = false;
    }
  }

  /** Reload the dialog if it is showing (e.g. after an agent reply may have added entries). */
  function refreshIfOpen() {
    return dialog.open ? load() : Promise.resolve();
  }

  return { open, save, clear, refreshIfOpen };
}
