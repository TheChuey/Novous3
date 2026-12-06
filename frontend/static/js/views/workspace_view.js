/**
 * Squad folders: the squad builder (orchestration/LEAD_ORCHESTRATION.md, section 13).
 *
 * Left: squad folders (library/squads/<id>/). Centre: the pipeline canvas, with the Lead pinned on top
 * and START -> sub-agents -> FINISH drawn and edited here. Right: an inspector for the squad, the
 * selected agent or the selected edge. Nothing is written until Save squad, which saves the Lead,
 * every sub-agent (with its tools and prompt) and the pipeline in one call.
 */
import { Api } from '../api.js';
import { esc, refreshSquads } from '../shell.js';
import { groupTools } from '../tool_categories.js';
import { createPromptStarter } from '../prompt_starter.js';
import { createSquadStarter, lastSquadStarterAgent } from '../squad_starter/squad_starter.js';
import {
  ASK_MICRO_TOOL, applyMicroSection, applyToolsSection, microSectionOf, microSectionText, toolsSectionText,
} from '../squad_starter/squad_starter_model.js';
import { squadReadiness, toolsAfterFix } from '../squads/readiness_model.js';
import { openSquadScratchpad } from '../squad_scratchpad.js';
import { createAgentScratchpad } from '../agent_scratchpad.js';
import { buildTestPanel } from '../test_panel.js';
import { openMicroToolTest } from '../micro/micro_test.js';
import { openMicroMaker } from '../micro/micro_maker.js';
import { microColor } from '../micro/micro_colors.js';
import {
  CANVAS, DEFAULT_MODEL_LABEL, FINISH, LIMIT_RANGES, NODE_RANGES, START, addEdge, addLead, addMember, allIds,
  NOVOUS_STEPS, addNovousStep, attachMicro, attachPair, autoLayout, detachMicro, microProblem, microRows, checkDraft, connectProblem, curveControl, draftFromDetail, draftFromStored,
  edgeShape, executionOrder, fillTemplate, idLockReason, idTaken, insertIntoEdge, isConnected, layoutOrder, nearestEdge,
  pipelineDepths, placeInOrder,
  refreshSquadAgents, removeAgent, removeEdge, renameAgent, safeLabel, safeLabelEdit, savePayload, squadAgentsText,
  storedDraftData, takeOut, toggleSkill, unknownSkills,
} from '../squads/pipeline_model.js';

const NODE = { w: 150, h: 50 };
const TERMINAL = { w: 92, h: 36 };
const LEAD = { w: 176, h: 52 };
const ID_PATTERN = /^[a-z0-9][a-z0-9_-]{0,63}$/;
const STARTER_ON_CLICK_KEY = 'novous.squadBuilder.starterOnClick';
const PANEL_SIZES_KEY = 'novous.squadBuilder.panels';
// Panel widths in px: the squad list (left) and the inspector (right); the canvas takes the rest.
const PANEL_LIMITS = { left: [160, 0.4], right: [240, 0.6] };
const CANVAS_MIN = 360;
const SPLITTER = 12;

let mounted = null;

function readStarterOnClick() {
  try { return localStorage.getItem(STARTER_ON_CLICK_KEY) !== '0'; } catch { return true; }
}

/** Called by the shell before it leaves this page: false keeps the user here. */
export function leaveSquadFolders() {
  if (!mounted) return true;
  if (mounted.atRisk() && !confirm('Your latest changes could not be kept as a draft. Leave anyway?')) return false;
  mounted.dispose();  // keeps unsaved work as the squad's draft and closes a Prompt Starter window
  mounted = null;
  return true;
}

function clip(text, max) {
  const value = String(text ?? '');
  return value.length > max ? `${value.slice(0, max - 1)}…` : value;
}

function stripFrontmatter(text) {
  const lines = String(text || '').split('\n');
  if (lines[0]?.trim() !== '---') return String(text || '');
  const end = lines.findIndex((line, index) => index > 0 && line.trim() === '---');
  return end < 0 ? String(text || '') : lines.slice(end + 1).join('\n').replace(/^\n+/, '');
}

export function renderWorkspaceView(container, payload = null) {
  mounted?.dispose();
  const state = {
    folders: [], selectedId: null, detail: null, draft: null, dirty: false, selection: null,
    connectMode: false, connectFrom: null, drag: null, link: null, orderDrag: null, suppressClick: false,
    tools: [], models: [], defaultModel: DEFAULT_MODEL_LABEL, defaults: null, busy: false,
    knowledgeBases: [],  // the RAG branches (GET /api/rag/bases), for the squad's Knowledge branch
    starterOnClick: readStarterOnClick(),
    restored: null,  // { savedAt, stale } when unsaved work was restored from the squad's draft
    microDefs: {},     // micro agent definitions this squad can attach: { id: detail }
    pendingPair: '',   // the first micro agent of a Lead pair being chosen
    skillCatalog: [],  // the kind folders of library/skills-for-agents (GET /api/skills-for-agents)
    runPaths: null,    // the folders the open squad's last run used: { output, assets, assets_exists, files } or null
  };
  let starter = null;
  // The Squad Prompt Starter (squad_starter/): the pop-up that designs the Lead and its sub-agents.
  let squadStarter = null;
  // The agent the Prompt Starter is editing: { squadId, agentId, name, last } (last: the fields as the
  // builder and the starter last agreed on them, so only what changed in the starter is applied).
  let starterSession = null;
  let metaTimer = null;
  // Unsaved work is kept on the server as a draft, a moment after each change.
  let draftTimer = null;
  let draftInFlight = null;
  let draftSaveFailed = false;
  let disposed = false;

  container.innerHTML = `
    <div class="sq-page sf-page">
      <header class="sq-page-head">
        <div>
          <h2>Squad folders</h2>
          <p class="text-muted">Build a Lead squad: draw its pipeline, give each agent a role, tools and a prompt, then save everything at once.</p>
        </div>
      </header>
      <div class="sf-builder">
        <aside class="card sf-folders" aria-label="Squad folders">
          <div class="sf-folders-head"><strong>Squads</strong>
            <button class="btn btn-sm btn-primary" type="button" data-act="show-new">+ New squad</button></div>
          <form class="sf-new hidden" data-role="new-form">
            <label class="small">Name <input class="form-input" name="name" maxlength="64" placeholder="e.g. Research" required></label>
            <label class="small">Description <input class="form-input" name="description" maxlength="500"></label>
            <p class="small text-danger" data-role="new-error" role="alert"></p>
            <div class="toolbar-row"><button class="btn btn-sm btn-primary" type="submit">Create</button>
              <button class="btn btn-sm" type="button" data-act="cancel-new">Cancel</button></div>
          </form>
          <ul class="sf-folder-list" data-role="folders"><li class="text-muted small">Loading…</li></ul>
          <div class="sf-scratchpad test-grid" data-role="scratchpad"></div>
        </aside>
        <div class="sf-splitter" data-split="left" role="separator" aria-orientation="vertical" tabindex="0"
             aria-label="Resize the squad list" title="Drag to resize · arrow keys · double-click to reset"></div>
        <section class="card sf-stage">
          <div class="sf-toolbar">
            <strong class="sf-title" data-role="title">Select a squad</strong>
            <span class="small text-muted" data-role="draft-note" aria-live="polite"></span>
            <span class="sf-spacer"></span>
            <button class="btn btn-sm" type="button" data-act="add-member" title="Add a sub-agent to the squad">+ Sub-agent</button>
            <select class="form-select sf-novous-step" data-role="novous-step" aria-label="Add a Novous step"
                    title="Steps Novous runs itself, without a model: ask the user questions in a pop-up, search the knowledge base, check a result’s citations, or save the previous result to a file">
              <option value="">+ Novous step…</option>
              ${Object.entries(NOVOUS_STEPS).map(([id, step]) => `<option value="${id}">${esc(step.name)}</option>`).join('')}
            </select>
            <select class="form-select sf-novous-step" data-role="micro-agent" aria-label="Attach a micro agent"
                    title="Micro agents: small helpers with one job (fact check, tool-call test, code review, edit). Select a sub-agent to attach one (they run in parallel on its turn), or the Lead to give it a pair.">
              <option value="">+ Micro agent…</option>
            </select>
            <button class="btn btn-sm" type="button" data-act="connect" aria-pressed="false"
                    title="Click a step, then the step that may follow it (or drag from a step's ● handle)">Connect</button>
            <button class="btn btn-sm" type="button" data-act="delete-selected" title="Delete the selected agent or edge">Delete</button>
            <button class="btn btn-sm" type="button" data-act="layout" title="Rearrange the nodes">Tidy layout</button>
            <button class="btn btn-sm" type="button" data-act="squad-starter"
                    title="Design the Lead and its sub-agents in the Squad Prompt Starter (opens where you left off)">Squad Starter</button>
            <label class="sf-toggle small" title="Clicking the Lead or a sub-agent opens it in the Squad Prompt Starter">
              <input type="checkbox" data-role="starter-on-click"> Squad Starter on click</label>
            <button class="btn btn-sm btn-primary" type="button" data-act="save">Save squad</button>
            <button class="btn btn-sm" type="button" data-act="test-run" title="Run the saved squad and watch its context live">Test run</button>
            <button class="btn btn-sm" type="button" data-act="micro-test"
                    title="Try a micro agent: it runs one tool and Python checks the call and the answer against the real result">Test micro agent</button>
          </div>
          <div data-role="banner"></div>
          <svg class="sf-canvas" data-role="canvas" viewBox="0 0 ${CANVAS.width} ${CANVAS.height}" tabindex="0"
               role="group" aria-label="Pipeline canvas"></svg>
          <div class="sf-order" data-role="order"></div>
          <div class="sf-checks" data-role="checks" aria-live="polite"></div>
          <p class="small sf-status" data-role="status" role="status" aria-live="polite"></p>
        </section>
        <div class="sf-splitter" data-split="right" role="separator" aria-orientation="vertical" tabindex="0"
             aria-label="Resize the inspector" title="Drag to resize · arrow keys · double-click to reset"></div>
        <aside class="card sf-inspector" data-role="inspector" aria-label="Inspector"></aside>
      </div>
    </div>`;

  const $ = role => container.querySelector(`[data-role="${role}"]`);
  const folderList = $('folders');
  const svg = $('canvas');
  const inspector = $('inspector');
  const statusLine = $('status');
  const newForm = $('new-form');
  const orderBox = $('order');
  const starterToggle = $('starter-on-click');
  starterToggle.checked = state.starterOnClick;
  starterToggle.addEventListener('change', () => {
    state.starterOnClick = starterToggle.checked;
    try { localStorage.setItem(STARTER_ON_CLICK_KEY, state.starterOnClick ? '1' : '0'); } catch { /* storage unavailable */ }
    say(state.starterOnClick ? 'Clicking an agent opens it in the Squad Prompt Starter.' : 'Clicking an agent only selects it.');
  });
  // "+ Novous step": a step Novous runs itself (Ask the user, Knowledge search), added unconnected.
  $('novous-step').addEventListener('change', event => {
    const id = event.target.value;
    event.target.value = '';
    if (id && state.draft && editable()) addNovousStepNow(id);
  });
  // "+ Micro agent": attach to the selected sub-agent, or (two picks) give the Lead a pair.
  $('micro-agent').addEventListener('change', event => {
    const id = event.target.value;
    event.target.value = '';
    if (!id || !state.draft || !editable()) return;
    if (id === '__new__') { openMakerFor(''); return; }
    attachMicroNow(id);
  });

  /** The output folder and assets path the open squad's last run used (the run windows offer them again). */
  async function loadRunPaths() {
    const squadId = state.draft?.id;
    state.runPaths = null;
    if (!squadId) return;
    try {
      const paths = await Api.getSkillPaths(squadId);
      if (state.draft?.id !== squadId) return;
      state.runPaths = paths;
    } catch {
      state.runPaths = null;  // not registered yet
    }
    if (!state.selection) renderInspector();
  }

  /** The kind folders a sub-agent may take skills from (squad/ and subagents/); agents/ is for Markdown agents. */
  const SUBAGENT_SKILL_KINDS = ['squad', 'subagents'];
  function subagentSkillKinds() {
    return state.skillCatalog.filter(kind => SUBAGENT_SKILL_KINDS.includes(kind.id));
  }
  function allSkills(kinds = state.skillCatalog) {
    return kinds.flatMap(kind => kind.categories.flatMap(category => category.skills));
  }

  async function loadMicroDefs() {
    try {
      const data = await Api.listMicroAgents(state.draft?.id || '');
      state.microDefs = Object.fromEntries((data.micro_agents || []).map(detail => [detail.id, detail]));
    } catch {
      state.microDefs = {};
    }
    renderMicroSelect();
    renderCanvas();
    syncMicroWiring();
  }

  function renderMicroSelect() {
    const select = $('micro-agent');
    const defs = Object.values(state.microDefs).sort((a, b) => a.name.localeCompare(b.name));
    select.innerHTML = `<option value="">${state.pendingPair ? `Pair ${esc(microName(state.pendingPair))} with…` : '+ Micro agent…'}</option>`
      + defs.map(d => `<option value="${esc(d.id)}" title="${esc(d.focus)}">${esc(d.name)} (${esc(d.role)})</option>`).join('')
      + '<option value="__new__">New micro agent…</option>';
  }

  function microName(id) {
    return state.microDefs[id]?.name || id;
  }



  function attachMicroNow(id, target = '') {
    const draft = state.draft;
    const selected = target || (state.selection?.type === 'node' ? state.selection.id : '');
    if (!selected) {
      say('Select the sub-agent first (click it on the canvas), then pick the micro agent — or use the Micro agents section in its inspector.', 'warning');
      return;
    }
    if (selected && selected === draft.lead?.agent_id) {
      if (!state.pendingPair) {
        state.pendingPair = id;
        renderMicroSelect();
        say(`Pair for the Lead: now pick the second micro agent to run in parallel with ${microName(id)}.`);
        return;
      }
      try {
        attachPair(draft, state.pendingPair, id);
        say(`The Lead got the pair ${microName(state.pendingPair)} + ${microName(id)}: both run in parallel and the Lead receives both.`);
        markDirty();
      } catch (error) {
        say(error.message, 'warning');
      }
      state.pendingPair = '';
      renderMicroSelect();
      renderCanvas();
      return;
    }
    const problem = microProblem(draft, selected, id);
    if (problem) { say(problem, 'warning'); return; }
    attachMicro(draft, selected, id);
    say(`Attached ${microName(id)} to ${nameOf(selected)}: it runs in parallel with its other micro agents on each of its turns.`
      + ` Its prompt got a "## Micro Agents" section and the ${ASK_MICRO_TOOL} tool.`);
    markDirty();
    syncMicroWiring();
    renderCanvas();
    renderInspector();
  }

  /**
   * Keep each sub-agent wired to its micro agents: its prompt's "## Micro Agents" section (who checks
   * it, how to pass, how to ask first) and the ask_micro_agent tool, both present exactly when it has
   * micro agents. Runs after every attach or detach and when the definitions load.
   */
  function syncMicroWiring() {
    const draft = state.draft;
    if (!draft || !editable()) return;
    let changed = false;
    for (const member of draft.members) {
      if (member.programmatic) continue;
      const entries = (draft.micro?.[member.agent_id] || []).filter(entry => typeof entry === 'string');
      const wantTool = entries.length > 0;
      const hasTool = member.tools.includes(ASK_MICRO_TOOL);
      let toolsChanged = false;
      if (wantTool !== hasTool) {
        member.tools = wantTool ? [...member.tools, ASK_MICRO_TOOL] : member.tools.filter(tool => tool !== ASK_MICRO_TOOL);
        toolsChanged = true;
      }
      const section = microSectionText(entries, state.microDefs);
      let promptChanged = false;
      if (String(member.prompt || '').trim() && microSectionOf(member.prompt) !== section.trim()) {
        member.prompt = applyMicroSection(member.prompt, section);
        promptChanged = true;
      }
      if (toolsChanged) syncToolsSection(member);
      if (toolsChanged || promptChanged) {
        changed = true;
        const showing = state.selection?.type === 'node' && state.selection.id === member.agent_id;
        const area = showing ? inspector.querySelector('[data-agent-field="prompt"]') : null;
        if (area) area.value = member.prompt;
      }
    }
    if (changed) {
      markDirty();
      if (squadStarter?.isOpen?.()) squadStarter.refresh();
    }
  }

  function openMakerFor(microId) {
    openMicroMaker(container, {
      microId, squadId: state.draft?.id || '',
      onSaved: async saved => {
        await loadMicroDefs();
        if (!microId && state.selection?.type === 'node' && editable()) attachMicroNow(saved.id);
      },
    });
  }

  $('checks').addEventListener('click', event => {
    const button = event.target.closest('[data-fix]');
    if (!button) return;
    try { applyReadinessFix(JSON.parse(button.dataset.fix)); } catch { /* an unreadable fix */ }
  });

  function say(message, kind = '') {
    statusLine.textContent = message;
    statusLine.className = `small sf-status${kind ? ` text-${kind}` : ''}`;
  }

  // The Chat Console's Scratchpad controls (View / Save / Clear), on the same Agent Scratchpad, plus
  // the squad scratchpad's Entries and Context window views, on the open squad's newest run.
  const scratchpad = createAgentScratchpad({ host: container, notify: say });
  const openRunScratchpad = view => openSquadScratchpad('', { view, squadId: state.draft?.id || '' })
    .catch(error => say(`The squad scratchpad could not be opened: ${error.message}`, 'danger'));
  buildTestPanel($('scratchpad'), {
    viewScratchpad: scratchpad.open,
    saveScratchpad: scratchpad.save,
    clearScratchpad: scratchpad.clear,
    squadEntries: () => openRunScratchpad('entries'),
    squadContext: () => openRunScratchpad('context'),
  }, { groups: ['Scratchpad'] });

  // --- Resizable panels: drag the bars between the squad list, the canvas and the inspector ---------
  const builder = container.querySelector('.sf-builder');
  const panels = { left: container.querySelector('.sf-folders'), right: inspector };
  const splitters = { left: container.querySelector('[data-split="left"]'), right: container.querySelector('[data-split="right"]') };

  /** Set one panel's width (px), kept between its limits and leaving the canvas at least CANVAS_MIN. */
  function setPanel(side, width) {
    const total = builder.clientWidth;
    const other = side === 'left' ? 'right' : 'left';
    const [low, share] = PANEL_LIMITS[side];
    const room = total - 2 * SPLITTER - CANVAS_MIN - panels[other].getBoundingClientRect().width;
    const high = Math.max(low, Math.min(total * share, room));
    const value = Math.round(Math.max(low, Math.min(high, width)));
    builder.style.setProperty(`--sf-${side}`, `${value}px`);
    splitters[side].setAttribute('aria-valuenow', String(value));
    splitters[side].setAttribute('aria-valuemin', String(low));
    splitters[side].setAttribute('aria-valuemax', String(Math.round(high)));
    return value;
  }

  function savePanelSizes() {
    const sizes = {};
    for (const side of ['left', 'right']) {
      const value = builder.style.getPropertyValue(`--sf-${side}`);
      if (value) sizes[side] = parseInt(value, 10);
    }
    try { localStorage.setItem(PANEL_SIZES_KEY, JSON.stringify(sizes)); } catch { /* storage unavailable */ }
  }

  function resetPanel(side) {
    builder.style.removeProperty(`--sf-${side}`);
    splitters[side].removeAttribute('aria-valuenow');
    savePanelSizes();
  }

  try {
    const stored = JSON.parse(localStorage.getItem(PANEL_SIZES_KEY) || '{}');
    for (const side of ['left', 'right']) {
      if (Number.isFinite(stored[side])) builder.style.setProperty(`--sf-${side}`, `${stored[side]}px`);
    }
  } catch { /* unreadable: keep the default widths */ }

  for (const [side, handle] of Object.entries(splitters)) {
    handle.addEventListener('pointerdown', event => {
      if (event.button !== 0) return;
      event.preventDefault();
      handle.setPointerCapture(event.pointerId);
      handle.classList.add('is-dragging');
      document.body.classList.add('sf-resizing');
      const move = moveEvent => {
        const box = builder.getBoundingClientRect();
        setPanel(side, side === 'left'
          ? moveEvent.clientX - box.left - SPLITTER / 2
          : box.right - moveEvent.clientX - SPLITTER / 2);
      };
      const end = () => {
        handle.removeEventListener('pointermove', move);
        handle.classList.remove('is-dragging');
        document.body.classList.remove('sf-resizing');
        savePanelSizes();
      };
      handle.addEventListener('pointermove', move);
      handle.addEventListener('pointerup', end, { once: true });
      handle.addEventListener('pointercancel', end, { once: true });
    });
    handle.addEventListener('dblclick', () => resetPanel(side));
    handle.addEventListener('keydown', event => {
      if (!['ArrowLeft', 'ArrowRight', 'Home', 'End'].includes(event.key)) return;
      event.preventDefault();
      const current = panels[side].getBoundingClientRect().width;
      // Arrow keys move the bar: the left panel grows to the right, the inspector to the left.
      const step = event.shiftKey ? 64 : 24;
      const grow = side === 'left' ? event.key === 'ArrowRight' : event.key === 'ArrowLeft';
      if (event.key === 'Home' || event.key === 'End') {
        setPanel(side, (event.key === 'End') === (side === 'left') ? Infinity : 0);
      } else {
        setPanel(side, current + (grow ? step : -step));
      }
      savePanelSizes();
    });
  }

  function editable() {
    const draft = state.draft;
    return Boolean(draft) && !draft.readOnly && !draft.convertible && !state.busy;
  }

  function markDirty() {
    state.dirty = true;
    renderToolbar();
    renderOrder();
    renderChecks();
    scheduleDraftSave();
  }

  // --- Draft autosave: unsaved work survives leaving the page, even while the squad cannot be saved ---
  function scheduleDraftSave() {
    if (!state.draft || state.draft.readOnly) return;
    clearTimeout(draftTimer);
    draftTimer = setTimeout(() => { saveDraftNow(); }, 1500);
  }

  function saveDraftNow({ keepalive = false } = {}) {
    clearTimeout(draftTimer);
    draftTimer = null;
    const draft = state.draft;
    if (!draft || draft.readOnly || !state.dirty) return Promise.resolve(true);
    const data = storedDraftData(draft);  // taken now, before anything else changes it
    const request = Api.saveSquadDraft(draft.id, data, state.detail?.version || '', { keepalive })
      .then(kept => {
        draftSaveFailed = false;
        if (!disposed && state.draft === draft && state.dirty) {
          $('draft-note').textContent = `Unsaved · draft kept ${new Date(kept.saved_at).toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' })}`;
        }
        return true;
      })
      .catch(error => {
        draftSaveFailed = true;
        if (!disposed) say(`Your unsaved changes could not be kept as a draft: ${error.message}`, 'warning');
        return false;
      })
      .finally(() => { if (draftInFlight === request) draftInFlight = null; });
    draftInFlight = request;
    return request;
  }

  /** Before switching squads or saving: finish keeping the draft (the Prompt Starter's last edits too). */
  async function settleDraft() {
    if (starterShowing()) starter.flush();
    squadStarter?.flush();
    if (draftTimer) await saveDraftNow();
    else if (draftInFlight) await draftInFlight;
    return !draftSaveFailed || !state.dirty;
  }

  function nameOf(id) {
    if (id === START || id === FINISH) return id;
    return agentById(id)?.agent.name || id;
  }

  /** Members changed: keep the Lead's agent list current (its textarea too, if open). */
  function syncAgentList() {
    const lead = state.draft.lead;
    if (!lead) return;
    lead.prompt = refreshSquadAgents(lead.prompt, state.draft);
    const area = inspector.querySelector('[data-agent-field="prompt"][data-agent="lead"]');
    if (area) area.value = lead.prompt;
  }

  function onBeforeUnload(event) {
    // Reloading or closing the browser: keep the latest work as a draft. The browser asks first only
    // while that is still on its way or failed.
    if (starterShowing()) starter.flush();
    squadStarter?.flush();
    const pending = Boolean(draftTimer || draftInFlight);
    if (draftTimer) saveDraftNow({ keepalive: true });
    if (state.dirty && (pending || draftSaveFailed)) { event.preventDefault(); event.returnValue = ''; }
  }
  window.addEventListener('beforeunload', onBeforeUnload);
  // The page is going away (reload or close): its Prompt Starter window would be left dead, so close it.
  function onPageHide() { starter?.dispose(); }
  window.addEventListener('pagehide', onPageHide);

  // --- Folders ------------------------------------------------------------------------------
  async function loadFolders() {
    state.folders = await refreshSquads();
    renderFolders();
  }

  function renderFolders() {
    folderList.innerHTML = state.folders.map(folder => {
      const pattern = folder.pattern === 'lead' ? 'Lead' : folder.pattern ? 'Ordered' : 'Empty';
      return `<li class="sf-folder${folder.id === state.selectedId ? ' is-selected' : ''}">
        <button type="button" class="sf-folder-open" data-folder="${esc(folder.id)}">
          <strong>${esc(folder.name)}</strong>
          <span class="small text-muted">${esc(pattern)}${folder.builtin ? ' · built-in' : ''}${folder.members ? ` · ${folder.members} agents` : ''}</span>
        </button>
        ${folder.builtin ? '' : `<button type="button" class="sf-folder-delete" data-delete="${esc(folder.id)}"
          data-name="${esc(folder.name)}" title="Delete ${esc(folder.name)}" aria-label="Delete ${esc(folder.name)}">×</button>`}
      </li>`;
    }).join('') || '<li class="text-muted small">No squad folders yet.</li>';
  }

  /** Open a squad. Unsaved work in the current one is kept as its draft first, so nothing is asked. */
  async function selectFolder(squadId) {
    if (state.draft && !(await settleDraft())
        && !confirm('Your latest changes could not be kept as a draft. Open the other squad anyway?')) return;
    if (starterShowing() && starterSession.squadId !== squadId) closeStarter();
    squadStarter?.close();
    await loadSquad(squadId);
  }

  /** Load a squad from the server: its saved definition, or the unsaved draft kept for it. */
  async function loadSquad(squadId) {
    say('Loading…');
    try {
      const detail = await Api.getSquadFolder(squadId);
      if (disposed) return;
      const stored = detail.draft && !detail.dedicated_pipeline ? detail.draft : null;
      clearTimeout(draftTimer);
      draftTimer = null;
      Object.assign(state, {
        selectedId: squadId, detail, draft: stored ? draftFromStored(detail, stored) : draftFromDetail(detail),
        dirty: Boolean(stored), selection: null, connectMode: false, connectFrom: null,
        restored: stored ? { savedAt: stored.saved_at, stale: Boolean(stored.base) && stored.base !== detail.version } : null,
      });
      say(detail.pipeline_errors?.length && !stored ? `The saved pipeline has problems: ${detail.pipeline_errors.join(' ')}` : '');
      state.pendingPair = '';
      renderAll();
      loadMicroDefs();
      loadRunPaths();
    } catch (error) {
      say(`Could not open the squad: ${error.message}`, 'danger');
    }
  }

  async function discardDraft() {
    const draft = state.draft;
    if (!draft || !confirm('Discard the unsaved changes and go back to the saved squad?')) return;
    if (starterShowing()) { starter.closeDraft(); starterSession = null; }
    squadStarter?.close();
    clearTimeout(draftTimer);
    draftTimer = null;
    if (draftInFlight) await draftInFlight;
    try {
      await Api.deleteSquadDraft(draft.id);
    } catch (error) {
      say(`Could not discard the draft: ${error.message}`, 'danger');
      return;
    }
    state.dirty = false;
    await loadSquad(draft.id);
    say('Back to the saved squad; the unsaved changes were discarded.');
  }

  // --- Canvas ---------------------------------------------------------------------------------
  function boxOf(id) {
    if (id === START || id === FINISH) return TERMINAL;
    return id === state.draft.lead?.agent_id ? LEAD : NODE;
  }

  function at(id) {
    return state.draft.layout[id] || { x: CANVAS.width / 2, y: CANVAS.height / 2 };
  }

  function leadSpot() {
    const draft = state.draft;
    return draft.lead ? at(draft.lead.agent_id) : (draft.leadSpot || { x: CANVAS.width / 2, y: 60 });
  }

  function border(from, to, box) {
    const dx = to.x - from.x;
    const dy = to.y - from.y;
    if (!dx && !dy) return { ...from };
    const scale = Math.min((box.w / 2) / Math.abs(dx || 1e-9), (box.h / 2) / Math.abs(dy || 1e-9));
    return { x: from.x + dx * scale, y: from.y + dy * scale };
  }

  /** Straight arrows, bowed pairs, rework arcs below the row, and a loop above a node for a retry. */
  function edgePath(from, to, shape) {
    const a = at(from);
    if (shape === 'loop') {
      const top = a.y - boxOf(from).h / 2;
      return `M${a.x - 18},${top} C${a.x - 46},${top - 58} ${a.x + 46},${top - 58} ${a.x + 18},${top}`;
    }
    const b = at(to);
    const control = curveControl(a, b, shape);
    const start = border(a, control || b, boxOf(from));
    const end = border(b, control || a, boxOf(to));
    return control ? `M${start.x},${start.y} Q${control.x},${control.y} ${end.x},${end.y}` : `M${start.x},${start.y} L${end.x},${end.y}`;
  }

  function nodeSvg(id, title, subtitle, kind, { step = 0, port = false } = {}) {
    const box = boxOf(id);
    const c = at(id);
    const selected = state.selection?.type === 'node' && state.selection.id === id;
    const classes = ['sf-node', `sf-node-${kind}`, selected ? 'is-selected' : '', state.connectFrom === id ? 'is-connecting' : '']
      .filter(Boolean).join(' ');
    const left = c.x - box.w / 2;
    const top = c.y - box.h / 2;
    return `<g class="${classes}" data-node="${esc(id)}" tabindex="0" role="button" aria-label="${step ? `Step ${step}: ` : ''}${esc(title)}${subtitle ? `, ${esc(subtitle)}` : ''}">
      <rect x="${left}" y="${top}" width="${box.w}" height="${box.h}" rx="${kind === 'terminal' ? 18 : 9}"></rect>
      <text x="${c.x}" y="${subtitle ? c.y - 3 : c.y + 4}" text-anchor="middle" class="sf-node-title">${esc(clip(title, 22))}</text>
      ${subtitle ? `<text x="${c.x}" y="${c.y + 14}" text-anchor="middle" class="sf-node-sub">${esc(clip(subtitle, 28))}</text>` : ''}
      ${step ? `<g class="sf-step" aria-hidden="true"><circle cx="${left + 3}" cy="${top + 3}" r="10"></circle>
        <text x="${left + 3}" y="${top + 7}" text-anchor="middle">${step}</text></g>` : ''}
      ${port ? `<circle class="sf-port" data-port="${esc(id)}" cx="${left + box.w}" cy="${c.y}" r="7"><title>Drag to the step that may follow</title></circle>` : ''}
    </g>`;
  }

  /** Micro agents: chips under their sub-agent, each joined by its own straight vertical line (they
   * run in parallel on its turn), and pairs beside the Lead on straight horizontal lines. Each micro
   * agent has its own colour; chips that would leave the canvas go above the node instead. */
  function microSvg() {
    const draft = state.draft;
    const chip = { w: 86, h: 20, gapY: 10 };
    const byTarget = {};
    microRows(draft).forEach(row => { (byTarget[row.target] ||= []).push(row); });
    const chipSvg = (x, y, id) => {
      const color = microColor(id);
      return `<rect x="${x - chip.w / 2}" y="${y - chip.h / 2}" width="${chip.w}" height="${chip.h}" rx="10"
          style="stroke:${color};fill:${color}2e" class="${state.microDefs[id] ? '' : 'is-unknown'}"></rect>
        <circle cx="${x - chip.w / 2 + 9}" cy="${y}" r="3.5" style="fill:${color}"></circle>
        <text x="${x + 4}" y="${y + 4}" text-anchor="middle">${esc(clip(microName(id), 13))}</text>`;
    };
    const group = (row, body) => {
      const selected = state.selection?.type === 'micro' && state.selection.target === row.target && state.selection.index === row.index;
      const tip = row.ids.map(id => `${microName(id)}: ${state.microDefs[id]?.focus || 'unknown micro agent'}`).join('\n');
      return `<g class="sf-micro${selected ? ' is-selected' : ''}" data-micro="${esc(row.target)}" data-micro-index="${row.index}"
          tabindex="0" role="button" aria-label="Micro ${row.pair ? 'pair' : 'agent'} ${esc(row.ids.map(microName).join(' and '))} on ${esc(nameOf(row.target))}">
        <title>${esc(tip)}</title>${body}</g>`;
    };
    return Object.entries(byTarget).map(([target, rows]) => {
      if (!agentById(target)) return '';
      const c = at(target);
      const box = boxOf(target);
      if (rows[0].pair) {  // the Lead's pairs: one straight horizontal line each, from its right side
        const x1 = c.x + box.w / 2;
        return rows.map((row, i) => {
          const y = c.y + (i - (rows.length - 1) / 2) * (chip.h + 6);
          const a = x1 + 26 + chip.w / 2;
          const b = a + chip.w + 14;
          const color = microColor(row.ids[0]);
          return group(row, `<path class="sf-micro-link" style="stroke:${color}" d="M${x1},${y} H${a - chip.w / 2}"></path>
            ${chipSvg(a, y, row.ids[0])}
            <path class="sf-micro-link" style="stroke:${microColor(row.ids[1])}" d="M${a + chip.w / 2},${y} H${b - chip.w / 2}"></path>
            <text x="${(a + b) / 2}" y="${y - 5}" text-anchor="middle" class="sf-micro-pair">∥</text>
            ${chipSvg(b, y, row.ids[1])}`);
        }).join('');
      }
      // A sub-agent's micro agents: up to two columns inside the node's width, rows stacked; every
      // line is a straight vertical line (to the chip above it in the same column after the first row).
      const columns = rows.length > 1 ? [c.x - chip.w / 2 - 2, c.x + chip.w / 2 + 2] : [c.x];
      const depth = Math.ceil(rows.length / columns.length);
      const below = c.y + box.h / 2 + 18 + depth * (chip.h + chip.gapY) <= CANVAS.height;
      const sign = below ? 1 : -1;
      const edge = c.y + sign * box.h / 2;
      return rows.map((row, i) => {
        const x = columns[i % columns.length];
        const level = Math.floor(i / columns.length);
        const y = edge + sign * (18 + chip.h / 2 + level * (chip.h + chip.gapY));
        const from = level === 0 ? edge : y - sign * (chip.h + chip.gapY) + sign * chip.h / 2;
        return group(row, `<path class="sf-micro-link" style="stroke:${microColor(row.ids[0])}"
            d="M${x},${from} V${y - sign * chip.h / 2}"></path>${chipSvg(x, y, row.ids[0])}`);
      }).join('');
    }).join('');
  }

  /** A × on the selected agent: a mouse shortcut for the inspector's Delete button. */
  function deleteHandleSvg(id) {
    const box = boxOf(id);
    const c = at(id);
    const x = c.x + box.w / 2 - 2;
    const y = c.y - box.h / 2 + 2;
    return `<g class="sf-node-delete" data-delete-node="${esc(id)}" aria-hidden="true">
      <title>Delete ${esc(nameOf(id))}</title>
      <circle cx="${x}" cy="${y}" r="10"></circle>
      <path d="M${x - 4},${y - 4} L${x + 4},${y + 4} M${x + 4},${y - 4} L${x - 4},${y + 4}"></path>
    </g>`;
  }

  function addLeadSvg() {
    const c = leadSpot();
    return `<g class="sf-node sf-node-placeholder" data-add-lead="1" tabindex="0" role="button" aria-label="Add a Lead">
      <rect x="${c.x - LEAD.w / 2}" y="${c.y - LEAD.h / 2}" width="${LEAD.w}" height="${LEAD.h}" rx="9"></rect>
      <text x="${c.x}" y="${c.y + 5}" text-anchor="middle" class="sf-node-title">+ Add Lead</text>
    </g>`;
  }

  function renderCanvas() {
    const draft = state.draft;
    if (!draft) {
      svg.innerHTML = `<text x="${CANVAS.width / 2}" y="${CANVAS.height / 2}" text-anchor="middle" class="sf-empty">Select a squad, or create one on the left.</text>`;
      return;
    }
    const canEdit = editable();
    const depth = pipelineDepths(draft.edges);
    const steps = new Map(executionOrder(draft).order.map((id, index) => [id, index + 1]));
    const lead = draft.lead;
    const leadAt = leadSpot();
    const dropEdge = state.drag?.dropEdge ?? -1;
    const edges = draft.edges.map((edge, index) => {
      const [from, to] = edge;
      const shape = edgeShape(draft, edge, depth);
      const selected = state.selection?.type === 'edge' && state.selection.index === index;
      const classes = ['sf-edge', shape === 'rework' || shape === 'loop' ? 'is-rework' : '', selected ? 'is-selected' : '',
        index === dropEdge ? 'is-drop-target' : ''].filter(Boolean).join(' ');
      const d = edgePath(from, to, shape);
      return `<path class="sf-edge-hit" d="${d}" data-edge="${index}"><title>${esc(nameOf(from))} → ${esc(nameOf(to))}</title></path>
        <path class="${classes}" d="${d}" marker-end="url(#sf-arrow${selected || index === dropEdge ? '-selected' : ''})"></path>`;
    }).join('');
    const selectedAgent = state.selection?.type === 'node' && agentById(state.selection.id) ? state.selection.id : null;
    svg.innerHTML = `
      <defs>
        <marker id="sf-arrow" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" class="sf-arrow-head"></path></marker>
        <marker id="sf-arrow-selected" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse">
          <path d="M0,0 L10,5 L0,10 z" class="sf-arrow-head is-selected"></path></marker>
      </defs>
      <path class="sf-lead-span" d="M40,${leadAt.y + LEAD.h / 2 + 14} H${CANVAS.width - 40}"></path>
      <text x="${CANVAS.width - 44}" y="${leadAt.y + LEAD.h / 2 + 30}" text-anchor="end" class="sf-lead-note">The Lead picks each next step along these edges</text>
      ${edges}
      ${microSvg()}
      ${nodeSvg(START, 'START', '', 'terminal', { port: canEdit })}
      ${nodeSvg(FINISH, 'FINISH', '', 'terminal')}
      ${draft.members.map(member => nodeSvg(member.agent_id, member.name || member.agent_id,
        member.programmatic ? 'programmatic step' : `${member.tools.length} tool${member.tools.length === 1 ? '' : 's'}${skillsNote(member)}${newOrRenamed(member)}`,
        member.programmatic ? 'programmatic' : 'member', { step: steps.get(member.agent_id) || 0, port: canEdit })).join('')}
      ${lead ? nodeSvg(lead.agent_id, lead.name || lead.agent_id, `Lead${newOrRenamed(lead)}`, 'lead') : addLeadSvg()}
      ${canEdit && selectedAgent ? deleteHandleSvg(selectedAgent) : ''}
      <path class="sf-link-preview" data-role="link-preview" d=""></path>`;
  }

  function toSvgPoint(event) {
    const point = svg.createSVGPoint();
    point.x = event.clientX;
    point.y = event.clientY;
    return point.matrixTransform(svg.getScreenCTM().inverse());
  }

  function onNodeActivate(id) {
    const draft = state.draft;
    if ((state.connectMode || state.connectFrom) && editable()) {
      if (!state.connectFrom) {
        if (id === FINISH || id === draft.lead?.agent_id) { say('Start an edge at START or a sub-agent.', 'warning'); return; }
        state.connectFrom = id;
        say(`Now click the step that may follow ${nameOf(id)}.`);
      } else {
        const from = state.connectFrom;
        const problem = addEdge(draft, from, id);
        say(problem || `Connected ${nameOf(from)} → ${nameOf(id)}.`, problem ? 'warning' : '');
        state.connectFrom = null;
        if (!problem) markDirty();
      }
      renderCanvas();
      return;
    }
    state.selection = { type: 'node', id };
    renderCanvas();
    renderInspector();
    const found = agentById(id);
    if (found && !found.agent.programmatic && state.starterOnClick && editable()) openSquadStarter(found.agent.agent_id);
  }

  // Drag from a step's ● handle to the step that may follow it.
  function moveLink(event) {
    const link = state.link;
    const point = toSvgPoint(event);
    if (!link.moved && Math.hypot(point.x - link.origin.x, point.y - link.origin.y) < 4) return;
    link.moved = true;
    const hit = document.elementFromPoint(event.clientX, event.clientY)?.closest?.('[data-node]');
    const target = hit && svg.contains(hit) && hit.dataset.node !== link.from ? hit.dataset.node : null;
    const problem = target ? connectProblem(state.draft, link.from, target) : '';
    svg.querySelectorAll('.is-link-target, .is-link-refused').forEach(node => node.classList.remove('is-link-target', 'is-link-refused'));
    if (target) hit.classList.add(problem ? 'is-link-refused' : 'is-link-target');
    if (target !== link.target) say(target ? (problem || `Release to connect ${nameOf(link.from)} → ${nameOf(target)}.`) : '', problem ? 'warning' : '');
    link.target = target;
    const end = target && !problem ? border(at(target), link.start, boxOf(target)) : point;
    svg.querySelector('[data-role="link-preview"]')?.setAttribute('d', `M${link.start.x},${link.start.y} L${end.x},${end.y}`);
  }

  function finishLink() {
    const link = state.link;
    state.link = null;
    if (!link.moved) {  // a click on the handle: click the step that follows to connect
      state.connectFrom = link.from;
      svg.focus({ preventScroll: true });
      say(`Now click the step that may follow ${nameOf(link.from)}. Esc cancels.`);
    } else if (link.target) {
      const problem = addEdge(state.draft, link.from, link.target);
      say(problem || `Connected ${nameOf(link.from)} → ${nameOf(link.target)}.`, problem ? 'warning' : '');
      if (!problem) markDirty();
    } else {
      say('');
    }
    renderCanvas();
  }

  svg.addEventListener('pointerdown', event => {
    // A new press: forget the click suppression left by the last one. When a press re-renders the
    // canvas, the browser may drop its click, so the flag cannot wait for that click to clear it.
    state.suppressClick = false;
    if (!state.draft || event.button !== 0) return;
    if (event.target.closest('[data-delete-node], [data-add-lead]')) return;  // handled on click
    const port = event.target.closest('[data-port]');
    if (port && editable()) {
      event.preventDefault();
      state.link = {
        from: port.dataset.port, origin: toSvgPoint(event), moved: false, target: null,
        start: { x: Number(port.getAttribute('cx')), y: Number(port.getAttribute('cy')) },
      };
      svg.setPointerCapture(event.pointerId);
      return;
    }
    const node = event.target.closest('[data-node]');
    if (!node) return;
    event.preventDefault();  // dragging a node must not select the SVG text
    const id = node.dataset.node;
    const start = toSvgPoint(event);
    state.drag = { id, start, origin: { ...at(id) }, moved: false, dropEdge: -1 };
    svg.setPointerCapture(event.pointerId);
  });
  svg.addEventListener('pointermove', event => {
    if (state.link) { moveLink(event); return; }
    const drag = state.drag;
    if (!drag) return;
    const point = toSvgPoint(event);
    const dx = point.x - drag.start.x;
    const dy = point.y - drag.start.y;
    if (!drag.moved && Math.hypot(dx, dy) < 4) return;
    if (!editable()) return;
    drag.moved = true;
    const box = boxOf(drag.id);
    const draft = state.draft;
    draft.layout[drag.id] = {
      x: Math.max(box.w / 2, Math.min(CANVAS.width - box.w / 2, drag.origin.x + dx)),
      y: Math.max(box.h / 2, Math.min(CANVAS.height - box.h / 2, drag.origin.y + dy)),
    };
    // A sub-agent that is not connected yet can be dropped onto an arrow to put it there.
    const loose = draft.members.some(member => member.agent_id === drag.id) && !isConnected(draft, drag.id);
    const dropEdge = loose ? nearestEdge(draft, draft.layout[drag.id], { skip: drag.id }) : -1;
    if (dropEdge !== drag.dropEdge) {
      const [from, to] = draft.edges[dropEdge] || [];
      say(dropEdge >= 0 ? `Release to put ${nameOf(drag.id)} between ${nameOf(from)} and ${nameOf(to)}.` : '');
    }
    drag.dropEdge = dropEdge;
    renderCanvas();
  });
  svg.addEventListener('pointerup', event => {
    if (svg.hasPointerCapture(event.pointerId)) svg.releasePointerCapture(event.pointerId);
    if (state.link) {
      state.suppressClick = true;
      finishLink();
      return;
    }
    const drag = state.drag;
    if (!drag) return;
    state.drag = null;
    state.suppressClick = true;
    if (!drag.moved) { onNodeActivate(drag.id); return; }
    if (drag.dropEdge >= 0) {
      const [from, to] = state.draft.edges[drag.dropEdge];
      const problem = insertIntoEdge(state.draft, drag.id, drag.dropEdge);
      say(problem || `Put ${nameOf(drag.id)} between ${nameOf(from)} and ${nameOf(to)}.`, problem ? 'warning' : '');
    }
    renderCanvas();
    markDirty();
  });
  svg.addEventListener('pointercancel', () => {
    state.drag = null;
    state.link = null;
    renderCanvas();
  });
  svg.addEventListener('click', event => {
    if (state.suppressClick) { state.suppressClick = false; return; }
    if (!state.draft) return;
    const remove = event.target.closest('[data-delete-node]');
    if (remove) { deleteAgent(remove.dataset.deleteNode); return; }
    if (event.target.closest('[data-add-lead]')) { addLeadNow(); return; }
    const micro = event.target.closest('[data-micro]');
    const edge = event.target.closest('[data-edge]');
    if (micro) {
      state.selection = { type: 'micro', target: micro.dataset.micro, index: Number(micro.dataset.microIndex) };
    } else if (edge) {
      state.selection = { type: 'edge', index: Number(edge.dataset.edge) };
    } else if (!event.target.closest('[data-node]')) {
      state.selection = null;
      state.connectFrom = null;
    }
    renderCanvas();
    renderInspector();
  });
  svg.addEventListener('keydown', event => {
    const node = event.target.closest?.('[data-node]');
    if (event.target.closest?.('[data-add-lead]') && (event.key === 'Enter' || event.key === ' ')) {
      event.preventDefault();
      addLeadNow();
    } else if (node && (event.key === 'Enter' || event.key === ' ')) {
      event.preventDefault();
      onNodeActivate(node.dataset.node);
    } else if (event.key === 'Escape') {
      state.connectFrom = null;
      say('');
      renderCanvas();
    } else if (event.key === 'Delete' || event.key === 'Backspace') {
      deleteSelected();
    }
  });

  // --- Order of execution -------------------------------------------------------------------
  function renderOrder() {
    const draft = state.draft;
    if (!draft || draft.readOnly) { orderBox.innerHTML = ''; return; }
    const canEdit = editable();
    const { order, loose, straight } = executionOrder(draft);
    const steps = order.map((id, index) => `<li class="sf-order-item" data-order-id="${esc(id)}"${canEdit ? ' draggable="true"' : ''}>
        <span class="sf-chip">
          <span class="sf-order-num" aria-hidden="true">${index + 1}</span>
          <button type="button" class="sf-order-name" data-order-select="${esc(id)}" title="Select ${esc(nameOf(id))}"
                  aria-label="Step ${index + 1}: ${esc(nameOf(id))}">${esc(clip(nameOf(id), 24))}</button>
          <button type="button" class="sf-order-move" data-order-move="-1" data-id="${esc(id)}" aria-label="Move ${esc(nameOf(id))} earlier"
                  ${canEdit && index > 0 ? '' : 'disabled'}>‹</button>
          <button type="button" class="sf-order-move" data-order-move="1" data-id="${esc(id)}" aria-label="Move ${esc(nameOf(id))} later"
                  ${canEdit && index < order.length - 1 ? '' : 'disabled'}>›</button>
        </span></li>`).join('');
    orderBox.innerHTML = `
      <div class="sf-order-head"><strong class="small">Order of execution</strong>
        <span class="small text-muted">${canEdit ? 'Drag a step or use ‹ › to reorder; the pipeline follows. On the canvas, drag from a ● handle to connect two steps, or drop a new agent on an arrow.' : ''}</span></div>
      <ol class="sf-order-list" aria-label="Order of execution">
        <li class="sf-order-terminal"><span class="sf-chip">START</span></li>
        ${steps || '<li class="sf-order-empty"><span class="small text-muted">No steps yet</span></li>'}
        <li class="sf-order-terminal"><span class="sf-chip">FINISH</span></li>
      </ol>
      ${straight || !order.length ? '' : `<p class="small text-warning sf-order-note">This pipeline branches or skips steps, so its steps are numbered by distance from START.
        Reordering makes it a straight line; rework edges that still point back are kept.</p>`}
      ${loose.length ? `<div class="sf-order-loose"><span class="small text-muted">Not in the pipeline yet:</span>
        ${loose.map(id => `<button type="button" class="btn btn-sm sf-order-add" data-order-add="${esc(id)}" data-order-id="${esc(id)}"
          title="Add ${esc(nameOf(id))} as the last step"${canEdit ? ' draggable="true"' : ' disabled'}>+ ${esc(clip(nameOf(id), 24))}</button>`).join('')}</div>` : ''}`;
  }

  /** After the order changed: line the steps up when the pipeline is a straight line, then redraw. */
  function orderChanged(message) {
    if (executionOrder(state.draft).straight) layoutOrder(state.draft);
    renderCanvas();
    renderInspector();
    markDirty();
    say(message);
  }

  function moveStep(id, index) {
    placeInOrder(state.draft, id, index);
    const position = executionOrder(state.draft).order.indexOf(id) + 1;
    orderChanged(`${nameOf(id)} is now step ${position}.`);
  }

  orderBox.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button || !state.draft) return;
    if (button.dataset.orderSelect) {
      state.selection = { type: 'node', id: button.dataset.orderSelect };
      renderCanvas();
      renderInspector();
      return;
    }
    if (!editable()) return;
    const { order } = executionOrder(state.draft);
    if (button.dataset.orderMove) {
      const id = button.dataset.id;
      moveStep(id, order.indexOf(id) + Number(button.dataset.orderMove));
      orderBox.querySelector(`[data-id="${CSS.escape(id)}"][data-order-move="${button.dataset.orderMove}"]:not(:disabled)`)?.focus();
    } else if (button.dataset.orderAdd) {
      moveStep(button.dataset.orderAdd, order.length);
    }
  });

  function dropIndex(event) {
    const items = [...orderBox.querySelectorAll('.sf-order-item')];
    const index = items.findIndex(item => {
      const box = item.getBoundingClientRect();
      return event.clientY < box.top || (event.clientY <= box.bottom && event.clientX < box.left + box.width / 2);
    });
    return { items, index: index < 0 ? items.length : index };
  }

  function clearDropMarks() {
    orderBox.querySelectorAll('.is-drop-before, .is-drop-after').forEach(item => item.classList.remove('is-drop-before', 'is-drop-after'));
  }

  orderBox.addEventListener('dragstart', event => {
    const item = event.target.closest('[data-order-id]');
    if (!item || !editable()) { event.preventDefault(); return; }
    state.orderDrag = item.dataset.orderId;
    event.dataTransfer.effectAllowed = 'move';
    event.dataTransfer.setData('text/plain', state.orderDrag);
  });
  orderBox.addEventListener('dragover', event => {
    if (!state.orderDrag || !event.target.closest('.sf-order-list')) return;
    event.preventDefault();
    event.dataTransfer.dropEffect = 'move';
    const { items, index } = dropIndex(event);
    clearDropMarks();
    if (items[index]) items[index].classList.add('is-drop-before');
    else items.at(-1)?.classList.add('is-drop-after');
  });
  orderBox.addEventListener('drop', event => {
    const id = state.orderDrag;
    if (!id || !event.target.closest('.sf-order-list')) return;
    event.preventDefault();
    const { index } = dropIndex(event);
    const current = executionOrder(state.draft).order.indexOf(id);
    state.orderDrag = null;
    moveStep(id, current >= 0 && current < index ? index - 1 : index);
  });
  orderBox.addEventListener('dragend', () => {
    state.orderDrag = null;
    clearDropMarks();
  });

  // --- Toolbar, banner and checks ------------------------------------------------------------
  function renderToolbar() {
    const draft = state.draft;
    $('title').textContent = draft ? `${draft.name}${state.dirty ? ' •' : ''}` : 'Select a squad';
    if (!state.dirty) $('draft-note').textContent = '';
    const canEdit = editable();
    for (const act of ['add-member', 'connect', 'delete-selected', 'layout']) {
      container.querySelector(`[data-act="${act}"]`).disabled = !canEdit;
    }
    const novous = $('novous-step');
    novous.disabled = !canEdit;
    $('micro-agent').disabled = !canEdit;
    for (const option of novous.options) {
      if (option.value) option.disabled = Boolean(draft && allIds(draft).includes(option.value));
    }
    container.querySelector('[data-act="save"]').disabled = !canEdit || !state.dirty;
    container.querySelector('[data-act="squad-starter"]').disabled = !canEdit;
    container.querySelector('[data-act="test-run"]').disabled = !draft || state.busy || draft.readOnly
      || (!draft.hasDefinition && !state.dirty);
    const connect = container.querySelector('[data-act="connect"]');
    connect.setAttribute('aria-pressed', String(state.connectMode));
    connect.classList.toggle('btn-primary', state.connectMode);
  }

  function renderBanner() {
    const draft = state.draft;
    const banner = $('banner');
    if (!draft) { banner.innerHTML = ''; return; }
    if (state.restored) {
      const when = new Date(state.restored.savedAt);
      const time = Number.isNaN(when.getTime()) ? 'earlier' : when.toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
      banner.innerHTML = `<p class="sf-banner sf-banner-draft">Unsaved changes from ${esc(time)} were restored${state.restored.stale
        ? '; the saved squad has changed since this draft was made' : ''}. <strong>Save squad</strong> makes them live.
        <button class="btn btn-sm" type="button" data-act="discard-draft">Discard draft</button></p>`;
      return;
    }
    if (draft.readOnly) {
      banner.innerHTML = '<p class="sf-banner">This squad runs its own plan → build → test → fix pipeline, so it is shown read-only.</p>';
    } else if (draft.convertible) {
      banner.innerHTML = `<p class="sf-banner">This squad runs as an ordered workflow. Switch it to the Lead pattern to edit its pipeline here;
        nothing changes until you save. <button class="btn btn-sm btn-primary" type="button" data-act="convert">Switch to Lead pattern</button></p>`;
    } else if (!draft.hasDefinition) {
      banner.innerHTML = '<p class="sf-banner">A new squad: add sub-agents, connect them from START to FINISH, give each a prompt, then save.</p>';
    } else {
      banner.innerHTML = '';
    }
  }

  function renderChecks() {
    const box = $('checks');
    if (!state.draft || state.draft.readOnly) { box.innerHTML = ''; return; }
    const { errors, warnings } = checkDraft(state.draft);
    // Readiness: what would stop an agent using its tools (never blocks saving).
    const ready = squadReadiness(state.draft, {
      toolNames: state.tools.map(tool => tool.name),
      ...(state.skillCatalog.length ? { skillIds: allSkills(subagentSkillKinds()).map(skill => skill.id) } : {}),
    });
    const who = id => esc(agentById(id)?.agent.name || id);
    box.innerHTML = errors.map(text => `<p class="sf-check is-error">${esc(text)}</p>`).join('')
      + warnings.map(text => `<p class="sf-check is-warning">${esc(text)}</p>`).join('')
      + ready.map(issue => `<p class="sf-check is-${issue.level === 'warning' ? 'warning' : 'info'}">${who(issue.agentId)}: ${esc(issue.text)}${issue.fix
        ? ` <button class="btn btn-sm sf-fix" type="button" data-fix="${esc(JSON.stringify({ agent: issue.agentId, ...issue.fix }))}">${esc(issue.fix.label)}</button>`
        : ''}</p>`).join('')
      || '<p class="sf-check is-ok">The squad is ready to save.</p>';
  }

  /** A readiness fix from the checks or the Squad Prompt Starter: add or swap tools, or add a Novous step. */
  function applyReadinessFix(fix) {
    if (!state.draft || !editable() || !fix) return;
    if (fix.kind === 'add-step') { addNovousStepNow(fix.id); return; }
    const found = agentById(fix.agent);
    const tools = found ? toolsAfterFix(found.agent.tools, fix) : null;
    if (!tools) return;
    applyAgentFields(found.agent, found.isLead, { tools });
    pushMetaToStarter(found.agent);
    syncToolsSection(found.agent);
    say(`${found.agent.name || found.agent.agent_id}: ${fix.label}.`, 'success');
  }

  function addNovousStepNow(id) {
    try {
      const step = addNovousStep(state.draft, id);
      state.selection = { type: 'node', id: step.agent_id };
      syncAgentList();
      renderCanvas();
      renderInspector();
      renderToolbar();
      markDirty();
      say(`Added the ${step.name} step. Connect it into the pipeline where it should run.`);
      squadStarter?.refresh();
    } catch (error) {
      say(error.message, 'warning');
    }
  }

  function renderAll() {
    renderFolders();
    renderToolbar();
    renderBanner();
    renderCanvas();
    renderOrder();
    renderChecks();
    renderInspector();
  }

  // --- Inspector --------------------------------------------------------------------------------
  function agentById(id) {
    const draft = state.draft;
    if (!draft) return null;
    if (draft.lead && id === draft.lead.agent_id) return { agent: draft.lead, isLead: true };
    const agent = draft.members.find(member => member.agent_id === id);
    return agent ? { agent, isLead: false } : null;
  }

  function numberField(label, field, value, [low, high], hint, attr) {
    return `<label class="small">${esc(label)}
      <input class="form-input" type="number" min="${low}" max="${high}" step="1" ${attr}="${esc(field)}"
             value="${value ?? ''}" placeholder="${esc(hint)}"></label>`;
  }

  function squadForm() {
    const draft = state.draft;
    const limit = key => draft.limits?.[key];
    return `<h3>Squad</h3>
      <label class="small">Name <input class="form-input" data-squad-field="name" maxlength="80" value="${esc(draft.name)}"></label>
      <label class="small">Description <input class="form-input" data-squad-field="description" maxlength="500" value="${esc(draft.description)}"></label>
      <label class="small">Objective <textarea class="form-input" data-squad-field="objective" rows="3" maxlength="2000"
        placeholder="What the squad as a whole must accomplish">${esc(draft.objective)}</textarea></label>
      ${knowledgeField(draft)}
      ${runFoldersField(draft)}
      <h4>Run limits</h4>
      <p class="small text-muted">Leave blank for the default.</p>
      <div class="sf-grid">
        ${numberField('Max cycles', 'max_cycles', limit('max_cycles'), LIMIT_RANGES.max_cycles, 'default 8', 'data-limit')}
        ${numberField('Retries per decision', 'max_invalid_retries', limit('max_invalid_retries'), LIMIT_RANGES.max_invalid_retries, 'default 2', 'data-limit')}
        ${numberField('Lead decision timeout (s)', 'lead_timeout_s', limit('lead_timeout_s'), LIMIT_RANGES.lead_timeout_s, 'default 120', 'data-limit')}
        ${numberField('Run timeout (s)', 'run_timeout_s', limit('run_timeout_s'), LIMIT_RANGES.run_timeout_s, 'default 1800', 'data-limit')}
      </div>
      <p class="small text-muted">Select the Lead or a sub-agent on the canvas to edit it.</p>`;
  }

  /** The knowledge branch the squad's members (and its Knowledge search step) use when they name none. */
  function knowledgeField(draft) {
    const bases = state.knowledgeBases.filter(base => base.active !== false);
    const selected = bases.find(base => base.selected);
    const known = !draft.knowledgeBranch || bases.some(base => String(base.id) === draft.knowledgeBranch);
    const options = [`<option value="">The branch selected in Knowledge${selected ? ` (${esc(selected.name)})` : ''}</option>`,
      ...bases.map(base => `<option value="${esc(base.id)}"${String(base.id) === draft.knowledgeBranch ? ' selected' : ''}>${esc(base.name)}
        (${Number(base.documents || 0)} documents)</option>`),
      ...(known ? [] : [`<option value="${esc(draft.knowledgeBranch)}" selected>Missing branch ${esc(draft.knowledgeBranch)}</option>`])];
    return `<label class="small">Knowledge branch
        <select class="form-select" data-squad-field="knowledgeBranch">${options.join('')}</select></label>
      <p class="small text-muted sf-field-hint">What the members with knowledge tools, and the Knowledge search step, search
        when they name no branch. They are told the branches at the start of each task.</p>`;
  }

  function toolsField(agent) {
    const chosen = new Set(agent.tools);
    const groups = groupTools(state.tools.filter(tool => tool.name !== 'call_subagent'));
    return `<details class="sf-tools"${agent.tools.length ? '' : ' open'}>
      <summary><span class="sf-tools-count">Tools (${agent.tools.length})</span>
        <button class="btn btn-sm sf-tools-new" type="button" data-act="new-tool"
                title="Build a new tool in the Tool Builder and give it to this agent">New tool…</button></summary>
      <p class="small text-muted sf-tools-hint">Tick the tools this agent may use.</p>
      ${groups.map(([label, items]) => `<fieldset><legend class="small">${esc(label)}</legend>
        ${items.map(tool => `<label class="sf-tool small"><input type="checkbox" data-tool="${esc(tool.name)}"
          ${chosen.has(tool.name) ? 'checked' : ''}> ${esc(tool.name)}</label>`).join('')}</fieldset>`).join('')
        || '<p class="small text-muted">No tools are registered.</p>'}
    </details>`;
  }

  /**
   * Show the "## Available Tools" section a save writes, as soon as the tools change in the inspector
   * (the Squad Prompt Starter does the same for its own tool picker). A prompt still empty is left for
   * its template, and a prompt open in the pop-out Prompt Starter is that window's to change.
   */
  const toolsSections = new Map();
  const toolsTickets = new Map();
  async function syncToolsSection(agent) {
    if (!String(agent.prompt || '').trim() || inStarter(agent)) return;
    const tools = agent.tools.filter(tool => tool !== 'call_subagent');
    const key = tools.join(',');
    const ticket = (toolsTickets.get(agent) || 0) + 1;
    toolsTickets.set(agent, ticket);
    let section = toolsSections.get(key);
    if (section === undefined) {
      try {
        section = await Api.getToolsSection(tools);
      } catch (error) {
        say(`The tools section could not be updated: ${error.message}`, 'warning');
        return;
      }
      toolsSections.set(key, section);
    }
    if (disposed || toolsTickets.get(agent) !== ticket || agentById(agent.agent_id)?.agent !== agent) return;
    if (toolsSectionText(agent.prompt) === section.trim()) return;
    agent.prompt = applyToolsSection(agent.prompt, section);
    const showing = state.selection?.type === 'node' && state.selection.id === agent.agent_id;
    const area = showing ? inspector.querySelector('[data-agent-field="prompt"]') : null;
    if (area) area.value = agent.prompt;
    markDirty();
  }

  /** The canvas tag for an agent that is not saved yet, or whose id changes when the squad is saved. */
  function newOrRenamed(agent) {
    if (!agent.exists) return ' · new';
    return agent.renamedFrom ? ' · renamed' : '';
  }

  /** The agent's file name: a renamed agent's file keeps its old id until the save. */
  function agentFile(agent, isLead) {
    return `${agent.renamedFrom || agent.agent_id}.${isLead ? 'md' : 'yaml'}`;
  }

  /**
   * Change an agent's id in the draft. A saved agent's file is renamed when the squad is saved.
   * Returns '' when done, else why not (the inspector and the Squad Prompt Starter both use this).
   */
  function changeAgentId(oldId, value) {
    const found = editable() ? agentById(oldId) : null;
    if (!found) return 'That agent is not in the squad any more.';
    const { agent, isLead } = found;
    const id = String(value || '').trim();
    if (id === agent.agent_id) return '';
    const locked = idLockReason(state.draft, agent);
    if (locked) return locked;
    if (!ID_PATTERN.test(id) || id === START || id === FINISH) return 'Ids use lowercase letters, digits, "-" or "_" (up to 64).';
    if (idTaken(state.draft, id, agent)) return `The id "${id}" is already used in this squad (or by a file it still has until the save).`;
    if (starterSession?.squadId === state.draft.id && starterSession.agentId === agent.agent_id) starterSession.agentId = id;
    squadStarter?.renameAgent(agent.agent_id, id);
    renameAgent(state.draft, agent.agent_id, id);
    if (state.selection?.type === 'node' && state.selection.id === oldId) state.selection = { type: 'node', id };
    if (!isLead) syncAgentList();
    renderCanvas();
    renderInspector();
    markDirty();
    say(agent.renamedFrom
      ? `Renamed to "${id}". When you save, ${agentFile(agent, isLead)} becomes ${id}.${isLead ? 'md' : 'yaml'}.`
      : `The id is "${id}".`);
    return '';
  }

  /** What deleting an agent does to its file, in the words of the confirmation. */
  function deleteNote(agent, isLead) {
    if (agent.programmatic || !agent.exists) return '';
    const file = agentFile(agent, isLead);
    return agent.inFolder && !state.draft.builtin
      ? `When you save, ${file} moves to library/.trash.`
      : 'Its file is kept: it is not stored in this squad folder, or the squad is built in.';
  }

  function inspectorHead(title, agent, isLead) {
    return `<div class="sf-inspector-head"><h3>${esc(title)}</h3>
      <button class="btn btn-sm btn-danger" type="button" data-act="delete-agent"
              title="${esc(`Delete ${agent.name || agent.agent_id}. ${deleteNote(agent, isLead)}`.trim())}">${isLead ? 'Delete Lead' : 'Delete'}</button></div>`;
  }

  /** "Step n of m" for a sub-agent, or "Not in the pipeline". */
  function stepField(agent) {
    const { order } = executionOrder(state.draft);
    const index = order.indexOf(agent.agent_id);
    const count = index < 0 ? order.length + 1 : order.length;
    const options = Array.from({ length: count }, (_, step) =>
      `<option value="${step}"${step === index ? ' selected' : ''}>Step ${step + 1} of ${count}</option>`);
    options.push(`<option value="out"${index < 0 ? ' selected' : ''}>Not in the pipeline</option>`);
    return `<label class="small">Order of execution
      <select class="form-select" data-order-step="1">${options.join('')}</select></label>`;
  }

  function agentForm(agent, isLead) {
    if (agent.programmatic) {
      const step = NOVOUS_STEPS[agent.agent_id];
      const how = {
        questionnaire: 'The Lead writes the questions in its task to this step, one per line. You answer them in a pop-up '
          + '(it waits up to 5 minutes) and the next step gets your answers. Put it early in the pipeline.',
        'rag-retriever': 'The Lead’s task text is the search query. It searches the squad’s knowledge branch (in the squad '
          + 'settings), else the branch selected in Knowledge, and passes the matching passages to the next step.',
        'save-file': 'Put it after the agent whose result should be kept (for example the writer). It saves that '
          + 'result word for word as a .txt file in squad_reports/ inside the file manager folder, named from your '
          + 'request and today’s date, and never overwrites an older file. No model is involved, so it cannot skip the save.',
        'build-references': 'Put it right after the writer, with edges on to Check citations and back to the writer. '
          + 'The writer is given the sources the tools returned, each with the in-text citation to use. This step '
          + 'matches the writer’s citations to those sources, corrects their form and writes the REFERENCES list in '
          + 'APA 7 from the tools’ data, so no reference is written by a model. No model is involved.',
        'check-citations': 'Put it between the writer (or Build references) and Save to file, and add an edge from it '
          + 'back to the writer. It compares every reference’s DOI or URL with what the tools really returned in this '
          + 'run, and finds references listed twice and in-text citations with no reference. On any problem the task '
          + 'fails and the Lead can send the writer back: the writer is shown the list of problems. No model is involved.',
      }[agent.agent_id];
      return `${inspectorHead(step ? step.name : agent.agent_id, agent, false)}
        <p class="small text-muted">${step ? esc(step.role) : 'A programmatic step: Novous runs it itself, so it has no prompt or tools.'}</p>
        ${how ? `<p class="small sf-field-hint">${esc(how)}</p>` : ''}
        <div class="sf-prompt-head"><strong class="small">Code</strong><span class="sf-spacer"></span>
          <button class="btn btn-sm" type="button" data-act="view-code" title="Show the Python Novous runs for this step (read-only)">View Python code</button></div>
        ${stepField(agent)}`;
    }
    const where = `library/squads/${state.draft.id}/${agentFile(agent, isLead)}`;
    const locked = idLockReason(state.draft, agent);
    const renameNote = agent.renamedFrom
      ? `<p class="small text-muted sf-id-note">Renamed from <code>${esc(agent.renamedFrom)}</code>: when you save, its file becomes
          <code>${esc(agent.agent_id)}.${isLead ? 'md' : 'yaml'}</code>, keeping every setting, and the old file moves to library/.trash.
          Type <code>${esc(agent.renamedFrom)}</code> again to undo.</p>`
      : '';
    const models = [`<option value="">Default (${esc(state.defaultModel)})</option>`]
      .concat(state.models.map(model => `<option value="${esc(model)}"${model === agent.model ? ' selected' : ''}>${esc(model)}</option>`));
    if (agent.model && !state.models.includes(agent.model)) {
      models.push(`<option value="${esc(agent.model)}" selected>${esc(agent.model)}</option>`);
    }
    const tag = isLead ? 'lead' : 'member';
    return `${inspectorHead(isLead ? 'Lead' : 'Sub-agent', agent, isLead)}
      <p class="small text-muted">${agent.exists ? `Saved in ${esc(where)}` : `New: saved to ${esc(where)}`}</p>
      ${isLead ? '' : stepField(agent)}
      <label class="small">Name <input class="form-input" data-agent-field="name" data-agent="${tag}" maxlength="100" value="${esc(agent.name)}"></label>
      <label class="small">ID <input class="form-input" data-agent-field="agent_id" data-agent="${tag}" maxlength="64" value="${esc(agent.agent_id)}"
        ${locked ? `readonly title="${esc(locked)}"` : 'title="Lowercase letters, digits, - or _. A saved agent’s file is renamed when you save."'}></label>
      ${renameNote}
      <label class="small">Description <input class="form-input" data-agent-field="description" data-agent="${tag}" maxlength="500"
        value="${esc(agent.description)}" placeholder="${isLead ? 'Coordinates the squad' : 'One line: what this agent does'}"></label>
      <label class="small">Model <select class="form-select" data-agent-field="model" data-agent="${tag}">${models.join('')}</select></label>
      ${isLead ? '<p class="small text-muted">The Lead decides without tools; tools here only matter if it is used in chat.</p>' : ''}
      ${toolsField(agent)}
      ${isLead ? '' : skillsField(agent)}
      ${microField(agent, isLead)}
      ${isLead ? '' : `<div class="sf-grid">
        ${numberField('Max calls', 'max_calls', agent.max_calls, NODE_RANGES.max_calls, 'default 3', 'data-node-setting')}
        ${numberField('Timeout (s)', 'timeout_s', agent.timeout_s, NODE_RANGES.timeout_s, 'default 300', 'data-node-setting')}
      </div>`}
      ${inStarter(agent) ? `<div class="sf-prompt-head"><strong class="small">Prompt</strong>
        <span class="sf-spacer"></span>
        <button class="btn btn-sm" type="button" data-act="open-starter" title="Bring the Prompt Starter window to the front">Show window</button>
        <button class="btn btn-sm" type="button" data-act="edit-here" title="Close the Prompt Starter window and edit the prompt here">Edit here instead</button>
      </div>
      <p class="small sf-in-starter">Being edited in the Prompt Starter window; what you type there appears here.</p>` : `<div class="sf-prompt-head"><strong class="small">Prompt</strong>
        <span class="sf-spacer"></span>
        <button class="btn btn-sm" type="button" data-act="load-template">Load template</button>
        <button class="btn btn-sm" type="button" data-act="open-starter">Open in Prompt Starter</button>
        ${isLead ? '<button class="btn btn-sm" type="button" data-act="refresh-agents" title="Rewrite the Squad Agents section from the current members">Update agent list</button>' : ''}
      </div>`}
      <textarea class="form-input sf-prompt" data-agent-field="prompt" data-agent="${tag}" rows="16" spellcheck="false"
        ${inStarter(agent) ? 'readonly' : ''}
        placeholder="${isLead ? 'Load the Lead template, then fill it in the Prompt Starter.' : 'Load the sub-agent template, then fill it in the Prompt Starter.'}">${esc(agent.prompt)}</textarea>`;
  }

  /** " · 2 skills" under a sub-agent on the canvas. */
  function skillsNote(member) {
    const count = member.skills?.length || 0;
    return count ? ` · ${count} skill${count === 1 ? '' : 's'}` : '';
  }

  /** The skills this sub-agent runs with run_skill (from squad/ and subagents/), ticked by category, each with "View". */
  function skillsField(agent) {
    if (agent.programmatic) return '';
    const chosen = new Set(agent.skills || []);
    const kinds = subagentSkillKinds();
    const known = new Set(allSkills(kinds).map(skill => skill.id));
    const missing = [...chosen].filter(id => !known.has(id));
    const groups = kinds.flatMap(kind => kind.categories.filter(category => category.skills.length).map(category => ({ kind, category })))
      .map(({ kind, category }) => `<fieldset><legend class="small" title="${esc(category.description || kind.description)}">${esc(kind.name)} · ${esc(category.name)}</legend>
      ${category.skills.map(skill => `<div class="sf-skill small"><label title="${esc(skill.description)}">
          <input type="checkbox" data-skill="${esc(skill.id)}" ${chosen.has(skill.id) ? 'checked' : ''}${skill.ok ? '' : ' disabled'}>
          ${esc(skill.name)} <span class="text-muted">(${skill.commands.length} command${skill.commands.length === 1 ? '' : 's'})</span></label>
          <button class="btn btn-sm" type="button" data-act="view-skill" data-skill-id="${esc(skill.id)}" title="SKILL.md and the scripts (read-only)">View</button>
          ${skill.ok ? '' : `<span class="small text-warning" title="${esc(skill.problems.join(' '))}">has problems</span>`}</div>`).join('')}
    </fieldset>`).join('');
    return `<details class="sf-tools sf-skills-field"${chosen.size ? ' open' : ''}>
      <summary><strong class="small sf-skills-count">Skills (${chosen.size})</strong></summary>
      <p class="small text-muted">Fixed scripts from library/skills-for-agents (squad/ and subagents/). The agent gets the
        run_skill tool and the exact call of each command in its prompt; each command gets a copy of the run's assets
        and its results are copied to the output folder you pick when the run starts.</p>
      ${missing.length ? `<p class="small text-warning">Not a sub-agent skill in the library: ${missing.map(esc).join(', ')}. Untick them or the save is refused.
        ${missing.map(id => `<label class="small"><input type="checkbox" data-skill="${esc(id)}" checked> ${esc(id)}</label>`).join(' ')}</p>` : ''}
      ${groups || '<p class="small text-muted">No skills found in library/skills-for-agents/squad or /subagents.</p>'}
    </details>`;
  }

  /** The run's folders: asked in two windows when a run with skills starts; shows what the last run used. */
  function runFoldersField(draft) {
    const uses = draft.members.some(member => member.skills?.length);
    const last = state.runPaths;
    const files = last?.files || [];
    const list = files.length
      ? `<ul class="small sf-assets">${files.slice(0, 12).map(file => `<li>${esc(file.path)} <span class="text-muted">(${file.bytes} bytes)</span></li>`).join('')}
          ${files.length > 12 ? `<li class="text-muted">… and ${files.length - 12} more</li>` : ''}</ul>`
      : '';
    const assets = !last?.assets ? 'none'
      : `<code>${esc(last.assets)}</code>${last.assets_exists ? ` (${files.length} file${files.length === 1 ? '' : 's'})` : ' <span class="text-warning">(no longer exists)</span>'}`;
    const lastRun = last?.output
      ? `<p class="small">Last run: output to <code>${esc(last.output)}</code>; assets: ${assets}</p>${list}`
      : '<p class="small text-muted">No run has chosen its folders yet.</p>';
    return `<h4>Run folders</h4>
      <p class="small text-muted sf-field-hint">${uses
        ? 'When a run starts, one window asks where its output goes, then another asks for the path of the assets the agents build with (prefilled with the last one; it can be left empty).'
        : 'Used by sub-agents with skills: each run then asks for its output folder and the path of its assets.'}</p>
      ${uses ? lastRun : ''}`;
  }

  /** The agent's micro agents, listed with their colour, plus a picker that attaches to exactly this agent. */
  function microField(agent, isLead) {
    if (agent.programmatic) return '';
    const list = state.draft.micro?.[agent.agent_id] || [];
    const options = Object.values(state.microDefs).sort((a, b) => a.name.localeCompare(b.name))
      .map(d => `<option value="${esc(d.id)}" title="${esc(d.focus)}">${esc(d.name)} (${esc(d.role)})</option>`).join('');
    const dot = id => `<span class="sf-micro-dot" style="background:${microColor(id)}"></span>`;
    const rows = list.map((entry, index) => {
      const ids = Array.isArray(entry) ? entry : [entry];
      return `<li>${ids.map(id => `${dot(id)}<span title="${esc(state.microDefs[id]?.focus || 'unknown micro agent')}">${esc(microName(id))}</span>`).join(' <span class="text-muted">∥</span> ')}
        <button class="btn btn-sm" type="button" data-act="micro-detach-at" data-target="${esc(agent.agent_id)}" data-index="${index}" title="Detach">✕</button></li>`;
    }).join('');
    const picker = isLead
      ? `<div class="sf-micro-pick"><select class="form-select" data-micro-pair="0" aria-label="First micro agent of the pair"><option value="">First…</option>${options}</select>
          <select class="form-select" data-micro-pair="1" aria-label="Second micro agent of the pair"><option value="">Second…</option>${options}</select>
          <button class="btn btn-sm" type="button" data-act="micro-add-pair">Add pair</button></div>`
      : `<select class="form-select" data-micro-attach="${esc(agent.agent_id)}" aria-label="Attach a micro agent to ${esc(agent.name || agent.agent_id)}">
          <option value="">Attach a micro agent to ${esc(clip(agent.name || agent.agent_id, 24))}…</option>${options}</select>`;
    return `<details class="sf-tools sf-micro-field" open>
      <summary><strong class="small">Micro agents</strong> <span class="small text-muted">(${list.length}${isLead ? ' pairs' : ''})</span></summary>
      <p class="small text-muted">${isLead
        ? 'Pairs: after each sub-agent result, both run in parallel and you receive both answers and whether they agree.'
        : 'Each runs in parallel on this agent’s result after every turn; a checker’s fail sends it back with the reasons.'}</p>
      ${rows ? `<ul class="sf-micro-list">${rows}</ul>` : ''}
      ${picker}
    </details>`;
  }

  /** Whether the Prompt Starter window is showing this agent (its prompt is edited there then). */
  function inStarter(agent) {
    return starterShowing() && starterSession.squadId === state.draft?.id && starterSession.agentId === agent.agent_id;
  }

  function edgeForm(index) {
    const [from, to] = state.draft.edges[index] || [];
    if (!from) return '<p class="text-muted small">That edge no longer exists.</p>';
    return `<h3>Edge</h3><p>${esc(from)} → ${esc(to)}</p>
      <p class="small text-muted">After ${esc(from)} succeeds, the Lead may choose ${esc(to)} next.</p>
      <button class="btn btn-sm btn-danger" type="button" data-act="delete-selected"${editable() ? '' : ' disabled'}>Delete edge</button>`;
  }

  function renderInspector() {
    const draft = state.draft;
    if (!draft) { inspector.innerHTML = '<p class="text-muted small">Select a squad, or create one.</p>'; return; }
    const selection = state.selection;
    if (selection?.type === 'micro') {
      inspector.innerHTML = microForm(selection);
    } else if (selection?.type === 'edge') {
      inspector.innerHTML = edgeForm(selection.index);
    } else if (selection?.type === 'node' && (selection.id === START || selection.id === FINISH)) {
      inspector.innerHTML = selection.id === START
        ? '<h3>START</h3><p class="small text-muted">Where every run begins. Its edges are the Lead\'s first choices.</p>'
        : '<h3>FINISH</h3><p class="small text-muted">The Lead may finish as "complete" only after a step that has an edge here. It can always stop as "blocked".</p>';
    } else if (selection?.type === 'node' && agentById(selection.id)) {
      const { agent, isLead } = agentById(selection.id);
      inspector.innerHTML = agentForm(agent, isLead);
    } else if (!draft.lead && !draft.readOnly) {
      inspector.innerHTML = `${squadForm()}<p class="small text-warning">This squad has no Lead. Click "+ Add Lead" on the canvas.</p>`;
    } else {
      inspector.innerHTML = squadForm();
    }
    inspector.querySelectorAll('input, select, textarea, button[data-act]').forEach(control => {
      if (control.dataset.act === 'delete-selected') return;
      if (!editable()) control.disabled = true;
    });
  }

  function microForm(selection) {
    const entry = state.draft.micro?.[selection.target]?.[selection.index];
    if (!entry) return '<p class="small text-muted">This micro agent is no longer attached.</p>';
    const ids = Array.isArray(entry) ? entry : [entry];
    const pair = ids.length === 2;
    const card = id => {
      const d = state.microDefs[id];
      if (!d) return `<div class="sf-micro-card"><strong>${esc(id)}</strong><p class="small text-danger">Unknown micro agent: no definition with this id.</p></div>`;
      return `<div class="sf-micro-card" style="border-left-color:${microColor(id)}"><div><strong>${esc(d.name)}</strong> <span class="small text-muted">${esc(d.role)} · ${esc(d.scope)}</span></div>
        <p class="small">${esc(d.focus)}</p>
        <p class="small text-muted">Input: ${esc(d.input)} (up to ${d.max_items}) · Tools: ${d.tools.length ? esc(d.tools.join(', ')) : 'none'} ·
          Model: ${esc(d.model)} · Policy: ${d.policy.attempts} attempts, then ${esc(d.policy.on_exhausted)}</p>
        <button class="btn btn-sm" type="button" data-act="micro-edit" data-micro-id="${esc(id)}">View / edit YAML, test</button></div>`;
    };
    return `<h3>${pair ? 'Micro pair' : 'Micro agent'}</h3>
      <p class="small text-muted">${pair
        ? `Given to the Lead as one step: both run in parallel on the Lead's task, and the Lead receives both answers and whether they agree.`
        : `Attached to <strong>${esc(nameOf(selection.target))}</strong>: after each of its turns, its micro agents run in parallel on its result. A checker's fail sends it back with the reasons; an editor's checked edit becomes the work.`}</p>
      ${ids.map(card).join('')}
      <button class="btn btn-sm btn-danger" type="button" data-act="micro-detach">Detach</button>`;
  }

  function selectedAgent() {
    const selection = state.selection;
    return selection?.type === 'node' ? agentById(selection.id) : null;
  }

  inspector.addEventListener('change', event => {
    const select = event.target.closest('[data-micro-attach]');
    if (!select || !select.value || !state.draft || !editable()) return;
    attachMicroNow(select.value, select.dataset.microAttach);
  });

  inspector.addEventListener('input', event => {
    if (event.target.closest('[data-micro-attach], [data-micro-pair]')) return;  // handled on change
    const target = event.target;
    const draft = state.draft;
    if (!draft || !editable()) return;
    if (target.dataset.squadField) {
      draft[target.dataset.squadField] = target.value;
      if (target.dataset.squadField !== 'description') syncAgentList();
      markDirty();
      return;
    }
    if (target.dataset.limit) {
      const value = target.value === '' ? null : Number(target.value);
      if (value === null) delete draft.limits[target.dataset.limit];
      else draft.limits[target.dataset.limit] = value;
      markDirty();
      return;
    }
    const found = selectedAgent();
    if (!found) return;
    const { agent, isLead } = found;
    if (target.dataset.nodeSetting) {
      agent[target.dataset.nodeSetting] = target.value === '' ? null : Number(target.value);
      markDirty();
    } else if (target.dataset.agentField && target.dataset.agentField !== 'agent_id') {
      if (target.dataset.agentField === 'prompt' && inStarter(agent)) return;  // edited in the window
      if (['name', 'description'].includes(target.dataset.agentField)) {
        // The server refuses "quotes", backslashes and line breaks here: swap them as they are typed.
        const edit = safeLabelEdit(target.value, target.selectionStart ?? target.value.length);
        if (edit) { target.value = edit.value; target.setSelectionRange(edit.caret, edit.caret); }
      }
      agent[target.dataset.agentField] = target.value;
      if (!isLead && ['name', 'description'].includes(target.dataset.agentField)) syncAgentList();
      if (['name', 'description'].includes(target.dataset.agentField)) pushMetaToStarter(agent, 400);
      if (target.dataset.agentField === 'name') renderCanvas();
      markDirty();
    }
  });

  inspector.addEventListener('change', event => {
    const target = event.target;
    const found = selectedAgent();
    if (!found || !editable()) return;
    const { agent, isLead } = found;
    if (target.dataset.orderStep) {
      if (target.value === 'out') {
        takeOut(state.draft, agent.agent_id);
        state.draft.layout[agent.agent_id] = { x: at(agent.agent_id).x, y: CANVAS.height - 60 };
        orderChanged(`${nameOf(agent.agent_id)} is out of the pipeline; the steps around it are joined.`);
      } else {
        moveStep(agent.agent_id, Number(target.value));
      }
      inspector.querySelector('[data-order-step]')?.focus();
      return;
    }
    if (target.dataset.skill) {
      toggleSkill(agent, target.dataset.skill, target.checked);
      const count = inspector.querySelector('.sf-skills-count');
      if (count) count.textContent = `Skills (${agent.skills.length})`;
      renderCanvas();
      markDirty();
      return;
    }
    if (target.dataset.tool) {
      agent.tools = target.checked
        ? [...new Set([...agent.tools, target.dataset.tool])]
        : agent.tools.filter(tool => tool !== target.dataset.tool);
      if (!isLead) syncAgentList();
      pushMetaToStarter(agent);
      inspector.querySelector('.sf-tools-count').textContent = `Tools (${agent.tools.length})`;
      renderCanvas();
      markDirty();
      syncToolsSection(agent);
    } else if (target.dataset.agentField === 'agent_id' && !idLockReason(state.draft, agent)) {
      const problem = changeAgentId(agent.agent_id, target.value);
      if (problem) {
        say(problem, 'warning');
        target.value = agent.agent_id;
      }
    }
  });

  inspector.addEventListener('click', async event => {
    const act = event.target.closest('button')?.dataset.act;
    if (!act || act === 'delete-selected') return;
    if (act === 'micro-edit') { openMakerFor(event.target.closest('button').dataset.microId); return; }
    if (act === 'view-skill') { openSkillCode(event.target.closest('button').dataset.skillId); return; }
    if (act === 'micro-detach-at' && editable()) {
      const button = event.target.closest('button');
      detachMicro(state.draft, button.dataset.target, Number(button.dataset.index));
      markDirty();
      syncMicroWiring();
      renderCanvas();
      renderInspector();
      say('Detached.');
      return;
    }
    if (act === 'micro-add-pair' && editable()) {
      const [first, second] = [0, 1].map(n => inspector.querySelector(`[data-micro-pair="${n}"]`)?.value || '');
      if (!first || !second) { say('Pick both micro agents of the pair.', 'warning'); return; }
      try {
        attachPair(state.draft, first, second);
        say(`The Lead got the pair ${microName(first)} + ${microName(second)}: both run in parallel and the Lead receives both.`);
        markDirty();
      } catch (error) {
        say(error.message, 'warning');
      }
      renderCanvas();
      renderInspector();
      return;
    }
    if (act === 'micro-detach' && state.selection?.type === 'micro' && editable()) {
      detachMicro(state.draft, state.selection.target, state.selection.index);
      state.selection = null;
      markDirty();
      syncMicroWiring();
      renderCanvas();
      renderInspector();
      say('Detached.');
      return;
    }
    const found = selectedAgent();
    if (!found) return;
    const { agent, isLead } = found;
    if (act === 'view-code') { openStepCode(agent); return; }
    if (act === 'delete-agent') { deleteAgent(agent.agent_id); return; }
    if (act === 'new-tool') {
      event.preventDefault();  // the button sits in the Tools summary: do not fold the list as well
      openToolWizard(agent.agent_id);
      return;
    }
    if (act === 'edit-here') {
      closeStarter();
      renderInspector();
      inspector.querySelector('[data-agent-field="prompt"]')?.focus();
      return;
    }
    if (act === 'load-template') await loadTemplate(agent, isLead);
    if (act === 'open-starter') openStarter(agent, isLead);
    if (act === 'refresh-agents') {
      syncAgentList();
      if (!/## Squad Agents|\[SQUAD AGENTS\]/.test(agent.prompt)) say('The Lead prompt has no "## Squad Agents" section to update.', 'warning');
      markDirty();
    }
  });

  /** The Lead or sub-agent template, filled with the squad's own values (the rest stays as [VARIABLES]). */
  async function templatePrompt(agent, isLead) {
    state.defaults ||= await Api.getStarterDefaults();
    const template = state.defaults[isLead ? 'lead' : 'lead_subagent']?.prompt;
    if (!template) throw new Error('This server does not offer the Lead templates yet.');
    return fillTemplate(stripFrontmatter(template), state.draft, agent);
  }

  async function loadTemplate(agent, isLead) {
    try {
      const filled = await templatePrompt(agent, isLead);
      if (agent.prompt.trim() && !confirm('Replace the current prompt with the template?')) return;
      agent.prompt = filled;
      renderInspector();
      markDirty();
      say('Template loaded. Fill the remaining [VARIABLES] here or in the Prompt Starter.');
    } catch (error) {
      say(`Could not load the template: ${error.message}`, 'danger');
    }
  }

  function starterShowing() {
    return Boolean(starter && starterSession && starter.isDraftOpen());
  }

  /** End the Prompt Starter session (its window closes); its last edits are passed back first. */
  function closeStarter() {
    clearTimeout(metaTimer);
    if (starterShowing()) starter.closeDraft();
    starterSession = null;
  }

  function agentFields(agent) {
    return { prompt: agent.prompt, name: agent.name, description: agent.description, tools: [...agent.tools] };
  }

  /**
   * Open an agent's prompt in the pop-out Prompt Starter window, or switch the open window to it. Its
   * current prompt is loaded (a new agent with no prompt gets the template filled with its name), with
   * its name, role and tools as frontmatter so tools can be added there. What is typed there comes back
   * by itself, so switching agents or closing the window never loses anything.
   */
  function openStarter(agent, isLead) {
    const draft = state.draft;
    const name = agent.name || agent.agent_id;
    if (inStarter(agent)) { starter.focus(); return; }
    starter ||= createPromptStarter(container);
    clearTimeout(metaTimer);
    starter.flush?.();  // the previous agent's last edits go to that agent before the switch
    starterSession = { squadId: draft.id, agentId: agent.agent_id, name, last: agentFields(agent) };
    const opening = starter.open({
      popout: true,
      draft: {
        template: isLead ? 'lead' : 'lead_subagent',
        text: agent.prompt,
        values: isLead
          ? { 'AGENT NAME': agent.name, 'AGENT ID': agent.agent_id, 'DESCRIPTION': agent.description,
              'SQUAD NAME': draft.name, 'SQUAD OBJECTIVE': draft.objective, 'SQUAD AGENTS': squadAgentsText(draft) }
          : { 'SUB-AGENT NAME': agent.name, 'SUB-AGENT ID': agent.agent_id },
        meta: { id: agent.agent_id, name: agent.name, description: agent.description, tools: [...agent.tools] },
        onChange: fromStarter,
        onSave: saveFromStarter,
        onNewTool: () => openToolWizard(starterSession?.agentId),
        onClose: starterClosed,
      },
    });
    renderInspector();  // the prompt is edited in the window now
    Promise.resolve(opening).then(() => {
      if (disposed || starterSession?.agentId !== agent.agent_id) return;
      say(starter.isPoppedOut()
        ? `Editing ${name} in the Prompt Starter window. What you type there comes back here by itself.`
        : 'Pop-ups are blocked for this site, so the Prompt Starter opened over the builder. Allow pop-ups to keep it in its own window beside the canvas.',
      starter.isPoppedOut() ? '' : 'warning');
    });
  }

  /** The Prompt Starter window was closed (from the window itself, or by the builder). */
  function starterClosed() {
    starterSession = null;
    clearTimeout(metaTimer);
    if (!disposed && state.draft) renderInspector();
  }

  function sameList(a, b) {
    return a.length === b.length && a.every((item, index) => item === b[index]);
  }

  /**
   * Fields edited in a starter (prompt, name, description, tools), applied to an agent. The Lead's agent
   * list always follows the current members, and a sub-agent's name, role or tools update that list.
   * Returns the fields that changed.
   */
  function applyAgentFields(agent, isLead, fields) {
    const changed = [];
    if (typeof fields.prompt === 'string' && fields.prompt !== agent.prompt) {
      agent.prompt = isLead ? refreshSquadAgents(fields.prompt, state.draft) : fields.prompt;
      changed.push('prompt');
    }
    const name = typeof fields.name === 'string' ? safeLabel(fields.name).trim() : '';
    if (name && name !== agent.name) {
      agent.name = name;
      changed.push('name');
    }
    const description = typeof fields.description === 'string' ? safeLabel(fields.description) : null;
    if (description !== null && description !== agent.description) {
      agent.description = description;
      changed.push('description');
    }
    if (Array.isArray(fields.tools)) {
      const tools = fields.tools.filter(tool => tool !== 'call_subagent');
      if (!sameList(tools, agent.tools)) {
        agent.tools = tools;
        changed.push('tools');
      }
    }
    // Tool-use settings (sub-agents only): remembered as touched so the save writes them, even when off.
    if (!isLead) {
      const settings = [['remindEveryTurn', 'boolean'], ['toolReminder', 'string'], ['requireToolCall', 'boolean']];
      for (const [key, type] of settings) {
        if (typeof fields[key] === type && fields[key] !== agent[key]) {
          agent[key] = fields[key];
          agent.toolSettingsTouched = true;
          if (!changed.includes('tool-use')) changed.push('tool-use');
        }
      }
    }
    if (!changed.length) return changed;
    if (!isLead && changed.some(field => field !== 'prompt' && field !== 'tool-use')) syncAgentList();
    renderCanvas();
    const showing = state.selection?.type === 'node' && state.selection.id === agent.agent_id;
    if (showing && !inspector.contains(document.activeElement)) renderInspector();
    else if (showing) {
      const area = inspector.querySelector('[data-agent-field="prompt"]');
      if (area) area.value = agent.prompt;
    }
    markDirty();
    return changed;
  }

  /**
   * Edits passed back from the Prompt Starter: apply only the fields that changed there since the last
   * hand-back, to whichever agent has that id now (it still works after a save rebuilt the draft).
   */
  function fromStarter(result) {
    const session = starterSession;
    if (disposed || !session || state.draft?.id !== session.squadId) return;
    const found = agentById(session.agentId);
    if (!found) return;
    const last = session.last;
    const fields = {};
    if (typeof result.prompt === 'string' && result.prompt !== last.prompt) fields.prompt = result.prompt;
    if (typeof result.name === 'string' && result.name !== last.name) fields.name = result.name;
    if (typeof result.description === 'string' && result.description !== last.description) fields.description = result.description;
    if (Array.isArray(result.tools) && !sameList(result.tools, last.tools)) fields.tools = result.tools;
    session.last = {
      prompt: typeof result.prompt === 'string' ? result.prompt : last.prompt,
      name: typeof result.name === 'string' ? result.name : last.name,
      description: typeof result.description === 'string' ? result.description : last.description,
      tools: Array.isArray(result.tools) ? [...result.tools] : last.tools,
    };
    if (applyAgentFields(found.agent, found.isLead, fields).length) session.name = found.agent.name || found.agent.agent_id;
  }

  /**
   * Open the Squad Prompt Starter on an agent (or switch it to that agent). The pop-out Prompt Starter
   * lets go first, so one prompt is never edited in two places.
   */
  function openSquadStarter(agentId) {
    if (!state.draft || !editable()) return;
    if (starterShowing()) closeStarter();
    squadStarter ||= createSquadStarter(container, {
      getDraft: () => state.draft,
      getTools: () => state.tools,
      getModels: () => ({ models: state.models, default: state.defaultModel }),
      onChange: (id, fields) => {
        const found = agentById(id);
        if (found && editable()) applyAgentFields(found.agent, found.isLead, fields);
      },
      onSquadChange: fields => {
        if (!editable()) return;
        if (typeof fields.objective === 'string') state.draft.objective = fields.objective;
        markDirty();
      },
      onSave: saveFromStarter,
      onRenameAgent: (oldId, newId) => changeAgentId(oldId, newId),
      onAddNovousStep: id => addNovousStepNow(id),
      onNewTool: id => openToolWizard(id),
      templatePrompt: async id => {
        const found = agentById(id);
        if (!found) throw new Error('That agent is no longer in the squad.');
        return templatePrompt(found.agent, found.isLead);
      },
      onClose: () => {
        if (disposed || !state.draft) return;
        renderCanvas();
        renderInspector();
      },
    });
    squadStarter.open(agentId).catch(error => say(`Could not open the Squad Prompt Starter: ${error.message}`, 'danger'));
  }

  /** The inspector changed the agent's name, role or tools: show it in the window too. */
  function pushMetaToStarter(agent, delay = 0) {
    if (!inStarter(agent)) return;
    clearTimeout(metaTimer);
    metaTimer = setTimeout(() => {
      if (!inStarter(agent)) return;
      const meta = { name: agent.name, description: agent.description, tools: [...agent.tools] };
      const updating = starter.updateDraftMeta(meta);  // passes the window's own edits back first
      starterSession.last = { ...starterSession.last, ...meta };
      Promise.resolve(updating).catch(() => {});
    }, delay);
  }

  /** "Save squad" in the Prompt Starter window: save now, or say why the squad cannot be saved yet. */
  async function saveFromStarter() {
    if (disposed || !state.draft) return { ok: false, message: 'Open the squad in the builder first.' };
    if (!editable()) return { ok: false, message: 'This squad cannot be saved from here.' };
    if (!state.dirty) return { ok: true, message: 'Nothing has changed since the last save.' };
    const { errors } = checkDraft(state.draft);
    if (errors.length) {
      await saveDraftNow();
      return {
        ok: false,
        message: `Kept as a draft; the squad can't be saved yet: ${errors[0]}${errors.length > 1
          ? ` (+${errors.length - 1} more, listed in the builder)` : ''}`,
      };
    }
    const ok = await save();
    return { ok, message: ok ? 'Saved.' : statusLine.textContent };
  }

  // --- View Python code: what a Novous step runs, read-only, one tab per file -----------------------
  function openStepCode(agent) {
    const step = NOVOUS_STEPS[agent.agent_id];
    const name = step ? step.name : (agent.name || agent.agent_id);
    return openCodeDialog(`Python code: ${name}`, () => Api.getNovousStepCode(agent.agent_id));
  }

  /** A skill's SKILL.md, test cases and scripts, read-only. */
  function openSkillCode(skillId) {
    const skill = allSkills().find(item => item.id === skillId);
    return openCodeDialog(`Skill: ${skill ? skill.name : skillId}`, () => Api.getSkillCode(skillId));
  }

  async function openCodeDialog(title, load) {
    if (container.querySelector('.sf-code-dialog')) return;
    const name = title;
    const dialog = document.createElement('dialog');
    dialog.className = 'sf-tool-dialog sf-code-dialog';  // sf-tool-dialog: the builder's click handler ignores it
    dialog.setAttribute('aria-label', name);
    dialog.innerHTML = `<header class="sf-tool-dialog-head"><h3>${esc(name)}</h3>
        <span class="small text-muted" data-role="code-note">Loading…</span>
        <span class="sf-spacer"></span>
        <button class="btn btn-sm" type="button" data-role="copy-code" disabled title="Copy the shown file">Copy</button>
        <button class="btn btn-sm" type="button" data-role="close-code">Close</button></header>
      <div class="sf-code-tabs" role="tablist" data-role="code-tabs"></div>
      <div class="sf-code-body" data-role="code-body"></div>`;
    container.append(dialog);
    let editor = null;
    let monacoApi = null;
    let files = [];
    let shown = 0;
    const body = dialog.querySelector('[data-role="code-body"]');
    const close = () => { if (dialog.open) dialog.close(); };
    dialog.addEventListener('close', () => { editor?.dispose(); dialog.remove(); });
    dialog.querySelector('[data-role="close-code"]').addEventListener('click', close);
    dialog.showModal();

    const show = index => {
      shown = index;
      dialog.querySelectorAll('.sf-code-tab').forEach((tab, i) => tab.setAttribute('aria-selected', String(i === index)));
      const code = files[index]?.code || '';
      if (editor) {
        editor.setValue(code);
        const language = /\.md$/i.test(files[index]?.path || '') ? 'markdown' : 'python';
        if (monacoApi && editor.getModel()) monacoApi.editor.setModelLanguage(editor.getModel(), language);
      }
      else body.innerHTML = `<pre class="sf-code-pre"><code>${esc(code)}</code></pre>`;
    };
    dialog.querySelector('[data-role="code-tabs"]').addEventListener('click', event => {
      const tab = event.target.closest('.sf-code-tab');
      if (tab) show(Number(tab.dataset.index));
    });
    dialog.querySelector('[data-role="copy-code"]').addEventListener('click', async () => {
      try {
        await navigator.clipboard.writeText(files[shown]?.code || '');
        say(`Copied ${files[shown]?.path}.`);
      } catch (error) {
        say(`Could not copy: ${error.message}`, 'warning');
      }
    });

    try {
      const detail = await load();
      if (!dialog.isConnected) return;
      files = detail.files || [];
      dialog.querySelector('[data-role="code-note"]').textContent = detail.note || '';
      dialog.querySelector('[data-role="code-tabs"]').innerHTML = files.map((file, index) =>
        `<button class="sf-code-tab" type="button" role="tab" data-index="${index}" aria-selected="false">${esc(file.path)}</button>`).join('');
      dialog.querySelector('[data-role="copy-code"]').disabled = !files.length;
      try {
        const { loadMonaco } = await import('../codebuilder/codebuilder_editor.js');
        const monaco = await loadMonaco();
        if (!dialog.isConnected) return;
        monacoApi = monaco;
        body.replaceChildren();
        // A viewer: the editing helpers are off (their pending work also made quick tab switches
        // reject with Monaco's "Canceled").
        editor = monaco.editor.create(body, {
          value: '', language: 'python', readOnly: true, domReadOnly: true, theme: 'vs-dark', automaticLayout: true,
          minimap: { enabled: false }, scrollBeyondLastLine: false, fontSize: 13, wordWrap: 'off',
          fontFamily: "'Cascadia Code', 'Fira Code', Consolas, monospace", ariaLabel: name,
          occurrencesHighlight: 'off', selectionHighlight: false, quickSuggestions: false, hover: { enabled: false },
          links: false, codeLens: false, contextmenu: false, renderValidationDecorations: 'off',
        });
      } catch {
        editor = null;  // no Monaco: plain, read-only text
      }
      show(0);
    } catch (error) {
      if (!dialog.isConnected) return;
      dialog.querySelector('[data-role="code-note"]').textContent = '';
      body.innerHTML = `<p class="small text-danger">Could not load the code: ${esc(error.message)}</p>`;
    }
  }

  // --- New tool: the Tool Builder's wizard in a dialog; the tool it makes goes to the agent --------
  async function openToolWizard(agentId) {
    const found = agentId ? agentById(agentId) : null;
    if (!found || !editable() || container.querySelector('.sf-tool-dialog')) return;
    const name = found.agent.name || agentId;
    const dialog = document.createElement('dialog');
    dialog.className = 'sf-tool-dialog';
    dialog.setAttribute('aria-label', `New tool for ${name}`);
    dialog.innerHTML = `<header class="sf-tool-dialog-head"><h3>New tool for ${esc(name)}</h3>
        <span class="small text-muted">When the tool is promoted it is given to ${esc(name)}.</span>
        <span class="sf-spacer"></span>
        <button class="btn btn-sm" type="button" data-act="close-tool-dialog">Close</button></header>
      <div class="sf-tool-dialog-body" data-role="tool-wizard"><p class="small text-muted">Loading the Tool Builder…</p></div>`;
    container.append(dialog);
    const close = () => { if (dialog.open) dialog.close(); dialog.remove(); };
    dialog.addEventListener('close', () => dialog.remove());
    dialog.querySelector('[data-act="close-tool-dialog"]').addEventListener('click', close);
    dialog.showModal();
    try { window.focus(); } catch { /* the browser decides */ }
    say(`The Tool Builder is open for ${name}.`);
    try {
      const { renderToolWizard } = await import('../tool_wizard.js');
      if (!dialog.isConnected) return;
      renderToolWizard(dialog.querySelector('[data-role="tool-wizard"]'), {
        onCancel: close,
        onPromoted: result => attachNewTool(agentId, result?.name),
        finishLabel: `Done — attached to ${name}`,
        onFinish: close,
      });
    } catch (error) {
      dialog.querySelector('[data-role="tool-wizard"]').innerHTML =
        `<p class="small text-danger">Could not open the Tool Builder: ${esc(error.message)}</p>`;
    }
  }

  /** A tool was promoted in the wizard: add it to the agent (saved with the squad) and to the window. */
  async function attachNewTool(agentId, toolName) {
    if (!toolName) return;
    try { state.tools = (await Api.getTools()).tools || state.tools; } catch { /* keep the list we have */ }
    if (disposed) return;
    const found = agentById(agentId);
    if (!found) { say(`Made ${toolName}, but ${agentId} is no longer in the squad.`, 'warning'); return; }
    const { agent, isLead } = found;
    if (!agent.tools.includes(toolName)) agent.tools = [...agent.tools, toolName];
    if (!isLead) syncAgentList();
    pushMetaToStarter(agent);
    renderCanvas();
    renderInspector();
    markDirty();
    squadStarter?.refresh();
    say(`Made ${toolName} and gave it to ${agent.name || agentId}. Save the squad to keep it.`, 'success');
  }

  // --- Actions ------------------------------------------------------------------------------------
  function deleteSelected() {
    const draft = state.draft;
    const selection = state.selection;
    if (!draft || !selection || !editable()) return;
    if (selection.type === 'node') {
      if (agentById(selection.id)) deleteAgent(selection.id);
      else say('START and FINISH are part of every pipeline and cannot be deleted.', 'warning');
      return;
    }
    if (selection.type !== 'edge') return;
    removeEdge(draft, selection.index);
    state.selection = null;
    renderCanvas();
    renderInspector();
    markDirty();
  }

  /** Delete the Lead or a sub-agent from the draft. Its file goes to the trash only when the squad is saved. */
  function deleteAgent(id) {
    const draft = state.draft;
    const found = draft && editable() ? agentById(id) : null;
    if (!found) return;
    const { agent, isLead } = found;
    const label = `${isLead ? 'the Lead ' : ''}"${agent.name || agent.agent_id}"`;
    let question = '';
    if (agent.programmatic) question = `Remove the step ${label} from this squad?`;
    else if (agent.exists) question = `Delete ${label}? It leaves the squad now. ${deleteNote(agent, isLead)}`;
    else if (String(agent.prompt || '').trim()) question = `Delete ${label}? Its unsaved prompt is lost.`;
    if (question && !confirm(question)) return;
    if (starterSession?.squadId === draft.id && starterSession.agentId === id) closeStarter();
    removeAgent(draft, id);
    if (!isLead) syncAgentList();
    if (state.connectFrom === id) state.connectFrom = null;
    state.selection = null;
    renderCanvas();
    renderInspector();
    markDirty();
    say(isLead
      ? 'Lead deleted. Click "+ Add Lead" on the canvas to give the squad a new one, then save.'
      : `Deleted ${agent.name || agent.agent_id}; the steps around it are joined. Save to apply.`);
    svg.focus();
  }

  function addLeadNow() {
    if (!editable() || state.draft.lead) return;
    const lead = addLead(state.draft);
    state.selection = { type: 'node', id: lead.agent_id };
    renderCanvas();
    renderInspector();
    markDirty();
    say('Added a new Lead. Use "Load template" to start its prompt.');
  }

  function savedMessage(files) {
    const trashed = files.filter(file => file.trash).map(file => file.file);
    const kept = files.filter(file => file.kept).map(file => `${file.file} (${file.kept})`);
    return ['Saved. The Lead, its sub-agents and the pipeline are in the squad folder.',
      trashed.length ? `Moved to library/.trash: ${trashed.join(', ')}.` : '',
      kept.length ? `Kept: ${kept.join('; ')}.` : ''].filter(Boolean).join(' ');
  }

  async function save() {
    if (starterShowing()) starter.flush();  // the window's last edits are part of the squad
    squadStarter?.flush();
    const draft = state.draft;
    const { errors } = checkDraft(draft);
    if (errors.length) { say('Fix the problems listed under the canvas first.', 'danger'); return false; }
    state.busy = true;
    renderToolbar();
    say('Saving…');
    // A draft save still on its way must not land after the save has removed the draft.
    clearTimeout(draftTimer);
    draftTimer = null;
    if (draftInFlight) await draftInFlight;
    try {
      const detail = await Api.saveSquadFolder(draft.id, savePayload(draft));
      if (disposed) return false;
      Object.assign(state, { detail, draft: draftFromDetail(detail), dirty: false, busy: false, restored: null });
      const keep = state.selection;
      state.selection = keep?.type === 'node' && agentById(keep.id) ? keep : null;
      await loadFolders();
      renderAll();
      squadStarter?.refresh();
      say(savedMessage(detail.removed_files || []), 'success');
      return true;
    } catch (error) {
      state.busy = false;
      renderToolbar();
      say(`Not saved: ${error.message}. Your changes are kept as a draft.`, 'danger');
      scheduleDraftSave();
      return false;
    }
  }

  async function testRun() {
    const draft = state.draft;
    if (state.dirty) {
      if (!confirm('Save the squad before running it?')) return;
      if (!(await save())) return;
    }
    const query = prompt(`What should ${state.draft.name} work on?`);
    if (!query || !query.trim()) return;
    try {
      const started = await Api.startOrchestrationRun(draft.id, query.trim());
      say(`Running (${started.trace_id.slice(0, 14)}…). The scratchpad follows it live.`);
      openSquadScratchpad(started.trace_id, { view: 'context' });
    } catch (error) {
      say(`Could not start the run: ${error.message}`, 'danger');
    }
  }

  container.addEventListener('click', async event => {
    const button = event.target.closest('button');
    if (!button || inspector.contains(button) && button.dataset.act !== 'delete-selected') return;
    if (button.closest('.sf-tool-dialog')) return;  // the Tool Builder's own buttons
    const act = button.dataset.act;
    if (button.dataset.folder) { await selectFolder(button.dataset.folder); return; }
    if (button.dataset.delete) {
      const name = button.dataset.name || button.dataset.delete;
      if (!confirm(`Delete squad "${name}"? Its folder, including its agent files, moves to library/.trash.`)) return;
      try {
        if (state.selectedId === button.dataset.delete) {
          closeStarter();
          squadStarter?.close();
          clearTimeout(draftTimer);
          draftTimer = null;
          if (draftInFlight) await draftInFlight;
        }
        await Api.deleteSquad(button.dataset.delete);
        if (state.selectedId === button.dataset.delete) {
          Object.assign(state, { selectedId: null, detail: null, draft: null, dirty: false, selection: null, restored: null });
        }
        await loadFolders();
        renderAll();
        say(`Deleted "${name}".`);
      } catch (error) {
        say(`Could not delete: ${error.message}`, 'danger');
      }
      return;
    }
    if (act === 'show-new') { newForm.classList.remove('hidden'); newForm.querySelector('[name="name"]').focus(); }
    if (act === 'cancel-new') { newForm.classList.add('hidden'); newForm.reset(); }
    // Needs no squad: it tests one micro agent on its own.
    if (act === 'micro-test') { openMicroToolTest(container, { models: state.models, defaultModel: state.defaultModel }); return; }
    if (!state.draft) return;
    if (act === 'discard-draft') { await discardDraft(); return; }
    if (act === 'convert') {
      state.draft.convertible = false;
      state.draft.pattern = 'lead';
      renderAll();
      markDirty();
      say('Switched to the Lead pattern. Give the Lead a Lead prompt, then save.');
    }
    if (act === 'add-member' && editable()) {
      const member = addMember(state.draft);
      state.selection = { type: 'node', id: member.agent_id };
      syncAgentList();
      renderCanvas();
      renderInspector();
      markDirty();
      say('Added a sub-agent. Connect it into the pipeline and give it a prompt.');
    }
    if (act === 'connect' && editable()) {
      state.connectMode = !state.connectMode;
      state.connectFrom = null;
      renderToolbar();
      renderCanvas();
      say(state.connectMode ? 'Connect: click a step, then the step that may follow it. Press Connect again when done.' : '');
    }
    if (act === 'delete-selected') deleteSelected();
    if (act === 'layout' && editable()) {
      autoLayout(state.draft, true);
      renderCanvas();
      markDirty();
    }
    if (act === 'save' && editable()) await save();
    if (act === 'test-run') await testRun();
    if (act === 'squad-starter' && editable()) {
      const remembered = lastSquadStarterAgent(state.draft.id);
      const selected = state.selection?.type === 'node' && agentById(state.selection.id) ? state.selection.id : '';
      openSquadStarter(agentById(remembered) ? remembered : selected || state.draft.lead?.agent_id || '');
    }
  });

  newForm.addEventListener('submit', async event => {
    event.preventDefault();
    const data = new FormData(newForm);
    const errorBox = $('new-error');
    try {
      const created = await Api.createSquad(String(data.get('name')).trim(), String(data.get('description')).trim());
      newForm.classList.add('hidden');
      newForm.reset();
      errorBox.textContent = '';
      await loadFolders();
      await selectFolder(created.squad.id);
    } catch (error) {
      errorBox.textContent = error.message;
    }
  });

  mounted = {
    // Leaving needs a question only when the latest work could not be kept as a draft.
    atRisk: () => state.dirty && draftSaveFailed,
    dispose() {
      if (starterShowing()) starter.flush();  // the window's last edits go into the draft
      squadStarter?.flush();
      if (draftTimer) saveDraftNow({ keepalive: true });
      clearTimeout(metaTimer);
      disposed = true;
      window.removeEventListener('beforeunload', onBeforeUnload);
      window.removeEventListener('pagehide', onPageHide);
      starter?.dispose();
      squadStarter?.dispose();
    },
  };

  renderAll();
  Promise.all([
    loadFolders(),
    Api.getTools().then(data => { state.tools = data.tools || []; }).catch(() => {}),
    Api.getModels().then(data => {
      state.models = (data.models || []).filter(model => !/embed/i.test(model));
      state.defaultModel = data.default || DEFAULT_MODEL_LABEL;
    }).catch(() => {}),
    Api.getRagBases().then(data => { state.knowledgeBases = data.bases || []; }).catch(() => {}),
    Api.listSkills().then(data => { state.skillCatalog = data.kinds || []; }).catch(() => {}),
  ]).then(() => {
    if (disposed) return;
    if (payload?.create) { newForm.classList.remove('hidden'); newForm.querySelector('[name="name"]').focus(); }
    else if (payload?.squadId) selectFolder(payload.squadId);
  }).catch(error => say(`Could not load squad folders: ${error.message}`, 'danger'));
}
