/**
 * Squad-folder builder model (orchestration/LEAD_ORCHESTRATION.md, sections 3 and 13).
 *
 * A draft is the editable form of one squad folder: the squad's labels, its Lead, its sub-agent
 * members and the pipeline graph (START -> members -> FINISH) with node positions. These pure
 * functions load a draft from GET /api/squads/{id}, edit it, check it the way the server will,
 * and build the PUT body. No DOM, so they can be tested with node.
 */

export const START = 'START';
export const FINISH = 'FINISH';
export const CANVAS = { width: 900, height: 520 };
export const DEFAULT_MODEL_LABEL = 'qwen2.5-coder:14b';

const ID_PATTERN = /^[a-z0-9][a-z0-9_-]{0,63}$/;
const UNSAFE_LABEL = /["\\\r\n]/;
const PLACEHOLDER = /\[([A-Z][A-Z0-9 _-]{0,63})\]/g;
export const LIMIT_RANGES = {
  max_cycles: [1, 50], max_invalid_retries: [0, 5], lead_timeout_s: [10, 1800], run_timeout_s: [60, 21600],
};
export const NODE_RANGES = { max_calls: [1, 20], timeout_s: [10, 3600] };

export function toId(name) {
  return String(name || '').trim().toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-+|-+$/g, '').slice(0, 64);
}

/**
 * A name or description the server accepts (no straight double quotes, backslashes or line breaks),
 * looking the same: "x" becomes “x”, a line break a space, a backslash a slash. Each character is
 * decided from the text before it, so cleaning the text up to the caret gives the caret's new place.
 */
export function safeLabel(value) {
  return String(value ?? '')
    .replace(/[ \t]*(?:\r\n|\r|\n)+[ \t]*/g, ' ')
    .replace(/\\/g, '/')
    .replace(/"/g, (quote, at, text) => (at === 0 || /[\s([{‘“]/.test(text[at - 1]) ? '“' : '”'));
}

/** safeLabel for a field being typed in: the cleaned value and where the caret goes, or null if nothing changes. */
export function safeLabelEdit(value, caret = String(value ?? '').length) {
  const text = String(value ?? '');
  const clean = safeLabel(text);
  if (clean === text) return null;
  return { value: clean, caret: safeLabel(text.slice(0, caret)).length };
}

function agentFromNode(agentId, node, fallbackName) {
  const missing = !node || node.missing;
  return {
    agent_id: agentId,
    name: missing ? fallbackName : (node.name || agentId),
    description: missing ? '' : (node.description || ''),
    model: missing ? '' : (node.model || ''),
    tools: missing ? [] : [...(node.tools || [])].filter(tool => tool !== 'call_subagent'),
    prompt: missing ? '' : (node.prompt || ''),
    exists: !missing,
    inFolder: Boolean(node?.in_folder),
    programmatic: node?.kind === 'programmatic',
    // Tool-use settings (sub-agents): the reminder added to its message every turn, and whether a
    // reply without a tool call is corrected, retried and then failed.
    remindEveryTurn: !missing && Boolean(node.remind_every_turn),
    toolReminder: missing ? '' : String(node.tool_reminder || ''),
    requireToolCall: !missing && Boolean(node.require_tool_call),
    // Skills ("kind/category/skill"): Novous gives the agent run_skill and the exact call of each command.
    skills: missing ? [] : [...(node.skills || [])],
  };
}

function newAgent(agentId, name) {
  return {
    agent_id: agentId, name, description: '', model: '', tools: [], prompt: '',
    exists: false, inFolder: false, programmatic: false, max_calls: null, timeout_s: null,
    remindEveryTurn: false, toolReminder: '', requireToolCall: false, skills: [],
  };
}

/** Give a sub-agent a squad skill, or take it away; returns the new list (each skill once, in order). */
export function toggleSkill(agent, skillId, on) {
  const current = [...(agent.skills || [])].filter(id => id !== skillId);
  agent.skills = on ? [...current, skillId] : current;
  return agent.skills;
}

/** Skills listed on agents that the library does not have: [{ agent, skill }]. */
export function unknownSkills(draft, knownIds) {
  const known = new Set(knownIds);
  return draft.members.flatMap(member => (member.skills || [])
    .filter(id => !known.has(id)).map(skill => ({ agent: member.agent_id, skill })));
}

/** An editable draft from the squad-folder API response. */
export function draftFromDetail(detail) {
  const squad = detail.squad || {};
  const nodes = detail.nodes || {};
  const name = squad.name || squad.id || 'Squad';
  const leadId = squad.lead || `${toId(squad.id || name) || 'squad'}-lead`;
  const members = (squad.members || []).map(id => agentFromNode(id, nodes[id], id));
  const pipeline = squad.pipeline || derivePipeline(members.map(member => member.agent_id));
  const settings = new Map((pipeline.nodes || []).map(node => [node.agent, node]));
  members.forEach(member => {
    member.max_calls = settings.get(member.agent_id)?.max_calls ?? null;
    member.timeout_s = settings.get(member.agent_id)?.timeout_s ?? null;
  });
  const draft = {
    id: squad.id,
    name,
    description: squad.description || '',
    objective: squad.objective || '',
    pattern: squad.pattern || '',
    lead: squad.lead ? agentFromNode(leadId, nodes[leadId], `${name} Lead`)
      : { ...agentFromNode(leadId, null, `${name} Lead`), exists: false },
    members,
    edges: (pipeline.edges || []).map(edge => [edge[0], edge[1]]),
    limits: { ...(pipeline.limits || {}) },
    layout: { ...(pipeline.layout || {}) },
    // Micro agents in the diagram: { sub-agent id: [micro id, ...], lead id: [[id, id], ...] }.
    micro: copyMicro(pipeline.micro),
    readOnly: Boolean(detail.dedicated_pipeline),
    convertible: !detail.has_definition && Boolean(squad.pattern) && squad.pattern !== 'lead' && !detail.dedicated_pipeline,
    hasDefinition: Boolean(detail.has_definition),
    builtin: Boolean(detail.builtin),
    // The knowledge branch the members search when they name none ('' = the branch selected in Knowledge).
    knowledgeBranch: String(squad.knowledge_branch || ''),
    // Saved agents deleted in this draft: new agents do not reuse their ids before the save.
    removed: [],
    leadSpot: null,
  };
  autoLayout(draft);
  return draft;
}

function copyMicro(micro) {
  return Object.fromEntries(Object.entries(micro || {}).filter(([, list]) => Array.isArray(list))
    .map(([target, list]) => [target, list.map(entry => (Array.isArray(entry) ? [...entry] : entry))]));
}

// --- Micro agents attached in the diagram (micro_agents component) -------------------------------
export const MICRO_PER_MEMBER = 4;
export const MICRO_PAIRS_PER_LEAD = 3;

/** Why a micro agent cannot be attached to a sub-agent ('' when it can). */
export function microProblem(draft, target, microId) {
  const member = draft.members.find(m => m.agent_id === target);
  if (!member) return draft.lead?.agent_id === target ? 'The Lead takes micro agents in pairs.' : 'Select a sub-agent first.';
  if (member.programmatic) return 'Novous steps take no micro agents.';
  const list = draft.micro?.[target] || [];
  if (list.includes(microId)) return 'It is already attached to this sub-agent.';
  if (list.length >= MICRO_PER_MEMBER) return `A sub-agent can have at most ${MICRO_PER_MEMBER} micro agents.`;
  return '';
}

/** Attach a micro agent to a sub-agent; it runs in parallel with the others on the sub-agent's turn. */
export function attachMicro(draft, target, microId) {
  const problem = microProblem(draft, target, microId);
  if (problem) throw new Error(problem);
  draft.micro ||= {};
  draft.micro[target] = [...(draft.micro[target] || []), microId];
}

/** Give the Lead a micro pair: two micro agents that run in parallel, the Lead receiving both. */
export function attachPair(draft, first, second) {
  const lead = draft.lead?.agent_id;
  if (!lead) throw new Error('The squad has no Lead.');
  if (!first || !second) throw new Error('A micro pair needs two micro agents.');
  const pairs = draft.micro?.[lead] || [];
  if (pairs.length >= MICRO_PAIRS_PER_LEAD) throw new Error(`The Lead can have at most ${MICRO_PAIRS_PER_LEAD} micro pairs.`);
  draft.micro ||= {};
  draft.micro[lead] = [...pairs, [first, second]];
}

/** Remove the micro agent (or the Lead's pair) at ``index`` of ``target``. */
export function detachMicro(draft, target, index) {
  const list = draft.micro?.[target];
  if (!list || index < 0 || index >= list.length) return;
  list.splice(index, 1);
  if (!list.length) delete draft.micro[target];
}

/** Every attachment as rows: { target, index, ids, pair } (for drawing and listing). */
export function microRows(draft) {
  const lead = draft.lead?.agent_id;
  return Object.entries(draft.micro || {}).flatMap(([target, list]) => list.map((entry, index) => ({
    target, index, pair: target === lead, ids: Array.isArray(entry) ? entry : [entry],
  })));
}

/** What the builder keeps on the server as unsaved work: a plain copy of the draft. */
export function storedDraftData(draft) {
  return JSON.parse(JSON.stringify(draft));
}

/**
 * Unsaved work kept on the server (`detail.draft`), restored over the saved squad. The server's facts
 * win: which agents have files (exists, inFolder), read-only, built-in and whether a definition exists.
 */
export function draftFromStored(detail, stored) {
  const base = draftFromDetail(detail);
  const data = stored?.data;
  if (!data || typeof data !== 'object') return base;
  const nodes = detail.nodes || {};
  const restore = item => {
    if (!item || typeof item !== 'object' || !item.agent_id) return null;
    // A saved agent renamed in the draft: its file still has the old id. If that file is gone, the
    // agent is new under its new id.
    const renamedNode = item.renamedFrom ? nodes[item.renamedFrom] : null;
    const renamed = Boolean(renamedNode) && !renamedNode.missing;
    const node = renamed ? renamedNode : nodes[item.agent_id];
    const agent = {
      ...newAgent(item.agent_id, item.name || item.agent_id),
      ...item,
      // A draft kept before labels were cleaned on the way in may still hold "quotes" or line breaks.
      ...(typeof item.name === 'string' ? { name: safeLabel(item.name) } : {}),
      ...(typeof item.description === 'string' ? { description: safeLabel(item.description) } : {}),
      tools: Array.isArray(item.tools) ? item.tools.filter(tool => tool !== 'call_subagent') : [],
      exists: Boolean(node) && !node.missing,
      inFolder: Boolean(node?.in_folder),
      programmatic: node?.kind === 'programmatic' || Boolean(item.programmatic),
    };
    if (!renamed) delete agent.renamedFrom;
    return agent;
  };
  const members = Array.isArray(data.members) ? data.members.map(restore).filter(Boolean) : base.members;
  return {
    ...base,
    name: typeof data.name === 'string' ? data.name : base.name,
    description: typeof data.description === 'string' ? data.description : base.description,
    objective: typeof data.objective === 'string' ? data.objective : base.objective,
    knowledgeBranch: typeof data.knowledgeBranch === 'string' ? data.knowledgeBranch : base.knowledgeBranch,
    pattern: data.pattern || base.pattern,
    lead: data.lead === null ? null : (restore(data.lead) || base.lead),
    members,
    edges: Array.isArray(data.edges) ? data.edges.filter(Array.isArray).map(([from, to]) => [from, to]) : base.edges,
    limits: { ...(data.limits || base.limits) },
    layout: { ...base.layout, ...(data.layout || {}) },
    micro: data.micro && typeof data.micro === 'object' ? copyMicro(data.micro) : base.micro,
    removed: Array.isArray(data.removed) ? data.removed.map(String) : [],
    leadSpot: data.leadSpot || null,
    convertible: base.convertible && data.convertible !== false,
  };
}

export function derivePipeline(memberIds) {
  const chain = [START, ...memberIds, FINISH];
  return {
    nodes: memberIds.map(agent => ({ agent })),
    edges: chain.slice(1).map((target, index) => [chain[index], target]),
    limits: {},
    layout: {},
  };
}

export function allIds(draft) {
  return [draft.lead?.agent_id, ...draft.members.map(member => member.agent_id)].filter(Boolean);
}

/** Ids a saved agent renamed in this draft still has a file under (renamed when the squad is saved). */
function renamedFromIds(draft) {
  return [draft.lead, ...draft.members].map(agent => agent?.renamedFrom).filter(Boolean);
}

/**
 * Whether an id is not free for `agent` (null for a new agent): another agent has it, or a file in the
 * folder still has it until the save (a deleted agent, or the old id of a renamed one). An agent may
 * always take back the id it was saved with.
 */
export function idTaken(draft, id, agent = null) {
  if (agent && (id === agent.agent_id || id === agent.renamedFrom)) return false;
  const others = [draft.lead, ...draft.members].filter(item => item && item !== agent);
  return others.some(item => item.agent_id === id || item.renamedFrom === id) || (draft.removed || []).includes(id);
}

/** Why an agent's id cannot be changed here ('' when it can). Saved agents are renamed when the squad is saved. */
export function idLockReason(draft, agent) {
  if (!agent || agent.programmatic) return 'Programmatic steps keep their id.';
  if (!agent.exists) return '';
  if (draft.builtin) return 'Built-in squads keep their agent ids.';
  if (!agent.inFolder) return 'Its file is outside this squad’s folder, so it keeps its id.';
  return '';
}

export function uniqueId(draft, base) {
  const taken = new Set([...allIds(draft), ...(draft.removed || []), ...renamedFromIds(draft)]);
  const root = toId(base) || 'agent';
  if (!taken.has(root)) return root;
  let index = 2;
  while (taken.has(`${root}-${index}`)) index += 1;
  return `${root}-${index}`;
}

/** Add a new sub-agent member (not yet connected) and return it. */
export function addMember(draft, name = 'New agent') {
  const member = newAgent(uniqueId(draft, name), name);
  draft.members.push(member);
  const row = draft.members.length;
  draft.layout[member.agent_id] = { x: Math.min(CANVAS.width - 100, 160 + (row % 4) * 170), y: CANVAS.height - 70 };
  return member;
}

/**
 * Steps Novous runs itself in a Lead squad: no prompt and no tools, the Lead delegates to them like
 * agents (orchestration LEAD_NOVOUS_STEPS). `role` is what the inspector and the Lead see.
 */
export const NOVOUS_STEPS = {
  questionnaire: {
    name: 'Ask the user',
    role: 'Novous step: asks the user the questions the Lead writes in its task (one per line) in a pop-up and passes the answers on.',
  },
  'rag-retriever': {
    name: 'Knowledge search',
    role: 'Novous step: searches the knowledge base with the Lead’s task text as the query and passes the matching passages on.',
  },
  'save-file': {
    name: 'Save to file',
    role: 'Novous step: saves the previous step’s full result as a .txt file in squad_reports/, named from the user’s request and today’s date.',
  },
  // The two below are standalone Python modules in novous_steps/ (their SUMMARY says the same).
  'build-references': {
    name: 'Build references',
    role: 'Novous step: writes the REFERENCES list in code from the tools’ data (APA 7) and corrects the in-text citations to match it.',
  },
  'check-citations': {
    name: 'Check citations',
    role: 'Novous step: checks every reference’s DOI or URL against what the tools returned in this run, finds references listed twice and in-text citations with no reference; on a failure the writer is sent back with the problems.',
  },
};

/** Add a Novous step (not connected yet) and return it. Throws when the squad already has it. */
export function addNovousStep(draft, id) {
  const kind = NOVOUS_STEPS[id];
  if (!kind) throw new Error(`Unknown Novous step: ${id}`);
  if (allIds(draft).includes(id)) throw new Error(`The squad already has the ${kind.name} step.`);
  const step = { ...newAgent(id, kind.name), description: kind.role, programmatic: true, exists: true };
  draft.members.push(step);
  draft.removed = (draft.removed || []).filter(removed => removed !== id);
  const row = draft.members.length;
  draft.layout[id] = { x: Math.min(CANVAS.width - 100, 160 + (row % 4) * 170), y: CANVAS.height - 70 };
  return step;
}

/** Give a squad whose Lead was deleted a new, empty Lead. */
export function addLead(draft) {
  if (draft.lead) return draft.lead;
  const name = `${String(draft.name || '').trim() || 'Squad'} Lead`;
  const lead = newAgent(uniqueId(draft, `${draft.id || toId(draft.name) || 'squad'}-lead`), name);
  delete lead.max_calls;
  delete lead.timeout_s;
  draft.lead = lead;
  draft.layout[lead.agent_id] = draft.leadSpot || { x: CANVAS.width / 2, y: 60 };
  return lead;
}

/** The Lead or a sub-agent leaves the draft. A sub-agent is taken out of the pipeline first, so the
 * steps around it stay joined. Returns the removed agent (null when the id is unknown). */
export function removeAgent(draft, agentId) {
  const isLead = Boolean(draft.lead) && draft.lead.agent_id === agentId;
  const agent = isLead ? draft.lead : draft.members.find(member => member.agent_id === agentId);
  if (!agent) return null;
  // The id its file has: a renamed agent's file still has the old one until the save.
  const fileId = agent.renamedFrom || agentId;
  if (agent.exists && !draft.removed?.includes(fileId)) draft.removed = [...(draft.removed || []), fileId];
  if (isLead) {
    draft.leadSpot = draft.layout[agentId] || draft.leadSpot;
    draft.lead = null;
  } else {
    takeOut(draft, agentId);
    draft.members = draft.members.filter(member => member.agent_id !== agentId);
  }
  delete draft.layout[agentId];
  if (draft.micro) delete draft.micro[agentId];
  return agent;
}

export function removeMember(draft, agentId) {
  if (draft.members.some(member => member.agent_id === agentId)) removeAgent(draft, agentId);
}

/**
 * Rename an agent id everywhere it appears. A saved agent remembers the id its file has (renamedFrom);
 * the save renames the file. Taking the saved id back forgets the rename.
 */
export function renameAgent(draft, oldId, newId) {
  const agent = oldId === draft.lead?.agent_id ? draft.lead : draft.members.find(member => member.agent_id === oldId);
  if (!agent || oldId === newId) return;
  if (agent.exists) {
    agent.renamedFrom ||= oldId;
    if (agent.renamedFrom === newId) delete agent.renamedFrom;
  }
  agent.agent_id = newId;
  draft.edges = draft.edges.map(([from, to]) => [from === oldId ? newId : from, to === oldId ? newId : to]);
  if (draft.micro?.[oldId]) {
    draft.micro[newId] = draft.micro[oldId];
    delete draft.micro[oldId];
  }
  if (draft.layout[oldId]) {
    draft.layout[newId] = draft.layout[oldId];
    delete draft.layout[oldId];
  }
}

/** Why an edge cannot be drawn ('' when it can). */
export function connectProblem(draft, from, to) {
  const members = new Set(draft.members.map(member => member.agent_id));
  const lead = draft.lead?.agent_id;
  if (lead && (from === lead || to === lead)) return 'The Lead is not part of the pipeline; it chooses the moves.';
  if (from === FINISH) return 'Nothing can follow FINISH.';
  if (to === START) return 'Nothing can lead into START.';
  if (from !== START && !members.has(from)) return `"${from}" is not a pipeline step.`;
  if (to !== FINISH && !members.has(to)) return `"${to}" is not a pipeline step.`;
  if (from === START && to === FINISH) return 'Connect START to an agent first.';
  if (draft.edges.some(([a, b]) => a === from && b === to)) return 'That edge already exists.';
  return '';
}

export function addEdge(draft, from, to) {
  const problem = connectProblem(draft, from, to);
  if (!problem) draft.edges.push([from, to]);
  return problem;
}

export function removeEdge(draft, index) {
  draft.edges.splice(index, 1);
}

/** Each step's distance from START along the edges (FINISH ends a path). */
export function pipelineDepths(edges) {
  const depth = new Map([[START, 0]]);
  const queue = [START];
  while (queue.length) {
    const current = queue.shift();
    if (current === FINISH) continue;
    for (const [from, to] of edges) {
      if (from === current && !depth.has(to)) { depth.set(to, depth.get(current) + 1); queue.push(to); }
    }
  }
  return depth;
}

/** A rework edge goes back to an earlier (or the same) step; the canvas draws it dashed. */
export function isRework(depth, [from, to]) {
  if (from === to) return true;
  if (from === START || to === FINISH || !depth.has(from) || !depth.has(to)) return false;
  return depth.get(to) <= depth.get(from);
}

export function isConnected(draft, agentId) {
  return draft.edges.some(([from, to]) => from === agentId || to === agentId);
}

function chainEdges(ids) {
  const chain = [START, ...ids, FINISH];
  return chain.slice(1).map((to, index) => [chain[index], to]);
}

const edgeKey = ([from, to]) => `${from}\u0000${to}`;

/**
 * The order of execution the pipeline implies: connected steps by distance from START (ties by
 * their place on the canvas), the steps not connected yet, and whether the pipeline is a straight
 * line START -> 1 -> 2 -> ... -> FINISH apart from rework edges.
 */
export function executionOrder(draft) {
  const depth = pipelineDepths(draft.edges);
  const ids = draft.members.map(member => member.agent_id);
  const index = new Map(ids.map((id, position) => [id, position]));
  const spot = id => draft.layout?.[id] || { x: 0, y: 0 };
  const order = ids.filter(id => depth.has(id)).sort((a, b) => depth.get(a) - depth.get(b)
    || spot(a).x - spot(b).x || spot(a).y - spot(b).y || index.get(a) - index.get(b));
  const loose = ids.filter(id => !depth.has(id));
  const forward = new Set(draft.edges.filter(edge => !isRework(depth, edge)).map(edgeKey));
  const chain = chainEdges(order).map(edgeKey);
  const straight = forward.size === chain.length && chain.every(key => forward.has(key));
  return { order, loose, straight };
}

/**
 * Make the pipeline the straight line START -> ids... -> FINISH. Rework edges that still point back
 * in the new order are kept; every other edge is replaced. Members not in ids are left unconnected.
 */
export function applyOrder(draft, ids) {
  const depth = pipelineDepths(draft.edges);
  const position = new Map(ids.map((id, index) => [id, index]));
  const rework = draft.edges.filter(([from, to]) => position.has(from) && position.has(to)
    && isRework(depth, [from, to]) && position.get(to) <= position.get(from));
  draft.edges = [...chainEdges(ids), ...rework.map(([from, to]) => [from, to])];
  return draft;
}

/** Move a step to a 0-based place in the order of execution; a step not connected yet joins it there. */
export function placeInOrder(draft, agentId, index) {
  const ids = executionOrder(draft).order.filter(id => id !== agentId);
  ids.splice(Math.max(0, Math.min(ids.length, index)), 0, agentId);
  return applyOrder(draft, ids);
}

/** Take a step out of the pipeline (it stays in the squad): the steps before it now lead to the steps
 * after it. START -> FINISH is only added when START would otherwise have no edge at all. */
export function takeOut(draft, agentId) {
  const depth = pipelineDepths(draft.edges);
  const forward = edge => edge[0] !== edge[1] && !isRework(depth, edge);
  const before = draft.edges.filter(edge => edge[1] === agentId && forward(edge)).map(([from]) => from);
  const after = draft.edges.filter(edge => edge[0] === agentId && forward(edge)).map(([, to]) => to);
  const first = draft.edges.findIndex(([from, to]) => from === agentId || to === agentId);
  const remaining = draft.edges.filter(([from, to]) => from !== agentId && to !== agentId);
  const joins = [];
  const add = ([from, to]) => {
    if (![...remaining, ...joins].some(([a, b]) => a === from && b === to)) joins.push([from, to]);
  };
  const pairs = before.flatMap(from => after.map(to => [from, to])).filter(([from, to]) => from !== to);
  pairs.filter(([from, to]) => !(from === START && to === FINISH)).forEach(add);
  if (pairs.some(([from, to]) => from === START && to === FINISH)
      && ![...remaining, ...joins].some(([from]) => from === START)) {
    add([START, FINISH]);
  }
  remaining.splice(first < 0 ? remaining.length : first, 0, ...joins);  // where the step's edges were
  draft.edges = remaining;
  return draft;
}

/** Put a sub-agent that is not connected yet onto an arrow: A -> B becomes A -> agent -> B. */
export function insertIntoEdge(draft, agentId, edgeIndex) {
  const edge = draft.edges[edgeIndex];
  if (!edge) return 'That arrow no longer exists.';
  if (!draft.members.some(member => member.agent_id === agentId)) return `"${agentId}" is not a sub-agent of this squad.`;
  if (isConnected(draft, agentId)) return `${agentId} is already connected; change its place in the order of execution instead.`;
  const [from, to] = edge;
  if (from === to) return 'Drop it on an arrow between two different steps.';
  draft.edges.splice(edgeIndex, 1, [from, agentId], [agentId, to]);
  return '';
}

/** Line START, the ordered steps and FINISH up along the middle row; the Lead and loose agents stay. */
export function layoutOrder(draft) {
  const ids = [START, ...executionOrder(draft).order, FINISH];
  const step = (CANVAS.width - 120) / Math.max(1, ids.length - 1);
  ids.forEach((id, index) => { draft.layout[id] = { x: 60 + index * step, y: 290 }; });
  return draft;
}

/** How an edge is drawn: 'loop' (to itself), 'rework' (arcs below the steps it skips back over),
 * 'pair' (bowed, beside an opposite edge) or 'line'. */
export function edgeShape(draft, edge, depth = pipelineDepths(draft.edges)) {
  const [from, to] = edge;
  if (from === to) return 'loop';
  if (isRework(depth, edge)) return 'rework';
  const opposite = draft.edges.some(([a, b]) => a === to && b === from);
  return opposite && !isRework(depth, [to, from]) ? 'pair' : 'line';
}

/** The control point of a bowed edge from point a to point b; null for a straight line. */
export function curveControl(a, b, shape) {
  if (shape !== 'pair' && shape !== 'rework') return null;
  const length = Math.hypot(b.x - a.x, b.y - a.y) || 1;
  const bend = shape === 'pair' ? 30 : -Math.max(40, Math.min(140, length * 0.3));
  return { x: (a.x + b.x) / 2 - ((b.y - a.y) / length) * bend, y: (a.y + b.y) / 2 + ((b.x - a.x) / length) * bend };
}

function segmentDistance(point, a, b) {
  const dx = b.x - a.x;
  const dy = b.y - a.y;
  const length = dx * dx + dy * dy;
  const t = length ? Math.max(0, Math.min(1, ((point.x - a.x) * dx + (point.y - a.y) * dy) / length)) : 0;
  return Math.hypot(point.x - (a.x + t * dx), point.y - (a.y + t * dy));
}

function curveDistance(point, a, control, b) {
  let best = Infinity;
  let previous = a;
  for (let step = 1; step <= 16; step += 1) {
    const t = step / 16;
    const next = {
      x: (1 - t) ** 2 * a.x + 2 * (1 - t) * t * control.x + t * t * b.x,
      y: (1 - t) ** 2 * a.y + 2 * (1 - t) * t * control.y + t * t * b.y,
    };
    best = Math.min(best, segmentDistance(point, previous, next));
    previous = next;
  }
  return best;
}

/** The index of the edge drawn nearest a canvas point (closer than `within` units), ignoring
 * self-loops and edges that touch `skip`; -1 when none is that close. */
export function nearestEdge(draft, point, { skip = null, within = 24 } = {}) {
  const center = id => draft.layout?.[id] || { x: CANVAS.width / 2, y: CANVAS.height / 2 };
  const depth = pipelineDepths(draft.edges);
  let best = -1;
  let bestDistance = within;
  draft.edges.forEach((edge, index) => {
    const [from, to] = edge;
    if (from === to || from === skip || to === skip) return;
    const a = center(from);
    const b = center(to);
    const control = curveControl(a, b, edgeShape(draft, edge, depth));
    const distance = control ? curveDistance(point, a, control, b) : segmentDistance(point, a, b);
    if (distance < bestDistance) { best = index; bestDistance = distance; }
  });
  return best;
}

function reachable(edges) {
  const seen = new Set();
  const todo = [START];
  while (todo.length) {
    const current = todo.pop();
    for (const [from, to] of edges) {
      if (from === current && !seen.has(to)) { seen.add(to); todo.push(to); }
    }
  }
  return seen;
}

/** The problems the server would refuse (errors) and things worth a look (warnings). */
export function checkDraft(draft) {
  const errors = [];
  const warnings = [];
  if (!String(draft.name || '').trim()) errors.push('The squad needs a name.');
  if (!draft.lead) errors.push('The squad needs a Lead: click "+ Add Lead" on the canvas.');
  const agents = [
    ...(draft.lead ? [{ role: 'Lead', agent: draft.lead }] : []),
    ...draft.members.map(agent => ({ role: `Member "${agent.agent_id}"`, agent })),
  ];
  const ids = agents.map(item => item.agent.agent_id);
  const repeated = [...new Set(ids.filter((id, index) => ids.indexOf(id) !== index))];
  if (repeated.length) errors.push(`Each agent id may appear once: ${repeated.join(', ')}.`);
  for (const { role, agent } of agents) {
    if (!ID_PATTERN.test(agent.agent_id)) errors.push(`${role}: ids use lowercase letters, digits, '-' or '_'.`);
    if (!String(agent.name || '').trim()) errors.push(`${role}: a name is required.`);
    if (UNSAFE_LABEL.test(agent.name || '') || UNSAFE_LABEL.test(agent.description || '')) {
      errors.push(`${role}: names and descriptions cannot contain double quotes, backslashes or line breaks.`);
    }
    if (agent.programmatic) continue;
    if (agent === draft.lead && agent.skills?.length) {
      errors.push('Lead: the Lead decides the steps and has no tools, so it cannot run skills; give them to a sub-agent.');
    }
    if (!agent.exists && !String(agent.prompt || '').trim()) errors.push(`${role}: a new agent needs a prompt.`);
    const unfilled = [...new Set([...String(agent.prompt || '').matchAll(PLACEHOLDER)].map(match => match[1]))];
    if (unfilled.length) warnings.push(`${role}: the prompt still has ${unfilled.map(name => `[${name}]`).join(', ')}.`);
  }
  if (!draft.edges.some(([from]) => from === START)) errors.push('START needs at least one outgoing edge.');
  const seen = reachable(draft.edges);
  const unreachable = draft.members.map(member => member.agent_id).filter(id => !seen.has(id));
  if (unreachable.length) errors.push(`Not reachable from START: ${unreachable.join(', ')}.`);
  if (!seen.has(FINISH)) errors.push('FINISH is not reachable from START.');
  for (const [key, value] of Object.entries(draft.limits || {})) {
    const [low, high] = LIMIT_RANGES[key] || [];
    if (value !== null && value !== '' && (low === undefined || !Number.isInteger(value) || value < low || value > high)) {
      errors.push(`Limit ${key} must be a whole number from ${low} to ${high}.`);
    }
  }
  for (const member of draft.members) {
    for (const [key, [low, high]] of Object.entries(NODE_RANGES)) {
      const value = member[key];
      if (value !== null && value !== undefined && (!Number.isInteger(value) || value < low || value > high)) {
        errors.push(`Member "${member.agent_id}": ${key} must be a whole number from ${low} to ${high}.`);
      }
    }
  }
  return { errors, warnings };
}

/** The Lead's [SQUAD AGENTS] text: one line per member, mentioning it but never how to call it. */
export function squadAgentsText(draft) {
  if (!draft.members.length) return '(No agents yet.)';
  return draft.members.map(member => {
    const role = String(member.description || '').trim();
    const tools = member.tools?.length ? ` Tools: ${member.tools.join(', ')}.` : '';
    return `- **${member.name || member.agent_id}** (\`${member.agent_id}\`)${role ? `: ${role.replace(/\.$/, '')}.` : '.'}${tools}`;
  }).join('\n');
}

/** Keep the Lead prompt's agent list current: fill [SQUAD AGENTS], or rewrite its "## Squad Agents" section. */
export function refreshSquadAgents(prompt, draft) {
  const text = String(prompt || '');
  const list = squadAgentsText(draft);
  if (text.includes('[SQUAD AGENTS]')) return text.split('[SQUAD AGENTS]').join(list);
  const match = /(^|\n)## Squad Agents[^\n]*\n([\s\S]*?)(?=\n## |$)/.exec(text);
  if (!match) return text;
  const start = match.index + match[1].length;
  const heading = text.slice(start).split('\n', 1)[0];
  return `${text.slice(0, start)}${heading}\n${list}\n${text.slice(match.index + match[0].length)}`;
}

/** Fill the squad's own values into a template (other placeholders stay for the Prompt Starter). */
export function fillTemplate(template, draft, agent) {
  const values = {
    'AGENT NAME': agent.name, 'AGENT ID': agent.agent_id, 'SUB-AGENT NAME': agent.name, 'SUB-AGENT ID': agent.agent_id,
    'SQUAD NAME': draft.name, 'SQUAD OBJECTIVE': draft.objective || '[SQUAD OBJECTIVE]',
    'SQUAD AGENTS': squadAgentsText(draft),
  };
  return String(template || '').replace(PLACEHOLDER, (match, name) => values[name] ?? match);
}

/** The body for PUT /api/squads/{id}. */
export function savePayload(draft) {
  // A sub-agent's tool-use settings, sent once they are on or were changed (so untouched agents' files
  // keep their keys as they are); the Lead and Novous steps never send them.
  const toolSettings = item => (item.programmatic || item === draft.lead
    || !(item.remindEveryTurn || String(item.toolReminder || '').trim() || item.requireToolCall || item.toolSettingsTouched))
    ? {}
    : {
      remind_every_turn: Boolean(item.remindEveryTurn),
      tool_reminder: String(item.toolReminder || '').trim(),
      require_tool_call: Boolean(item.requireToolCall),
    };
  const agent = item => ({
    agent_id: item.agent_id,
    name: String(item.name || item.agent_id).trim(),
    description: String(item.description || '').trim(),
    model: item.model || '',
    tools: item.programmatic ? [] : [...(item.tools || [])],
    prompt: item.programmatic ? null : (item.exists && !String(item.prompt || '').trim() ? null : item.prompt),
    ...(item.exists && item.renamedFrom && item.renamedFrom !== item.agent_id ? { renamed_from: item.renamedFrom } : {}),
    ...toolSettings(item),
    // A sub-agent's squad skills ([] removes them); the Lead and Novous steps never have any.
    ...(item.programmatic || item === draft.lead ? {} : { skills: [...(item.skills || [])] }),
  });
  const limits = Object.fromEntries(Object.entries(draft.limits || {})
    .filter(([, value]) => Number.isInteger(value)));
  const ids = new Set([START, FINISH, ...allIds(draft)]);
  const layout = Object.fromEntries(Object.entries(draft.layout || {})
    .filter(([id]) => ids.has(id))
    .map(([id, point]) => [id, { x: Math.round(point.x), y: Math.round(point.y) }]));
  return {
    name: String(draft.name || '').trim(),
    description: String(draft.description || '').trim(),
    objective: String(draft.objective || '').trim(),
    knowledge_branch: String(draft.knowledgeBranch || '').trim(),
    lead: draft.lead ? agent(draft.lead) : null,
    members: draft.members.map(agent),
    pipeline: {
      nodes: draft.members.map(member => ({
        agent: member.agent_id,
        ...(Number.isInteger(member.max_calls) ? { max_calls: member.max_calls } : {}),
        ...(Number.isInteger(member.timeout_s) ? { timeout_s: member.timeout_s } : {}),
      })),
      edges: draft.edges.map(([from, to]) => [from, to]),
      limits,
      layout,
      micro: Object.fromEntries(Object.entries(copyMicro(draft.micro))
        .filter(([target, list]) => list.length && (target === draft.lead?.agent_id
          || draft.members.some(member => member.agent_id === target && !member.programmatic)))),
    },
  };
}

/** Place nodes that have no position yet: Lead on top, START left, members by depth, FINISH right. */
export function autoLayout(draft, force = false) {
  const layout = force ? {} : { ...draft.layout };
  const midY = 290;
  const depth = new Map([[START, 0]]);
  const queue = [START];
  while (queue.length) {
    const current = queue.shift();
    for (const [from, to] of draft.edges) {
      if (from === current && to !== FINISH && !depth.has(to)) { depth.set(to, depth.get(current) + 1); queue.push(to); }
    }
  }
  const columns = Math.max(1, ...[...depth.values()]) + 1;
  const step = Math.min(200, (CANVAS.width - 140) / columns);
  const byColumn = new Map();
  draft.members.forEach(member => {
    const column = depth.get(member.agent_id) ?? -1;
    byColumn.set(column, [...(byColumn.get(column) || []), member.agent_id]);
  });
  const place = (id, x, y) => { if (!layout[id]) layout[id] = { x, y }; };
  if (draft.lead) place(draft.lead.agent_id, CANVAS.width / 2, 60);
  place(START, 60, midY);
  for (const [column, ids] of byColumn) {
    ids.forEach((id, index) => {
      if (column < 0) place(id, 160 + index * 170, CANVAS.height - 60);
      else place(id, 60 + column * step, midY + (index - (ids.length - 1) / 2) * 90);
    });
  }
  place(FINISH, Math.min(CANVAS.width - 60, 60 + columns * step), midY);
  draft.layout = layout;
  return draft;
}
