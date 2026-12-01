/**
 * Squad Prompt Starter: the pure part (no DOM), so it can be tested on its own.
 *
 * The prompt is the one source of truth for its `## ` sections. The starter's Setup fields read and
 * write the Role and Responsibilities sections; the Build tab writes the remaining sections one at a
 * time, in document order, each building on the ones before it without repeating them.
 */
import { executionOrder, squadAgentsText } from '../squads/pipeline_model.js';
import { LEAD_VARIABLE_PREPROMPTS, STARTER_VARIABLE_DESCRIPTIONS, STARTER_VARIABLE_PREPROMPTS } from '../starter_prompts.js';

// The Prompt Starter's variable pattern: [ROLE], [OUTPUT FORMAT], ...
const PLACEHOLDER = /\[([A-Z][A-Z0-9 _-]{0,63})\]/g;
const ONLY_PLACEHOLDER = /^\[[A-Z][A-Z0-9 _-]{0,63}\]$/;
const TOOL_VARIABLE = /^TOOL \d+$/;
// Filled by the squad builder from the squad itself, never written by the model.
const BUILDER_FILLED = new Set(['SQUAD AGENTS', 'SQUAD OBJECTIVE', 'SQUAD NAME', 'AGENT NAME', 'AGENT ID',
  'SUB-AGENT NAME', 'SUB-AGENT ID']);
const NAME_PLACEHOLDERS = new Set(['[AGENT NAME]', '[SUB-AGENT NAME]']);

/** Where a missing Setup section goes: after the first of these headings the prompt has (else after the title). */
export const SECTION_PLACEMENT = {
  Role: [],
  Responsibilities: ['Squad Agents', 'Purpose', 'Role'],
};

/** Run fn on the text with \n line endings and give the result the text's own line endings back. */
function withEol(text, fn) {
  const value = String(text ?? '');
  const crlf = value.includes('\r\n');
  const result = fn(value.replace(/\r\n/g, '\n'));
  return crlf ? result.replace(/\r?\n/g, '\r\n') : result;
}

const lf = text => String(text ?? '').replace(/\r\n/g, '\n');

const sameHeading = (a, b) => String(a).trim().replace(/\s+/g, ' ').toLowerCase()
  === String(b).trim().replace(/\s+/g, ' ').toLowerCase();

/** The text's lines with their offsets, and which are headings (outside frontmatter and code fences). */
function scan(text) {
  const lines = [];
  let offset = 0;
  let fence = null;
  let frontmatter = text.startsWith('---\n');
  text.split('\n').forEach((line, index) => {
    const entry = { line, start: offset, level: 0, heading: '' };
    offset += line.length + 1;
    lines.push(entry);
    if (frontmatter) {
      if (index > 0 && line.trim() === '---') frontmatter = false;
      return;
    }
    const fenceMatch = /^\s*(```+|~~~+)/.exec(line);
    if (fenceMatch) {
      if (!fence) fence = fenceMatch[1][0];
      else if (fenceMatch[1][0] === fence) fence = null;
      return;
    }
    if (fence) return;
    const heading = /^(#{1,2})\s+(.+?)\s*#*\s*$/.exec(line);
    if (heading) Object.assign(entry, { level: heading[1].length, heading: heading[2] });
  });
  return lines;
}

/**
 * The `## ` sections in order: { heading, body, start, bodyStart, end }. `start` is where the heading
 * line begins, `bodyStart` the line after it, `end` where the next heading begins (or the text ends).
 * Offsets are in the text with \n line endings.
 */
export function promptSections(prompt) {
  const text = lf(prompt);
  const lines = scan(text);
  const sections = [];
  lines.forEach((entry, index) => {
    if (entry.level !== 2) return;
    const next = lines.slice(index + 1).find(item => item.level > 0);
    const bodyStart = Math.min(text.length, entry.start + entry.line.length + 1);
    const end = next ? next.start : text.length;
    sections.push({ heading: entry.heading, body: text.slice(bodyStart, end).trim(), start: entry.start, bodyStart, end });
  });
  return sections;
}

function findSection(text, heading) {
  return promptSections(text).find(section => sameHeading(section.heading, heading)) || null;
}

/** A section's body, or '' when it is missing or only holds a placeholder such as [ROLE]. */
export function readSection(prompt, heading) {
  const section = findSection(prompt, heading);
  if (!section || ONLY_PLACEHOLDER.test(section.body)) return '';
  return section.body;
}

/** The placeholder name for a heading: "Output Format" -> "OUTPUT FORMAT". */
export function placeholderName(heading) {
  let name = String(heading || '').toUpperCase().replace(/[^A-Z0-9 _-]+/g, ' ').replace(/\s+/g, ' ').trim();
  if (!/^[A-Z]/.test(name)) name = `SECTION ${name}`.trim();
  return name.slice(0, 64).trimEnd();
}

/** Add a block at pos with one blank line around it. */
function insertBlock(text, pos, block) {
  const before = text.slice(0, pos);
  const after = text.slice(pos);
  const lead = !before ? '' : before.endsWith('\n\n') ? '' : before.endsWith('\n') ? '\n' : '\n\n';
  const tail = !after ? '' : after.startsWith('\n') ? '' : '\n';
  return `${before}${lead}${block}${tail}${after}`;
}

/** Where a new section goes: after the first `after` heading that exists, else after the title line. */
function insertionPoint(text, after = []) {
  const sections = promptSections(text);
  for (const heading of [].concat(after)) {
    const anchor = sections.find(section => sameHeading(section.heading, heading));
    if (anchor) return { pos: anchor.end, anchor: anchor.heading };
  }
  const title = scan(text).find(entry => entry.level === 1);
  if (title) return { pos: Math.min(text.length, title.start + title.line.length + 1), anchor: null };
  return { pos: text.length, anchor: null };
}

/**
 * Replace a section's body, or add the section when it is missing (see insertionPoint). The rest of the
 * text stays as it was; the blank lines after the section are kept.
 */
export function writeSection(prompt, heading, body, { after = SECTION_PLACEMENT[heading] || [] } = {}) {
  return withEol(prompt, text => {
    const value = lf(body).trim();
    const section = findSection(text, heading);
    if (!section) {
      const { pos } = insertionPoint(text, after);
      return insertBlock(text, pos, `## ${heading}\n${value}\n`);
    }
    const region = text.slice(section.bodyStart, section.end);
    const trailing = /\s*$/.exec(region)[0];
    let keep = trailing.includes('\n') ? trailing.slice(trailing.indexOf('\n')) : '';
    // A heading follows: keep one blank line before it.
    if (section.end < text.length && !keep.startsWith('\n\n')) keep = '\n\n';
    return `${text.slice(0, section.bodyStart)}${value}${value ? keep : keep.replace(/^\n/, '')}${text.slice(section.end)}`;
  });
}

/** Add an empty section (holding its placeholder, so it becomes a build step). Throws if it exists. */
export function insertSection(prompt, heading, { after = [] } = {}) {
  const name = String(heading || '').trim();
  if (!name) throw new Error('Give the section a heading.');
  if (/[\r\n]/.test(name) || name.startsWith('#')) throw new Error('A heading is one line of text, without #.');
  if (findSection(prompt, name)) throw new Error(`The prompt already has a "${name}" section.`);
  return writeSection(prompt, name, `[${placeholderName(name)}]`, { after });
}

/** Update the `# Title` line when it still shows the old name or a name placeholder. */
export function renameTitle(prompt, oldName, newName) {
  const name = String(newName || '').trim();
  if (!name) return String(prompt ?? '');
  return withEol(prompt, text => {
    const title = scan(text).find(entry => entry.level === 1);
    if (!title) return text;
    const current = title.heading.trim();
    if (current !== String(oldName || '').trim() && !NAME_PLACEHOLDERS.has(current)) return text;
    return `${text.slice(0, title.start)}# ${name}${text.slice(title.start + title.line.length)}`;
  });
}

/** The placeholders still in the prompt (in order, once each), apart from [TOOL n]. */
export function unfilledVariables(prompt) {
  return [...new Set([...String(prompt ?? '').matchAll(PLACEHOLDER)].map(match => match[1]))]
    .filter(name => !TOOL_VARIABLE.test(name));
}

/** The placeholders in a section body the model writes (not the builder's own, not [TOOL n]). */
function openTokens(body) {
  return [...new Set([...String(body).matchAll(PLACEHOLDER)].map(match => match[1]))]
    .filter(name => !BUILDER_FILLED.has(name) && !TOOL_VARIABLE.test(name));
}

/** A section still to write: empty, or holding a placeholder the model fills. */
function isOpen(section) {
  return !section.body || openTokens(section.body).length > 0;
}

/** A section with text of its own (not only a placeholder). */
function isWritten(section) {
  return Boolean(section.body) && !ONLY_PLACEHOLDER.test(section.body);
}

/**
 * The sections still to write, in document order: { heading, token, name }. `token` is the placeholder
 * to replace inside the section (other text in it stays), or null when the section is empty. Sections
 * with only written text are not steps; the builder's own placeholders ([SQUAD AGENTS], ...) are not either.
 */
export function buildSteps(prompt) {
  const steps = [];
  for (const section of promptSections(prompt)) {
    const tokens = openTokens(section.body);
    if (tokens.length) tokens.forEach(token => steps.push({ heading: section.heading, token, name: token }));
    else if (!section.body) steps.push({ heading: section.heading, token: null, name: placeholderName(section.heading) });
  }
  return steps;
}

/** Write a step's text: replace its placeholder in the section, or set the section's body. */
export function fillStep(prompt, step, value) {
  const text = lf(value).trim();
  if (!step.token) return writeSection(prompt, step.heading, text, step.after ? { after: step.after } : undefined);
  return withEol(prompt, source => {
    const section = findSection(source, step.heading);
    if (!section) throw new Error(`The prompt no longer has a "${step.heading}" section.`);
    const region = source.slice(section.bodyStart, section.end);
    const at = region.indexOf(`[${step.token}]`);
    if (at < 0) throw new Error(`The "${step.heading}" section no longer holds [${step.token}].`);
    const filled = `${region.slice(0, at)}${text}${region.slice(at + step.token.length + 2)}`;
    return `${source.slice(0, section.bodyStart)}${filled}${source.slice(section.end)}`;
  });
}

// --- Prompts sent to the model ------------------------------------------------------------------

/** The choices-store key for a saved pre-prompt; the Prompt Starter's wizard uses the same keys. */
export function prepromptKey(name) {
  return `AI PRE-PROMPT ${name}`.slice(0, 64).trimEnd();
}

// The squad starter's own defaults for sections with several steps or duties: ### sub-headings, not
// numbered lists (see FORMAT_RULE). The Prompt Starter keeps its defaults in starter_prompts.js.
const SQUAD_PREPROMPTS = {
  'INSTRUCTIONS': 'Write the Instructions section: the steps this sub-agent follows to complete the task the Lead '
    + 'assigns, using only its listed tools. Give each step its own ### sub-heading followed by one or two plain sentences; 3-6 steps.',
  'EXECUTION INSTRUCTIONS': 'Write the Execution Instructions section: the steps the agent follows when performing its task. '
    + 'Give each step its own ### sub-heading followed by one or two plain sentences; 3-6 steps.',
  'RESPONSIBILITIES': 'Write the Responsibilities section: 3-6 concrete duties this agent is responsible for. '
    + 'Give each duty its own ### sub-heading followed by one plain sentence.',
};
const SQUAD_LEAD_PREPROMPTS = {
  'RESPONSIBILITIES': 'Write the Responsibilities section for a squad Lead: 3-6 duties for coordinating the agents below '
    + 'toward the objective. Give each duty its own ### sub-heading followed by one plain sentence. '
    + 'Do not mention tools, function calls or how agents are invoked.',
  'EXECUTION INSTRUCTIONS': "Write the Execution Instructions section for a squad Lead: how the Lead reviews each agent's "
    + 'result, chooses the next agent the pipeline allows or decides the objective is met, and when to stop because it '
    + 'cannot be met. Give each step its own ### sub-heading followed by one or two plain sentences. '
    + 'Do not mention tools, JSON or how agents are invoked.',
};

/** Sent with every section: structure comes from sub-headings only (no numbers, emphasis or backticks). */
export const FORMAT_RULE = 'Format: plain markdown. When the section covers several steps or topics, give each its own '
  + '### sub-heading (#### under it if needed), followed by plain sentences or - bullets. Never use numbered lists, '
  + 'bold or italics (no ** __ * _ emphasis markers). Never use backticks: write tool names, file names and code as '
  + 'plain text, and indent any example by four spaces instead of fencing it. Never use # or ## headings; those belong '
  + 'to the prompt itself. This format overrides any formatting asked for above.';

/** The instructions a step starts with: the user's saved ones, else the Lead's or the general default. */
export function defaultPreprompt(step, kind, choices = {}) {
  const saved = (choices[prepromptKey(step.name)] || []).slice(-1)[0];
  if (saved) return saved;
  if (kind === 'lead') {
    const lead = SQUAD_LEAD_PREPROMPTS[step.name] || LEAD_VARIABLE_PREPROMPTS[step.name];
    if (lead) return lead;
  }
  return SQUAD_PREPROMPTS[step.name] || STARTER_VARIABLE_PREPROMPTS[step.name]
    || `Write the ${step.heading} section of this agent prompt.`;
}

/**
 * What the prompt already says around a step: the written sections before it, the text its own section
 * keeps (around its placeholder), the written sections after it, and the headings still to be written.
 */
export function sectionContext(prompt, step) {
  const text = lf(prompt);
  const sections = promptSections(text);
  const found = sections.findIndex(section => sameHeading(section.heading, step.heading));
  let split = found;
  if (found < 0) {
    // Not there yet: it will go after its anchor (or the title), so everything up to there is earlier.
    const { anchor } = insertionPoint(text, step.after || SECTION_PLACEMENT[step.heading] || []);
    split = anchor ? sections.findIndex(section => section.heading === anchor) + 1 : 0;
  }
  const later = sections.slice(found < 0 ? split : found + 1);
  const withoutOpenTokens = body => body.replace(PLACEHOLDER, (match, name) => (BUILDER_FILLED.has(name) ? match : '')).trim();
  return {
    earlier: sections.slice(0, split).filter(isWritten)
      .map(section => ({ heading: section.heading, body: withoutOpenTokens(section.body) }))
      .filter(section => section.body),
    own: found >= 0 && step.token ? sections[found].body.split(`[${step.token}]`).join('').trim() : '',
    laterWritten: later.filter(section => isWritten(section) && !isOpen(section))
      .map(section => ({ heading: section.heading, body: section.body })),
    laterOpen: later.filter(isOpen).map(section => section.heading),
  };
}

function block(title, sections) {
  if (!sections.length) return '';
  return `\n\n${title}\n${sections.map(section => `## ${section.heading}\n${section.body}`).join('\n\n')}`;
}

function setupLines(ctx) {
  const agent = ctx.agent || {};
  const lines = [`- Name: ${agent.name || '(unnamed)'}`];
  // Typographic quotes: a model that echoes them leaves nothing the save check refuses.
  lines.push(ctx.kind === 'lead'
    ? `- Kind: the Lead of the “${ctx.squad?.name || 'squad'}” squad`
    : `- Kind: a sub-agent of the “${ctx.squad?.name || 'squad'}” squad; reports to ${agent.reportsTo || 'the Lead'}`);
  if (agent.description) lines.push(`- Description: ${agent.description}`);
  if (ctx.squad?.objective) lines.push(`- Squad objective: ${ctx.squad.objective}`);
  // The Lead decides without tools, so its prompt never hears about them.
  if (ctx.kind !== 'lead') {
    const tools = agent.tools || [];
    lines.push(tools.length
      ? `- Tools:\n${tools.map(tool => `  - ${tool.name}${tool.description ? `: ${String(tool.description).split('\n')[0]}` : ''}`).join('\n')}`
      : '- Tools: none');
  }
  return lines.join('\n');
}

// Sections that are a sub-agent's working steps: they must say how and when each tool is used.
const STEP_SECTIONS = new Set(['INSTRUCTIONS', 'EXECUTION INSTRUCTIONS']);
const KNOWLEDGE_TOOL_NAMES = ['search_knowledge_branch', 'list_knowledge_branch_documents', 'read_knowledge_branch_document',
  'get_knowledge_catalog'];

/**
 * A sub-agent's rules for using its tools reliably: every section says its reply is its result (small
 * models otherwise reply with a made-up "report success" call); its working steps name each tool,
 * search first when it can, and end with what the reply must contain.
 */
function toolRules(step, ctx) {
  const tools = (ctx.agent?.tools || []).map(tool => (typeof tool === 'string' ? tool : tool.name));
  const rules = ['Never tell the agent to report, confirm or verify success, or to reply with a function call: '
    + 'its reply is its result, and Novous saves it for the Lead.'];
  if (!STEP_SECTIONS.has(step.name)) return rules;
  if (!tools.length) {
    rules.push('This agent has no tools: do not describe searching, reading files or calling any tool; it works '
      + 'from its task and the input it is given.');
    return rules;
  }
  rules.push('Every tool listed under Agent setup gets a step that names it exactly, says when to call it and what to pass.');
  if (tools.some(tool => KNOWLEDGE_TOOL_NAMES.includes(tool))) {
    rules.push('Start with a step that searches the knowledge base (search_knowledge_branch) for what the task needs, '
      + 'leaving knowledge_branch_id empty unless a specific branch is required, and uses the passages it finds.');
  }
  if (tools.includes('ask_user_window')) {
    rules.push('Include a step that calls ask_user_window with a JSON object of two to four short questions, for example '
      + '{"q1": "...", "q2": "..."}, and uses the answers.');
  }
  rules.push('Do not add steps that save the result to the scratchpad or read it back: Novous saves the reply. '
    + 'End with a step that says what the reply must contain: the full result itself.');
  return rules;
}

/** The Lead's rules: it only delegates or finishes, in the pipeline's order. */
function leadRules(ctx) {
  const rules = ['The Lead only gives one agent its next task, or finishes. It cannot ask the user, search, read or '
    + 'write anything itself: describe which agent does what, and when to finish.'];
  if (ctx.pipeline) rules.push('Follow the order of execution given below: name the agents in that order.');
  if (ctx.askStep) {
    rules.push('To ask the user something, the Lead delegates to the Ask the user step and writes the questions in its '
      + 'task, one per line.');
  }
  if (ctx.buildStep) {
    rules.push('After the writer, the Lead delegates to the Build references step: Novous writes the reference list '
      + 'from the tools’ data, so the Lead never asks the writer for one. When the step fails, the Lead sends the '
      + 'writer back to fix the listed problems.');
  }
  if (ctx.checkStep) {
    rules.push(`After ${ctx.buildStep ? 'Build references' : 'the writer'}, the Lead delegates to the Check citations `
      + 'step. When the check fails, the Lead sends the writer back to fix the listed citations; when it passes, the '
      + 'Lead moves on.');
  }
  if (ctx.saveStep) {
    rules.push('To keep a result as a file, the Lead delegates to the Save to file step right after the agent that '
      + 'wrote it, with a short task such as "Save the review"; Novous names and saves the file itself.');
  }
  return rules;
}

/**
 * The request for one section. ctx: { kind: 'lead'|'subagent', squad: { name, objective },
 * agent: { name, description, reportsTo, tools: [{ name, description }] }, agentsText, leadRole,
 * preprompt, addition }. The earlier sections go in full and in order, with the rule not to repeat them.
 */
export function sectionPrompt(prompt, step, ctx) {
  const lead = ctx.kind === 'lead';
  const context = sectionContext(prompt, step);
  // The Lead decides without tools: its request never carries the tools section either.
  const keep = section => !(lead && isToolsHeading(section.heading));
  const earlier = context.earlier.filter(keep);
  const laterWritten = context.laterWritten.filter(keep);
  const laterOpen = context.laterOpen.filter(heading => keep({ heading }));
  const { own } = context;
  const meaning = STARTER_VARIABLE_DESCRIPTIONS[step.name];
  const rules = [
    `Output only the body of the "## ${step.heading}" section: no heading, no preamble, no closing remarks.`,
    'Build on the earlier sections below: stay consistent with them and refer to them where useful.',
    'Do not repeat, restate or paraphrase anything the earlier sections, the already written later sections '
      + `or this section's kept text already say. Add only what is new for "${step.heading}".`,
  ];
  if (laterOpen.length) rules.push(`Leave the topics of the sections still to be written (${laterOpen.join(', ')}) to those sections.`);
  rules.push(lead
    ? 'Never mention tools, function calls, JSON or how agents are invoked: Novous starts the agents.'
    : 'Never describe calling or delegating to other agents: Novous coordinates the squad.');
  rules.push(...(lead ? leadRules(ctx) : toolRules(step, ctx)));
  rules.push(FORMAT_RULE);
  let text = String(ctx.preprompt || '').trim();
  if (ctx.addition?.trim()) text += `\n\n${ctx.addition.trim()}`;
  text += `\n\nYou are writing the "## ${step.heading}" section of the prompt for ${lead ? 'the Lead' : 'a sub-agent'} `
    + `“${ctx.agent?.name || ''}” in the “${ctx.squad?.name || ''}” squad.${meaning ? ` ${step.heading} means: ${meaning}` : ''}`;
  text += `\n\nRules:\n${rules.map((rule, index) => `${index + 1}. ${rule}`).join('\n')}`;
  text += `\n\nAgent setup:\n${setupLines(ctx)}`;
  if (ctx.agentsText) text += `\n\nThe squad's sub-agents:\n${ctx.agentsText}`;
  if (lead && ctx.pipeline) text += `\n\nOrder of execution (the pipeline the Lead must follow):\n${ctx.pipeline}`;
  if (!lead && ctx.leadRole) text += `\n\nThe Lead's role:\n${ctx.leadRole}`;
  text += block('Earlier sections (already written, in order):', earlier);
  if (own) text += `\n\nThis section already contains (kept as it is; do not repeat it):\n${own}`;
  text += block('Later sections (already written; do not repeat them):', laterWritten);
  return text;
}

/** The request for the agent's one-line description (an agent field, not a prompt section). */
export function descriptionPrompt(prompt, ctx) {
  const lead = ctx.kind === 'lead';
  const sections = promptSections(prompt).filter(isWritten).map(section => ({ heading: section.heading, body: section.body }));
  let text = `${STARTER_VARIABLE_PREPROMPTS.DESCRIPTION}\n\nOutput only that one sentence on one line: no quotation `
    + 'marks or double quotes, no line breaks, no markdown, no preamble.';
  if (lead) text += ' Do not mention tools or how agents are invoked.';
  text += `\n\nAgent setup:\n${setupLines({ ...ctx, agent: { ...ctx.agent, description: '' } })}`;
  if (ctx.agentsText) text += `\n\nThe squad's sub-agents:\n${ctx.agentsText}`;
  text += block('The prompt so far:', sections);
  return text;
}

/** The model's reply as a section body: without an echoed heading or a fence around the whole reply. */
export function cleanResponse(text, heading) {
  let value = lf(text).trim();
  const fenced = /^```[a-z]*\n([\s\S]*?)\n```$/i.exec(value);
  if (fenced) value = fenced[1].trim();
  const first = value.split('\n', 1)[0];
  const bare = first.replace(/^#+\s*/, '').replace(/[:*]+$/g, '').replace(/^\*+/, '').trim();
  if ((/^#+\s/.test(first) || /:\s*$/.test(first) || /^\*\*.+\*\*:?$/.test(first)) && sameHeading(bare, heading)) {
    value = value.slice(first.length).trim();
  }
  return value;
}

// --- Heading format: structure from ### sub-headings; no numbers, emphasis or backticks ----------

const FENCE_LINE = /^\s*(```+|~~~+)/;
const LIST_LINE = /^\s*(?:[-*+]|\d+[.)])\s+/;
const CODE_INDENT = /^(?: {4}|\t)/;
// Written by Novous, not the model: the Lead's agent list, and the tools section a save generates.
// Tidy format leaves them alone.
const BUILDER_SECTIONS = new Set(['squad agents', 'available tools', 'tools']);
// The heading the save treats as the tools section (agent_library.TOOLS_HEADING_PATTERN).
const TOOLS_HEADING = /^(available\s+)?tools$/i;

/** Whether a heading is the tools section the save regenerates (## Tools or ## Available Tools). */
export function isToolsHeading(heading) {
  return TOOLS_HEADING.test(String(heading || '').trim());
}

/**
 * Put the "## Available Tools" section a save would write into the prompt now, the way the save does
 * (agent_library._apply_section): it replaces a ## Tools / ## Available Tools section in place, is
 * added at the end when there is none, and is removed when `section` is empty (no tools).
 */
export function applyToolsSection(prompt, section) {
  return withEol(prompt, text => {
    const value = lf(section).trim();
    const found = promptSections(text).find(item => isToolsHeading(item.heading));
    const before = (found ? text.slice(0, found.start) : text).replace(/\s+$/, '');
    const after = found ? text.slice(found.end).trim() : '';
    let result = before;
    if (value) result += `${before ? '\n\n' : ''}${value}`;
    if (after) result += `${result ? '\n\n' : ''}${after}`;
    return `${result}\n`;
  });
}

/** The tools section the prompt has now ('' when none), to compare with what a save would write. */
export function toolsSectionText(prompt) {
  const text = lf(prompt);
  const found = promptSections(text).find(item => isToolsHeading(item.heading));
  return found ? text.slice(found.start, found.end).trim() : '';
}

/** Bold and italic markers go (their text stays), `code` spans become plain text, stray backticks go. */
function plainInline(text) {
  const spans = [];
  const value = String(text)
    .replace(/(`+)(.+?)\1/g, (match, ticks, code) => { spans.push(code); return `${spans.length - 1}`; })
    .replace(/(\*\*\*|___)(?=\S)(.+?)(?<=\S)\1/g, '$2')
    .replace(/\*\*(?=\S)(.+?)(?<=\S)\*\*/g, '$1')
    // __bold__, but not a name such as __init__ (so tidying twice changes nothing more).
    .replace(/(?<![A-Za-z0-9_])__(?=\S)(.+?)(?<=\S)__(?![A-Za-z0-9_])/g, (match, inner) => (/^\w+$/.test(inner) ? match : inner))
    .replace(/(?<![*\w])\*(?=[^\s*])(.+?)(?<=[^\s*])\*(?![*\w])/g, '$1')
    .replace(/(?<![A-Za-z0-9_])_(?=[^\s_])(.+?)(?<=[^\s_])_(?![A-Za-z0-9_])/g, '$1')
    .replace(/\*\*+/g, '')
    .replace(/`/g, '');
  return value.replace(/(\d+)/g, (match, index) => spans[Number(index)]);
}

/**
 * A section body in the squad starter's format: steps and topics as ### sub-headings (#### under
 * them), plain sentences and - bullets, no numbered lists, no bold or italics, no backticks.
 * "1. **Label**: text" becomes "### Label" then "text"; a code fence becomes an indented block (an
 * indented "# comment" is no heading, so it cannot split the prompt); an indented block stays as it is.
 */
export function headingFormat(text) {
  const out = [];
  let fence = null;
  let inCode = false;
  let previous = '';  // the last non-blank line of the source
  const blankBefore = () => { if (out.length && out[out.length - 1].trim()) out.push(''); };
  const heading = (level, label, rest = '') => {
    blankBefore();
    out.push(`${'#'.repeat(level)} ${plainInline(label).replace(/\s*[:：]\s*$/, '').trim()}`);
    if (rest.trim()) out.push(plainInline(rest.trim()));
  };
  for (const line of lf(text).split('\n')) {
    const before = previous;
    if (line.trim()) previous = line;
    const fenceMatch = FENCE_LINE.exec(line);
    if (fence) {
      if (fenceMatch && fenceMatch[1][0] === fence[0] && fenceMatch[1].length >= fence.length) { fence = null; out.push(''); }
      else out.push(line.trim() ? `    ${line}` : '');
      continue;
    }
    if (fenceMatch) { fence = fenceMatch[1]; blankBefore(); continue; }
    if (inCode) {
      if (!line.trim() || CODE_INDENT.test(line)) { out.push(line); continue; }
      inCode = false;
    }
    // An indented code block starts after a blank line that does not follow a list item.
    if (line.trim() && CODE_INDENT.test(line) && !(out[out.length - 1] || '').trim() && !LIST_LINE.test(before)) {
      inCode = true;
      out.push(line);
      continue;
    }
    let match = /^(#{1,6})\s+(.*?)\s*#*\s*$/.exec(line);
    if (match) { heading(Math.max(3, match[1].length), match[2]); continue; }
    match = /^(\s*)([-*+]|\d+[.)])\s+(\*\*|__)(.+?)\3(.*)$/.exec(line);
    if (match) {
      const [, indent, marker, , label, after] = match;
      const separated = /^\s*[:：—–-]/.test(after);
      if (/[:：]\s*$/.test(label) || separated || !after.trim() || /\d/.test(marker)) {
        heading(indent.length ? 4 : 3, label, separated ? after.replace(/^\s*[:：—–-]\s*/, '') : after);
        continue;
      }
    }
    match = /^\s*(\*\*|__)(.+?)\1\s*[:：]?\s*$/.exec(line);
    if (match) { heading(3, match[2]); continue; }
    match = /^(\s*)(?:\d+[.)]|[*+])\s+(.*)$/.exec(line);
    if (match) { out.push(`${match[1]}- ${plainInline(match[2])}`); continue; }
    out.push(plainInline(line));
  }
  return out.join('\n').replace(/\n{3,}/g, '\n\n').replace(/^\n+|\n+$/g, '');
}

/** A model's reply for a section, in the squad starter's format. */
export function sectionResponse(text, heading) {
  return headingFormat(cleanResponse(text, heading));
}

/** Every written section in the heading format (Tidy format), apart from the builder's own sections. */
export function tidyPrompt(prompt) {
  return withEol(prompt, text => {
    let result = text;
    for (const section of promptSections(text).reverse()) {
      if (BUILDER_SECTIONS.has(section.heading.trim().toLowerCase()) || !isWritten(section)) continue;
      const region = result.slice(section.bodyStart, section.end);
      const lead = /^(?:[ \t]*\n)*/.exec(region)[0];
      const trail = /\s*$/.exec(region.slice(lead.length))[0];
      const core = region.slice(lead.length, region.length - trail.length);
      const tidy = headingFormat(core);
      if (tidy !== core) result = `${result.slice(0, section.bodyStart)}${lead}${tidy}${trail}${result.slice(section.end)}`;
    }
    return result;
  });
}

// --- Repetition guard ---------------------------------------------------------------------------

function units(text) {
  return lf(text).split('\n')
    .flatMap(line => line.split(/(?<=[.!?])\s+/))
    .map(raw => {
      const words = raw.toLowerCase().replace(/^\s*(?:[-*+>]|\d+[.)])\s+/, '').replace(/[^a-z0-9]+/g, ' ').trim();
      return { raw: raw.trim(), key: words, words: words ? words.split(' ') : [] };
    })
    .filter(unit => unit.words.length >= 5);
}

/**
 * Lines of a generated section that repeat an earlier section: the same sentence, or one that shares
 * most of its words with an earlier one. Returns [{ text, heading, match }].
 */
export function repeatedLines(text, earlierSections, threshold = 0.8) {
  const earlier = earlierSections.flatMap(section => units(section.body).map(unit => ({ ...unit, heading: section.heading })));
  const found = [];
  for (const unit of units(text)) {
    const mine = new Set(unit.words);
    const hit = earlier.find(other => {
      if (other.key === unit.key) return true;
      const theirs = new Set(other.words);
      let shared = 0;
      mine.forEach(word => { if (theirs.has(word)) shared += 1; });
      return shared / Math.max(mine.size, theirs.size) >= threshold;
    });
    if (hit) found.push({ text: unit.raw, heading: hit.heading, match: hit.raw });
  }
  return found;
}

// --- The squad, as the starter shows it ---------------------------------------------------------

function agentEntry(draft, agentId) {
  if (draft?.lead && draft.lead.agent_id === agentId) return { agent: draft.lead, kind: 'lead' };
  const member = draft?.members?.find(item => item.agent_id === agentId);
  return member ? { agent: member, kind: 'subagent' } : null;
}

/** 'empty' (no prompt), 'partial' (placeholders left) or 'done'. */
export function agentStatus(agent) {
  if (!String(agent?.prompt || '').trim()) return 'empty';
  return unfilledVariables(agent.prompt).length ? 'partial' : 'done';
}

/** One agent as the Setup tab shows it, following the squad pattern. */
export function agentDesign(draft, agentId) {
  const entry = agentEntry(draft, agentId);
  if (!entry) return null;
  const { agent, kind } = entry;
  return {
    agentId, kind,
    name: agent.name || agent.agent_id,
    role: readSection(agent.prompt, 'Role'),
    description: agent.description || '',
    responsibilities: kind === 'lead' ? readSection(agent.prompt, 'Responsibilities') : undefined,
    reportsTo: kind === 'subagent' ? (draft.lead ? draft.lead.name || draft.lead.agent_id : '') : undefined,
    tools: [...(agent.tools || [])],
    unfilled: unfilledVariables(agent.prompt),
    status: agentStatus(agent),
  };
}

/** The Lead, then the sub-agents in order of execution, then the ones not in the pipeline yet. */
export function rosterOrder(draft) {
  if (!draft) return [];
  const { order, loose } = executionOrder(draft);
  const byId = new Map(draft.members.map(member => [member.agent_id, member]));
  const usable = id => byId.get(id) && !byId.get(id).programmatic;
  const roster = [];
  if (draft.lead && !draft.lead.programmatic) roster.push({ agentId: draft.lead.agent_id, kind: 'lead', inPipeline: true });
  order.filter(usable).forEach(id => roster.push({ agentId: id, kind: 'subagent', inPipeline: true }));
  loose.filter(usable).forEach(id => roster.push({ agentId: id, kind: 'subagent', inPipeline: false }));
  return roster;
}

/** The squad's sub-agents other than this one, for the model's context (all of them for the Lead). */
export function otherAgentsText(draft, agentId) {
  const members = (draft?.members || []).filter(member => member.agent_id !== agentId && !member.programmatic);
  return members.length ? squadAgentsText({ ...draft, members }) : '';
}

function field(label, value) {
  const text = String(value ?? '').trim();
  if (!text) return `- **${label}:** _(not written yet)_`;
  const lines = lf(text).split('\n');
  return lines.length === 1 ? `- **${label}:** ${text}` : `- **${label}:**\n${lines.map(line => `  ${line}`).join('\n')}`;
}

/** The whole squad written out in the squad pattern: the Lead, then the sub-agents connected to it. */
export function squadDesignMarkdown(draft) {
  const lines = [`# ${draft?.name || 'Squad'}: squad design`, ''];
  if (draft?.objective) lines.push(`Objective: ${draft.objective}`, '');
  lines.push('## 1. Lead Agent', '');
  const lead = draft?.lead ? agentDesign(draft, draft.lead.agent_id) : null;
  if (!lead) {
    lines.push('_This squad has no Lead yet._', '');
  } else {
    lines.push(field('Agent name', lead.name), field('Role', lead.role), field('Description', lead.description),
      field('Responsibilities', lead.responsibilities), field('Tools', lead.tools.join(', ') || 'none'), '');
  }
  lines.push('## 2. Subagents — Connected Directly to the Lead', '');
  const subagents = rosterOrder(draft).filter(item => item.kind === 'subagent');
  if (!subagents.length) lines.push('_No sub-agents yet._', '');
  subagents.forEach(item => {
    const design = agentDesign(draft, item.agentId);
    lines.push(`### ${design.name}${item.inPipeline ? '' : ' (not in the pipeline yet)'}`, '',
      field('Agent name', design.name), field('Role', design.role), field('Reports to', design.reportsTo || 'No Lead yet'),
      field('Description', design.description), field('Tools', design.tools.join(', ') || 'none'), '');
  });
  return lines.join('\n');
}

// --- Micro agents: the "## Micro Agents" section Novous keeps in a sub-agent's prompt ------------
const MICRO_HEADING = /^micro agents$/i;
export const ASK_MICRO_TOOL = 'ask_micro_agent';
export const ASK_MICRO_PER_TASK = 2;

/**
 * The section that tells a sub-agent who checks its result: one line per attached micro agent
 * (`entries` are micro ids; `defs` maps id -> { name, role, focus }), how to pass, and how to ask
 * one to check a draft first with ask_micro_agent. '' when it has no micro agents.
 */
export function microSectionText(entries, defs = {}) {
  const ids = (entries || []).filter(entry => typeof entry === 'string');
  if (!ids.length) return '';
  const lines = ids.map(id => {
    const d = defs[id];
    return `- **${d?.name || id}** (\`${id}\`${d?.role ? `, ${d.role}` : ''})${d?.focus ? `: ${String(d.focus).trim()}` : '.'}`;
  });
  return ['## Micro Agents',
    'After each of your replies these micro agents check it in parallel; a fail sends you back with their reasons.',
    ...lines,
    'To pass: state only what your tools returned, quote it exactly, and name the tool behind each fact.',
    `Only after your own tools have run, you may call ${ASK_MICRO_TOOL} with a micro_id above and your draft to have `
      + `it checked before you reply (at most ${ASK_MICRO_PER_TASK} times per task). Asking does not replace your tools.`].join('\n');
}

/** The prompt's "## Micro Agents" section, or ''. */
export function microSectionOf(prompt) {
  const text = lf(prompt);
  const found = promptSections(text).find(item => MICRO_HEADING.test(String(item.heading || '').trim()));
  return found ? text.slice(found.start, found.end).trim() : '';
}

/**
 * Put `section` into the prompt as its "## Micro Agents" section: replaced in place, else placed just
 * before "## Available Tools" (or at the end), and removed when `section` is empty.
 */
export function applyMicroSection(prompt, section) {
  return withEol(prompt, text => {
    const value = lf(section).trim();
    const sections = promptSections(text);
    const found = sections.find(item => MICRO_HEADING.test(String(item.heading || '').trim()));
    if (found) {
      const before = text.slice(0, found.start).replace(/\s+$/, '');
      const after = text.slice(found.end).trim();
      return `${[before, value, after].filter(Boolean).join('\n\n')}\n`;
    }
    if (!value) return text;
    const tools = sections.find(item => isToolsHeading(item.heading));
    if (tools) {
      const before = text.slice(0, tools.start).replace(/\s+$/, '');
      return `${[before, value, text.slice(tools.start).trim()].filter(Boolean).join('\n\n')}\n`;
    }
    return `${[text.replace(/\s+$/, ''), value].filter(Boolean).join('\n\n')}\n`;
  });
}
