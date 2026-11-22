/**
 * Tools section: build new tools (guided wizard, drafts, Tool Workbench: generate → test →
 * promote). The tool catalog and registered tool library live in the Inventory.
 * payload.tool (a tool name) loads that registered tool into the Workbench for testing.
 */
import { Api } from '../api.js';
import { esc, navigate } from '../shell.js';
import { renderTestingView } from '../testing.js';
import { renderToolWizard } from '../tool_wizard.js';

export function renderToolsView(container, payload = null) {
  let attachTo = payload?.attachTo || '';
  container.innerHTML = `
    <div class="sq-page">
      <header class="sq-page-head">
        <div>
          <h2>Tool Builder</h2>
          <p class="text-muted">Give agents the abilities they need. Start the guided wizard to build a new tool, or work directly in the Workbench below.
            Browse, edit and attach existing tools in the <a href="#" data-act="open-inventory">Inventory</a>.</p>
        </div>
        <button type="button" class="btn" data-act="open-inventory">Tool catalog &amp; library</button>
      </header>
      <div class="sq-msg sq-msg-ok hidden" data-role="promoted" role="status"></div>
      <p class="small text-danger hidden" data-role="error" role="alert"></p>
      <section class="card" data-role="drafts-card">
        <div class="card-head">
          <h3>Unpromoted drafts</h3>
          <button type="button" class="btn btn-primary" data-act="new-tool">+ New Tool</button>
        </div>
        <div class="tw-drafts-list" data-role="drafts"><p class="text-muted small">Loading drafts…</p></div>
      </section>
      <div data-role="wizard-host"></div>
      <div data-role="workbench"></div>
    </div>`;

  const errorBox = container.querySelector('[data-role="error"]');
  const promoted = container.querySelector('[data-role="promoted"]');
  const draftsBox = container.querySelector('[data-role="drafts"]');
  const wizardHost = container.querySelector('[data-role="wizard-host"]');
  const sections = [...container.querySelectorAll('.sq-page > section'), container.querySelector('[data-role="workbench"]')];
  let overview = { agents: [], tools: [] };

  const agentOptions = (exclude = []) => overview.agents
    .filter(agent => !exclude.includes(agent.id))
    .map(agent => `<option value="${esc(agent.id)}" ${agent.id === attachTo ? 'selected' : ''}>${esc(agent.name)} (${agent.kind === 'agent' ? 'primary' : 'sub-agent'})</option>`)
    .join('');

  async function load() {
    overview = await Api.getSquadsOverview();
  }

  async function attach(agentId, tool) {
    errorBox.classList.add('hidden');
    try {
      const updated = await Api.attachAgentTool(agentId, tool);
      attachTo = agentId;
      await load();
      return updated;
    } catch (err) {
      errorBox.textContent = err.message;
      errorBox.classList.remove('hidden');
      return null;
    }
  }

  async function loadDrafts() {
    try {
      const { drafts } = await Api.listToolDrafts();
      draftsBox.innerHTML = drafts.length ? `
        <div class="tw-drafts-list">${drafts.map(draft => `
          <div class="tw-draft-item" data-draft="${esc(draft.draft_id)}">
            <span><strong>${esc(draft.title || draft.name || 'Untitled tool')}</strong>
              <span class="text-muted small">Step ${draft.step + 1} of 6 · updated ${esc(new Date(draft.updated_at).toLocaleString())}</span></span>
            <span class="tw-draft-item-actions">
              <button type="button" class="btn btn-sm" data-act="resume-draft">Resume</button>
              <button type="button" class="btn btn-sm btn-ghost" data-act="discard-draft">Discard</button>
            </span>
          </div>`).join('')}</div>`
        : '<p class="text-muted small">No drafts in progress.</p>';
    } catch (err) {
      draftsBox.innerHTML = `<p class="text-danger small">Could not load drafts: ${esc(err.message)}</p>`;
    }
  }

  function setSectionsHidden(hidden) {
    sections.forEach(section => section.hidden = hidden);
  }

  function openWizard(draftId = null) {
    setSectionsHidden(true);
    const host = document.createElement('div');
    wizardHost.replaceChildren(host);
    renderToolWizard(host, {
      draftId,
      onCancel: () => { wizardHost.replaceChildren(); setSectionsHidden(false); loadDrafts(); },
      onPromoted: async () => { await load(); await loadDrafts(); },
    });
  }

  container.querySelectorAll('[data-act="open-inventory"]').forEach(control =>
    control.addEventListener('click', event => {
      event.preventDefault();
      navigate('inventory', { section: 'tools' });
    }));
  container.querySelector('[data-act="new-tool"]').addEventListener('click', () => openWizard());
  draftsBox.addEventListener('click', async event => {
    const row = event.target.closest('[data-draft]');
    if (!row) return;
    if (event.target.closest('[data-act="resume-draft"]')) { openWizard(row.dataset.draft); return; }
    if (event.target.closest('[data-act="discard-draft"]') && confirm('Discard this draft? This cannot be undone.')) {
      await Api.deleteToolDraft(row.dataset.draft);
      await loadDrafts();
    }
  });
  // A tool promoted in the workbench can be attached straight away.
  container.addEventListener('novous:tool-promoted', async event => {
    const name = event.detail.name;
    await load();
    promoted.classList.remove('hidden');
    promoted.innerHTML = `
      <span><strong>${esc(name)}</strong> is in the tool catalog. Attach it to an agent:</span>
      <select class="form-select" aria-label="Agent for ${esc(name)}"><option value="">Choose agent…</option>${agentOptions()}</select>
      <button type="button" class="btn btn-sm btn-primary">Attach</button>`;
    promoted.querySelector('button').addEventListener('click', async () => {
      const agentId = promoted.querySelector('select').value;
      if (!agentId) return;
      const updated = await attach(agentId, name);
      if (updated) promoted.innerHTML = `<span>Attached <strong>${esc(name)}</strong> to ${esc(updated.name)}.</span>`;
    });
  });

  const workbench = renderTestingView(container.querySelector('[data-role="workbench"]'));
  const url = new URL(window.location.href);
  const testTool = payload?.tool || url.searchParams.get('tool');
  if (url.searchParams.has('tool')) {
    // Consume the hand-off from the standalone Inventory page so a later visit starts clean.
    url.searchParams.delete('tool');
    history.replaceState(null, '', url);
  }
  if (testTool) {
    Api.getWorkbenchTool(testTool)
      .then(tool => workbench.loadTool(tool))
      .catch(err => {
        errorBox.textContent = `Could not load ${testTool}: ${err.message}`;
        errorBox.classList.remove('hidden');
      });
  }
  load().catch(err => {
    errorBox.textContent = `Could not load agents: ${err.message}`;
    errorBox.classList.remove('hidden');
  });
  loadDrafts();
}
