/**
 * Squad Prompt Starter: designs a Lead squad's agents in a pop-up over the Squad folders builder.
 *
 * Left: the squad's roster (the Lead, then the sub-agents that report to it). Middle: Setup, the agent
 * in the squad pattern (name, role, reports to, description, responsibilities, tools), and Build, which
 * writes the prompt's remaining `## ` sections one at a time, each building on the ones before it and
 * told not to repeat them. Right: the prompt itself in Monaco, one model per agent.
 *
 * Nothing is saved here: every change goes to the builder (hooks.onChange), which keeps it in the
 * squad's draft. The pure parts live in squad_starter_model.js.
 */
import { Api } from '../api.js';
import { esc } from '../shell.js';
import { groupTools } from '../tool_categories.js';
import { loadMonaco } from '../codebuilder/codebuilder_editor.js';
import { formatPastedMarkdown } from '../studio_paste_markdown.js';
import { microColor } from '../micro/micro_colors.js';
import { openMicroMaker } from '../micro/micro_maker.js';
import { executionOrder, idLockReason, NOVOUS_STEPS, safeLabel, safeLabelEdit } from '../squads/pipeline_model.js';
import { agentReadiness, toolsAfterFix } from '../squads/readiness_model.js';
import {
  agentDesign, agentStatus, applyToolsSection, buildSteps, cleanResponse, defaultPreprompt, descriptionPrompt, fillStep,
  headingFormat, insertSection, otherAgentsText, placeholderName, prepromptKey, promptSections, readSection, renameTitle,
  repeatedLines, rosterOrder, sectionContext, sectionPrompt, sectionResponse, squadDesignMarkdown, tidyPrompt,
  toolsSectionText, unfilledVariables, writeSection,
} from './squad_starter_model.js';
import {
  OUTPUT_HEADING, OUTPUT_TYPES, SAVED_FORMATS_KEY, allFormats, applyOutputFormat, outputFormatBody, outputFormatText,
  savedFormatValues,
} from './output_formats.js';

const PREFS_KEY = 'novous.squadStarter.prefs';
const LAST_KEY = 'novous.squadStarter.last';
const SECTIONS_CHOICE = 'SQUAD SECTIONS';
const SYNC_DELAY = 300;
const REFRESH_DELAY = 200;
const FONT_RANGE = [10, 22];

const ICONS = {
  maximize: '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="2" y="2" width="12" height="12" rx="1"/></svg>',
  restore: '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="1.5"><rect x="1" y="4" width="9" height="9" rx="1"/><path d="M5 4V3a1 1 0 011-1h7a1 1 0 011 1v7a1 1 0 01-1 1h-1"/></svg>',
  close: '<svg width="14" height="14" viewBox="0 0 16 16" fill="none" stroke="currentColor" stroke-width="2"><path d="M4 4l8 8M12 4l-8 8"/></svg>',
};

function readJson(key, fallback) {
  try { return { ...fallback, ...JSON.parse(localStorage.getItem(key) || '{}') }; } catch { return { ...fallback }; }
}

function writeJson(key, value) {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* storage unavailable */ }
}

/** The agent the Squad Prompt Starter last had open in this squad (for the builder's toolbar button). */
export function lastSquadStarterAgent(squadId) {
  return readJson(LAST_KEY, {})[squadId]?.agentId || '';
}

const stepKey = step => `${step.heading}\u0000${step.token || ''}`;

/**
 * hooks: { getDraft, getTools, getModels: () => ({ models, default }), onChange(agentId, fields),
 * onSquadChange({ objective }), onSave(): Promise<{ ok, message }>, onRenameAgent(oldId, newId): '' or
 * why not (renames the agent in the draft and calls renameAgent here), onNewTool(agentId),
 * templatePrompt(agentId): Promise<string>, onClose() }
 */
export function createSquadStarter(host, hooks) {
  const prefs = readJson(PREFS_KEY, {
    maximized: false, split: 0, model: '', fontSize: 13, wrap: true, outputType: 'markdown', outputFormat: '',
  });
  const dialog = document.createElement('dialog');
  dialog.className = 'ss-dialog';
  dialog.setAttribute('aria-labelledby', 'ss-title');
  dialog.innerHTML = `
    <header class="ss-head">
      <div class="ss-title"><h2 id="ss-title">Squad Prompt Starter</h2>
        <span class="small text-muted" data-ss="squad"></span></div>
      <span class="ss-spacer"></span>
      <label class="ss-model small">Model <select class="form-select" data-ss="model" aria-label="Model for AI drafts"></select></label>
      <button class="btn btn-sm" type="button" data-ss-act="copy-design"
              title="Copy the whole squad, written out in the squad pattern, as Markdown">Copy design</button>
      <div class="ss-window">
        <button type="button" class="sd-wc-btn" data-ss-act="maximize" title="Maximize">${ICONS.maximize}</button>
        <button type="button" class="sd-wc-btn sd-wc-close" data-ss-act="close" title="Close (Esc)">${ICONS.close}</button>
      </div>
    </header>
    <div class="ss-body" data-ss="body">
      <nav class="ss-roster" data-ss="roster" aria-label="Squad agents"></nav>
      <section class="ss-design" aria-label="Agent design">
        <div class="ss-tabs" role="tablist">
          <button type="button" role="tab" class="ss-tab" data-ss-tab="setup">Setup</button>
          <button type="button" role="tab" class="ss-tab" data-ss-tab="build">Build</button>
        </div>
        <div class="ss-panel" data-ss="panel" role="tabpanel"></div>
      </section>
      <div class="ss-divider" data-ss="divider" role="separator" aria-orientation="vertical" tabindex="0"
           aria-label="Resize the design panel" title="Drag to resize · double-click to reset"></div>
      <section class="ss-prompt" aria-label="Prompt">
        <div class="ss-prompt-bar">
          <strong class="small" data-ss="prompt-title">Prompt</strong>
          <span class="ss-spacer"></span>
          <button class="btn btn-sm" type="button" data-ss-act="load-template" title="Replace the prompt with the Lead or sub-agent template">Load template</button>
          <button class="btn btn-sm" type="button" data-ss-act="add-section" title="Inject a new ## section into the prompt; it joins the Build steps">+ Section</button>
          <button class="btn btn-sm" type="button" data-ss-act="output-format" title="Put a standard output format (Text, Markdown or HTML, with an optional structure) into ## Output Format">Output format</button>
          <button class="btn btn-sm" type="button" data-ss-act="tidy" title="Turn numbered lists, bold, italics and backticks in the written sections into ### sub-headings and plain text (Ctrl+Z undoes it)">Tidy format</button>
          <button class="btn btn-sm" type="button" data-ss-act="wrap" title="Wrap long lines">Wrap</button>
          <button class="btn btn-sm" type="button" data-ss-act="font-down" title="Smaller text" aria-label="Smaller text">A−</button>
          <button class="btn btn-sm" type="button" data-ss-act="font-up" title="Larger text" aria-label="Larger text">A+</button>
        </div>
        <div class="ss-editor" data-ss="editor"><p class="small text-muted">Loading the editor…</p></div>
      </section>
    </div>
    <div class="ss-popover" data-ss="popover" hidden></div>
    <footer class="ss-foot">
      <span class="small" data-ss="status" role="status" aria-live="polite"></span>
      <span class="ss-spacer"></span>
      <button class="btn btn-sm btn-primary" type="button" data-ss-act="save" title="Save the whole squad">Save squad</button>
      <button class="btn btn-sm" type="button" data-ss-act="close">Close</button>
    </footer>`;
  host.append(dialog);
  const $ = name => dialog.querySelector(`[data-ss="${name}"]`);
  const body = $('body');
  const panel = $('panel');
  const popover = $('popover');
  const statusLine = $('status');
  const modelSelect = $('model');

  let squadId = '';
  let agentId = '';
  let monaco = null;
  let editor = null;      // the Monaco editor, or null when the textarea fallback is used
  let textarea = null;
  let editorReady = null;
  let decorations = [];
  const models = new Map();   // `${squadId}/${agentId}` -> { model, view }
  const uiState = new Map();  // agentId -> what the Setup/Build tabs remember for that agent
  let pending = {};
  let syncTimer = null;
  let refreshTimer = null;
  let sayTimer = null;
  let saying = false;        // a message is showing in the status line
  let pulling = false;        // the editor is taking the builder's version: not an edit to pass back
  let choices = null;
  let choicesLoading = null;
  let requestSeq = 0;
  let toolsSeq = 0;
  const toolsSections = new Map();  // "tool,tool" -> the "## Available Tools" section a save writes
  let disposed = false;
  // Micro agents (micro_agents component): listed under the agent they belong to. When one is shown,
  // the editor holds its YAML definition and agentId is '' (agent edits stop until an agent is chosen).
  let micro = null;          // { id, target } of the micro agent being shown
  let microDefs = {};        // id -> { id, name, role, focus, yaml, scope, ... } (GET /micro/agents)
  let microTimer = null;

  // --- Small helpers -----------------------------------------------------------------------------
  const draft = () => hooks.getDraft();
  function agentOf(id = agentId) {
    const d = draft();
    if (!d || !id) return null;
    if (d.lead?.agent_id === id) return d.lead;
    return d.members.find(member => member.agent_id === id) || null;
  }
  const design = () => agentOf() && agentDesign(draft(), agentId);

  function ui(id = agentId) {
    if (!uiState.has(id)) {
      const last = readJson(LAST_KEY, {})[squadId] || {};
      uiState.set(id, {
        tab: last.tabs?.[id] || 'setup', current: last.steps?.[id] || '', accepted: new Set(), skipped: new Set(),
        preprompt: {}, addition: {}, response: {}, repeats: {}, busy: '', auto: false, error: '', drafts: {},
      });
    }
    return uiState.get(id);
  }

  function remember() {
    const all = readJson(LAST_KEY, {});
    const entry = all[squadId] || { tabs: {}, steps: {} };
    entry.agentId = agentId;
    entry.tabs = { ...entry.tabs, [agentId]: ui().tab };
    entry.steps = { ...entry.steps, [agentId]: ui().current };
    all[squadId] = entry;
    writeJson(LAST_KEY, all);
  }

  function savePrefs() { writeJson(PREFS_KEY, prefs); }

  function say(message, kind = '', hold = 6000) {
    clearTimeout(sayTimer);
    saying = true;
    statusLine.textContent = message;
    statusLine.className = `small${kind ? ` text-${kind}` : ''}`;
    if (hold) sayTimer = setTimeout(showStatus, hold);
  }

  /** The resting status: what is still unfilled, and that changes reach the draft by themselves. */
  function showStatus() {
    clearTimeout(sayTimer);
    saying = false;
    if (micro) {
      statusLine.className = 'small text-muted';
      statusLine.textContent = 'Micro agent YAML: Save micro agent writes it (it is not part of Save squad).';
      return;
    }
    const left = unfilledVariables(currentText());
    statusLine.className = 'small text-muted';
    statusLine.textContent = `${left.length ? `${left.length} unfilled [VARIABLE${left.length === 1 ? '' : 'S'}]` : 'Every placeholder is filled'}`
      + ' · Changes go to the squad draft as you type.';
  }

  async function loadChoices() {
    if (choices) return choices;
    choicesLoading ||= Api.getStarterChoices().then(data => { choices = data; return data; })
      .catch(error => { choicesLoading = null; say(`Saved instructions could not be loaded: ${error.message}`, 'warning'); return {}; });
    return choicesLoading;
  }

  function savedSections() {
    return (choices?.[SECTIONS_CHOICE] || []).map(value => {
      try { const parsed = JSON.parse(value); return parsed?.heading ? { ...parsed, value } : null; } catch { return null; }
    }).filter(Boolean);
  }

  /** Keep a saved value as the newest one for its key (the newest wins as the default). */
  async function saveChoice(variable, value) {
    const text = String(value || '').trim();
    if (!text) return;
    await loadChoices();
    const list = choices[variable] || [];
    if (list[list.length - 1] === text) return;
    if (list.includes(text)) choices = await Api.removeStarterChoice(variable, text);
    choices = await Api.addStarterChoice(variable, text);
  }

  // --- The editor --------------------------------------------------------------------------------
  function currentText() {
    if (editor) return editor.getModel()?.getValue() ?? '';
    if (textarea) return textarea.value;
    return agentOf()?.prompt || '';
  }

  /** Change only the part of the text that differs, so the cursor, scroll and undo history survive. */
  function replaceIn(target, next) {
    const old = target.getValue();
    if (old === next) return;
    let start = 0;
    while (start < old.length && start < next.length && old[start] === next[start]) start += 1;
    let endOld = old.length;
    let endNew = next.length;
    while (endOld > start && endNew > start && old[endOld - 1] === next[endNew - 1]) { endOld -= 1; endNew -= 1; }
    const range = monaco.Range.fromPositions(target.getPositionAt(start), target.getPositionAt(endOld));
    // Its own undo step: Ctrl+Z undoes this change, not the typing just before it as well.
    target.pushStackElement();
    target.pushEditOperations([], [{ range, text: next.slice(start, endNew), forceMoveMarkers: true }], () => null);
    target.pushStackElement();
  }

  /** Put text in the editor. `sync: false` when it came from the builder (nothing to pass back). */
  function setText(next, { sync = true } = {}) {
    pulling = !sync;
    try {
      if (editor) replaceIn(editor.getModel(), next);
      else if (textarea && textarea.value !== next) { textarea.value = next; onEditorChange(); }
    } finally { pulling = false; }
  }

  function onEditorChange() {
    if (micro) {
      if (pulling) return;
      clearTimeout(microTimer);
      microTimer = setTimeout(validateMicro, 600);
      return;
    }
    if (!agentId) return;
    if (!pulling) {
      pending.prompt = currentText();
      clearTimeout(syncTimer);
      syncTimer = setTimeout(flush, SYNC_DELAY);
    }
    clearTimeout(refreshTimer);
    refreshTimer = setTimeout(refreshInPlace, REFRESH_DELAY);
  }

  function ensureEditor() {
    editorReady ||= (async () => {
      try { monaco = await loadMonaco(); } catch { monaco = null; }
      if (disposed) return;
      const element = $('editor');
      element.replaceChildren();
      if (monaco) {
        editor = monaco.editor.create(element, {
          model: null, theme: 'vs-dark', automaticLayout: true, fontSize: prefs.fontSize,
          fontFamily: "'Cascadia Code', 'Fira Code', Consolas, monospace", wordWrap: prefs.wrap ? 'on' : 'off',
          wrappingIndent: 'same', minimap: { enabled: false }, lineNumbers: 'on', scrollBeyondLastLine: false,
          padding: { top: 10, bottom: 10 }, renderLineHighlight: 'line', folding: true, glyphMargin: false,
          lineDecorationsWidth: 6, lineNumbersMinChars: 3, contextmenu: false, ariaLabel: 'Agent prompt (Markdown)',
        });
        editor.onDidChangeModelContent(onEditorChange);
        // A pasted one-line agent definition is laid out as Markdown, as in Squad Development.
        editor.onDidPaste(event => {
          const model = editor.getModel();
          if (!model || !event.range) return;
          const pasted = model.getValueInRange(event.range);
          const formatted = formatPastedMarkdown(pasted);
          if (formatted !== pasted) model.pushEditOperations([], [{ range: event.range, text: formatted }], () => null);
        });
      } else {
        textarea = document.createElement('textarea');
        textarea.className = 'form-input ss-textarea';
        textarea.spellcheck = false;
        textarea.setAttribute('aria-label', 'Agent prompt (Markdown)');
        textarea.style.fontSize = `${prefs.fontSize}px`;
        textarea.addEventListener('input', onEditorChange);
        element.append(textarea);
      }
      applyEditorPrefs();
    })();
    return editorReady;
  }

  function applyEditorPrefs() {
    editor?.updateOptions({ fontSize: prefs.fontSize, wordWrap: prefs.wrap ? 'on' : 'off' });
    if (textarea) {
      textarea.style.fontSize = `${prefs.fontSize}px`;
      textarea.wrap = prefs.wrap ? 'soft' : 'off';
    }
    dialog.querySelector('[data-ss-act="wrap"]').setAttribute('aria-pressed', String(prefs.wrap));
  }

  /** Show this agent's prompt: its own Monaco model, brought up to date with the builder's copy. */
  function showAgentText() {
    const agent = agentOf();
    const text = agent?.prompt || '';
    if (editor) {
      const key = `${squadId}/${agentId}`;
      let entry = models.get(key);
      if (!entry) {
        entry = { model: monaco.editor.createModel(text, 'markdown'), view: null };
        models.set(key, entry);
      }
      if (editor.getModel() !== entry.model) {
        editor.setModel(entry.model);
        if (entry.view) editor.restoreViewState(entry.view);
      }
      setText(text, { sync: false });
      decorations = editor.deltaDecorations(decorations, []);
    } else if (textarea) {
      pulling = true;
      textarea.value = text;
      pulling = false;
    }
  }

  function keepViewState() {
    if (micro && editor) {
      const entry = models.get(`${squadId}/micro:${micro.id}`);
      if (entry && editor.getModel() === entry.model) entry.view = editor.saveViewState();
      return;
    }
    if (!editor || !agentId) return;
    const entry = models.get(`${squadId}/${agentId}`);
    if (entry && editor.getModel() === entry.model) entry.view = editor.saveViewState();
  }

  /** Mark the section being written in the editor and bring it into view. */
  function highlightSection(heading) {
    if (!editor) return;
    const model = editor.getModel();
    const section = heading && promptSections(currentText()).find(item => item.heading === heading);
    if (!model || !section) { decorations = editor.deltaDecorations(decorations, []); return; }
    const text = currentText().replace(/\r\n/g, '\n');
    const lineAt = offset => text.slice(0, offset).split('\n').length;
    const first = lineAt(section.start);
    const last = Math.max(first, lineAt(Math.max(section.start, section.end - 1)));
    decorations = editor.deltaDecorations(decorations, [{
      range: new monaco.Range(first, 1, last, 1),
      options: { isWholeLine: true, className: 'ss-writing-line', linesDecorationsClassName: 'ss-writing-gutter' },
    }]);
    editor.revealLinesInCenterIfOutsideViewport(first, last);
  }

  /** Mark prompt lines a check found (amber in the gutter and the line), and show the first of them. */
  let flagDecorations = [];
  function flagLines(numbers = []) {
    if (!editor) return;
    const model = editor.getModel();
    const valid = numbers.filter(number => model && number >= 1 && number <= model.getLineCount());
    flagDecorations = editor.deltaDecorations(flagDecorations, valid.map(number => ({
      range: new monaco.Range(number, 1, number, 1),
      options: { isWholeLine: true, className: 'ss-flag-line', linesDecorationsClassName: 'ss-flag-gutter' },
    })));
    if (valid.length) editor.revealLineInCenter(valid[0]);
  }

  // --- Readiness: what would stop this agent using its tools ---------------------------------------
  const toolNames = () => (hooks.getTools() || []).map(tool => tool.name);
  const issuesOf = (id = agentId) => agentReadiness(draft(), id, { toolNames: toolNames() });

  function checksHtml() {
    const issues = issuesOf();
    if (!issues.length) {
      return `<div class="ss-checks is-ok" data-ss="checks"><span class="small">Checks</span>
        <span class="small text-muted">Nothing found that would stop this agent using its tools.</span></div>`;
    }
    return `<div class="ss-checks" data-ss="checks">
      <div class="ss-field-head"><span class="small">Checks</span>
        <span class="small text-muted">what would stop this agent using its tools</span></div>
      <ul>${issues.map(issue => `<li class="ss-check is-${issue.level}">${esc(issue.text)}
        ${issue.fix ? `<button class="btn btn-sm" type="button" data-ss-fix="${esc(JSON.stringify(issue.fix))}">${esc(issue.fix.label)}</button>` : ''}
        ${issue.lines?.length ? `<button class="btn btn-sm" type="button" data-ss-flag="${issue.lines.join(',')}"
          title="Mark these lines in the prompt">Show line${issue.lines.length === 1 ? '' : 's'} ${esc(issue.lines.slice(0, 4).join(', '))}${issue.lines.length > 4 ? '…' : ''}</button>` : ''}
      </li>`).join('')}</ul></div>`;
  }

  function refreshChecks() {
    const box = panel.querySelector('[data-ss="checks"]');
    if (box) box.outerHTML = checksHtml();
  }

  /** A check's one-click fix: tools are changed here, a Novous step is added by the builder. */
  function applyFix(fix) {
    if (fix.kind === 'add-step') {
      flush();
      hooks.onAddNovousStep?.(fix.id);
      renderRoster();
      refreshChecks();
      return;
    }
    const tools = toolsAfterFix(design()?.tools, fix);
    if (!tools) return;
    change({ tools }, { now: true });
    if (ui().tab === 'setup') renderSetup();
    renderRoster();
    syncToolsSection();
    say(`${fix.label}: done.`, 'success');
  }

  // --- Passing changes back ----------------------------------------------------------------------
  /** Pass pending changes to the builder now, then take its version back (the Lead's agent list follows the squad). */
  function flush() {
    clearTimeout(syncTimer);
    syncTimer = null;
    if (!agentId || !Object.keys(pending).length) return;
    const fields = pending;
    pending = {};
    hooks.onChange(agentId, fields);
    const agent = agentOf();
    if (agent && typeof fields.prompt === 'string' && agent.prompt !== currentText()) setText(agent.prompt, { sync: false });
  }

  function change(fields, { now = false } = {}) {
    Object.assign(pending, fields);
    clearTimeout(syncTimer);
    if (now) flush();
    else syncTimer = setTimeout(flush, SYNC_DELAY);
  }

  // --- Rendering ---------------------------------------------------------------------------------
  function renderRoster() {
    const d = draft();
    const roster = rosterOrder(d);
    const item = entry => {
      const agent = agentOf(entry.agentId);
      const status = agentStatus(agent);
      const label = { done: 'Prompt complete', partial: 'Sections left to write', empty: 'No prompt yet' }[status];
      const warnings = issuesOf(entry.agentId).filter(issue => issue.level === 'warning').length;
      return `<li><button type="button" class="ss-agent${entry.agentId === agentId ? ' is-current' : ''}" data-ss-agent="${esc(entry.agentId)}"
          aria-current="${entry.agentId === agentId}">
        <span class="ss-dot is-${status}" title="${label}" aria-label="${label}"></span>
        <span class="ss-agent-text"><strong>${esc(agent.name || agent.agent_id)}</strong>
          <span class="small text-muted">${esc(entry.agentId)}${entry.inPipeline ? '' : ' · not in the pipeline'}</span></span>
        ${warnings ? `<span class="ss-warn-badge" title="${warnings} check${warnings === 1 ? '' : 's'} to look at in Setup"
          aria-label="${warnings} check${warnings === 1 ? '' : 's'}">${warnings}</span>` : ''}
      </button>${microChildren(entry.agentId, agent.name || agent.agent_id)}</li>`;
    };
    const lead = roster.filter(entry => entry.kind === 'lead');
    const subs = roster.filter(entry => entry.kind === 'subagent');
    $('roster').innerHTML = `
      <h3 class="ss-roster-title">Lead</h3>
      <ul class="ss-roster-list">${lead.map(item).join('') || '<li class="small text-muted">No Lead yet. Add one on the canvas.</li>'}</ul>
      <h3 class="ss-roster-title">Sub-agents${d?.lead ? ` <span class="small text-muted">report to ${esc(d.lead.name || d.lead.agent_id)}</span>` : ''}</h3>
      <ul class="ss-roster-list">${subs.map(item).join('') || '<li class="small text-muted">No sub-agents yet.</li>'}</ul>`;
  }

  /** The micro agents of one agent, nested under its button: a branch line in each one's colour. */
  function microChildren(target, targetName) {
    const entries = draft()?.micro?.[target] || [];
    if (!entries.length) return '';
    const button = id => {
      const d = microDefs[id];
      const current = micro?.id === id && micro?.target === target;
      return `<button type="button" class="ss-agent ss-micro${current ? ' is-current' : ''}" data-ss-micro="${esc(id)}"
          data-ss-micro-target="${esc(target)}" aria-current="${current}" style="--micro:${microColor(id)}"
          title="${esc(d ? `${d.name}: ${d.focus}` : `Unknown micro agent ${id}`)} (micro agent of ${esc(targetName)})">
        <span class="ss-micro-dot" aria-hidden="true"></span>
        <span class="ss-agent-text"><strong>${esc(d?.name || id)}</strong>
          <span class="small text-muted">micro · ${esc(d?.role || 'unknown')}</span></span></button>`;
    };
    return `<ul class="ss-micro-list" aria-label="Micro agents of ${esc(targetName)}">${entries.map(entry => (Array.isArray(entry)
      ? `<li class="ss-micro-pair" style="--micro:${microColor(entry[0])}">${button(entry[0])}<span class="ss-micro-par" title="A pair: both run in parallel">∥</span>${button(entry[1])}</li>`
      : `<li style="--micro:${microColor(entry)}">${button(entry)}</li>`)).join('')}</ul>`;
  }

  async function loadMicroDefs() {
    try {
      const data = await Api.listMicroAgents(squadId);
      microDefs = Object.fromEntries((data.micro_agents || []).map(d => [d.id, d]));
    } catch {
      microDefs = {};
    }
    if (dialog.open) renderRoster();
  }

  // --- A micro agent shown in the starter: its YAML in the editor, its details in the panel -------
  async function showMicro(id, target) {
    flush();
    keepBuildInputs();
    keepViewState();
    closePopover();
    agentId = '';
    micro = { id, target };
    if (!microDefs[id]) await loadMicroDefs();
    const text = microDefs[id]?.yaml || '';
    if (editor) {
      const key = `${squadId}/micro:${id}`;
      let entry = models.get(key);
      if (!entry) {
        entry = { model: monaco.editor.createModel(text, 'yaml'), view: null };
        models.set(key, entry);
      }
      editor.setModel(entry.model);
      if (entry.view) editor.restoreViewState(entry.view);
      decorations = editor.deltaDecorations(decorations, []);
    } else if (textarea) {
      pulling = true;
      textarea.value = text;
      pulling = false;
    }
    renderAll();
    validateMicro();
  }

  function renderMicroPanel() {
    const d = microDefs[micro.id];
    const target = agentOf(micro.target);
    const pair = (draft()?.micro?.[micro.target] || []).find(entry => Array.isArray(entry) && entry.includes(micro.id));
    const where = pair
      ? `In a pair for the Lead (${esc(pair.map(id => microDefs[id]?.name || id).join(' ∥ '))}): after each sub-agent result both run in parallel and the Lead receives both answers.`
      : `Attached to <strong>${esc(target?.name || micro.target)}</strong>: it runs in parallel with that agent's other micro agents on its result after every turn. A checker's fail sends the agent back with the reasons.`;
    panel.innerHTML = `<div class="ss-micro-head" style="--micro:${microColor(micro.id)}">
        <span class="ss-micro-dot" aria-hidden="true"></span><h3>${esc(d?.name || micro.id)}</h3>
        <span class="small text-muted">micro agent${d ? ` · ${esc(d.role)} · ${esc(d.scope)}` : ''}</span></div>
      <p class="small">${where}</p>
      ${d ? `<p class="small"><strong>Its one job:</strong> ${esc(d.focus)}</p>
        <p class="small text-muted">Input: ${esc(d.input)} (up to ${d.max_items}) · Tools: ${d.tools.length ? esc(d.tools.join(', ')) : 'none'} ·
          Model: ${esc(d.model)} · Policy: ${d.policy.attempts} attempts, then ${esc(d.policy.on_exhausted)}</p>`
        : '<p class="small text-danger">No micro agent with this id: write its YAML on the right and save it.</p>'}
      <div class="ss-micro-actions">
        <button class="btn btn-sm btn-primary" type="button" data-ss-act="micro-save">Save micro agent</button>
        <button class="btn btn-sm" type="button" data-ss-act="micro-test" title="Run it once on a pasted result">Test…</button>
      </div>
      <div class="ss-micro-check small" data-ss="micro-check">Checking…</div>
      <div class="ss-field-head"><span class="small">The prompt it gets</span>
        <span class="small text-muted">the generic micro agent prompt, filled from the YAML</span></div>
      <pre class="ss-micro-prompt" data-ss="micro-prompt"></pre>`;
  }

  async function validateMicro() {
    if (!micro) return;
    const shown = micro.id;
    try {
      const result = await Api.validateMicroAgent(currentText());
      if (micro?.id !== shown) return;
      const box = panel.querySelector('[data-ss="micro-check"]');
      if (box) {
        const lines = [...result.problems.map(p => `<li class="text-danger">${esc(p)}</li>`),
          ...result.warnings.map(w => `<li class="text-warning">${esc(w)}</li>`)];
        box.innerHTML = `${result.ok ? '<span class="text-success">Valid.</span>' : '<strong class="text-danger">Not valid yet:</strong>'}${lines.length ? `<ul>${lines.join('')}</ul>` : ''}`;
      }
      const pre = panel.querySelector('[data-ss="micro-prompt"]');
      if (pre) pre.textContent = result.prompt || '(fix the problems to see the prompt)';
    } catch (error) {
      const box = panel.querySelector('[data-ss="micro-check"]');
      if (box) box.textContent = `Could not check it: ${error.message}`;
    }
  }

  async function saveMicro() {
    if (!micro) return;
    const text = currentText();
    const id = (text.match(/^id:\s*([a-z0-9-]+)/m) || [])[1] || micro.id;
    const scope = microDefs[micro.id]?.scope === 'squad' ? squadId : null;
    try {
      const saved = await Api.saveMicroAgent(id, text, scope);
      await loadMicroDefs();
      say(`Saved micro agent ${saved.id}${scope ? ' in this squad' : ' to the shared library'}.`, 'success');
      if (saved.id !== micro.id) say(`Saved as ${saved.id}; the squad still points to ${micro.id}.`, 'warning', 10000);
      renderMicroPanel();
      validateMicro();
    } catch (error) {
      say(`Could not save the micro agent: ${error.message}`, 'danger', 12000);
    }
  }

  function renderHead() {
    const d = draft();
    const current = design();
    dialog.querySelector('.ss-tabs').hidden = Boolean(micro);
    for (const act of ['load-template', 'add-section', 'output-format', 'tidy']) {
      const button = dialog.querySelector(`[data-ss-act="${act}"]`);
      if (button) button.disabled = Boolean(micro);
    }
    if (micro) {
      const name = microDefs[micro.id]?.name || micro.id;
      const of = agentOf(micro.target);
      $('squad').textContent = d ? `${d.name} · Micro agent: ${name} (of ${of?.name || micro.target})` : '';
      $('prompt-title').textContent = `Micro agent YAML · ${name}`;
      return;
    }
    $('squad').textContent = d ? `${d.name}${current ? ` · ${current.kind === 'lead' ? 'Lead' : 'Sub-agent'}: ${current.name}` : ''}` : '';
    $('prompt-title').textContent = current ? `Prompt · ${current.name}` : 'Prompt';
    dialog.querySelectorAll('[data-ss-tab]').forEach(tab => {
      const selected = tab.dataset.ssTab === ui().tab;
      tab.classList.toggle('is-active', selected);
      tab.setAttribute('aria-selected', String(selected));
    });
  }

  function renderModels() {
    const { models: list = [], default: fallback = '' } = hooks.getModels() || {};
    const chosen = [prefs.model, fallback, list[0]].find(name => name && list.includes(name)) || '';
    modelSelect.innerHTML = list.length
      ? list.map(name => `<option value="${esc(name)}"${name === chosen ? ' selected' : ''}>${esc(name)}</option>`).join('')
      : '<option value="">No models found</option>';
  }

  function draftButton(target) {
    return `<button type="button" class="btn btn-sm ss-ai" data-ss-draft="${esc(target)}"
      title="Write it with the model, using the setup, the squad and the sections already written">Draft with AI</button>`;
  }

  function draftCard(target) {
    const state = ui().drafts[target];
    if (!state) return '';
    if (state.busy) return '<div class="ss-card"><p class="small text-muted ss-busy">Writing…</p></div>';
    if (state.error) {
      return `<div class="ss-card"><p class="small text-danger">${esc(state.error)}</p>
        <div class="ss-row"><button class="btn btn-sm" type="button" data-ss-draft="${esc(target)}">Try again</button>
        <button class="btn btn-sm" type="button" data-ss-draft-discard="${esc(target)}">Discard</button></div></div>`;
    }
    return `<div class="ss-card">
      ${repeatsHtml(state.repeats)}
      <label class="small">Suggested text (edit before using it)
        <textarea class="form-input" rows="5" data-ss-draft-text="${esc(target)}">${esc(state.text)}</textarea></label>
      <div class="ss-row"><button class="btn btn-sm btn-primary" type="button" data-ss-draft-use="${esc(target)}">Use this</button>
        <button class="btn btn-sm" type="button" data-ss-draft="${esc(target)}">Regenerate</button>
        <button class="btn btn-sm" type="button" data-ss-draft-discard="${esc(target)}">Discard</button></div></div>`;
  }

  function repeatsHtml(repeats) {
    if (!repeats?.length) return '';
    return `<div class="ss-warn" role="alert"><strong>This repeats what the prompt already says:</strong><ul>
      ${repeats.slice(0, 5).map(hit => `<li>“${esc(hit.text)}” <span class="text-muted">(like ${esc(hit.heading)}: “${esc(hit.match)}”)</span></li>`).join('')}
      </ul><span class="small">Regenerate, or edit it before using it.</span></div>`;
  }

  function sectionField(label, heading, value, rows, placeholder) {
    const target = `section:${heading}`;
    return `<div class="ss-field">
      <div class="ss-field-head"><label class="small" for="ss-f-${esc(placeholderName(heading))}">${esc(label)}</label>
        <span class="small text-muted">## ${esc(heading)}</span>${draftButton(target)}</div>
      <textarea class="form-input" id="ss-f-${esc(placeholderName(heading))}" rows="${rows}" data-ss-section="${esc(heading)}"
        placeholder="${esc(placeholder)}">${esc(value)}</textarea>
      <div data-ss-card="${esc(target)}">${draftCard(target)}</div></div>`;
  }

  /** The agent's id: a saved agent's file is renamed when the squad is saved. */
  function idField() {
    const agent = agentOf();
    const locked = idLockReason(draft(), agent);
    const note = agent.renamedFrom
      ? `Renamed from ${agent.renamedFrom}: its file is renamed when the squad is saved.`
      : locked || 'Lowercase letters, digits, - or _. Press Enter or leave the field to apply.';
    return `<div class="ss-field" data-ss-id-field>
      <div class="ss-field-head"><label class="small" for="ss-f-id">Agent ID</label>
        <span class="small text-muted">${esc(note)}</span></div>
      <input class="form-input ss-id" id="ss-f-id" data-ss-id maxlength="64" spellcheck="false" autocomplete="off"
        value="${esc(agent.agent_id)}"${locked ? ` readonly title="${esc(locked)}"` : ''}></div>`;
  }

  /** The ID field was changed: the builder renames the agent everywhere (and the starter's state with it). */
  function renameFromSetup(input) {
    const oldId = agentId;
    const value = input.value.trim();
    if (!oldId || value === oldId) return;
    flush();
    const problem = hooks.onRenameAgent ? hooks.onRenameAgent(oldId, value) : 'Renaming is not available here.';
    if (problem) {
      input.value = oldId;
      say(problem, 'warning', 10000);
      return;
    }
    remember();
    renderHead();
    renderRoster();
    // Only the ID field is rebuilt: the field the user is moving into stays as it is.
    input.closest('[data-ss-id-field]').outerHTML = idField();
    const agent = agentOf();
    say(agent?.renamedFrom ? `Renamed to "${agentId}". Its file is renamed when you save the squad.` : `The id is "${agentId}".`, 'success');
  }

  function renderSetup() {
    const current = design();
    const lead = current.kind === 'lead';
    const chips = current.tools.map(name => `<span class="ss-chip">${esc(name)}<button type="button" data-ss-remove-tool="${esc(name)}"
      aria-label="Remove ${esc(name)}" title="Remove ${esc(name)}">×</button></span>`).join('')
      || '<span class="small text-muted">No tools yet.</span>';
    panel.innerHTML = `
      <p class="small text-muted ss-hint">${lead
        ? 'The Lead coordinates the squad: each cycle it reviews the latest result and chooses the next agent the pipeline allows.'
        : `Reports to ${esc(current.reportsTo || 'the Lead')}. Novous gives it its task and saves its reply for the Lead.`}</p>
      <div class="ss-field"><label class="small" for="ss-f-name">Agent name</label>
        <input class="form-input" id="ss-f-name" data-ss-field="name" maxlength="100" value="${esc(current.name)}"></div>
      ${idField()}
      ${sectionField('Role', 'Role', current.role, 3, lead ? 'Who the Lead is and what it coordinates' : 'Who this agent is and its primary responsibility')}
      ${lead ? '' : `<div class="ss-field"><span class="small">Reports to</span>
        ${current.reportsTo ? `<button type="button" class="ss-link" data-ss-agent="${esc(draft().lead.agent_id)}">${esc(current.reportsTo)}</button>`
          : '<span class="small text-muted">No Lead yet</span>'}</div>`}
      <div class="ss-field">
        <div class="ss-field-head"><label class="small" for="ss-f-description">Description</label>
          <span class="small text-muted">one line, shown to the Lead</span>${draftButton('field:description')}</div>
        <textarea class="form-input" id="ss-f-description" rows="2" maxlength="500" data-ss-field="description"
          placeholder="What this agent does, in one sentence">${esc(current.description)}</textarea>
        <div data-ss-card="field:description">${draftCard('field:description')}</div></div>
      ${lead ? `<div class="ss-field">
        <div class="ss-field-head"><label class="small" for="ss-f-objective">Squad objective</label>
          <span class="small text-muted">what the whole squad must accomplish</span></div>
        <textarea class="form-input" id="ss-f-objective" rows="2" maxlength="2000" data-ss-squad="objective"
          placeholder="e.g. Answer research questions with cited primary sources">${esc(draft().objective || '')}</textarea>
        ${currentText().includes('[SQUAD OBJECTIVE]') ? '<p class="small text-muted">The prompt’s [SQUAD OBJECTIVE] is filled in when you leave this field.</p>' : ''}</div>` : ''}
      ${lead ? sectionField('Responsibilities', 'Responsibilities', current.responsibilities, 5, 'The duties of coordinating the squad toward its objective') : ''}
      <div class="ss-field">
        <div class="ss-field-head"><span class="small">Tools</span><span class="ss-spacer"></span>
          <button class="btn btn-sm" type="button" data-ss-act="pick-tools">+ Add tools</button>
          <button class="btn btn-sm" type="button" data-ss-act="new-tool" title="Build a new tool in the Tool Builder and give it to this agent">New tool…</button></div>
        <div class="ss-chips">${chips}</div>
        ${lead ? '<p class="small text-muted">The Lead decides without tools; tools here only matter if it is used in chat.</p>' : ''}</div>
      ${lead ? '' : toolUseHtml(current.tools.length > 0)}
      ${checksHtml()}
      <div class="ss-setup-actions">
        <button class="btn btn-primary" type="button" data-ss-act="start-build">Start building</button>
        <span class="small text-muted">Writes the remaining sections one at a time, each building on the ones before it.</span></div>`;
  }

  /** A sub-agent's tool-use settings: the reminder added to its message every turn, and whether a
   * reply without a tool call is corrected, retried once in a fresh turn and then failed. */
  function toolUseHtml(hasTools) {
    const agent = agentOf() || {};
    const remind = Boolean(agent.remindEveryTurn);
    const require = Boolean(agent.requireToolCall) && hasTools;
    return `<fieldset class="ss-field ss-tool-use">
        <legend class="small">Tool use</legend>
        <label class="small"><input type="checkbox" data-ss-tooluse="remindEveryTurn" ${remind ? 'checked' : ''}>
          Remind every turn</label>
        <textarea class="form-input" rows="2" maxlength="2000" data-ss-tooluse="toolReminder" ${remind ? '' : 'disabled'}
          aria-label="Reminder text"
          placeholder="e.g. Call factual_lookup now before you write anything. Report only what the tool returned.">${esc(agent.toolReminder || '')}</textarea>
        <label class="small"><input type="checkbox" data-ss-tooluse="requireToolCall" ${require ? 'checked' : ''} ${hasTools ? '' : 'disabled'}>
          Require a tool call</label>
        <p class="small text-muted">${hasTools
          ? 'A reply without a tool call gets one correction (ending with the reminder above), then one fresh try; after that the task fails and the reply is thrown away, so nothing made up reaches the next step.'
          : 'Add a tool first: an agent with no tools cannot be required to call one.'}</p>
      </fieldset>`;
  }

  /** Every section of the prompt with where it stands in the build. */
  function outlineHtml(text, steps, step) {
    const state = ui();
    const open = new Set(steps.map(item => item.heading));
    return promptSections(text).map(section => {
      const mine = steps.filter(item => item.heading === section.heading);
      let status;
      if (step && step.heading === section.heading) status = 'current';
      else if (open.has(section.heading)) status = mine.every(item => state.skipped.has(stepKey(item))) ? 'skipped' : 'todo';
      else if (/^\[[A-Z][A-Z0-9 _-]{0,63}\]$/.test(section.body)) status = 'auto';
      else status = state.accepted.has(section.heading) ? 'new' : 'written';
      const label = { current: 'Writing now', todo: 'To write', skipped: 'Skipped', auto: 'Filled by Novous', new: 'Written in this build', written: 'Written' }[status];
      const target = mine.find(item => !state.skipped.has(stepKey(item))) || mine[0];
      return `<li class="ss-step is-${status}"><button type="button" title="${label}"
        ${target ? `data-ss-step="${esc(stepKey(target))}"` : `data-ss-reveal="${esc(section.heading)}"`}>
        <span class="ss-step-icon" aria-hidden="true"></span><span>${esc(section.heading)}</span>
        <span class="small text-muted ss-step-state">${label}</span></button></li>`;
    }).join('');
  }

  function currentStep(steps) {
    const state = ui();
    const chosen = steps.find(item => stepKey(item) === state.current && !state.skipped.has(stepKey(item)));
    return chosen || steps.find(item => !state.skipped.has(stepKey(item))) || null;
  }

  function renderBuild() {
    if (!choices) {
      loadChoices().then(() => {
        if (!disposed && dialog.open && ui().tab === 'build' && !ui().busy) { keepBuildInputs(); renderBuild(); }
      });
    }
    const current = design();
    const text = currentText();
    const steps = buildSteps(text);
    const state = ui();
    const step = currentStep(steps);
    state.current = step ? stepKey(step) : '';
    const open = steps.filter(item => !state.skipped.has(stepKey(item)));
    const done = state.accepted.size;
    const total = done + open.length;
    let card;
    if (!step) {
      card = `<div class="ss-card ss-done"><p><strong>${steps.length ? 'The rest was skipped.' : 'Every section of this prompt is written.'}</strong></p>
        ${done ? `<p class="small">Written in this build: ${esc([...state.accepted].join(', '))}.</p>` : ''}
        ${state.skipped.size ? `<p class="small">Skipped: ${esc([...new Set([...state.skipped].map(key => key.split('\u0000')[0]))].join(', '))}.
          <button class="btn btn-sm" type="button" data-ss-act="unskip">Write the skipped ones</button></p>` : ''}
        <div class="ss-row"><button class="btn btn-sm" type="button" data-ss-act="add-section">+ Section</button>
          <button class="btn btn-sm btn-primary" type="button" data-ss-act="save">Save squad</button></div></div>`;
    } else {
      const key = stepKey(step);
      const preprompt = state.preprompt[key] ?? defaultPreprompt(step, current.kind, choices || {});
      const context = sectionContext(text, step);
      const response = state.response[key];
      const busy = state.busy === key;
      const last = open.length === 1;
      card = `<div class="ss-card">
        <h4 class="ss-step-title">Writing: ${esc(step.heading)}${step.token && step.token !== placeholderName(step.heading) ? ` <code>[${esc(step.token)}]</code>` : ''}</h4>
        ${isOutputStep(step) ? `<div class="ss-format-card"><p class="small"><strong>Standard format</strong>: fills this section
          without the model.</p>${formatPickerHtml('card')}</div>
          <p class="small text-muted ss-or">Or write it with the model:</p>` : ''}
        <label class="small">Instructions for the model
          <textarea class="form-input" rows="4" data-ss-build="preprompt">${esc(preprompt)}</textarea></label>
        <div class="ss-row"><button class="btn btn-sm" type="button" data-ss-act="save-preprompt"
          title="Use these instructions for every ${esc(step.heading)} section from now on (shared with the Prompt Starter)">Save as my default</button></div>
        <label class="small">Extra instructions (optional)
          <input class="form-input" data-ss-build="addition" value="${esc(state.addition[key] || '')}" placeholder="e.g. keep it to five bullets"></label>
        <p class="small text-muted ss-context-note">Sent with the setup, the squad's other agents and
          ${context.earlier.length ? `the ${context.earlier.length} section${context.earlier.length === 1 ? '' : 's'} before it (${esc(context.earlier.map(item => item.heading).join(', '))})` : 'no earlier sections yet'},
          with the rule not to repeat them.</p>
        ${state.error ? `<p class="small text-danger" role="alert">${esc(state.error)}</p>` : ''}
        ${busy ? `<p class="small text-muted ss-busy">Writing ${esc(step.heading)}…</p>` : ''}
        ${response !== undefined && !busy ? `${repeatsHtml(state.repeats[key])}
          <label class="small">The model's text (edit before accepting it)
          <textarea class="form-input" rows="9" data-ss-build="response">${esc(response)}</textarea></label>` : ''}
        <div class="ss-row">
          ${response === undefined || busy
            ? `<button class="btn btn-sm btn-primary" type="button" data-ss-act="generate"${busy ? ' disabled' : ''}>Generate</button>`
            : `<button class="btn btn-sm btn-primary" type="button" data-ss-act="accept">${last ? 'Accept' : 'Accept &amp; next'}</button>
               <button class="btn btn-sm" type="button" data-ss-act="generate">Regenerate</button>`}
          <button class="btn btn-sm" type="button" data-ss-act="skip"${busy ? ' disabled' : ''}>Skip</button>
          <span class="ss-spacer"></span>
          ${state.auto
            ? '<button class="btn btn-sm btn-danger" type="button" data-ss-act="stop">Stop</button>'
            : `<button class="btn btn-sm" type="button" data-ss-act="fill-all"${open.length ? '' : ' disabled'}
                title="Write every remaining section without stopping, unless one repeats earlier text">Fill all remaining</button>`}
        </div></div>`;
    }
    panel.innerHTML = `
      <div class="ss-progress"><span class="small">${total ? `Step ${Math.min(done + 1, total)} of ${total}` : 'Nothing left to write'}</span>
        <progress max="${Math.max(total, 1)}" value="${done}"></progress></div>
      <ol class="ss-outline" data-ss="outline" aria-label="Sections">${outlineHtml(text, steps, step)}</ol>
      <div class="ss-row"><button class="btn btn-sm" type="button" data-ss-act="add-section">+ Section</button>
        <span class="small text-muted">Inject a section; it joins the steps where you place it.</span></div>
      ${card}`;
    highlightSection(step?.heading || '');
    remember();
  }

  function renderPanel() {
    if (micro) { renderMicroPanel(); return; }
    if (!agentOf()) { panel.innerHTML = '<p class="small text-muted">Choose an agent on the left.</p>'; return; }
    if (ui().tab === 'build') renderBuild();
    else { renderSetup(); highlightSection(''); }
  }

  function renderAll() {
    renderHead();
    renderRoster();
    renderPanel();
    showStatus();
  }

  /** After an edit: update what shows the prompt without rebuilding fields that are being typed in. */
  function refreshInPlace() {
    if (!dialog.open || !agentOf()) return;
    renderRoster();
    const text = currentText();
    panel.querySelectorAll('[data-ss-section]').forEach(area => {
      if (area !== document.activeElement) area.value = readSection(text, area.dataset.ssSection);
    });
    const outline = panel.querySelector('[data-ss="outline"]');
    if (outline) {
      const steps = buildSteps(text);
      outline.innerHTML = outlineHtml(text, steps, currentStep(steps));
    }
    refreshChecks();
    if (!saying) showStatus();
  }

  // --- AI ----------------------------------------------------------------------------------------
  function aiContext(extra = {}) {
    const d = draft();
    const current = design();
    const tools = hooks.getTools() || [];
    // The wording the model is given for each tool (Tools → prompt description), else its docstring.
    const describe = name => {
      const tool = tools.find(item => item.name === name);
      return tool?.prompt_description || tool?.description || '';
    };
    return {
      kind: current.kind,
      squad: { name: d.name, objective: d.objective },
      agent: { name: current.name, description: current.description, reportsTo: current.reportsTo,
        tools: current.tools.map(name => ({ name, description: describe(name) })) },
      agentsText: otherAgentsText(d, current.agentId),
      leadRole: current.kind === 'subagent' && d.lead ? readSection(d.lead.prompt, 'Role') : '',
      pipeline: current.kind === 'lead' ? pipelineText(d) : '',
      askStep: d.members.some(member => member.agent_id === 'questionnaire'),
      saveStep: d.members.some(member => member.agent_id === 'save-file'),
      buildStep: d.members.some(member => member.agent_id === 'build-references'),
      checkStep: d.members.some(member => member.agent_id === 'check-citations'),
      ...extra,
    };
  }

  /** The order the pipeline runs the steps in, by name, for the Lead's requests. */
  function pipelineText(d) {
    const { order, loose } = executionOrder(d);
    const label = id => {
      const member = d.members.find(item => item.agent_id === id);
      return NOVOUS_STEPS[id] ? `${NOVOUS_STEPS[id].name} (${id})` : (member?.name && member.name !== id ? `${member.name} (${id})` : id);
    };
    const line = ['START', ...order.map(label), 'FINISH'].join(' → ');
    return loose.length ? `${line}\nNot in the pipeline yet: ${loose.map(label).join(', ')}` : line;
  }

  function chosenModel() {
    if (!modelSelect.value) throw new Error('No model is available. Install one in Models first.');
    return modelSelect.value;
  }

  /** Setup's "Draft with AI": one section (Role, Responsibilities) or the description. */
  async function draftWithAi(target) {
    const forAgent = agentId;
    const state = ui();
    const [kind, name] = target.split(':');
    state.drafts[target] = { busy: true };
    renderDraftCard(target);
    const ticket = ++requestSeq;
    try {
      const model = chosenModel();
      await loadChoices();
      const text = currentText();
      let request;
      let step = null;
      if (kind === 'section') {
        const section = promptSections(text).find(item => item.heading === name);
        const token = section ? buildSteps(`## ${name}\n${section.body}`).find(item => item.token)?.token || null : null;
        step = { heading: name, token, name: token || placeholderName(name) };
        const existing = readSection(text, name);
        request = sectionPrompt(text, step, aiContext({
          preprompt: defaultPreprompt(step, design().kind, choices),
          addition: existing && !token ? `The section currently says this; write an improved version that keeps its intent:\n${existing}` : '',
        }));
      } else {
        request = descriptionPrompt(text, aiContext());
      }
      const data = await Api.generateStarterText(model, request);
      if (ticket !== requestSeq || forAgent !== agentId || disposed) return;
      // A description is one line the server accepts: no "quotes", backslashes or markup.
      const reply = kind === 'section' ? sectionResponse(data.text, name)
        : safeLabel(headingFormat(cleanResponse(data.text, 'Description').split('\n')[0]).replace(/^#+\s*/, '')).trim();
      let repeats = [];
      if (step) {
        const around = sectionContext(text, step);
        repeats = repeatedLines(reply, [...around.earlier, ...around.laterWritten]);
      }
      state.drafts[target] = { text: reply, repeats };
    } catch (error) {
      if (forAgent !== agentId) return;
      state.drafts[target] = { error: error.message };
    }
    renderDraftCard(target);
  }

  function renderDraftCard(target) {
    const slot = panel.querySelector(`[data-ss-card="${CSS.escape(target)}"]`);
    if (slot) slot.innerHTML = draftCard(target);
  }

  function useDraft(target) {
    const state = ui();
    const text = panel.querySelector(`[data-ss-draft-text="${CSS.escape(target)}"]`)?.value ?? state.drafts[target]?.text ?? '';
    const [kind, name] = target.split(':');
    delete state.drafts[target];
    if (kind === 'section') {
      setText(writeSection(currentText(), name, text.trim() || `[${placeholderName(name)}]`));
      const area = panel.querySelector(`[data-ss-section="${CSS.escape(name)}"]`);
      if (area) area.value = readSection(currentText(), name);
    } else {
      const description = safeLabel(text).trim();
      const input = panel.querySelector('[data-ss-field="description"]');
      if (input) input.value = description;
      change({ description }, { now: true });
    }
    renderDraftCard(target);
  }

  /** Build: write the current step with the model. */
  async function generate() {
    const forAgent = agentId;
    const state = ui();
    const steps = buildSteps(currentText());
    const step = currentStep(steps);
    if (!step) return;
    const key = stepKey(step);
    keepBuildInputs();
    state.error = '';
    state.busy = key;
    renderBuild();
    const ticket = ++requestSeq;
    try {
      const model = chosenModel();
      await loadChoices();
      const text = currentText();
      const preprompt = state.preprompt[key] ?? defaultPreprompt(step, design().kind, choices);
      const request = sectionPrompt(text, step, aiContext({ preprompt, addition: state.addition[key] || '' }));
      const data = await Api.generateStarterText(model, request);
      if (ticket !== requestSeq || forAgent !== agentId || disposed) return;
      const reply = sectionResponse(data.text, step.heading);
      if (!reply) throw new Error('The model returned an empty reply. Regenerate, or adjust the instructions.');
      const around = sectionContext(text, step);
      state.response[key] = reply;
      state.repeats[key] = repeatedLines(reply, [...around.earlier, ...around.laterWritten,
        ...(around.own ? [{ heading: `${step.heading} (kept text)`, body: around.own }] : [])]);
    } catch (error) {
      if (forAgent !== agentId) return;
      state.error = error.message;
      state.auto = false;
    } finally {
      if (ticket === requestSeq && forAgent === agentId) state.busy = '';
    }
    if (forAgent !== agentId || disposed) return;
    if (state.auto && state.response[key] !== undefined) {
      if (state.repeats[key]?.length) {
        state.auto = false;
        say(`Fill all remaining stopped at ${step.heading}: it repeats earlier text. Regenerate or edit it.`, 'warning', 10000);
      } else {
        accept();
        return;
      }
    }
    renderBuild();
  }

  /** Remember what is typed in the Build card, so re-rendering it keeps it. */
  function keepBuildInputs() {
    const state = ui();
    const key = state.current;
    if (!key) return;
    const read = name => panel.querySelector(`[data-ss-build="${name}"]`);
    if (read('preprompt')) state.preprompt[key] = read('preprompt').value;
    if (read('addition')) state.addition[key] = read('addition').value;
    if (read('response')) state.response[key] = read('response').value;
  }

  function accept() {
    keepBuildInputs();
    const state = ui();
    const step = currentStep(buildSteps(currentText()));
    if (!step) return;
    const key = stepKey(step);
    const text = String(state.response[key] || '').trim();
    if (!text) { say('There is no text to accept yet.', 'warning'); return; }
    try {
      setText(fillStep(currentText(), step, text));
    } catch (error) {
      say(error.message, 'danger');
      return;
    }
    flush();
    state.accepted.add(step.heading);
    delete state.response[key];
    delete state.repeats[key];
    state.current = '';
    const next = currentStep(buildSteps(currentText()));
    if (next) {
      state.current = stepKey(next);
      renderBuild();
      generate();
    } else {
      state.auto = false;
      renderBuild();
      say('Every section is written. Save the squad when you are ready.', 'success');
    }
  }

  function skip() {
    keepBuildInputs();
    const state = ui();
    const step = currentStep(buildSteps(currentText()));
    if (!step) return;
    state.skipped.add(stepKey(step));
    state.current = '';
    renderBuild();
    if (state.auto && currentStep(buildSteps(currentText()))) generate();
  }

  // --- Popovers: tools and + Section ---------------------------------------------------------------
  function closePopover() {
    popover.hidden = true;
    popover.replaceChildren();
  }

  function openToolPicker() {
    const current = design();
    const chosen = new Set(current.tools);
    const groups = groupTools((hooks.getTools() || []).filter(tool => tool.name !== 'call_subagent'));
    popover.innerHTML = `<div class="ss-pop-card" role="dialog" aria-label="Tools for ${esc(current.name)}">
      <h3>Tools for ${esc(current.name)}</h3>
      <input class="form-input" type="search" data-ss-tool-filter placeholder="Filter tools…" aria-label="Filter tools">
      <div class="ss-tool-groups">${groups.map(([label, items]) => `<fieldset><legend class="small">${esc(label)}</legend>
        ${items.map(tool => `<label class="ss-tool small" data-ss-tool-name="${esc(tool.name.toLowerCase())}" title="${esc(tool.description || '')}">
          <input type="checkbox" data-ss-tool="${esc(tool.name)}"${chosen.has(tool.name) ? ' checked' : ''}> ${esc(tool.name)}</label>`).join('')}
        </fieldset>`).join('') || '<p class="small text-muted">No tools are registered.</p>'}</div>
      <div class="ss-row"><button class="btn btn-sm" type="button" data-ss-act="new-tool">New tool…</button>
        <span class="ss-spacer"></span><button class="btn btn-sm btn-primary" type="button" data-ss-act="close-popover">Done</button></div></div>`;
    popover.hidden = false;
    popover.querySelector('[data-ss-tool-filter]').focus();
  }

  async function openSectionForm() {
    await loadChoices();
    const sections = promptSections(currentText());
    const step = currentStep(buildSteps(currentText()));
    const defaultAfter = step ? sections[Math.max(0, sections.findIndex(item => item.heading === step.heading) - 1)]?.heading
      : sections[sections.length - 1]?.heading;
    const saved = savedSections();
    popover.innerHTML = `<div class="ss-pop-card" role="dialog" aria-label="Add a section">
      <h3>Add a section</h3>
      <p class="small text-muted">It is added to the prompt with a placeholder and joins the Build steps where you place it.</p>
      ${saved.length ? `<div class="ss-saved"><span class="small">My sections:</span>${saved.map(item => `<span class="ss-chip">
        <button type="button" class="ss-chip-pick" data-ss-saved-section="${esc(item.value)}" title="${esc(item.preprompt || '')}">${esc(item.heading)}</button>
        <button type="button" data-ss-forget-section="${esc(item.value)}" aria-label="Forget ${esc(item.heading)}" title="Forget">×</button></span>`).join('')}</div>` : ''}
      <label class="small">Heading <input class="form-input" data-ss-sec="heading" maxlength="80" placeholder="e.g. Examples"></label>
      <label class="small">Place it after
        <select class="form-select" data-ss-sec="after">
          <option value="">The title (first section)</option>
          ${sections.map(item => `<option value="${esc(item.heading)}"${item.heading === defaultAfter ? ' selected' : ''}>${esc(item.heading)}</option>`).join('')}
        </select></label>
      <label class="small">Instructions for the model (optional)
        <textarea class="form-input" rows="3" data-ss-sec="preprompt" placeholder="What the model should write in this section"></textarea></label>
      <label class="small ss-check"><input type="checkbox" data-ss-sec="save"> Save to my sections</label>
      <p class="small text-danger" data-ss-sec="error" role="alert"></p>
      <div class="ss-row"><span class="ss-spacer"></span>
        <button class="btn btn-sm" type="button" data-ss-act="close-popover">Cancel</button>
        <button class="btn btn-sm btn-primary" type="button" data-ss-act="insert-section">Add section</button></div></div>`;
    popover.hidden = false;
    popover.querySelector('[data-ss-sec="heading"]').focus();
  }

  async function insertSectionFromForm() {
    const read = name => popover.querySelector(`[data-ss-sec="${name}"]`);
    const heading = read('heading').value.trim();
    const after = read('after').value;
    const preprompt = read('preprompt').value.trim();
    let next;
    try {
      next = insertSection(currentText(), heading, { after: after ? [after] : [] });
    } catch (error) {
      read('error').textContent = error.message;
      return;
    }
    const saveIt = read('save').checked;
    setText(next);
    flush();
    const step = buildSteps(next).find(item => item.heading === heading);
    const state = ui();
    if (step) {
      if (preprompt) state.preprompt[stepKey(step)] = preprompt;
      state.skipped.delete(stepKey(step));
      state.current = stepKey(step);
    }
    closePopover();
    state.tab = 'build';
    renderAll();
    if (saveIt) {
      try {
        await saveChoice(SECTIONS_CHOICE, JSON.stringify({ heading, preprompt }).slice(0, 2000));
        if (preprompt && step) await saveChoice(prepromptKey(step.name), preprompt);
        say(`Added "${heading}" and saved it to your sections.`, 'success');
      } catch (error) {
        say(`Added "${heading}", but it could not be saved to your sections: ${error.message}`, 'warning');
      }
    } else {
      say(`Added "${heading}". It is the next step to write.`, 'success');
    }
  }

  // --- Tools section: the prompt lists the chosen tools the way a save writes them ----------------
  /**
   * Keep the prompt's "## Available Tools" section in step with the agent's tools. The text comes from
   * the server's own renderer, so the save leaves it as it is. When opening an agent, an agent without
   * tools is left alone (the save would drop a ## Tools section; choosing tools here shows that).
   */
  async function syncToolsSection({ opening = false } = {}) {
    const forAgent = agentId;
    const tools = (design()?.tools || []).filter(name => name !== 'call_subagent');
    if (!forAgent || !currentText().trim() || (opening && !tools.length)) return;
    const key = tools.join(',');
    const ticket = ++toolsSeq;
    let section = toolsSections.get(key);
    if (section === undefined) {
      try {
        section = await Api.getToolsSection(tools);
      } catch (error) {
        if (forAgent === agentId && !disposed) say(`The tools section could not be loaded: ${error.message}`, 'warning');
        return;
      }
      toolsSections.set(key, section);
    }
    if (ticket !== toolsSeq || forAgent !== agentId || disposed) return;
    const text = currentText();
    if (toolsSectionText(text) === section.trim()) return;
    setText(applyToolsSection(text, section));
    flush();
    say(tools.length
      ? `## Available Tools lists ${tools.length} tool${tools.length === 1 ? '' : 's'}, as saving writes it (Ctrl+Z undoes it).`
      : 'No tools are chosen, so the prompt has no tools section (saving drops it too).', 'success');
  }

  // --- Output format: Text / Markdown / HTML, with an optional structure -------------------------
  const isOutputStep = step => Boolean(step) && step.heading.trim().toLowerCase() === OUTPUT_HEADING.toLowerCase();

  function chosenFormat() {
    return allFormats(choices || {}).find(format => format.id === prefs.outputFormat) || null;
  }

  function chosenOutputBody() {
    return outputFormatBody({ type: prefs.outputType, format: chosenFormat() });
  }

  /** The picker, in the Build card of the Output Format step or in the popover. */
  function formatPickerHtml(where) {
    const formats = allFormats(choices || {});
    const format = chosenFormat();
    const option = item => `<option value="${esc(item.id)}"${item.id === format?.id ? ' selected' : ''}>${esc(item.name)}</option>`;
    const builtin = formats.filter(item => item.builtin);
    const mine = formats.filter(item => !item.builtin);
    return `<div class="ss-format" data-ss-format="${where}">
      <div class="ss-row" role="radiogroup" aria-label="Output type"><span class="small">Output type</span>
        ${OUTPUT_TYPES.map(type => `<label class="ss-check small"><input type="radio" name="ss-out-type-${where}" value="${type.id}"
          data-ss-out="type"${type.id === prefs.outputType ? ' checked' : ''}> ${esc(type.label)}</label>`).join('')}</div>
      <label class="small">Structure
        <select class="form-select" data-ss-out="format">
          <option value="">None (the output type only)</option>
          ${builtin.length ? `<optgroup label="Built in">${builtin.map(option).join('')}</optgroup>` : ''}
          ${mine.length ? `<optgroup label="My formats">${mine.map(option).join('')}</optgroup>` : ''}
        </select></label>
      <label class="small">What goes into ## ${esc(OUTPUT_HEADING)}
        <textarea class="form-input ss-format-preview" rows="${where === 'card' ? 7 : 12}" readonly data-ss-out="preview">${esc(chosenOutputBody())}</textarea></label>
      <div class="ss-row">
        <button class="btn btn-sm btn-primary" type="button" data-ss-act="use-format" data-ss-where="${where}">Use this format</button>
        <button class="btn btn-sm" type="button" data-ss-act="new-format" title="Save a structure of your own to this list">Save as my format…</button>
        ${format && !format.builtin ? '<button class="btn btn-sm" type="button" data-ss-act="delete-format">Delete this format</button>' : ''}
        ${where === 'popover' ? '<span class="ss-spacer"></span><button class="btn btn-sm" type="button" data-ss-act="close-popover">Cancel</button>' : ''}
      </div></div>`;
  }

  async function openFormatPicker() {
    await loadChoices();
    popover.innerHTML = `<div class="ss-pop-card ss-pop-wide" role="dialog" aria-label="Output format">
      <h3>Output format</h3>
      <p class="small text-muted">Goes into ## ${esc(OUTPUT_HEADING)} (added after Instructions if the prompt has none).
        Novous’s line about returning the reply stays at the end.</p>
      ${formatPickerHtml('popover')}</div>`;
    popover.hidden = false;
  }

  /** A type or structure was picked: remember it and update that picker's preview in place. */
  function onFormatPick(target) {
    if (target.dataset.ssOut === 'type') prefs.outputType = target.value;
    else prefs.outputFormat = target.value;
    savePrefs();
    const root = target.closest('[data-ss-format]');
    if (target.dataset.ssOut === 'format') {
      root.outerHTML = formatPickerHtml(root.dataset.ssFormat);
    } else {
      root.querySelector('[data-ss-out="preview"]').value = chosenOutputBody();
    }
  }

  function useFormat(where) {
    const text = currentText();
    const existing = outputFormatText(text);
    if (existing && !existing.startsWith('### Output type')
        && !confirm(`Replace what ## ${OUTPUT_HEADING} says now? Ctrl+Z in the editor undoes it.`)) return;
    const step = currentStep(buildSteps(text));
    setText(applyOutputFormat(text, chosenOutputBody()));
    flush();
    const label = chosenFormat() ? `${OUTPUT_TYPES.find(type => type.id === prefs.outputType)?.label} · ${chosenFormat().name}`
      : OUTPUT_TYPES.find(type => type.id === prefs.outputType)?.label;
    const state = ui();
    if (where === 'card' && isOutputStep(step)) {
      state.accepted.add(step.heading);
      delete state.response[stepKey(step)];
      delete state.repeats[stepKey(step)];
      state.current = '';
    }
    closePopover();
    if (state.tab === 'build') renderBuild();
    else refreshInPlace();
    highlightSection(OUTPUT_HEADING);
    say(`## ${OUTPUT_HEADING} now uses ${label}.`, 'success');
  }

  function openFormatForm() {
    const base = chosenFormat();
    popover.innerHTML = `<div class="ss-pop-card ss-pop-wide" role="dialog" aria-label="Save as my format">
      <h3>Save as my format</h3>
      <p class="small text-muted">Kept with your Prompt Starter choices and listed under My formats. Write the structure in
        Markdown (# title, ## parts, - fields); it is rewritten to Text or HTML when you pick those.</p>
      <label class="small">Name <input class="form-input" data-ss-fmt="name" maxlength="60"
        value="${esc(base && !base.builtin ? base.name : '')}" placeholder="e.g. Research Report"></label>
      <label class="small">Instructions (how to fill it in)
        <textarea class="form-input" rows="6" data-ss-fmt="instructions" maxlength="1800">${esc(base?.instructions || '')}</textarea></label>
      <label class="small">Structure
        <textarea class="form-input ss-format-preview" rows="12" data-ss-fmt="template" maxlength="1800"
          placeholder="# REPORT&#10;&#10;## Summary&#10;- Main result:&#10;&#10;## Sources&#10;- Source:">${esc(base?.template || '')}</textarea></label>
      <p class="small text-danger" data-ss-fmt="error" role="alert"></p>
      <div class="ss-row"><span class="ss-spacer"></span>
        <button class="btn btn-sm" type="button" data-ss-act="output-format">Back</button>
        <button class="btn btn-sm btn-primary" type="button" data-ss-act="save-format">Save format</button></div></div>`;
    popover.hidden = false;
    popover.querySelector('[data-ss-fmt="name"]').focus();
  }

  async function saveFormatFromForm() {
    const read = name => popover.querySelector(`[data-ss-fmt="${name}"]`);
    let values;
    try {
      values = savedFormatValues({ name: read('name').value, instructions: read('instructions').value, template: read('template').value });
    } catch (error) {
      read('error').textContent = error.message;
      return;
    }
    const name = JSON.parse(values[0]).name;
    try {
      await loadChoices();
      // Saving under a name that exists replaces that format.
      const old = allFormats(choices).find(format => !format.builtin && format.name === name);
      for (const value of old?.values || []) choices = await Api.removeStarterChoice(SAVED_FORMATS_KEY, value);
      for (const value of values) choices = await Api.addStarterChoice(SAVED_FORMATS_KEY, value);
    } catch (error) {
      read('error').textContent = `Could not save it: ${error.message}`;
      return;
    }
    prefs.outputFormat = `saved:${name}`;
    savePrefs();
    await openFormatPicker();
    if (ui().tab === 'build') { keepBuildInputs(); renderBuild(); }
    say(`Saved "${name}" to your formats.`, 'success');
  }

  async function deleteFormat() {
    const format = chosenFormat();
    if (!format || format.builtin || !confirm(`Delete your format "${format.name}"?`)) return;
    try {
      for (const value of format.values) choices = await Api.removeStarterChoice(SAVED_FORMATS_KEY, value);
    } catch (error) { say(`Could not delete it: ${error.message}`, 'danger'); return; }
    prefs.outputFormat = '';
    savePrefs();
    if (!popover.hidden) await openFormatPicker();
    if (ui().tab === 'build') { keepBuildInputs(); renderBuild(); }
    say(`Deleted "${format.name}".`, 'success');
  }

  function tidyFormat() {
    const text = currentText();
    const next = tidyPrompt(text);
    if (next === text) { say('Nothing to tidy: no numbered lists, bold, italics or backticks in the written sections.'); return; }
    setText(next);
    flush();
    refreshInPlace();
    say('Tidied: numbered lists, bold, italics and backticks became ### sub-headings and plain text. Ctrl+Z in the editor undoes it.', 'success', 10000);
  }

  // --- Switching agents, opening and closing -----------------------------------------------------
  async function showAgent(id) {
    if (micro) {
      keepViewState();
      clearTimeout(microTimer);
      micro = null;
      agentId = '';
    }
    if (id !== agentId) {
      flush();
      keepBuildInputs();
      keepViewState();
      closePopover();
      agentId = id;
      remember();
    }
    const agent = agentOf();
    if (!agent) { renderAll(); return; }
    // A new agent with no prompt starts from the Lead or sub-agent template.
    if (!String(agent.prompt || '').trim()) {
      try {
        const template = await hooks.templatePrompt(id);
        if (template && id === agentId && !String(agentOf()?.prompt || '').trim()) hooks.onChange(id, { prompt: template });
      } catch (error) {
        say(`The template could not be loaded: ${error.message}`, 'warning');
      }
    }
    if (id !== agentId) return;
    showAgentText();
    renderAll();
    syncToolsSection({ opening: true });
  }

  function onClosed() {
    flush();
    keepBuildInputs();
    keepViewState();
    closePopover();
    clearTimeout(refreshTimer);
    hooks.onClose?.();
  }

  // --- Events --------------------------------------------------------------------------------------
  dialog.addEventListener('close', onClosed);
  dialog.addEventListener('cancel', event => {
    if (!popover.hidden) { event.preventDefault(); closePopover(); }
  });
  // The description is one line (the server refuses line breaks in it).
  dialog.addEventListener('keydown', event => {
    if (event.key === 'Enter' && event.target.dataset?.ssField === 'description') event.preventDefault();
  });

  // A press on a micro agent must not move the focus first: leaving a field re-renders the roster,
  // which would replace the button before the click lands.
  dialog.addEventListener('mousedown', event => {
    if (event.target.closest('[data-ss-micro]')) event.preventDefault();
  });

  dialog.addEventListener('click', async event => {
    const button = event.target.closest('button');
    if (!button || !dialog.contains(button)) return;
    const data = button.dataset;
    if (data.ssMicro) { await showMicro(data.ssMicro, data.ssMicroTarget); return; }
    if (data.ssAgent) { await showAgent(data.ssAgent); return; }
    if (data.ssTab) {
      keepBuildInputs();
      ui().tab = data.ssTab;
      remember();
      renderAll();
      return;
    }
    if (data.ssAct === 'micro-save') { saveMicro(); return; }
    if (data.ssAct === 'micro-test' && micro) {
      openMicroMaker(dialog, { microId: micro.id, squadId, onSaved: () => loadMicroDefs() });
      return;
    }
    if (data.ssDraft) { draftWithAi(data.ssDraft); return; }
    if (data.ssDraftUse) { useDraft(data.ssDraftUse); return; }
    if (data.ssDraftDiscard) { delete ui().drafts[data.ssDraftDiscard]; renderDraftCard(data.ssDraftDiscard); return; }
    if (data.ssRemoveTool) {
      change({ tools: design().tools.filter(tool => tool !== data.ssRemoveTool) }, { now: true });
      renderSetup();
      syncToolsSection();
      return;
    }
    if (data.ssStep) {
      keepBuildInputs();
      ui().current = data.ssStep;
      ui().skipped.delete(data.ssStep);
      renderBuild();
      return;
    }
    if (data.ssReveal) { highlightSection(data.ssReveal); return; }
    if (data.ssFix) {
      try { applyFix(JSON.parse(data.ssFix)); } catch (error) { say(`Could not apply it: ${error.message}`, 'danger'); }
      return;
    }
    if (data.ssFlag) { flagLines(data.ssFlag.split(',').map(Number)); return; }
    if (data.ssSavedSection) {
      try {
        const item = JSON.parse(data.ssSavedSection);
        popover.querySelector('[data-ss-sec="heading"]').value = item.heading || '';
        popover.querySelector('[data-ss-sec="preprompt"]').value = item.preprompt || '';
      } catch { /* unreadable saved section */ }
      return;
    }
    if (data.ssForgetSection) {
      try {
        choices = await Api.removeStarterChoice(SECTIONS_CHOICE, data.ssForgetSection);
        openSectionForm();
      } catch (error) { say(`Could not forget it: ${error.message}`, 'danger'); }
      return;
    }
    const act = data.ssAct;
    if (!act) return;
    if (act === 'close') dialog.close();
    if (act === 'maximize') {
      prefs.maximized = !prefs.maximized;
      savePrefs();
      applyLayout();
    }
    if (act === 'copy-design') {
      flush();
      try {
        await navigator.clipboard.writeText(squadDesignMarkdown(draft()));
        say('Copied the squad design as Markdown.', 'success');
      } catch (error) { say(`Could not copy: ${error.message}`, 'danger'); }
    }
    if (act === 'save') {
      flush();
      button.disabled = true;
      say('Saving…', '', 0);
      try {
        const result = await hooks.onSave();
        say(result?.message || 'Saved.', result?.ok ? 'success' : 'warning', 10000);
      } finally { button.disabled = false; }
    }
    if (act === 'load-template') {
      if (currentText().trim() && !confirm('Replace this prompt with the template?')) return;
      try {
        setText(await hooks.templatePrompt(agentId));
        flush();
        uiState.delete(agentId);
        renderAll();
        say('Template loaded.', 'success');
      } catch (error) { say(`The template could not be loaded: ${error.message}`, 'danger'); }
    }
    if (act === 'add-section') openSectionForm();
    if (act === 'insert-section') insertSectionFromForm();
    if (act === 'output-format') { keepBuildInputs(); openFormatPicker(); }
    if (act === 'use-format') { keepBuildInputs(); useFormat(data.ssWhere); }
    if (act === 'new-format') { keepBuildInputs(); openFormatForm(); }
    if (act === 'save-format') saveFormatFromForm();
    if (act === 'delete-format') deleteFormat();
    if (act === 'tidy') tidyFormat();
    if (act === 'close-popover') closePopover();
    if (act === 'wrap') { prefs.wrap = !prefs.wrap; savePrefs(); applyEditorPrefs(); }
    if (act === 'font-down' || act === 'font-up') {
      prefs.fontSize = Math.min(FONT_RANGE[1], Math.max(FONT_RANGE[0], prefs.fontSize + (act === 'font-up' ? 1 : -1)));
      savePrefs();
      applyEditorPrefs();
    }
    if (act === 'pick-tools') openToolPicker();
    if (act === 'new-tool') { flush(); closePopover(); hooks.onNewTool(agentId); }
    if (act === 'start-build') {
      const current = design();
      if (!current.name.trim() || !current.description.trim()) {
        say('Give the agent a name and a description first: the build uses them as its starting point.', 'warning');
        panel.querySelector(current.name.trim() ? '[data-ss-field="description"]' : '[data-ss-field="name"]')?.focus();
        return;
      }
      ui().tab = 'build';
      renderAll();
    }
    if (act === 'generate') generate();
    if (act === 'accept') accept();
    if (act === 'skip') skip();
    if (act === 'fill-all') {
      ui().auto = true;
      keepBuildInputs();
      const state = ui();
      if (state.response[state.current] !== undefined) accept();
      else generate();
    }
    if (act === 'stop') { ui().auto = false; renderBuild(); say('Stopped after this section.'); }
    if (act === 'unskip') { ui().skipped.clear(); renderBuild(); }
    if (act === 'save-preprompt') {
      keepBuildInputs();
      const step = currentStep(buildSteps(currentText()));
      if (!step) return;
      try {
        await saveChoice(prepromptKey(step.name), ui().preprompt[stepKey(step)] ?? defaultPreprompt(step, design().kind, choices || {}));
        say(`Saved as your default instructions for ${step.heading}.`, 'success');
      } catch (error) { say(`Could not save: ${error.message}`, 'danger'); }
    }
  });

  dialog.addEventListener('input', event => {
    const target = event.target;
    if (target.dataset.ssField === 'name' || target.dataset.ssField === 'description') {
      // The server refuses "quotes", backslashes and line breaks in these: swap them as they are typed.
      const edit = safeLabelEdit(target.value, target.selectionStart ?? target.value.length);
      if (edit) { target.value = edit.value; target.setSelectionRange(edit.caret, edit.caret); }
    }
    if (target.dataset.ssField === 'name') {
      // The title follows what the field showed a keystroke ago (the builder's copy lags behind).
      const previous = target.dataset.prev ?? agentOf()?.name ?? '';
      setText(renameTitle(currentText(), previous, target.value));
      if (target.value.trim()) target.dataset.prev = target.value.trim();
      change({ name: target.value });
    } else if (target.dataset.ssField === 'description') {
      change({ description: target.value });
    } else if (target.dataset.ssSection) {
      const heading = target.dataset.ssSection;
      setText(writeSection(currentText(), heading, target.value.trim() ? target.value : `[${placeholderName(heading)}]`));
    } else if (target.dataset.ssTooluse === 'toolReminder') {
      change({ toolReminder: target.value });
    } else if (target.dataset.ssSquad) {
      hooks.onSquadChange?.({ [target.dataset.ssSquad]: target.value });
    } else if (target.dataset.ssBuild) {
      keepBuildInputs();
    } else if (target.dataset.ssDraftText) {
      const state = ui().drafts[target.dataset.ssDraftText];
      if (state) state.text = target.value;
    } else if (target.matches('[data-ss-tool-filter]')) {
      const term = target.value.trim().toLowerCase();
      popover.querySelectorAll('[data-ss-tool-name]').forEach(label => { label.hidden = Boolean(term) && !label.dataset.ssToolName.includes(term); });
    }
  });

  dialog.addEventListener('change', event => {
    const target = event.target;
    if (target === modelSelect) { prefs.model = modelSelect.value; savePrefs(); return; }
    if (target.dataset.ssOut === 'type' || target.dataset.ssOut === 'format') { onFormatPick(target); return; }
    if (target.matches('[data-ss-id]')) { renameFromSetup(target); return; }
    if (target.dataset.ssTooluse === 'remindEveryTurn' || target.dataset.ssTooluse === 'requireToolCall') {
      change({ [target.dataset.ssTooluse]: target.checked }, { now: true });
      const text = panel.querySelector('[data-ss-tooluse="toolReminder"]');
      if (text && target.dataset.ssTooluse === 'remindEveryTurn') text.disabled = !target.checked;
      return;
    }
    if (target.dataset.ssTooluse === 'toolReminder') { flush(); return; }
    if (target.dataset.ssTool) {
      const tools = new Set(design().tools);
      if (target.checked) tools.add(target.dataset.ssTool);
      else tools.delete(target.dataset.ssTool);
      change({ tools: [...tools] }, { now: true });
      if (ui().tab === 'setup') renderSetup();
      renderRoster();
      syncToolsSection();
    }
    if (target.dataset.ssSquad === 'objective' && target.value.trim() && currentText().includes('[SQUAD OBJECTIVE]')) {
      setText(currentText().split('[SQUAD OBJECTIVE]').join(target.value.trim()));
      flush();
      target.closest('.ss-field')?.querySelector('p')?.remove();
    }
    // Leaving the name field: pass it on and show it, without rebuilding the panel the user is moving into.
    if (target.dataset.ssField === 'name') {
      flush();
      renderHead();
      renderRoster();
    }
  });

  // --- Layout: maximize and the divider between Design and Prompt ---------------------------------
  function applyLayout() {
    dialog.classList.toggle('ss-maximized', prefs.maximized);
    const button = dialog.querySelector('[data-ss-act="maximize"]');
    button.innerHTML = prefs.maximized ? ICONS.restore : ICONS.maximize;
    button.title = prefs.maximized ? 'Restore' : 'Maximize';
    if (prefs.split) body.style.setProperty('--ss-design', `${prefs.split}px`);
    else body.style.removeProperty('--ss-design');
  }

  const divider = $('divider');
  divider.addEventListener('pointerdown', event => {
    if (event.button !== 0) return;
    event.preventDefault();
    divider.setPointerCapture(event.pointerId);
    divider.classList.add('is-dragging');
    const designPanel = dialog.querySelector('.ss-design');
    const move = moveEvent => {
      const left = designPanel.getBoundingClientRect().left;
      const max = body.getBoundingClientRect().right - left - 340;
      prefs.split = Math.round(Math.max(280, Math.min(max, moveEvent.clientX - left)));
      body.style.setProperty('--ss-design', `${prefs.split}px`);
    };
    const end = () => {
      divider.removeEventListener('pointermove', move);
      divider.classList.remove('is-dragging');
      savePrefs();
    };
    divider.addEventListener('pointermove', move);
    divider.addEventListener('pointerup', end, { once: true });
    divider.addEventListener('pointercancel', end, { once: true });
  });
  divider.addEventListener('dblclick', () => { prefs.split = 0; savePrefs(); applyLayout(); });
  divider.addEventListener('keydown', event => {
    if (!['ArrowLeft', 'ArrowRight'].includes(event.key)) return;
    event.preventDefault();
    const width = dialog.querySelector('.ss-design').getBoundingClientRect().width;
    prefs.split = Math.round(Math.max(280, width + (event.key === 'ArrowRight' ? 32 : -32)));
    savePrefs();
    applyLayout();
  });

  applyLayout();

  return {
    /** Open the starter on an agent (or switch to it). */
    async open(id) {
      const d = draft();
      if (!d || disposed) return;
      if (d.id !== squadId) {
        flush();
        keepViewState();
        // Another squad: its agents' editor models go; this squad's are made as they are shown.
        editor?.setModel(null);
        for (const [key, entry] of models) if (!key.startsWith(`${d.id}/`)) { entry.model.dispose(); models.delete(key); }
        uiState.clear();
        squadId = d.id;
        agentId = '';
      }
      renderModels();
      loadMicroDefs();
      if (!dialog.open) dialog.showModal();
      await ensureEditor();
      if (disposed) return;
      await showAgent(id || rosterOrder(d)[0]?.agentId || '');
    },
    close() { if (dialog.open) dialog.close(); },
    isOpen: () => dialog.open,
    agentId: () => agentId,
    /** The builder changed the squad (a save, a new tool): show its current state. */
    refresh() {
      if (!dialog.open) return;
      if (micro) { loadMicroDefs(); renderRoster(); return; }
      flush();
      if (!agentOf()) { agentId = rosterOrder(draft())[0]?.agentId || ''; }
      showAgentText();
      renderAll();
      syncToolsSection({ opening: true });  // a tool made with New tool… joins the section
    },
    flush,
    /** An agent's id changed in the builder: keep its editor model and remembered state. */
    renameAgent(oldId, newId) {
      const entry = models.get(`${squadId}/${oldId}`);
      if (entry) { models.delete(`${squadId}/${oldId}`); models.set(`${squadId}/${newId}`, entry); }
      if (uiState.has(oldId)) { uiState.set(newId, uiState.get(oldId)); uiState.delete(oldId); }
      if (agentId === oldId) agentId = newId;
      if (micro?.target === oldId) micro.target = newId;
    },
    dispose() {
      if (disposed) return;
      if (dialog.open) dialog.close();
      disposed = true;
      clearTimeout(syncTimer);
      clearTimeout(refreshTimer);
      clearTimeout(sayTimer);
      editor?.dispose();
      for (const entry of models.values()) entry.model.dispose();
      models.clear();
      dialog.remove();
    },
  };
}
