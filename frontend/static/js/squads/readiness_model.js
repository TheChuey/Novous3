/**
 * Squad readiness: what in an agent's setup will stop it from using its tools, found before a run.
 * Pure, no DOM; the Squad folders builder lists the issues under the canvas and the Squad Prompt
 * Starter shows them, with one-click fixes, in Setup.
 *
 * Each issue: { agentId, level: 'warning' | 'info', code, text, lines?: [1-based prompt lines], fix? }
 * fix: { kind: 'add-tools', tools, label } | { kind: 'remove-tools', label }
 *    | { kind: 'swap-tool', from, to, label } | { kind: 'add-step', id, label }
 */
import { NOVOUS_STEPS, executionOrder } from './pipeline_model.js';

export const KNOWLEDGE_TOOLS = ['search_knowledge_branch', 'list_knowledge_branch_documents',
  'read_knowledge_branch_document', 'get_knowledge_catalog'];
/** What "Add knowledge tools" gives: search, list and read (the catalog only matters for other branches). */
export const KNOWLEDGE_PACK = ['search_knowledge_branch', 'list_knowledge_branch_documents', 'read_knowledge_branch_document'];
export const ASK_TOOL = 'ask_user_window';

// Sections Novous writes itself: the Lead's agent list and the generated tools section.
const GENERATED_SECTION = /^(squad agents|(available\s+)?tools)$/i;
const KNOWLEDGE_TALK = /\b(knowledge[ -](base|branch)|indexed (knowledge|documents?)|table of contents|\bTOC\b|\bRAG\b|retriev(e|es|ing|al)\b|search(es|ing)? (the |its )?(knowledge|documents?|indexed))/i;
const ASK_TALK = /\b(ask(s|ing)? (the )?user|questionnaire|ask_user_\w+|clarification (loop|questions?) (with|from|to) the user)/i;
const REPORT_TALK = /\b(report(s|ing)?\s+(back\s+)?success|confirm(s|ing)?\s+success|confirm success|success(fully)?\s+(saved|logged|written|stored)|verify\b[^.]*\b(saved|before|success)|read (it|them) back\b)/i;
const SAVE_TALK = /\b(save|write|store|log)s?\b[^.]*\b(squad )?(scratchpad|notepad)\b/i;
const LEAD_TOOL_TALK = /\b(call_subagent|ask_user_\w+|(read|write|clear)_\w*scratchpad)\b/i;

/** The prompt's lines with their numbers, without frontmatter, code fences and Novous's own sections. */
export function authoredLines(prompt) {
  const lines = String(prompt ?? '').replace(/\r\n/g, '\n').split('\n');
  const out = [];
  let frontmatter = lines[0]?.trim() === '---';
  let fence = false;
  let generated = false;
  lines.forEach((line, index) => {
    if (frontmatter) {
      if (index > 0 && line.trim() === '---') frontmatter = false;
      return;
    }
    if (/^\s*(```|~~~)/.test(line)) { fence = !fence; return; }
    if (fence) return;
    const heading = /^##\s+(.+?)\s*$/.exec(line);
    if (heading) generated = GENERATED_SECTION.test(heading[1].trim());
    if (!generated) out.push({ number: index + 1, text: line });
  });
  return out;
}

/** The text of one ## section (by heading), or '' when the prompt has none. */
function sectionText(prompt, pattern) {
  const lines = String(prompt ?? '').replace(/\r\n/g, '\n').split('\n');
  const start = lines.findIndex(line => /^##\s+/.test(line) && pattern.test(line.replace(/^##\s+/, '').trim()));
  if (start < 0) return '';
  const end = lines.findIndex((line, index) => index > start && /^#{1,2}\s+/.test(line));
  return lines.slice(start + 1, end < 0 ? lines.length : end).join('\n');
}

const toolPattern = names => names.length
  ? new RegExp(`\\b(${[...names].sort((a, b) => b.length - a.length).map(name => name.replace(/[.*+?^${}()|[\]\\]/g, '\\$&')).join('|')})\\b`, 'g')
  : null;

function mentions(lines, pattern) {
  const found = new Set();
  const numbers = [];
  for (const line of lines) {
    const hits = line.text.match(pattern);
    if (hits) {
      hits.forEach(hit => found.add(hit));
      numbers.push(line.number);
    }
  }
  return { names: [...found], lines: numbers };
}

const linesMatching = (lines, pattern) => lines.filter(line => pattern.test(line.text)).map(line => line.number);
const listed = names => names.map(name => `${name}`).join(', ');

function leadIssues(draft, lead, toolNames) {
  const issues = [];
  const lines = authoredLines(lead.prompt);
  const known = toolPattern([...toolNames]);
  const toolTalk = known ? mentions(lines, known) : { names: [], lines: [] };
  const syntax = mentions(lines, new RegExp(LEAD_TOOL_TALK.source, 'gi'));
  const names = [...new Set([...toolTalk.names, ...syntax.names])];
  if (names.length) {
    issues.push({
      level: 'warning', code: 'lead-tool-talk',
      text: `The Lead has no tools in a Lead squad: it can only give an agent its next task or finish. Its prompt still names ${listed(names)}; describe who does what instead.`,
      lines: [...new Set([...toolTalk.lines, ...syntax.lines])].sort((a, b) => a - b),
    });
  }
  if (lead.tools?.length) {
    issues.push({
      level: 'info', code: 'lead-has-tools',
      text: `The Lead's tools (${listed(lead.tools)}) are never used in a Lead squad.`,
      fix: { kind: 'remove-tools', label: 'Remove them' },
    });
  }
  const asks = linesMatching(lines, ASK_TALK);
  const canAsk = draft.members.some(member => member.agent_id === 'questionnaire' || (member.tools || []).includes(ASK_TOOL));
  if (asks.length && !canAsk) {
    issues.push({
      level: 'warning', code: 'lead-asks-user',
      text: 'The Lead is told to ask the user, but nothing in the squad can: add the Ask the user step, and the Lead writes the questions in its task to it.',
      lines: asks, fix: { kind: 'add-step', id: 'questionnaire', label: 'Add Ask the user' },
    });
  }
  // The order the Lead's instructions name the agents in, against the pipeline.
  const { order } = executionOrder(draft);
  const instructions = sectionText(lead.prompt, /instructions/i) || lines.map(line => line.text).join('\n');
  const position = member => {
    const words = [member.agent_id, member.name].filter(Boolean).map(word => word.toLowerCase());
    const lower = instructions.toLowerCase();
    const found = words.map(word => lower.indexOf(word)).filter(index => index >= 0);
    return found.length ? Math.min(...found) : -1;
  };
  const named = order.map(id => draft.members.find(member => member.agent_id === id)).filter(Boolean)
    .map(member => ({ member, at: position(member) })).filter(item => item.at >= 0);
  const written = [...named].sort((a, b) => a.at - b.at).map(item => item.member.agent_id);
  if (named.length >= 2 && written.join() !== named.map(item => item.member.agent_id).join()) {
    const labels = ids => ids.map(id => draft.members.find(member => member.agent_id === id)?.name || id).join(' → ');
    issues.push({
      level: 'info', code: 'lead-order',
      text: `The Lead's instructions name the agents as ${labels(written)}, but the pipeline runs ${labels(named.map(item => item.member.agent_id))}. The Lead can only choose the step the pipeline allows next.`,
    });
  }
  return issues;
}

function memberIssues(member, toolNames) {
  const issues = [];
  const tools = new Set(member.tools || []);
  const lines = authoredLines(member.prompt);
  const prose = [member.description || '', ...lines.map(line => line.text)].join('\n');
  const label = member.name || member.agent_id;
  const hasKnowledge = KNOWLEDGE_TOOLS.some(tool => tools.has(tool));

  if (KNOWLEDGE_TALK.test(prose) && !hasKnowledge) {
    issues.push({
      level: 'warning', code: 'needs-knowledge-tools',
      text: `${label} is meant to search the knowledge base but has no knowledge tools, so it will make its findings up.`,
      lines: linesMatching(lines, KNOWLEDGE_TALK),
      fix: { kind: 'add-tools', tools: KNOWLEDGE_PACK, label: 'Add knowledge tools' },
    });
  }
  if (ASK_TALK.test(prose) && !tools.has(ASK_TOOL)) {
    issues.push({
      level: 'warning', code: 'needs-ask-tool',
      text: `${label} is meant to ask the user but cannot: give it ask_user_window (a pop-up questionnaire), or use the Ask the user step.`,
      lines: linesMatching(lines, ASK_TALK),
      fix: { kind: 'add-tools', tools: [ASK_TOOL], label: 'Add ask_user_window' },
    });
  }
  if (tools.has('ask_user_questions') || /\bask_user_questions\b/.test(prose)) {
    issues.push({
      level: 'warning', code: 'ask-user-questions',
      text: 'ask_user_questions is the Code Builder\'s file-based tool; in a squad, ask_user_window asks the user in a pop-up.',
      lines: linesMatching(lines, /\bask_user_questions\b/),
      fix: tools.has('ask_user_questions') ? { kind: 'swap-tool', from: 'ask_user_questions', to: ASK_TOOL, label: 'Use ask_user_window' } : undefined,
    });
  }
  const known = toolPattern([...toolNames].filter(name => !tools.has(name) && name !== 'ask_user_questions'));
  const missing = known ? mentions(lines, known) : { names: [] };
  const missingTools = missing.names.filter(name => name !== 'call_subagent');
  if (missingTools.length) {
    issues.push({
      level: 'warning', code: 'missing-tools',
      text: `${label}'s prompt names ${listed(missingTools)}, which it does not have.`,
      lines: missing.lines,
      fix: { kind: 'add-tools', tools: missingTools, label: missingTools.length === 1 ? `Add ${missingTools[0]}` : 'Add them' },
    });
  }
  const reports = linesMatching(lines, REPORT_TALK);
  if (reports.length) {
    issues.push({
      level: 'warning', code: 'report-success',
      text: 'Steps that verify, confirm or "report success" make small models reply with a fake report_success call instead of the result. Say what the reply must contain instead.',
      lines: reports,
    });
  }
  // Lines that say Novous saves the reply (the template's own line) are not the agent saving it.
  const novousSaves = new Set(linesMatching(lines, /^\s*Return your result as your reply|\bNovous saves\b/i));
  const saves = linesMatching(lines, SAVE_TALK).filter(number => !reports.includes(number) && !novousSaves.has(number));
  if (saves.length) {
    issues.push({
      level: 'info', code: 'saves-result',
      text: 'Novous already saves the reply for the Lead. Saving the result to the scratchpad as well is a step the model can get wrong; keep write_squad_scratchpad for extra notes.',
      lines: saves,
    });
  }
  if (tools.has('search_knowledge_branch') && !/\bsearch|knowledge\b/i.test(lines.map(line => line.text).join('\n'))) {
    issues.push({
      level: 'info', code: 'unused-search',
      text: `${label} has search_knowledge_branch but its prompt never says when to search. Add a step such as "Search the knowledge base for …".`,
    });
  }
  if (!tools.size && /\b(use|call)s?\b[^.]*\btools?\b/i.test(prose)) {
    issues.push({ level: 'info', code: 'no-tools', text: `${label} has no tools, but its prompt talks about using tools.` });
  }
  return issues;
}

/** The issues of one agent (the Lead or a sub-agent). `toolNames`: the registered tool names;
 * `skillIds`: the squad skills in the library (left out, skills are not checked). */
export function agentReadiness(draft, agentId, options = {}) {
  const { toolNames = [] } = options;
  if (!draft) return [];
  const names = new Set(toolNames);
  const isLead = draft.lead?.agent_id === agentId;
  const agent = isLead ? draft.lead : draft.members.find(member => member.agent_id === agentId);
  if (!agent || agent.programmatic || NOVOUS_STEPS[agentId]) return [];
  const issues = isLead ? leadIssues(draft, agent, names) : memberIssues(agent, names);
  // Skills the library does not have for sub-agents (options.skillIds: the ids in library/skills-for-agents
  // that a sub-agent may use, from squad/ and subagents/).
  const known = Array.isArray(options.skillIds) ? new Set(options.skillIds) : null;
  const missing = known && !isLead ? (agent.skills || []).filter(id => !known.has(id)) : [];
  if (missing.length) {
    issues.push({ level: 'warning', code: 'unknown-skill',
      text: `Skills that are not sub-agent skills in library/skills-for-agents: ${missing.join(', ')}. The save is refused until they are removed.` });
  }
  return issues.map(issue => ({ agentId, ...issue, ...(issue.fix ? {} : { fix: undefined }) }));
}

/** Every agent's issues, the Lead first. */
export function squadReadiness(draft, options = {}) {
  if (!draft) return [];
  const ids = [draft.lead?.agent_id, ...draft.members.map(member => member.agent_id)].filter(Boolean);
  return ids.flatMap(id => agentReadiness(draft, id, options));
}

/** The agent's tools after a fix (add-tools, remove-tools, swap-tool); null for other fixes. */
export function toolsAfterFix(tools, fix) {
  const current = [...(tools || [])];
  if (fix?.kind === 'add-tools') return [...new Set([...current, ...fix.tools])].filter(tool => tool !== 'call_subagent');
  if (fix?.kind === 'remove-tools') return [];
  if (fix?.kind === 'swap-tool') return [...new Set(current.map(tool => (tool === fix.from ? fix.to : tool)))];
  return null;
}
