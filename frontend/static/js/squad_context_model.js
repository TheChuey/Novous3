/**
 * Context window model for Lead runs (orchestration/LEAD_ORCHESTRATION.md, section 14).
 *
 * Turns a squad scratchpad's entries into the list of model calls a Lead run made: each `context`
 * entry (what the call was given) joined with what came out of it (Lead decisions, a member's task
 * and result, or the final answer). Pure functions, no DOM, so they can be tested with node.
 */

const SEGMENTS = ['system', 'context', 'tools', 'reply_reserve', 'free'];

export function parseJson(text) {
  try {
    const value = JSON.parse(text);
    return value && typeof value === 'object' ? value : null;
  } catch {
    return null;
  }
}

/** Entries in posting order: by `seq` (older entries without one keep their timestamps' order). */
export function chronological(entries) {
  return [...(entries || [])].sort((a, b) =>
    (a.seq ?? 0) - (b.seq ?? 0) || String(a.created_at).localeCompare(String(b.created_at)));
}

/** Add newly fetched entries to the known ones, without duplicates; returns newest first. */
export function mergeEntries(existing, incoming) {
  const byId = new Map((existing || []).map(entry => [entry.id, entry]));
  for (const entry of incoming || []) byId.set(entry.id, entry);
  return chronological([...byId.values()]).reverse();
}

function taskIdOf(title) {
  const match = /^(T\d+)\b/.exec(String(title || ''));
  return match ? match[1] : '';
}

function resultStatus(title) {
  const match = /\((\w+)\)\s*$/.exec(String(title || ''));
  return match ? match[1] : '';
}

/**
 * The model calls of a Lead run, oldest first. Each call:
 * { entryId, title, agent, kind: 'lead'|'member'|'consolidation', cycle, taskId, context,
 *   decisions, task, result, answer, status, measured }
 */
export function buildCalls(entries) {
  const ordered = chronological(entries);
  const decisions = ordered.filter(entry => entry.kind === 'decision')
    .map(entry => ({ entry, data: parseJson(entry.content) || {} }));
  const tasks = new Map(ordered.filter(entry => entry.kind === 'task').map(entry => [taskIdOf(entry.title), entry]));
  const results = new Map(ordered.filter(entry => entry.kind === 'result').map(entry => [taskIdOf(entry.title), entry]));
  const answer = ordered.filter(entry => entry.kind === 'summary' && entry.title === 'Final answer').at(-1) || null;

  return ordered.filter(entry => entry.kind === 'context').map(entry => {
    const context = parseJson(entry.content);
    const title = String(entry.title || '');
    const kind = /consolidation context$/.test(title) ? 'consolidation'
      : /member context$/.test(title) ? 'member' : 'lead';
    const call = {
      entryId: entry.id, title, agent: entry.author, kind,
      cycle: context?.cycle ?? null, taskId: context?.task_id || taskIdOf(title),
      context, decisions: [], task: null, result: null, answer: null, status: 'running', measured: null,
    };
    if (kind === 'lead') {
      call.decisions = decisions.filter(item => item.data.cycle === call.cycle).map(item => ({
        id: item.entry.id, valid: Boolean(item.data.valid), attempt: item.data.attempt ?? null,
        decision: item.data.decision || {}, error: item.data.error || '',
        measured: item.data.measured_prompt_tokens ?? null,
      }));
      const accepted = call.decisions.find(item => item.valid);
      call.status = accepted ? 'success' : call.decisions.length ? 'rejected' : 'running';
      const withTokens = [...call.decisions].reverse().find(item => item.measured);
      call.measured = withTokens ? withTokens.measured : null;
    } else if (kind === 'member') {
      call.task = tasks.get(call.taskId) || null;
      call.result = results.get(call.taskId) || null;
      call.status = call.result ? (resultStatus(call.result.title) || 'done') : 'running';
    } else {
      call.answer = answer;
      call.status = answer ? 'done' : 'running';
    }
    return call;
  });
}

/** Short label for the timeline: "C3 lead", "T2 researcher", "Final answer". */
export function callLabel(call) {
  if (call.kind === 'consolidation') return 'Final answer';
  if (call.kind === 'member') return `${call.taskId || 'T?'} ${call.agent}`;
  return `C${call.cycle ?? '?'} lead`;
}

/** The gauge: each segment's token count and its share of the window (percent, 0-100). */
export function gaugeSegments(context) {
  const segments = context?.segments || {};
  const window = Number(context?.num_ctx) || 0;
  return SEGMENTS.map(name => {
    const tokens = Number(segments[name]) || 0;
    return { name, tokens, percent: window ? Math.min(100, Math.round(tokens / window * 1000) / 10) : 0 };
  }).filter(segment => segment.tokens > 0);
}

/** Key under which CONTEXT_USAGE events for a call are kept: the task id, or the agent for Lead calls. */
export function usageKey(agentId, taskId) {
  return taskId ? `task:${taskId}` : `agent:${agentId}`;
}
