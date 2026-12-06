/**
 * Inventory: the tool catalog and registered tool library (view/edit code and prompt
 * descriptions, attach to agents, send to the Workbench, remove custom tools), the agents (*.md)
 * and sub-agents (*.yaml) of the library/ folder and its subfolders in one searchable page, plus management of the
 * library sources: extra folders/files (listed in library_paths.json / subagent_paths.json)
 * whose .md files load as agents and .yaml files as sub-agents.
 * The Micro agents section lists the micro agents (micro_agents component) with their tools and where
 * they are attached, and the micro tools only micro agents get. The Skills for agents section lists the
 * skills in library/skills-for-agents (squad_skills component) by kind and category, with their commands,
 * code and test cases.
 * Rendered both as the "Inventory" tab and by the standalone /inventory page.
 */
import { Api } from '../api.js';
import { esc, navigate, openInEditor } from '../shell.js';
import { openToolDialog } from '../tool_dialog.js';
import { groupTools, toolCategory } from '../tool_categories.js';
import { microColor } from '../micro/micro_colors.js';
import { openMicroMaker } from '../micro/micro_maker.js';
import { openMicroToolCode, openSkillCode } from '../micro/code_view.js';
import {
  addLibrarySource, folderGroups, folderSummary, loadLibrarySources, removeLibrarySource, sourceLabel, sourceSummary,
} from '../library_sources.js';

const LIBRARIES = {
  library: { title: 'Agent library', noun: 'agent', ext: '.md' },
  subagent: { title: 'Sub-agent library', noun: 'sub-agent', ext: '.yaml' },
};
const SECTIONS = [
  ['tools', 'Tools'],
  ['toollib', 'Tool library'],
  ['library', 'Agents'],
  ['subagent', 'Sub-agents'],
  ['micro', 'Micro agents'],
  ['skills', 'Skills for agents'],
  ['sources', 'Sources'],
];

// View choices survive re-renders and tab switches.
const view = { section: 'tools', search: '', toolFilter: 'all', openFolders: new Set() };

export function renderInventoryView(container, payload = null) {
  const standalone = payload?.standalone === true;
  if (SECTIONS.some(([id]) => id === payload?.section)) view.section = payload.section;
  container.innerHTML = `
    <div class="sq-page inv-page">
      <header class="sq-page-head">
        <div>
          <h2>Inventory</h2>
          <p class="text-muted">Every tool, agent and sub-agent Novous can use, and the folders the agent libraries load from.</p>
        </div>
        <button type="button" class="btn" data-act="sync" title="Rescan every library and clear the 'new' markers">Sync now</button>
      </header>
      <div class="inv-stats" data-role="stats" aria-live="polite"></div>
      <div class="sq-toolbar inv-toolbar">
        <div class="sq-segmented" role="radiogroup" aria-label="Inventory section">
          ${SECTIONS.map(([id, label]) => `
            <label><input type="radio" name="inv-section" value="${id}" ${view.section === id ? 'checked' : ''}>
              ${label} <span class="inv-count" data-count="${id}"></span></label>`).join('')}
        </div>
        <input class="form-input sq-search" type="search" placeholder="Search name, id, tool or path"
          value="${esc(view.search)}" aria-label="Search inventory">
      </div>
      <p class="small" data-role="status" role="status" aria-live="polite"></p>
      <div data-role="body"><p class="text-muted small">Loading inventory…</p></div>
    </div>`;

  const body = container.querySelector('[data-role="body"]');
  const stats = container.querySelector('[data-role="stats"]');
  const status = container.querySelector('[data-role="status"]');
  let data = null;

  function showStatus(message, kind = 'muted') {
    status.textContent = message;
    status.className = `small text-${kind}`;
  }

  async function load() {
    const [catalog, library, sources, micro, skills] = await Promise.all([
      Api.getTools(),
      Api.getToolLibrary(),
      loadLibrarySources(),
      Api.getMicroInventory().catch(error => ({ micro_agents: [], micro_tools: [], error: error.message })),
      Api.listSkills().catch(error => ({ kinds: [], error: error.message })),
    ]);
    data = {
      tools: catalog.tools || [],
      toolWarnings: catalog.warnings || [],
      libraryTools: new Map((library.tools || []).map(tool => [tool.name, tool])),
      library: sources.scans.library,
      subagent: sources.scans.subagent,
      sources: sources.sources,
      sourceErrors: sources.errors,
      configs: sources.configs,
      micro,
      skills,
      skillTests: data?.skillTests || {},  // { skill id: test result }, kept across reloads
    };
    render();
  }

  // --- Helpers -------------------------------------------------------------------

  const term = () => view.search.trim().toLowerCase();
  const matches = (...fields) => !term() || fields.flat().join(' ').toLowerCase().includes(term());

  function usersByTool() {
    const users = new Map();
    for (const kind of ['library', 'subagent']) {
      for (const entry of data[kind].definitions) {
        for (const tool of entry.tools) {
          if (!users.has(tool)) users.set(tool, []);
          users.get(tool).push(entry);
        }
      }
    }
    return users;
  }

  /** Agents a tool can be attached to (primary agents first; broken definitions skipped). */
  function attachableAgents(exclude) {
    const seen = new Set(exclude);
    const options = [];
    for (const [kind, label] of [['library', 'primary'], ['subagent', 'sub-agent']]) {
      for (const entry of data[kind].definitions) {
        if (entry.error || seen.has(entry.id)) continue;
        seen.add(entry.id);
        options.push(`<option value="${esc(entry.id)}">${esc(entry.name)} (${label})</option>`);
      }
    }
    return options.join('');
  }

  function editControl(path, label) {
    if (standalone) {
      return `<a class="btn btn-sm" href="/editor?path=${encodeURIComponent(path)}" aria-label="Edit ${esc(label)}">Edit</a>`;
    }
    return `<button type="button" class="btn btn-sm" data-act="edit" data-path="${esc(path)}" aria-label="Edit ${esc(label)}">Edit</button>`;
  }

  // --- Rendering -----------------------------------------------------------------

  function render() {
    const newCount = data.library.new.length + data.subagent.new.length;
    const counts = {
      tools: data.tools.length,
      toollib: data.libraryTools.size,
      library: data.library.count,
      subagent: data.subagent.count,
      micro: data.micro.micro_agents.length,
      skills: (data.skills.kinds || []).reduce((total, kind) => total + kind.categories.reduce((sum, category) => sum + category.skills.length, 0), 0),
      sources: data.sources.filter(source => !source.builtin).length,
    };
    stats.innerHTML = [
      [data.tools.length, 'tools'],
      [data.tools.filter(tool => data.libraryTools.has(tool.name)).length, 'in tool library'],
      [data.library.count, 'agents'],
      [data.subagent.count, 'sub-agents'],
      [data.micro.micro_agents.length, 'micro agents'],
      [counts.sources, 'extra paths'],
      [newCount, 'new since last sync'],
    ].map(([value, label]) => `<div class="inv-stat"><strong>${value}</strong><span>${label}</span></div>`).join('');
    for (const [id, count] of Object.entries(counts)) {
      container.querySelector(`[data-count="${id}"]`).textContent = `(${count})`;
    }

    if (view.section === 'tools') body.innerHTML = renderTools();
    else if (view.section === 'toollib') body.innerHTML = renderToolLibrary();
    else if (view.section === 'sources') body.innerHTML = renderSources();
    else if (view.section === 'micro') body.innerHTML = renderMicro();
    else if (view.section === 'skills') body.innerHTML = renderSkills();
    else body.innerHTML = renderDefinitions(view.section);
  }

  function renderTools() {
    const users = usersByTool();
    const tools = data.tools.filter(tool => {
      const inLibrary = data.libraryTools.has(tool.name);
      if (view.toolFilter === 'library' && !inLibrary) return false;
      if (view.toolFilter === 'builtin' && inLibrary) return false;
      const description = Array.isArray(tool.description) ? tool.description.join(' ') : tool.description || '';
      return matches(tool.name, tool.provider, description, toolCategory(tool),
        (users.get(tool.name) || []).map(entry => entry.name));
    });
    const warnings = data.toolWarnings.length
      ? `<div class="sq-msg sq-msg-warn">${data.toolWarnings.map(esc).join('<br>')}</div>` : '';
    const groups = groupTools(tools).map(([category, items]) => `
      <section class="sq-tool-category" aria-label="${esc(category)}">
        <h4>${esc(category)} <span class="text-muted small">(${items.length})</span></h4>
        ${items.map(tool => {
          const description = Array.isArray(tool.description) ? tool.description.join(' ') : tool.description || '';
          const usedBy = users.get(tool.name) || [];
          const microUsers = data.micro.micro_agents.filter(agent => agent.tools.includes(tool.name));
          const registered = data.libraryTools.get(tool.name);
          const custom = Boolean(registered?.custom || tool.custom);
          return `
            <div class="sq-tool-item" data-tool="${esc(tool.name)}">
              <div>
                <strong>${esc(tool.name)}</strong> <span class="badge">${esc(tool.provider)}</span>
                ${registered ? '<span class="badge badge-success">tool library</span>' : '<span class="badge">built-in</span>'}
                ${custom ? '<span class="badge badge-accent">custom</span>' : ''}
                <p class="text-muted small">${esc(description.split('\n')[0] || 'No description.')}</p>
                <code class="small">${esc(tool.signature || registered?.signature || '')}</code>
                ${registered ? `
                  <div class="toolbar-row inv-tool-actions">
                    <button type="button" class="btn btn-sm" data-act="view-tool">${custom ? 'Edit' : 'View'}</button>
                    <button type="button" class="btn btn-sm" data-act="test-tool" title="Load this tool into the Tool Workbench">Test in Workbench</button>
                    ${custom ? '<button type="button" class="btn btn-sm btn-danger" data-act="remove-tool">Remove</button>' : ''}
                  </div>` : ''}
              </div>
              <div class="sq-tool-users">
                <span class="small text-muted">${usedBy.length ? `Used by ${esc(usedBy.map(entry => entry.name).join(', '))}` : 'Not used by any agent'}</span>
                ${microUsers.length ? `<span class="small inv-micro-users">Micro agents: ${microUsers.map(agent =>
                  `<span class="inv-micro-dot" style="background:${microColor(agent.id)}"></span>${esc(agent.name)}`).join(', ')}</span>` : ''}
                <span class="sq-tool-add">
                  <select class="form-select" aria-label="Agent to attach ${esc(tool.name)} to">
                    <option value="">Attach to…</option>${attachableAgents(usedBy.map(entry => entry.id))}
                  </select>
                  <button type="button" class="btn btn-sm" data-act="attach-tool">Attach</button>
                </span>
              </div>
            </div>`;
        }).join('')}
      </section>`).join('');
    return `
      <section class="card">
        <div class="card-head">
          <h3>Tool catalog &amp; library</h3>
          <div class="sq-segmented" role="radiogroup" aria-label="Tool source">
            ${[['all', 'All'], ['library', 'Tool library'], ['builtin', 'Built-in']].map(([id, label]) => `
              <label><input type="radio" name="inv-tool-filter" value="${id}" ${view.toolFilter === id ? 'checked' : ''}>${label}</label>`).join('')}
          </div>
        </div>
        <p class="text-muted small">The tool library holds tools registered from the file-tool modules and <code>promoted_tools.py</code> in <code>tools/</code>; built-ins come from the core engine.
          Open a library tool to read its code, edit custom tool code, or change the prompt description agents see.
          Build new tools in <a href="${standalone ? '/?tab=tools' : '#'}" ${standalone ? '' : 'data-act="go-tools"'}>Tools</a>.</p>
        ${warnings}
        <div class="sq-tool-catalog">${groups || '<p class="text-muted small">No tools match.</p>'}</div>
      </section>`;
  }

  /** Micro agents: the micro tools grouped by category (with their Python code), and every micro agent. */
  function renderMicro() {
    const micro = data.micro;
    const toolNames = new Set(micro.micro_tools.map(tool => tool.name));
    const nameOf = id => micro.micro_agents.find(agent => agent.id === id)?.name || id;
    const tools = micro.micro_tools.filter(tool => matches(tool.name, tool.category, tool.summary, tool.docstring,
      tool.used_by.map(nameOf)));
    const agents = micro.micro_agents.filter(agent => matches(agent.id, agent.name, agent.role, agent.focus, agent.tools,
      agent.used_in.map(use => `${use.squad_name} ${use.target}`)));
    const shape = returns => (returns ? `<ul class="inv-shape">${Object.entries(returns).map(([key, field]) =>
      `<li><code>${esc(key)}</code>${field.is_list ? ' list' : ''}${field.optional ? ' <span class="text-muted">optional</span>' : ''}${field.items
        ? `<ul>${Object.entries(field.items).map(([k, f]) => `<li><code>${esc(k)}</code>${f.optional ? ' <span class="text-muted">optional</span>' : ''}</li>`).join('')}</ul>` : ''}</li>`).join('')}</ul>`
      : '<p class="small text-muted">No documented return shape.</p>');
    const toolRow = tool => `
      <div class="sq-tool-item inv-micro-tool" data-micro-tool="${esc(tool.name)}">
        <div>
          <strong>${esc(tool.name)}</strong> <span class="badge badge-accent">micro tool</span>
          ${tool.can_auto_run ? '<span class="badge" title="Python can fill its arguments, so a micro agent can list it in always_run">auto</span>'
            : '<span class="badge" title="Needs arguments only the micro agent can give: it is the model\'s pick">model picks</span>'}
          <p class="text-muted small">${esc(tool.summary)}</p>
          <code class="small">${esc(tool.signature)}</code>
          <div class="toolbar-row inv-tool-actions">
            <button type="button" class="btn btn-sm" data-act="micro-code" data-tool-name="${esc(tool.name)}">View Python code</button>
          </div>
          <details class="inv-micro-doc"><summary class="small">Docstring and what Python reads from it</summary>
            <div class="inv-micro-doc-cols">
              <pre>${esc(tool.docstring)}</pre>
              <div>
                <table class="inv-micro-params"><tr><th>Argument</th><th></th><th>Allowed values</th></tr>
                  ${Object.entries(tool.params).map(([name, info]) => `<tr><td><code>${esc(name)}</code></td>
                    <td>${info.required ? 'required' : 'optional'}</td><td>${info.choices.length ? esc(info.choices.join(', ')) : '<span class="text-muted">any</span>'}</td></tr>`).join('')
                    || '<tr><td colspan="3" class="text-muted">no arguments (Novous gives it the run\'s evidence)</td></tr>'}</table>
                <span class="small text-muted">Output it must return</span>${shape(tool.returns)}
              </div>
            </div>
          </details>
        </div>
        <div class="sq-tool-users"><span class="small text-muted">${tool.used_by.length
          ? `Used by ${tool.used_by.map(id => `<span class="inv-micro-dot" style="background:${microColor(id)}"></span>${esc(nameOf(id))}${
            tool.always_run_by.includes(id) ? ' <em>(runs every time)</em>' : ''}`).join(', ')}`
          : 'Not used by any micro agent'}</span></div>
      </div>`;
    const categories = (micro.categories || [...new Set(tools.map(tool => tool.category))]).map(category => {
      const items = tools.filter(tool => tool.category === category);
      return items.length ? `<section class="sq-tool-category" aria-label="${esc(category)}">
          <h4>${esc(category)} <span class="text-muted small">(${items.length})</span></h4>${items.map(toolRow).join('')}</section>` : '';
    }).join('');
    const agentRows = agents.map(agent => `
      <div class="sq-tool-item inv-micro-agent" style="--micro:${microColor(agent.id)}">
        <div>
          <span class="inv-micro-dot" style="background:${microColor(agent.id)}"></span><strong>${esc(agent.name)}</strong>
          <code class="small">${esc(agent.id)}</code> <span class="badge">${esc(agent.role)}</span>
          <span class="badge${agent.scope === 'library' ? '' : ' badge-accent'}">${agent.scope === 'library' ? 'shared library' : 'one squad'}</span>
          <p class="small">${esc(agent.focus)}</p>
          <p class="small text-muted">Input: ${esc(agent.input)} (up to ${agent.max_items}) · Model: ${esc(agent.model)} ·
            Policy: ${agent.policy.attempts} attempts, then ${esc(agent.policy.on_exhausted)}</p>
          <div class="inv-micro-tools">${agent.tools.length ? agent.tools.map(tool => {
            const always = (agent.always_run || []).includes(tool);
            const label = `${esc(tool)}${always ? ' · runs every time' : ''}`;
            return toolNames.has(tool)
              ? `<button type="button" class="badge badge-accent inv-micro-toolbtn" data-act="micro-code" data-tool-name="${esc(tool)}"
                  title="A micro tool${always ? ' Python runs on every item' : ' the model may pick'} · click for its Python code">${label}</button>`
              : `<span class="badge" title="A tool from the catalog; the model may pick it">${label}</span>`;
          }).join(' ') : '<span class="small text-muted">No tools: it decides from the item alone.</span>'}</div>
          <div class="toolbar-row inv-tool-actions">
            <button type="button" class="btn btn-sm" data-act="micro-edit" data-micro-id="${esc(agent.id)}">View / edit YAML</button>
            <button type="button" class="btn btn-sm" data-act="micro-test" data-micro-id="${esc(agent.id)}">Test…</button>
          </div>
        </div>
        <div class="sq-tool-users"><span class="small text-muted">${agent.used_in.length
          ? `Attached in ${agent.used_in.map(use => `${esc(use.squad_name)} › ${esc(use.target)}${use.pair ? ' (Lead pair)' : ''}`).join('; ')}`
          : 'Not attached to any squad'}</span></div>
      </div>`).join('');
    return `
      ${micro.error ? `<div class="sq-msg sq-msg-warn">Micro agents could not be loaded: ${esc(micro.error)}</div>` : ''}
      <section class="card">
        <div class="card-head"><h3>Micro tools <span class="text-muted small">(${tools.length})</span></h3></div>
        <p class="text-muted small">Self-contained Python checks over what a squad run's tools really returned, offered to micro agents only
          (<code>micro_agents/micro_tools/</code>, one module per category). Each is shaped like any Novous tool: a docstring with its
          arguments and "Returns JSON" shape, so every call and output is checked. Tools marked <strong>auto</strong> can run on every
          item by themselves (a micro agent's <code>always_run</code>); the others are the model's pick.</p>
        <div class="sq-tool-catalog">${categories || '<p class="text-muted small">No micro tools match.</p>'}</div>
      </section>
      <section class="card">
        <div class="card-head"><h3>Micro agents <span class="text-muted small">(${agents.length})</span></h3>
          <button type="button" class="btn btn-sm" data-act="micro-new">New micro agent…</button></div>
        <p class="text-muted small">One job each, with up to 5 tools of their own; Python checks every answer. Attach them to a sub-agent
          (or in pairs to the Lead) in Squad folders. Definitions are YAML files in <code>library/micro_agents/</code>.</p>
        <div class="sq-tool-catalog">${agentRows || '<p class="text-muted small">No micro agents match.</p>'}</div>
      </section>`;
  }

  /** Skills for agents: each kind folder's categories and skills, with their commands, problems, code and
   * dry-run test cases. */
  function renderSkills() {
    const { kinds = [], error } = data.skills;
    const tested = id => {
      const result = data.skillTests[id];
      if (!result) return '';
      if (result.running) return '<p class="small text-muted">Running the cases…</p>';
      if (result.error) return `<p class="small text-danger">${esc(result.error)}</p>`;
      return `<div class="inv-skill-cases"><p class="small"><strong>${result.passed} of ${result.total} cases passed</strong>
          ${result.problems?.length ? `<span class="text-warning">${esc(result.problems.join(' '))}</span>` : ''}</p>
        <ul class="small">${result.cases.map(item => `<li class="${item.ok ? 'text-success' : 'text-danger'}">${item.ok ? '✔' : '✖'}
          ${esc(item.name)} <span class="text-muted">${esc(item.line || item.status)}</span>
          ${item.problems.length ? `<br><span>${esc(item.problems.join('; '))}</span>` : ''}</li>`).join('')}</ul></div>`;
    };
    const skillRow = skill => `
      <div class="sq-tool-item inv-skill" data-skill-id="${esc(skill.id)}">
        <div>
          <strong>${esc(skill.name)}</strong> <code class="small">${esc(skill.id)}</code>
          ${skill.ok ? '' : '<span class="badge badge-danger" title="It cannot run until these are fixed">problems</span>'}
          <p class="small">${esc(skill.description)}</p>
          ${skill.problems.length ? `<ul class="small text-danger">${skill.problems.map(problem => `<li>${esc(problem)}</li>`).join('')}</ul>` : ''}
          <table class="inv-micro-params"><tr><th>Command</th><th>Arguments</th><th>What it does</th></tr>
            ${skill.commands.map(command => `<tr><td><code>${esc(command.name)}</code></td>
              <td>${command.params.length ? command.params.map(param => `<code>${esc(param.name)}</code>${param.required ? '' : ` <span class="text-muted">= ${esc(param.default)}</span>`}`).join(', ') : '<span class="text-muted">none</span>'}</td>
              <td>${esc(command.summary)}</td></tr>`).join('') || '<tr><td colspan="3" class="text-muted">No commands.</td></tr>'}</table>
          <p class="small text-muted">Script: ${[...new Set(skill.commands.map(command => command.script))].map(script => `<code>${esc(script)}</code>`).join(', ') || 'none'}
            · time limit ${skill.timeout_s} s</p>
          <div class="toolbar-row inv-tool-actions">
            <button type="button" class="btn btn-sm" data-act="skill-code" data-skill-id="${esc(skill.id)}" data-skill-name="${esc(skill.name)}">View skill</button>
            <button type="button" class="btn btn-sm" data-act="skill-test" data-skill-id="${esc(skill.id)}"${skill.ok ? '' : ' disabled'}
              title="Run tests/cases.json, each case in throwaway folders">Test</button>
          </div>
          ${tested(skill.id)}
        </div>
      </div>`;
    const categorySection = category => {
      const skills = category.skills.filter(skill => matches(skill.id, skill.name, skill.description, skill.commands.map(command => command.name)));
      return skills.length ? `<section class="sq-tool-category" aria-label="${esc(category.name)}">
          <h4>${esc(category.name)} <span class="text-muted small">(${skills.length})</span></h4>
          ${category.description ? `<p class="small text-muted">${esc(category.description)}</p>` : ''}
          ${skills.map(skillRow).join('')}</section>` : '';
    };
    const searching = Boolean(view.search.trim());
    const kindSections = kinds.map(kind => {
      const count = kind.categories.reduce((total, category) => total + category.skills.length, 0);
      const inner = kind.categories.map(categorySection).join('');
      if (searching && !inner) return '';
      return `<section class="inv-skill-kind" aria-label="${esc(kind.name)}">
          <h3 class="small">${esc(kind.name)} <code class="small">${esc(kind.id)}/</code> <span class="text-muted small">(${count})</span>
            ${kind.runnable ? '' : '<span class="badge" title="Kept here for later: agents cannot run these yet">not run yet</span>'}</h3>
          ${kind.description ? `<p class="small text-muted">${esc(kind.description)}</p>` : ''}
          ${inner || '<p class="small text-muted">No skills here yet.</p>'}</section>`;
    }).join('');
    return `
      ${error ? `<div class="sq-msg sq-msg-warn">Skills could not be loaded: ${esc(error)}</div>` : ''}
      <section class="card">
        <div class="card-head"><h3>Skills for agents</h3></div>
        <p class="text-muted small">Fixed Python scripts an agent runs as commands with the <code>run_skill</code> tool; it never writes or
          copies their code. Each skill is a folder in <code>library/skills-for-agents/&lt;kind&gt;/&lt;category&gt;/</code> with a
          <code>SKILL.md</code> (how it works, and what the agent is told), <code>scripts/</code>, <code>assets/</code> and the
          <code>input/</code> and <code>output/</code> working folders. The kind says who may use it: <code>squad/</code> any agent,
          <code>agents/</code> Markdown agents, <code>subagents/</code> squad sub-agents. Every command prints <code>RESULT: PASS</code> or
          <code>RESULT: BLOCKED</code> first, and Python reads the status from that line. When a run starts, two windows ask for its output
          folder and the path of the assets the agents build with. Copy <code>_template/</code> to make a new skill (see
          <code>library/skills-for-agents/readme-skills.md</code>).</p>
        <div class="sq-tool-catalog">${kindSections || '<p class="text-muted small">No skills match.</p>'}</div>
      </section>`;
  }

  async function testSkill(skillId) {
    data.skillTests[skillId] = { running: true };
    render();
    try {
      data.skillTests[skillId] = await Api.testSkill(skillId);
    } catch (error) {
      data.skillTests[skillId] = { error: `Could not run the cases: ${error.message}` };
    }
    if (view.section === 'skills') render();
  }

  /** The Registered Tool Library (formerly at the bottom of the Tool Workbench). */
  function renderToolLibrary() {
    const tools = [...data.libraryTools.values()].filter(tool =>
      matches(tool.name, tool.signature || '', tool.path || ''));
    const rows = tools.map(tool => `
      <div class="tool-workbench-library-item" data-tool="${esc(tool.name)}">
        <code>${esc(tool.name)}</code>
        <span>${esc(tool.signature || '')}</span>
        ${tool.custom ? '<span class="badge badge-accent">custom</span>' : ''}
        <span class="tool-workbench-library-actions">
          <button type="button" class="btn btn-sm" data-act="view-tool">${tool.custom ? 'Edit' : 'View'}</button>
          <button type="button" class="btn btn-sm" data-act="test-tool" title="Load this tool into the Tool Workbench">Load</button>
          ${tool.custom ? '<button type="button" class="btn btn-sm btn-danger" data-act="remove-tool">Remove</button>' : ''}
        </span>
      </div>`).join('');
    return `
      <section class="card">
        <div class="card-head">
          <h3>Registered Tool Library</h3>
          <button type="button" class="btn btn-sm" data-act="go-tool-catalog">Tool catalog</button>
        </div>
        <p class="text-muted small">Tools listed here are registered from the five file-tool modules and <code>promoted_tools.py</code> in <code>tools/</code>.
          <strong>Edit</strong>/<strong>View</strong> opens the code and prompt description; <strong>Load</strong> opens it in the Tool Workbench.</p>
        <div class="tool-workbench-library">${rows || '<p class="text-muted small">No tools registered.</p>'}</div>
      </section>`;
  }

  function renderDefinitions(kind) {
    const scan = data[kind];
    const meta = LIBRARIES[kind];
    const entries = scan.definitions.filter(entry =>
      matches(entry.id, entry.name, entry.description, entry.path, entry.folder || '', entry.tools,
        sourceLabel(data.sources, entry.source)));
    const notes = [
      ...scan.duplicates.map(dup =>
        `Duplicate id <strong>${esc(dup.id)}</strong>: using <code>${esc(dup.used)}</code>, ignoring <code>${esc(dup.ignored)}</code>.`),
      ...(scan.removed.length ? [`No longer present since the last sync: ${esc(scan.removed.join(', '))}.`] : []),
    ];
    const rows = entries.map(entry => `
      <li class="ov-agent inv-definition">
        <div class="ov-agent-main">
          <div class="ov-agent-title">
            <strong>${esc(entry.name)}</strong>
            <code>${esc(entry.id)}</code>
            ${entry.folder ? `<span class="badge" title="Folder in library/">${esc(entry.folder)}/</span>` : ''}
            ${entry.new ? '<span class="badge badge-success">new</span>' : ''}
            ${(entry.copies || []).length > 1 ? `<span class="badge badge-accent" title="${esc(entry.copies.join('\n'))}">${entry.copies.length} copies</span>` : ''}
            ${entry.external ? `<span class="badge badge-accent">${esc(sourceLabel(data.sources, entry.source) || 'extra source')}</span>` : ''}
            ${entry.environment && entry.environment !== 'workspace' ? `<span class="badge">${esc(entry.environment)}</span>` : ''}
          </div>
          <p>${esc(entry.description || 'No description.')}</p>
          <code class="small inv-path">${esc(entry.path)}</code>
          ${(entry.copies || []).length > 1 ? `<p class="small text-muted">Copies (the one in the caller's own folder runs first): ${entry.copies.map(path => `<code>${esc(path)}</code>`).join(', ')}</p>` : ''}
          ${entry.error ? `<p class="small text-danger">Failed to load: ${esc(entry.error)}</p>` : ''}
          ${entry.missing_tools.length ? `<p class="small text-warning">Unknown tools: ${esc(entry.missing_tools.join(', '))}</p>` : ''}
          ${entry.tools.length ? `<div class="inv-chips">${entry.tools.map(tool =>
            `<span class="inv-chip${entry.missing_tools.includes(tool) ? ' inv-chip-missing' : ''}">${esc(tool)}</span>`).join('')}</div>` : ''}
        </div>
        <div class="ov-agent-meta">${editControl(entry.path, entry.name)}</div>
      </li>`).join('');
    return `
      <section class="card">
        <div class="card-head">
          <h3>${meta.title} <span class="text-muted small">${meta.ext}</span></h3>
          <button type="button" class="btn btn-sm" data-act="go-sources">Manage paths</button>
        </div>
        ${notes.length ? `<div class="sq-msg sq-msg-warn">${notes.join('<br>')}</div>` : ''}
        <ul class="ov-agent-list inv-list">${rows || `<li class="text-muted small">No ${meta.noun}s match.</li>`}</ul>
      </section>`;
  }

  /** The built-in library as one expandable section per subfolder, with its files. */
  function builtinFolders(source) {
    const groups = folderGroups(source);
    if (!groups.length) return '<p class="small text-muted">No subfolders yet.</p>';
    return `
      <div class="inv-folder-list" aria-label="Library folders">
        ${groups.map(({ folder, files }) => `
          <details class="inv-folder" ${view.openFolders.has(folder) ? 'open' : ''} data-folder="${esc(folder)}">
            <summary>
              <code>library/${esc(folder ? `${folder}/` : '')}</code>
              <span class="small text-muted">${esc(folderSummary(files))}</span>
            </summary>
            ${files.length ? `<ul>${files.map(({ entry, kind, path, copy }) => `
              <li class="small inv-folder-file">
                <span><strong>${esc(entry.name)}</strong> <span class="text-muted">${kind}</span>
                  ${copy || (entry.copies || []).length > 1 ? '<span class="badge badge-accent">copy</span>' : ''}</span>
                <code>${esc(path.split('/').pop())}</code>
                ${editControl(path, entry.name)}
              </li>`).join('')}</ul>` : '<p class="small text-muted">Empty — new prompts can be saved here.</p>'}
          </details>`).join('')}
      </div>`;
  }

  function sourceItem(source, index) {
    const missing = source.type === 'missing' || source.type === 'wrong-type';
    const label = source.builtin ? `${source.path}/ (built-in)` : source.name || source.path;
    const files = [
      ...source.agentFiles.map(entry => [entry, 'agent']),
      ...source.subagentFiles.map(entry => [entry, 'sub-agent']),
    ];
    return `
      <li class="rag-base-item${source.builtin ? ' rag-base-selected' : ''}">
        <strong>${esc(label)}</strong>
        <code>${esc(source.builtin ? source.resolved : source.path)}</code>
        ${!source.builtin && source.resolved && source.resolved !== source.path ? `<span class="small text-muted">Resolves to ${esc(source.resolved)}</span>` : ''}
        <span class="small ${missing ? 'text-danger' : 'text-muted'}">${esc(sourceSummary(source))}${source.builtin ? ' · always loaded first' : ` · listed in ${esc(data.configs[source.config] || source.config)}`}</span>
        ${source.builtin ? builtinFolders(source) : files.length ? `
          <details class="inv-source-files">
            <summary class="small">Show ${files.length} file${files.length === 1 ? '' : 's'}</summary>
            <ul>${files.map(([entry, kind]) => `<li class="small"><strong>${esc(entry.name)}</strong> <span class="text-muted">${kind}</span> <code>${esc(entry.path)}</code></li>`).join('')}</ul>
          </details>` : ''}
        ${source.builtin ? '' : `
          <div class="root-management-actions">
            <button type="button" class="btn btn-sm btn-danger" data-act="remove-source" data-index="${index}">Remove</button>
          </div>`}
      </li>`;
  }

  function renderSources() {
    const extras = data.sources.filter(source => !source.builtin);
    return `
      <section class="card root-management">
        <h3>Library sources</h3>
        <p class="text-muted small">Each source supplies <code>.md</code> files as agents and <code>.yaml</code> files as sub-agents, including subfolders.
          Relative paths start at the project root. The built-in folders always win an id clash.</p>
        ${data.sourceErrors.map(error => `<p class="small text-danger">${esc(error)}</p>`).join('')}
        <ul class="root-path-list rag-base-list" aria-label="Library sources">
          ${data.sources.map(source => sourceItem(source, data.sources.indexOf(source))).join('')}
        </ul>
        <details class="ov-add-source" ${extras.length ? '' : 'open'}>
          <summary>Add a library source</summary>
          <form data-role="add-source">
            <label class="small" for="inv-source-name">Source name (optional)</label>
            <input id="inv-source-name" class="form-input" name="name" type="text" placeholder="Shared agents">
            <label class="small" for="inv-source-path">Folder or .md/.yaml file</label>
            <textarea id="inv-source-path" class="form-input root-path-input" name="path" rows="2" required
              placeholder="E:\\Agents"></textarea>
            <button class="btn btn-primary" type="submit">Save library source</button>
          </form>
        </details>
      </section>`;
  }

  // --- Actions -------------------------------------------------------------------


  // Remember which library folders are expanded across re-renders.
  container.addEventListener('toggle', event => {
    const folder = event.target.closest?.('details.inv-folder');
    if (!folder) return;
    if (folder.open) view.openFolders.add(folder.dataset.folder);
    else view.openFolders.delete(folder.dataset.folder);
  }, true);

  container.addEventListener('change', event => {
    if (event.target.name === 'inv-section') {
      view.section = event.target.value;
      if (data) render();  // still loading: the chosen section shows when the data arrives
    } else if (event.target.name === 'inv-tool-filter') {
      view.toolFilter = event.target.value;
      render();
    }
  });

  container.querySelector('.sq-search').addEventListener('input', event => {
    view.search = event.target.value;
    if (data) render();
  });

  function testInWorkbench(name) {
    if (standalone) window.location.href = `/?tab=tools&tool=${encodeURIComponent(name)}`;
    else navigate('tools', { tool: name });
  }

  async function toolAction(act, button) {
    const row = button.closest('[data-tool]');
    const name = row.dataset.tool;
    if (act === 'view-tool') {
      try {
        await openToolDialog(name, {
          onUse: testInWorkbench,
          onChanged: () => load().catch(() => {}),
        });
      } catch (error) {
        showStatus(`Could not open ${name}: ${error.message}`, 'danger');
      }
    } else if (act === 'test-tool') {
      testInWorkbench(name);
    } else if (act === 'remove-tool') {
      if (!confirm(`Remove ${name} from the tool library? Existing agent sessions may keep the loaded function until reset.`)) return;
      button.disabled = true;
      try {
        const deleted = await Api.deleteWorkbenchTool(name);
        await load();
        showStatus(`Removed ${deleted.name} from ${deleted.path}.`, 'success');
      } catch (error) {
        showStatus(`Could not remove ${name}: ${error.message}`, 'danger');
        button.disabled = false;
      }
    } else if (act === 'attach-tool') {
      const agentId = row.querySelector('select').value;
      if (!agentId) return;
      button.disabled = true;
      try {
        const updated = await Api.attachAgentTool(agentId, name);
        await load();
        showStatus(`Attached ${name} to ${updated.name}.`, 'success');
      } catch (error) {
        showStatus(`Could not attach ${name}: ${error.message}`, 'danger');
        button.disabled = false;
      }
    }
  }

  container.addEventListener('click', async event => {
    const link = event.target.closest('a[data-act="go-tools"]');
    if (link) {
      event.preventDefault();
      navigate('tools');
      return;
    }
    const button = event.target.closest('button[data-act]');
    if (!button || !data) return;
    const act = button.dataset.act;
    if (act === 'micro-code') { openMicroToolCode(container, button.dataset.toolName); return; }
    if (act === 'skill-code') { openSkillCode(container, button.dataset.skillId, button.dataset.skillName); return; }
    if (act === 'skill-test') { testSkill(button.dataset.skillId); return; }
    if (act === 'micro-edit' || act === 'micro-test' || act === 'micro-new') {
      openMicroMaker(container, { microId: button.dataset.microId || '', onSaved: () => load().catch(() => {}) });
      if (act === 'micro-test') setTimeout(() => container.querySelector('.mm-dialog [data-tab="test"]')?.click(), 400);
      return;
    }
    if (act.endsWith('-tool')) {
      await toolAction(act, button);
    } else if (act === 'edit') {
      openInEditor(button.dataset.path);
    } else if (act === 'go-tool-catalog') {
      view.section = 'tools';
      container.querySelector('input[name="inv-section"][value="tools"]').checked = true;
      render();
    } else if (act === 'go-sources') {
      view.section = 'sources';
      container.querySelector('input[name="inv-section"][value="sources"]').checked = true;
      render();
    } else if (act === 'sync') {
      button.disabled = true;
      try {
        await Promise.all([Api.syncLibrary('library'), Api.syncLibrary('subagent')]);
        await load();
        showStatus('Libraries rescanned; everything is now marked as seen.', 'success');
      } catch (error) {
        showStatus(`Could not sync: ${error.message}`, 'danger');
      } finally {
        button.disabled = false;
      }
    } else if (act === 'remove-source') {
      const source = data.sources[Number(button.dataset.index)];
      if (!source || source.builtin ||
          !confirm(`Stop loading agents from "${source.name || source.path}"? The files stay where they are.`)) return;
      button.disabled = true;
      try {
        await removeLibrarySource(source);
        await load();
        showStatus(`Removed ${source.name || source.path}.`, 'success');
      } catch (error) {
        showStatus(`Could not remove source: ${error.message}`, 'danger');
        button.disabled = false;
      }
    }
  });

  container.addEventListener('submit', async event => {
    const form = event.target.closest('form[data-role="add-source"]');
    if (!form) return;
    event.preventDefault();
    const fields = new FormData(form);
    const path = String(fields.get('path') || '').trim();
    const name = String(fields.get('name') || '').trim();
    if (!path) return;
    const button = form.querySelector('[type="submit"]');
    button.disabled = true;
    try {
      const scan = await addLibrarySource(path, name);
      await load();
      showStatus(`Saved ${name || path}.${scan.new?.length ? ` New agents: ${scan.new.join(', ')}.` : ''}`, 'success');
    } catch (error) {
      showStatus(`Could not save source: ${error.message}`, 'danger');
      button.disabled = false;
    }
  });

  load().catch(error => {
    body.innerHTML = '';
    showStatus(`Could not load inventory: ${error.message}`, 'danger');
  });
}
