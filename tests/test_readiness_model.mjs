import assert from 'node:assert/strict';
import test from 'node:test';
import { FINISH, START, addNovousStep, draftFromDetail } from '../frontend/static/js/squads/pipeline_model.js';
import {
  KNOWLEDGE_PACK, agentReadiness, authoredLines, squadReadiness, toolsAfterFix,
} from '../frontend/static/js/squads/readiness_model.js';

const TOOL_NAMES = ['search_knowledge_branch', 'list_knowledge_branch_documents', 'read_knowledge_branch_document',
  'get_knowledge_catalog', 'read_squad_scratchpad', 'write_squad_scratchpad', 'ask_user_window',
  'ask_user_questions', 'call_subagent', 'read_file'];
const T = String.fromCharCode(96);

/** The Planner squad as the user built it (the run that read no knowledge and asked nothing). */
function planner() {
  return draftFromDetail({
    squad: {
      id: 'planner', name: 'Planner', pattern: 'lead', lead: 'lead', members: ['clarifier', 'filler', 'expander'],
      pipeline: {
        nodes: [{ agent: 'clarifier' }, { agent: 'filler' }, { agent: 'expander' }],
        edges: [[START, 'filler'], ['filler', 'clarifier'], ['clarifier', 'expander'], ['expander', FINISH]],
      },
    },
    has_definition: true,
    nodes: {
      lead: {
        id: 'lead', name: 'Planner Lead', tools: ['ask_user_questions', 'write_squad_scratchpad'], in_folder: true,
        prompt: [
          '# Planner Lead', '', '## Squad Agents', `- **Clarifier** (${T}clarifier${T}): Tools: read_squad_scratchpad.`, '',
          '## Execution Instructions',
          `Ask the user via ${T}ask_user_questions${T} whether the goal is short-term or long-term.`,
          `Invoke ${T}call_subagent${T} to run clarifier, then filler, then expander.`,
          'Read scratchpad memory using read_agent_scratchpad and synthesize.',
          '', '## Available Tools', '### ask_user_questions', 'Ask questions.',
        ].join('\n'),
      },
      clarifier: {
        id: 'clarifier', name: 'Clarifier', description: 'Finds gaps in the outline.', in_folder: true,
        tools: ['read_squad_scratchpad', 'write_squad_scratchpad', 'search_knowledge_branch'],
        prompt: [
          '# clarifier', '', '## Instructions',
          '### Log Questions', 'Save the questions to the squad scratchpad using the write_squad_scratchpad tool.',
          '### Verify and Confirm', 'Read them back using read_squad_scratchpad to verify that they have been saved correctly.',
          '### Report Success', 'Confirm to the Lead that the analysis is complete. Use get_knowledge_catalog first.',
        ].join('\n'),
      },
      filler: {
        id: 'filler', name: 'Filler', tools: [], in_folder: true,
        description: 'Retrieves matching facts from knowledge branches.',
        prompt: '# filler\n\n## Instructions\nSearch the indexed knowledge bases and Table of Contents (TOC) references.',
      },
      expander: {
        id: 'expander', name: 'Expander', tools: ['read_squad_scratchpad'], in_folder: true,
        description: 'Breaks the plan into steps.',
        prompt: '# expander\n\n## Instructions\nBreak each section into short-term steps. Reply with the full plan.\n\n'
          + '## Output Format\nReturn your result as your reply: write the full content itself. Novous saves it to the squad scratchpad for the Lead.',
      },
    },
  });
}

const codes = issues => issues.map(issue => issue.code);

test('the Planner\'s problems are found before the run', () => {
  const d = planner();
  const lead = agentReadiness(d, 'lead', { toolNames: TOOL_NAMES });
  assert.deepEqual(codes(lead), ['lead-tool-talk', 'lead-has-tools', 'lead-asks-user', 'lead-order']);
  assert.match(lead[0].text, /ask_user_questions/);
  assert.match(lead[0].text, /call_subagent/);
  assert.deepEqual(lead[0].lines, [7, 8, 9], 'the Squad Agents and Available Tools sections do not count');
  assert.deepEqual(lead[2].fix, { kind: 'add-step', id: 'questionnaire', label: 'Add Ask the user' });
  assert.match(lead[3].text, /Clarifier → Filler → Expander, but the pipeline runs Filler → Clarifier → Expander/);

  const filler = agentReadiness(d, 'filler', { toolNames: TOOL_NAMES });
  assert.deepEqual(codes(filler), ['needs-knowledge-tools']);
  assert.deepEqual(filler[0].fix.tools, KNOWLEDGE_PACK);

  const clarifier = agentReadiness(d, 'clarifier', { toolNames: TOOL_NAMES });
  assert.deepEqual(codes(clarifier), ['missing-tools', 'report-success', 'saves-result', 'unused-search']);
  assert.match(clarifier[0].text, /get_knowledge_catalog/);
  assert.deepEqual(clarifier[0].fix, { kind: 'add-tools', tools: ['get_knowledge_catalog'], label: 'Add get_knowledge_catalog' });
  assert.deepEqual(clarifier[1].lines, [7, 8], 'the read-back line and the "Report Success" step');
  assert.deepEqual(clarifier[2].lines, [5]);

  assert.deepEqual(agentReadiness(d, 'expander', { toolNames: TOOL_NAMES }), [], 'a sound prompt has no issues');
  assert.equal(squadReadiness(d, { toolNames: TOOL_NAMES }).length, 9);
});

test('fixes change the tools, and an Ask the user step answers the Lead\'s questions', () => {
  const d = planner();
  assert.deepEqual(toolsAfterFix([], { kind: 'add-tools', tools: KNOWLEDGE_PACK }), KNOWLEDGE_PACK);
  assert.deepEqual(toolsAfterFix(['a', 'call_subagent'], { kind: 'add-tools', tools: ['b'] }), ['a', 'b']);
  assert.deepEqual(toolsAfterFix(['ask_user_questions', 'x'], { kind: 'swap-tool', from: 'ask_user_questions', to: 'ask_user_window' }),
    ['ask_user_window', 'x']);
  assert.deepEqual(toolsAfterFix(['a'], { kind: 'remove-tools' }), []);
  assert.equal(toolsAfterFix(['a'], { kind: 'add-step', id: 'questionnaire' }), null);

  addNovousStep(d, 'questionnaire');
  assert.ok(!codes(agentReadiness(d, 'lead', { toolNames: TOOL_NAMES })).includes('lead-asks-user'));
  assert.deepEqual(agentReadiness(d, 'questionnaire', { toolNames: TOOL_NAMES }), [], 'Novous steps have no prompt to check');
  d.members.find(m => m.agent_id === 'filler').tools = [...KNOWLEDGE_PACK];
  assert.deepEqual(codes(agentReadiness(d, 'filler', { toolNames: TOOL_NAMES })), []);
});

test('authored lines skip frontmatter, fences and the sections Novous writes', () => {
  const lines = authoredLines('---\nid: x\n---\n# T\n```\ncall_subagent\n```\n## Available Tools\n### x\n## Role\nR');
  assert.deepEqual(lines.map(line => line.number), [4, 10, 11]);
  const member = draftFromDetail({ squad: { id: 's', name: 'S', pattern: 'lead', lead: 'l', members: ['m'] }, has_definition: true,
    nodes: { l: { id: 'l', name: 'L', prompt: '# L' }, m: { id: 'm', name: 'M', tools: [], prompt: '# M\n\n## Instructions\nAsk the user what they want.' } } });
  assert.deepEqual(codes(agentReadiness(member, 'm', { toolNames: TOOL_NAMES })), ['needs-ask-tool']);
});
