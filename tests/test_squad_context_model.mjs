import assert from 'node:assert/strict';
import test from 'node:test';
import {
  buildCalls, callLabel, chronological, gaugeSegments, mergeEntries, parseJson, usageKey,
} from '../frontend/static/js/squad_context_model.js';

let seq = 0;
const entry = (kind, author, title, content = '') => ({
  id: `e${++seq}`, seq, kind, author, title, content,
  created_at: `2026-11-26T10:00:${String(seq).padStart(2, '0')}Z`,
});
const context = (cycle, taskId = '') => JSON.stringify({
  cycle, task_id: taskId, agent: 'x', num_ctx: 8000, estimated_tokens: 1000, percent: 15,
  segments: { system: 400, context: 600, tools: 0, reply_reserve: 200, free: 6800 }, sections: [],
});
const decision = (cycle, attempt, valid, body, measured = null, error = '') =>
  JSON.stringify({ cycle, attempt, valid, decision: body, error, measured_prompt_tokens: measured });

function sampleRun() {
  seq = 0;
  return [
    entry('context', 'lead', 'C1 lead context', context(1)),
    entry('decision', 'lead', 'C1 decision rejected', decision(1, 1, false, { action: 'delegate', agent: 'writer' }, 800, 'not allowed')),
    entry('decision', 'lead', 'C1 decision', decision(1, 2, true, { action: 'delegate', agent: 'researcher' }, 850)),
    entry('task', 'orchestrator', 'T1 task -> researcher', 'Find sources'),
    entry('context', 'researcher', 'T1 member context', context(1, 'T1')),
    entry('result', 'researcher', 'T1 result (timed_out)', 'Timed out: slow'),
    entry('context', 'lead', 'C2 lead context', context(2)),
    entry('decision', 'lead', 'C2 decision', decision(2, 1, true, { action: 'finish', outcome: 'blocked' }, 900)),
    entry('context', 'lead', 'C2 consolidation context', context(2)),
    entry('summary', 'lead', 'Final answer', '## Answer'),
  ];
}

test('builds one call per context entry with what came out of it', () => {
  const calls = buildCalls(sampleRun().reverse()); // the API returns newest first
  assert.deepEqual(calls.map(callLabel), ['C1 lead', 'T1 researcher', 'C2 lead', 'Final answer']);
  const [first, member, second, final] = calls;
  assert.equal(first.status, 'success');
  assert.deepEqual(first.decisions.map(item => item.valid), [false, true]);
  assert.equal(first.decisions[0].error, 'not allowed');
  assert.equal(first.measured, 850);
  assert.equal(member.status, 'timed_out');
  assert.equal(member.task.content, 'Find sources');
  assert.equal(member.result.content, 'Timed out: slow');
  assert.equal(second.decisions[0].decision.outcome, 'blocked');
  assert.equal(final.kind, 'consolidation');
  assert.equal(final.answer.content, '## Answer');
});

test('calls still waiting for their outcome show as running', () => {
  const run = sampleRun().slice(0, 1).concat(sampleRun().slice(3, 5));
  const calls = buildCalls(run);
  assert.deepEqual(calls.map(call => call.status), ['running', 'running']);
});

test('merging fetched entries keeps one copy and returns newest first', () => {
  const run = sampleRun();
  const merged = mergeEntries(run.slice(0, 4).reverse(), run.slice(3, 6));
  assert.deepEqual(merged.map(item => item.id), ['e6', 'e5', 'e4', 'e3', 'e2', 'e1']);
  assert.deepEqual(chronological(merged).map(item => item.id), ['e1', 'e2', 'e3', 'e4', 'e5', 'e6']);
});

test('gauge segments are shares of the window, empty ones left out', () => {
  const segments = gaugeSegments(parseJson(context(1)));
  assert.deepEqual(segments.map(item => [item.name, item.percent]),
    [['system', 5], ['context', 7.5], ['reply_reserve', 2.5], ['free', 85]]);
  assert.deepEqual(gaugeSegments(null), []);
});

test('helpers tolerate bad input', () => {
  assert.equal(parseJson('not json'), null);
  assert.equal(parseJson('3'), null);
  assert.equal(usageKey('lead', ''), 'agent:lead');
  assert.equal(usageKey('researcher', 'T4'), 'task:T4');
});
