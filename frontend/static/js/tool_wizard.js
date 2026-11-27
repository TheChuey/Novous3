/**
 * Tool Creation Wizard: Intent -> Parameters -> Logic & Packages -> Output Schema ->
 * Synthesize & Test -> Promote. Works on a local draft, autosaved to the server so it
 * survives navigating away, and embeds the existing Tool Workbench (testing.js) for the
 * generate/multi-model-test/execute/promote engine instead of reimplementing it.
 */
import { Api } from './api.js';
import { esc, navigate } from './shell.js';
import { renderToolWorkbench } from './testing.js';
import { Sandbox } from './sandbox_ui.js';

const STEPS = ['Intent', 'Parameters', 'Logic & Packages', 'Output Schema', 'Synthesize & Test', 'Promote'];

const PARAMETER_TYPES = ['string', 'integer', 'number', 'boolean', 'array', 'object'];

const COMMON_PACKAGES = [
  'requests', 'pandas', 'numpy', 'beautifulsoup4', 'pydantic', 'httpx',
  'python-dateutil', 'pillow', 'pyyaml', 'lxml',
];

function uid() {
  try { return crypto.randomUUID(); } catch { return `draft-${Date.now()}-${Math.random().toString(16).slice(2)}`; }
}

function emptyDraft() {
  return {
    step: 0, name: '', title: '', invocation_rules: '', parameters: [],
    logic_text: '', packages: [], internal_modules: [], output_schema_text: '',
    model: '', generated_code: '',
  };
}

/**
 * @param {HTMLElement} host
 * @param {{draftId?: string|null, onPromoted?: Function, onCancel: Function, finishLabel?: string, onFinish?: Function|null}} options
 *   `onFinish` (with `finishLabel`) replaces the last step's hub and attach buttons with one button,
 *   for hosts that attach the promoted tool themselves (the squad builder).
 */
export function renderToolWizard(host, { draftId = null, onPromoted = () => {}, onCancel, finishLabel = '', onFinish = null }) {
  let id = draftId;
  let draft = emptyDraft();
  let step = 0;
  let loading = Boolean(draftId);
  let saveStatus = '';
  let internalModuleOptions = [];
  let models = [];
  let autosaveTimer = null;
  let promotedResult = null;
  let workbenchHandle = null;

  function captureWorkbenchCode() {
    if (step === 4 && workbenchHandle) {
      const code = workbenchHandle.getCode();
      if (code !== draft.generated_code) { draft.generated_code = code; scheduleAutosave(); }
    }
  }

  function payload() {
    const { step: s, name, title, invocation_rules, parameters, logic_text, packages,
      internal_modules, output_schema_text, model, generated_code } = draft;
    return { step: s, name, title, invocation_rules, parameters, logic_text, packages,
      internal_modules, output_schema_text, model, generated_code };
  }

  function scheduleAutosave() {
    if (!id) return;
    clearTimeout(autosaveTimer);
    saveStatus = 'Saving…';
    renderStatus();
    autosaveTimer = setTimeout(async () => {
      try {
        await Api.saveToolDraft(id, payload());
        saveStatus = `Draft saved ${new Date().toLocaleTimeString()}`;
      } catch (err) {
        saveStatus = `Could not save draft: ${err.message}`;
      }
      renderStatus();
    }, 1200);
  }

  function renderStatus() {
    const box = host.querySelector('[data-role="save-status"]');
    if (box) box.textContent = saveStatus;
  }

  function canAdvance() {
    if (step === 0) return draft.name.trim().length > 0;
    return true;
  }

  /** Enable Next and the later step tabs as soon as the step allows it, without re-rendering the form. */
  function updateNavState() {
    const allowed = canAdvance();
    const next = host.querySelector('[data-act="next"]');
    if (next) next.disabled = !allowed;
    host.querySelectorAll('[data-step]').forEach(button => {
      if (Number(button.dataset.step) > step) button.disabled = !allowed;
    });
  }

  function assembledDescription() {
    const lines = [`Tool name: ${draft.name.trim()}`];
    if (draft.title.trim()) lines.push(`Display title: ${draft.title.trim()}`);
    if (draft.invocation_rules.trim()) lines.push(`When and why an agent calls it: ${draft.invocation_rules.trim()}`);
    if (draft.parameters.length) {
      lines.push('Parameters:');
      for (const p of draft.parameters) {
        if (!p.name.trim()) continue;
        lines.push(`- ${p.name.trim()} (${p.type}${p.required ? ', required' : ', optional'}): ${p.description || ''}`);
      }
    }
    if (draft.logic_text.trim()) lines.push(`Logic:\n${draft.logic_text.trim()}`);
    if (draft.packages.length) lines.push(`Use these third-party packages: ${draft.packages.join(', ')}.`);
    if (draft.internal_modules.length) {
      lines.push(`Import these Novous internal modules directly by name: ${draft.internal_modules.join(', ')}.`);
    }
    if (draft.output_schema_text.trim()) lines.push(`Return shape:\n${draft.output_schema_text.trim()}`);
    return lines.join('\n');
  }

  function render() {
    if (loading) {
      host.innerHTML = '<p class="text-muted small">Loading draft…</p>';
      return;
    }
    host.innerHTML = `
      <div class="sq-builder card">
        <div class="card-head">
          <div>
            <h3>${draft.name ? `New tool · ${esc(draft.name)}` : 'New tool'}</h3>
            <p class="text-muted small">Define a tool step by step, then generate, test and promote it. Autosaved as you go — safe to navigate away and resume later.</p>
          </div>
          <div>
            <span class="text-muted small" data-role="save-status"></span>
            <button type="button" class="btn btn-sm" data-act="cancel">Close</button>
          </div>
        </div>
        <ol class="sq-stepper">
          ${STEPS.map((label, i) => `
            <li class="${i === step ? 'is-current' : i < step ? 'is-done' : ''}">
              <button type="button" data-step="${i}" ${i > step && !canAdvance() ? 'disabled' : ''}>
                <span class="sq-step-num">${i + 1}</span>${esc(label)}
              </button>
            </li>`).join('')}
        </ol>
        <div class="sq-step-body" data-role="step-body"></div>
        <div class="sq-builder-nav">
          <button type="button" class="btn" data-act="back" ${step === 0 ? 'disabled' : ''}>Back</button>
          <span class="spacer"></span>
          ${step < STEPS.length - 1
            ? `<button type="button" class="btn btn-primary" data-act="next" ${canAdvance() ? '' : 'disabled'}>Next: ${esc(STEPS[step + 1])}</button>`
            : ''}
        </div>
      </div>`;
    renderStatus();
    renderStepBody();
  }

  function renderStepBody() {
    const body = host.querySelector('[data-role="step-body"]');
    if (step === 0) {
      body.innerHTML = `
        <label class="sq-field"><span>Tool name (snake_case)</span>
          <input class="form-input" data-field="name" maxlength="64" value="${esc(draft.name)}" placeholder="e.g. lookup_weather"></label>
        <label class="sq-field"><span>Display title (optional)</span>
          <input class="form-input" data-field="title" maxlength="200" value="${esc(draft.title)}" placeholder="e.g. Weather Lookup"></label>
        <label class="sq-field"><span>When and why should an agent call it?</span>
          <textarea class="form-input" rows="4" data-field="invocation_rules" placeholder="Describe the tool's purpose and the rules for using it.">${esc(draft.invocation_rules)}</textarea></label>
        <div class="sq-field-inline sq-field">
          <span>Model for AI assist</span>
          <select class="form-select" data-field="model" aria-label="Model">${models.map(m =>
            `<option value="${esc(m)}" ${m === draft.model ? 'selected' : ''}>${esc(m)}</option>`).join('') || '<option value="">Loading models…</option>'}</select>
          <button type="button" class="btn btn-sm" data-act="refine-intent">AI Refine Intent</button>
        </div>
        <p class="small text-danger hidden" data-role="step-error" role="alert"></p>`;
      return;
    }
    if (step === 1) {
      body.innerHTML = `
        <p class="text-muted small">Declare the parameters this tool takes. These are checked against what Step 5 generates.</p>
        <div class="tw-param-table">
          ${draft.parameters.map((p, i) => `
            <div class="tw-param-row" data-index="${i}">
              <input class="form-input" data-param="name" value="${esc(p.name)}" placeholder="parameter_name" maxlength="64">
              <select class="form-select" data-param="type">${PARAMETER_TYPES.map(t =>
                `<option value="${t}" ${t === p.type ? 'selected' : ''}>${t}</option>`).join('')}</select>
              <label class="small"><input type="checkbox" data-param="required" ${p.required ? 'checked' : ''}> Required</label>
              <input class="form-input" data-param="description" value="${esc(p.description)}" placeholder="What this parameter means">
              <button type="button" class="btn btn-sm btn-ghost" data-act="remove-param" aria-label="Remove parameter">×</button>
            </div>`).join('') || '<p class="text-muted small">No parameters yet.</p>'}
        </div>
        <div class="sq-field-inline sq-field mt-2">
          <button type="button" class="btn btn-sm" data-act="add-param">+ Add parameter</button>
          <button type="button" class="btn btn-sm" data-act="detect-params">AI Auto-Detect Parameters</button>
        </div>
        <p class="small text-danger hidden" data-role="step-error" role="alert"></p>`;
      return;
    }
    if (step === 2) {
      body.innerHTML = `
        <label class="sq-field"><span>Logic / pseudocode</span>
          <textarea class="form-input" rows="6" data-field="logic_text" placeholder="Describe the steps the function should take.">${esc(draft.logic_text)}</textarea></label>
        <div class="sq-field">
          <span>Third-party packages</span>
          <div class="sq-chip-row">
            ${COMMON_PACKAGES.map(pkg => `
              <label class="small"><input type="checkbox" data-package="${esc(pkg)}" ${draft.packages.includes(pkg) ? 'checked' : ''}> ${esc(pkg)}</label>`).join('')}
          </div>
          <div class="sq-field-inline">
            <input class="form-input" data-role="custom-package" placeholder="Other package name">
            <button type="button" class="btn btn-sm" data-act="add-package">+ Add</button>
          </div>
          <div class="sq-chip-row">${draft.packages.filter(p => !COMMON_PACKAGES.includes(p)).map(p => `
            <span class="sq-chip">${esc(p)}<button type="button" class="sq-chip-x" data-act="remove-package" data-package="${esc(p)}" aria-label="Remove ${esc(p)}">×</button></span>`).join('')}</div>
        </div>
        <div class="sq-field">
          <span>Internal Novous modules</span>
          <p class="text-muted small">Selecting any of these widens the sandbox test run so the import actually works; default tests stay fully isolated.</p>
          <div class="sq-chip-row">
            ${internalModuleOptions.map(mod => `
              <label class="small"><input type="checkbox" data-internal-module="${esc(mod)}" ${draft.internal_modules.includes(mod) ? 'checked' : ''}> ${esc(mod)}</label>`).join('') || '<span class="text-muted small">Loading…</span>'}
          </div>
        </div>`;
      return;
    }
    if (step === 3) {
      body.innerHTML = `
        <label class="sq-field"><span>Expected return shape</span>
          <textarea class="form-input" rows="6" data-field="output_schema_text"
            placeholder='e.g. {"status": "success", "value": 12.3}'>${esc(draft.output_schema_text)}</textarea></label>
        <p class="text-muted small">Fed into the generation prompt's return-format instructions. Not enforced at runtime.</p>`;
      return;
    }
    if (step === 4) {
      body.innerHTML = '<div data-role="workbench-host"></div>';
      const workbenchHost = body.querySelector('[data-role="workbench-host"]');
      workbenchHandle = renderToolWorkbench(workbenchHost, {
        initialDescription: assembledDescription(),
        initialModel: draft.model,
        initialCode: draft.generated_code,
        internalModules: draft.internal_modules,
        expectedParameters: draft.parameters.map(p => p.name.trim()).filter(Boolean),
      });
      workbenchHost.addEventListener('novous:tool-promoted', event => {
        promotedResult = event.detail;
        step = 5;
        if (id) Api.deleteToolDraft(id).catch(() => {});
        render();
        onPromoted(promotedResult);
      });
      return;
    }
    body.innerHTML = promotedResult && onFinish ? `
      <div class="sq-msg sq-msg-ok">Promoted <strong>${esc(promotedResult.name)}</strong> to the tool library.</div>
      <div class="sq-field-inline">
        <button type="button" class="btn btn-primary" data-act="finish">${esc(finishLabel || 'Done')}</button>
      </div>` : promotedResult ? `
      <div class="sq-msg sq-msg-ok">Promoted <strong>${esc(promotedResult.name)}</strong> to the tool library.</div>
      <div class="sq-field-inline">
        <button type="button" class="btn btn-primary" data-act="open-hub">Open Tool &amp; Library Hub</button>
        <button type="button" class="btn" data-act="attach-tool">Attach to Agent Setup Wizard</button>
      </div>` : '<p class="text-muted small">Go back to Step 5 and promote the tool to finish.</p>';
  }

  async function loadDraft() {
    if (!id) { id = uid(); loading = false; render(); return; }
    try {
      const fetched = await Api.getToolDraft(id);
      draft = { ...emptyDraft(), ...fetched };
      step = draft.step || 0;
    } catch {
      // No existing draft under this id yet - start fresh with it.
    }
    loading = false;
    render();
  }

  async function loadModels() {
    try {
      const data = await Api.getModels();
      models = data.models || [];
      if (!draft.model && models.length) draft.model = models.includes(data.default) ? data.default : models[0];
      if (step === 0) renderStepBody();
    } catch { /* AI-assist stays unavailable; manual entry still works */ }
  }

  async function loadInternalModules() {
    try {
      const data = await Api.listInternalModules();
      internalModuleOptions = data.modules || [];
      if (step === 2) renderStepBody();
    } catch { /* leave empty; the checklist just stays blank */ }
  }

  function stepError(message) {
    const box = host.querySelector('[data-role="step-error"]');
    if (box) { box.textContent = message; box.classList.toggle('hidden', !message); }
  }

  host.addEventListener('input', event => {
    const field = event.target.dataset.field;
    if (field) {
      draft[field] = event.target.value;
      if (field === 'name') updateNavState();  // a name is what lets the wizard move on
      scheduleAutosave();
      return;
    }
    const param = event.target.dataset.param;
    if (param) {
      const row = event.target.closest('[data-index]');
      const index = Number(row.dataset.index);
      draft.parameters[index][param] = param === 'required' ? event.target.checked : event.target.value;
      scheduleAutosave();
    }
  });

  host.addEventListener('change', event => {
    if (event.target.dataset.field === 'model') { draft.model = event.target.value; scheduleAutosave(); return; }
    if (event.target.dataset.param === 'type') {
      const row = event.target.closest('[data-index]');
      draft.parameters[Number(row.dataset.index)].type = event.target.value;
      scheduleAutosave();
      return;
    }
    if (event.target.dataset.package !== undefined) {
      const pkg = event.target.dataset.package;
      draft.packages = event.target.checked
        ? [...new Set([...draft.packages, pkg])]
        : draft.packages.filter(p => p !== pkg);
      scheduleAutosave();
      return;
    }
    if (event.target.dataset.internalModule !== undefined) {
      const mod = event.target.dataset.internalModule;
      draft.internal_modules = event.target.checked
        ? [...new Set([...draft.internal_modules, mod])]
        : draft.internal_modules.filter(m => m !== mod);
      scheduleAutosave();
    }
  });

  host.addEventListener('click', async event => {
    const button = event.target.closest('button');
    if (!button) return;
    stepError('');
    if (button.dataset.step !== undefined) {
      const target = Number(button.dataset.step);
      if (target <= step || canAdvance()) { captureWorkbenchCode(); step = target; render(); }
      return;
    }
    const act = button.dataset.act;
    if (act === 'cancel') { onCancel(); return; }
    if (act === 'back') { captureWorkbenchCode(); step -= 1; render(); return; }
    if (act === 'next' && canAdvance()) {
      // Advancing past Step 2 proactively installs the selected third-party packages
      // instead of waiting for a failed test run to discover them.
      if (step === 2 && draft.packages.length) {
        try { await Sandbox.install(draft.packages); } catch { /* surfaced again on test if it still fails */ }
      }
      captureWorkbenchCode();
      step += 1;
      render();
      return;
    }
    if (act === 'add-param') {
      draft.parameters.push({ name: '', type: 'string', required: false, description: '' });
      renderStepBody();
      scheduleAutosave();
      return;
    }
    if (act === 'remove-param') {
      const index = Number(button.closest('[data-index]').dataset.index);
      draft.parameters.splice(index, 1);
      renderStepBody();
      scheduleAutosave();
      return;
    }
    if (act === 'add-package') {
      const input = host.querySelector('[data-role="custom-package"]');
      const value = input.value.trim();
      if (value) draft.packages = [...new Set([...draft.packages, value])];
      input.value = '';
      renderStepBody();
      scheduleAutosave();
      return;
    }
    if (act === 'remove-package') {
      draft.packages = draft.packages.filter(p => p !== button.dataset.package);
      renderStepBody();
      scheduleAutosave();
      return;
    }
    if (act === 'refine-intent') {
      if (!draft.model) { stepError('Choose a model first.'); return; }
      button.disabled = true;
      try {
        const prompt = `Rewrite this tool's purpose/invocation rules as 2-3 clear sentences describing when and why an agent should call it. Output only the rewritten text.\n\n${draft.invocation_rules || draft.name}`;
        const { text } = await Api.generateStarterText(draft.model, prompt);
        if (text?.trim()) { draft.invocation_rules = text.trim(); renderStepBody(); scheduleAutosave(); }
      } catch (err) {
        stepError(`Could not refine intent: ${err.message}`);
      } finally {
        button.disabled = false;
      }
      return;
    }
    if (act === 'detect-params') {
      if (!draft.model) { stepError('Choose a model first on Step 1.'); return; }
      button.disabled = true;
      try {
        const prompt = `Given this tool's intent, list the parameters it needs. Reply with ONLY a JSON array like `
          + `[{"name":"param_name","type":"string","required":true,"description":"..."}]. Valid types: `
          + `${PARAMETER_TYPES.join(', ')}.\n\nIntent: ${draft.invocation_rules || draft.name}`;
        const { text } = await Api.generateStarterText(draft.model, prompt);
        const match = (text || '').match(/\[[\s\S]*\]/);
        const detected = JSON.parse(match ? match[0] : text);
        const existing = new Set(draft.parameters.map(p => p.name));
        for (const item of Array.isArray(detected) ? detected : []) {
          const name = String(item?.name || '').trim();
          if (!name || existing.has(name)) continue;
          draft.parameters.push({
            name, type: PARAMETER_TYPES.includes(item.type) ? item.type : 'string',
            required: Boolean(item.required), description: String(item.description || ''),
          });
          existing.add(name);
        }
        renderStepBody();
        scheduleAutosave();
      } catch (err) {
        stepError(`Could not auto-detect parameters: ${err.message}`);
      } finally {
        button.disabled = false;
      }
      return;
    }
    if (act === 'open-hub') { onCancel(); return; }
    if (act === 'finish') { onFinish?.(promotedResult); return; }
    if (act === 'attach-tool') {
      try { localStorage.setItem('novous2.prompt-creation.attachTool', promotedResult.name); } catch { /* storage unavailable */ }
      onCancel();
      navigate('prompt-creation');
    }
  });

  render();
  loadDraft();
  loadModels();
  loadInternalModules();
}
