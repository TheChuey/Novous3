import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import { draftFromDetail, FINISH, fillTemplate, START } from '../frontend/static/js/squads/pipeline_model.js';
import {
  agentDesign, agentStatus, applyToolsSection, buildSteps, cleanResponse, defaultPreprompt, descriptionPrompt, FORMAT_RULE,
  fillStep, headingFormat, insertSection, isToolsHeading, otherAgentsText, placeholderName, prepromptKey, promptSections,
  readSection, renameTitle, repeatedLines, rosterOrder, sectionContext, sectionPrompt, sectionResponse, squadDesignMarkdown,
  tidyPrompt, toolsSectionText, unfilledVariables, writeSection,
} from '../frontend/static/js/squad_starter/squad_starter_model.js';
import { applyMicroSection, microSectionOf, microSectionText } from '../frontend/static/js/squad_starter/squad_starter_model.js';

const stripFrontmatter = text => text.replace(/^---\n[\s\S]*?\n---\n+/, '');
const LEAD_TEMPLATE = stripFrontmatter(readFileSync(new URL('../squad_developement/lead_prompt.md', import.meta.url), 'utf8')
  .replace(/\r\n/g, '\n'));
const SUB_TEMPLATE = readFileSync(new URL('../squad_developement/lead_subagent_prompt.md', import.meta.url), 'utf8')
  .replace(/\r\n/g, '\n');

function draft() {
  const d = draftFromDetail({
    squad: {
      id: 'research', name: 'Research', objective: 'Answer research questions with sources.', pattern: 'lead',
      lead: 'research-lead', members: ['researcher', 'writer', 'spare'],
      pipeline: {
        nodes: [{ agent: 'researcher' }, { agent: 'writer' }, { agent: 'spare' }],
        edges: [[START, 'researcher'], ['researcher', 'writer'], ['writer', FINISH]],
      },
    },
    has_definition: true,
    nodes: {
      'research-lead': { id: 'research-lead', kind: 'agent', name: 'Research Lead', tools: [], prompt: '' },
      researcher: { id: 'researcher', kind: 'subagent', name: 'Researcher', description: 'Finds sources.', tools: ['read_file'], prompt: '' },
      writer: { id: 'writer', kind: 'subagent', name: 'Writer', description: 'Writes the answer.', tools: [], prompt: '' },
      spare: { id: 'spare', kind: 'subagent', name: 'Spare', description: '', tools: [], prompt: '' },
    },
  });
  d.lead.prompt = fillTemplate(LEAD_TEMPLATE, d, d.lead);
  d.members[0].prompt = fillTemplate(SUB_TEMPLATE, d, d.members[0]);
  return d;
}

test('sections are read in order, outside frontmatter and code fences', () => {
  const text = '---\nname: x\n## not a heading\n---\n# T\n\n## Role\nYou are X.\n\n```md\n## Fenced\n```\n\n## Purpose\n[PURPOSE]\n';
  assert.deepEqual(promptSections(text).map(section => section.heading), ['Role', 'Purpose']);
  assert.equal(readSection(text, 'role'), 'You are X.\n\n```md\n## Fenced\n```');
  assert.equal(readSection(text, 'Purpose'), '', 'a placeholder alone reads as empty');
  assert.equal(readSection(text, 'Missing'), '');
});

test('writing a section replaces only its body and keeps CRLF', () => {
  const text = '# T\r\n\r\n## Role\r\n[ROLE]\r\n\r\n## Purpose\r\nKeep me.\r\n';
  const out = writeSection(text, 'Role', 'You find sources.\nCarefully.');
  assert.equal(out, '# T\r\n\r\n## Role\r\nYou find sources.\r\nCarefully.\r\n\r\n## Purpose\r\nKeep me.\r\n');
  assert.equal(writeSection('# T\n\n## Role\nold', 'Role', 'new'), '# T\n\n## Role\nnew');
});

test('a missing section goes after its anchor, else after the title', () => {
  const lead = '# L\n\n## Purpose\nP.\n\n## Squad Agents\n- a\n\n## Boundaries\nB.\n';
  assert.equal(writeSection(lead, 'Responsibilities', '- r'),
    '# L\n\n## Purpose\nP.\n\n## Squad Agents\n- a\n\n## Responsibilities\n- r\n\n## Boundaries\nB.\n');
  assert.equal(writeSection('# L\n\n## Purpose\nP.\n', 'Role', 'R.'), '# L\n\n## Role\nR.\n\n## Purpose\nP.\n');
  assert.equal(writeSection('', 'Role', 'R.'), '## Role\nR.\n');
});

test('injected sections hold a placeholder, join the steps in place and refuse duplicates', () => {
  const text = '# S\n\n## Instructions\nDo it.\n\n## Output Format\n[OUTPUT FORMAT]\n';
  const out = insertSection(text, 'Examples (good & bad)', { after: 'Instructions' });
  assert.match(out, /## Instructions\nDo it\.\n\n## Examples \(good & bad\)\n\[EXAMPLES GOOD BAD\]\n\n## Output Format/);
  assert.deepEqual(buildSteps(out).map(step => step.heading), ['Examples (good & bad)', 'Output Format']);
  assert.throws(() => insertSection(out, 'instructions'), /already has/);
  assert.throws(() => insertSection(out, '## Bad'), /without #/);
  assert.equal(placeholderName('2nd pass'), 'SECTION 2ND PASS');
});

test('the title follows a rename only while it shows the old name or a placeholder', () => {
  assert.equal(renameTitle('# [SUB-AGENT NAME]\n\n## Role\nx', 'old', 'Scout'), '# Scout\n\n## Role\nx');
  assert.equal(renameTitle('# Old\n', 'Old', 'New'), '# New\n');
  assert.equal(renameTitle('# Custom title\n', 'Old', 'New'), '# Custom title\n');
});

test('build steps: document order, written sections skipped, a mixed section keeps its fixed text', () => {
  const d = draft();
  const steps = buildSteps(d.members[0].prompt);
  assert.deepEqual(steps.map(step => [step.heading, step.token]),
    [['Role', 'ROLE'], ['Purpose', 'PURPOSE'], ['Instructions', 'INSTRUCTIONS'], ['Output Format', 'OUTPUT FORMAT']]);
  const filled = fillStep(d.members[0].prompt, steps[3], 'A bullet list of sources.');
  assert.match(filled, /## Output Format\nA bullet list of sources\.\nReturn your result as your reply[.:]/);
  // The Lead's [SQUAD AGENTS] is the builder's; its fixed Role/Purpose/Boundaries are not steps.
  assert.deepEqual(buildSteps(d.lead.prompt).map(step => step.heading), ['Responsibilities', 'Execution Instructions']);
  const empty = buildSteps('# X\n\n## Notes\n\n## Role\nR.');
  assert.deepEqual(empty, [{ heading: 'Notes', token: null, name: 'NOTES' }]);
  assert.equal(fillStep('# X\n\n## Notes\n\n## Role\nR.', empty[0], 'n'), '# X\n\n## Notes\nn\n\n## Role\nR.');
});

test('a step whose placeholder is gone is refused', () => {
  assert.throws(() => fillStep('# X\n\n## Role\nwritten', { heading: 'Role', token: 'ROLE' }, 'x'), /no longer holds/);
  assert.throws(() => fillStep('# X\n', { heading: 'Role', token: 'ROLE' }, 'x'), /no longer has/);
});

test('the request carries earlier sections in order, the no-repeat rule and what comes later', () => {
  const d = draft();
  let prompt = d.members[0].prompt;
  prompt = fillStep(prompt, { heading: 'Role', token: 'ROLE' }, 'You find primary sources.');
  prompt = fillStep(prompt, { heading: 'Purpose', token: 'PURPOSE' }, 'Give the Writer verified sources.');
  const step = buildSteps(prompt)[0];
  assert.equal(step.heading, 'Instructions');
  const ctx = { kind: 'subagent', squad: d, agent: { name: 'Researcher', reportsTo: 'Research Lead',
    tools: [{ name: 'read_file', description: 'Read a file.\nMore.' }] }, agentsText: otherAgentsText(d, 'researcher'),
    leadRole: readSection(d.lead.prompt, 'Role'), preprompt: defaultPreprompt(step, 'subagent') };
  const text = sectionPrompt(prompt, step, ctx);
  assert.ok(text.startsWith('Write the Instructions section'), 'starts with the default pre-prompt');
  assert.match(text, /Do not repeat, restate or paraphrase/);
  assert.ok(text.indexOf('## Role\nYou find primary sources.') < text.indexOf('## Purpose\nGive the Writer'), 'earlier sections in order');
  assert.match(text, /still to be written \(Output Format\)/);
  assert.match(text, /Later sections \(already written; do not repeat them\):\n## Boundaries/);
  assert.match(text, /reports to Research Lead/);
  assert.match(text, /- read_file: Read a file\.\n/);
  assert.match(text, /\*\*Writer\*\*/);
  assert.doesNotMatch(text, /\*\*Researcher\*\*/, 'the agent is not listed among the others');
  const ownCtx = sectionContext(prompt, { heading: 'Output Format', token: 'OUTPUT FORMAT' });
  assert.match(ownCtx.own, /^Return your result as your reply[.:]/);
});

test('the Lead request never hands the model tool names', () => {
  const d = draft();
  d.lead.tools = ['secret_tool'];
  const step = buildSteps(d.lead.prompt)[0];
  const text = sectionPrompt(d.lead.prompt, step, { kind: 'lead', squad: d,
    agent: { name: 'Research Lead', tools: [{ name: 'secret_tool', description: 'x' }] },
    agentsText: otherAgentsText(d, d.lead.agent_id), preprompt: defaultPreprompt(step, 'lead') });
  assert.doesNotMatch(text, /secret_tool|call_subagent/);
  assert.match(text, /Never mention tools, function calls, JSON/);
  assert.match(text, /coordinating the agents below/, 'the Lead default pre-prompt is used');
  assert.match(text, /Earlier sections[\s\S]*## Squad Agents\n- \*\*Researcher\*\*/);
  assert.match(descriptionPrompt(d.lead.prompt, { kind: 'lead', squad: d, agent: { name: 'Research Lead' } }),
    /one-sentence description[\s\S]*Do not mention tools/);
});

test('saved pre-prompts win over the defaults and share the wizard keys', () => {
  const step = { heading: 'Responsibilities', token: 'RESPONSIBILITIES', name: 'RESPONSIBILITIES' };
  assert.equal(prepromptKey('RESPONSIBILITIES'), 'AI PRE-PROMPT RESPONSIBILITIES');
  assert.equal(defaultPreprompt(step, 'lead', { 'AI PRE-PROMPT RESPONSIBILITIES': ['old', 'mine'] }), 'mine');
  assert.match(defaultPreprompt(step, 'subagent'), /3-6 concrete duties/);
  assert.equal(defaultPreprompt({ heading: 'Examples', name: 'EXAMPLES' }, 'subagent'), 'Write the Examples section of this agent prompt.');
});

test('a reply loses an echoed heading or a fence around it, nothing else', () => {
  assert.equal(cleanResponse('## Purpose\nGive sources.', 'Purpose'), 'Give sources.');
  assert.equal(cleanResponse('**Purpose:**\nGive sources.', 'purpose'), 'Give sources.');
  assert.equal(cleanResponse('```markdown\n- one\n- two\n```', 'Instructions'), '- one\n- two');
  assert.equal(cleanResponse('Purpose of this agent is clear.', 'Purpose'), 'Purpose of this agent is clear.');
  assert.equal(cleanResponse('## Role\nx', 'Purpose'), '## Role\nx');
});

test('the repetition guard flags copies and near-copies but leaves new text alone', () => {
  const earlier = [{ heading: 'Role', body: 'You are the researcher who finds primary sources for the squad.' }];
  const hits = repeatedLines('- You are the researcher who finds primary sources for the squad!\n'
    + '- Researcher who finds primary sources for the whole squad.\n- Check each source date before using it.', earlier);
  assert.deepEqual(hits.map(hit => hit.heading), ['Role', 'Role']);
  assert.equal(hits[0].text, '- You are the researcher who finds primary sources for the squad!');
  assert.deepEqual(repeatedLines('Summarise each finding in two lines.', earlier), []);
  assert.deepEqual(repeatedLines('Short line.', [{ heading: 'R', body: 'Short line.' }]), [], 'very short lines are ignored');
});

test('the design follows the squad pattern: Lead, then sub-agents that report to it', () => {
  const d = draft();
  d.lead.prompt = writeSection(d.lead.prompt, 'Responsibilities', '- Keep the squad on the objective.');
  const lead = agentDesign(d, 'research-lead');
  assert.equal(lead.kind, 'lead');
  assert.match(lead.role, /You are the Lead of the Research squad/);
  assert.equal(lead.responsibilities, '- Keep the squad on the objective.');
  assert.equal(lead.reportsTo, undefined);
  const sub = agentDesign(d, 'researcher');
  assert.deepEqual([sub.kind, sub.reportsTo, sub.role, sub.status], ['subagent', 'Research Lead', '', 'partial']);
  assert.equal(agentStatus(d.members[1]), 'empty');
  assert.deepEqual(unfilledVariables('[A] [TOOL 1] [A] [B C]'), ['A', 'B C']);
  assert.deepEqual(rosterOrder(d).map(item => [item.agentId, item.inPipeline]),
    [['research-lead', true], ['researcher', true], ['writer', true], ['spare', false]]);
  const md = squadDesignMarkdown(d);
  assert.match(md, /## 1\. Lead Agent\n\n- \*\*Agent name:\*\* Research Lead\n- \*\*Role:\*\* You are the Lead/);
  assert.match(md, /- \*\*Responsibilities:\*\* - Keep the squad on the objective\./);
  assert.match(md, /## 2\. Subagents — Connected Directly to the Lead\n\n### Researcher\n\n- \*\*Agent name:\*\* Researcher\n- \*\*Role:\*\* _\(not written yet\)_\n- \*\*Reports to:\*\* Research Lead/);
  assert.match(md, /### Spare \(not in the pipeline yet\)/);
  assert.match(md, /- \*\*Tools:\*\* read_file/);
});

// --- Heading format: ### sub-headings, no numbers, emphasis or backticks ---------------------------
const TICK = String.fromCharCode(96);
const NUMBERED_REPLY = [
  "1. **Identify Core Statement or Question**: Receive the user's core statement or question from the Lead.",
  '',
  `2. **Read Squad Scratchpad**: Use ${TICK}read_squad_scratchpad${TICK} to check if previous clarifications exist.`,
  '',
  `3. **Search for Relevant Knowledge**: Utilize ${TICK}search_knowledge_branch${TICK} with the ${TICK}knowledge_branch_id${TICK}.`,
  '',
  '4. **Report Findings**: Provide a summary of the identified clarifications to the Lead.',
].join('\n');
const isClean = text => !text.includes(TICK) && !text.includes('**') && !/^\s*\d+[.)]\s/m.test(text);

test('a numbered, bold reply becomes ### sub-headings with plain text', () => {
  const out = headingFormat(NUMBERED_REPLY);
  assert.equal(out, [
    '### Identify Core Statement or Question',
    "Receive the user's core statement or question from the Lead.",
    '',
    '### Read Squad Scratchpad',
    'Use read_squad_scratchpad to check if previous clarifications exist.',
    '',
    '### Search for Relevant Knowledge',
    'Utilize search_knowledge_branch with the knowledge_branch_id.',
    '',
    '### Report Findings',
    'Provide a summary of the identified clarifications to the Lead.',
  ].join('\n'));
  assert.ok(isClean(out));
  assert.equal(headingFormat(out), out, 'formatting twice changes nothing more');
  assert.equal(sectionResponse(`## Instructions\n${NUMBERED_REPLY}`, 'Instructions'), out, 'an echoed heading goes first');
});

test('the heading format handles nesting, emphasis, code and headings inside a reply', () => {
  const cases = [
    ['5. **Key Components**:\n   - **Core Problem**: Define it.\n   - **Requirements**: List them.',
      '### Key Components\n\n#### Core Problem\nDefine it.\n\n#### Requirements\nList them.'],
    [`- Keep *it* _short_ and ***clear***, read_squad_scratchpad and a_b_c stay, 2 * 3 stays, ${TICK}__init__${TICK} stays.`,
      '- Keep it short and clear, read_squad_scratchpad and a_b_c stay, 2 * 3 stays, __init__ stays.'],
    ['* star bullet\n+ plus bullet', '- star bullet\n- plus bullet'],
    ['- **Note** that this is not a label.', '- Note that this is not a label.'],
    ['**Steps:**\nDo the work.', '### Steps\nDo the work.'],
    ['# Big\n## Medium\n#### Small', '### Big\n\n### Medium\n\n#### Small'],
    ['1. Read the notes.\n2. Write the answer.', '- Read the notes.\n- Write the answer.'],
    ['Plain text stays.\n\n- So do bullets.', 'Plain text stays.\n\n- So do bullets.'],
    [`Example:\n${TICK.repeat(3)}python\n# a comment\nprint(1)\n${TICK.repeat(3)}\nAfter.`,
      'Example:\n\n    # a comment\n    print(1)\n\nAfter.'],
    ['Follow this structure:\n\n    # TITLE\n    1. **kept** as is\n\nAfter.', 'Follow this structure:\n\n    # TITLE\n    1. **kept** as is\n\nAfter.'],
  ];
  for (const [input, expected] of cases) {
    assert.equal(headingFormat(input), expected, input);
    assert.equal(headingFormat(expected), expected, `stable: ${input}`);
  }
  const fenced = headingFormat(`${TICK.repeat(3)}\n# not a section\n## nor this\n${TICK.repeat(3)}`);
  assert.ok(!fenced.includes(TICK));
  assert.equal(promptSections(`## Output Format\n${fenced}\n\n## Boundaries\n- x`).length, 2, 'an indented # line is no section');
});

test('formatted text fills a step without adding sections or steps', () => {
  const prompt = SUB_TEMPLATE.replace('[ROLE]', 'You find sources.').replace('[PURPOSE]', 'Find sources.');
  const steps = buildSteps(prompt);
  const filled = fillStep(prompt, steps.find(step => step.heading === 'Instructions'), headingFormat(NUMBERED_REPLY));
  assert.deepEqual(promptSections(filled).map(section => section.heading), promptSections(prompt).map(section => section.heading));
  assert.deepEqual(buildSteps(filled).map(step => step.heading), ['Output Format']);
  assert.match(readSection(filled, 'Instructions'), /^### Identify Core Statement or Question\n/);
});

test('Tidy format converts written sections and leaves the builder\'s Squad Agents alone', () => {
  const d = draft();
  let prompt = writeSection(d.lead.prompt, 'Execution Instructions', '1. **Review**: Read the latest result.\n2. **Decide**: Choose the next agent.');
  prompt = writeSection(prompt, 'Squad Agents', `- **Researcher** (${TICK}researcher${TICK}): Finds sources.`);
  const tidy = tidyPrompt(prompt);
  assert.equal(readSection(tidy, 'Execution Instructions'), '### Review\nRead the latest result.\n\n### Decide\nChoose the next agent.');
  assert.equal(readSection(tidy, 'Squad Agents'), `- **Researcher** (${TICK}researcher${TICK}): Finds sources.`);
  assert.equal(readSection(tidy, 'Boundaries'), readSection(prompt, 'Boundaries'), 'plain bullets stay');
  assert.equal(tidyPrompt(tidy), tidy);
  assert.equal(tidyPrompt(prompt.replace(/\n/g, '\r\n')), tidy.replace(/\n/g, '\r\n'), 'CRLF is kept');
});

test('every request carries the format rule; the squad defaults ask for sub-headings', () => {
  const d = draft();
  const prompt = d.members[0].prompt;
  const step = buildSteps(prompt).find(item => item.heading === 'Instructions');
  const ctx = {
    kind: 'subagent', squad: { name: 'Research', objective: '' },
    agent: { name: 'Researcher', description: 'Finds sources.', tools: [] }, preprompt: defaultPreprompt(step, 'subagent', {}),
  };
  const request = sectionPrompt(prompt, step, ctx);
  assert.ok(request.includes(FORMAT_RULE));
  assert.match(FORMAT_RULE, /overrides any formatting asked for above/);
  assert.ok(!FORMAT_RULE.includes(TICK), 'the rule gives the model no backticks to copy');
  assert.ok(!request.includes('"Research"'), 'the squad name is not in straight quotes');
  assert.match(request, /“Research” squad/);
  for (const [name, kind] of [['INSTRUCTIONS', 'subagent'], ['EXECUTION INSTRUCTIONS', 'subagent'], ['RESPONSIBILITIES', 'subagent'],
    ['EXECUTION INSTRUCTIONS', 'lead'], ['RESPONSIBILITIES', 'lead']]) {
    const text = defaultPreprompt({ name, heading: name }, kind, {});
    assert.match(text, /### sub-heading/, `${kind} ${name}`);
    assert.ok(!/numbered/i.test(text) && !text.includes(TICK), `${kind} ${name}`);
  }
  const saved = { [prepromptKey('INSTRUCTIONS')]: ['Mine.'] };
  assert.equal(defaultPreprompt({ name: 'INSTRUCTIONS', heading: 'Instructions' }, 'subagent', saved), 'Mine.');
  const description = descriptionPrompt(prompt, ctx);
  assert.match(description, /no quotation marks or double quotes, no line breaks/);
  assert.ok(!description.includes('"Research"'));
});

// --- Tools section: what a save writes, shown as soon as the tools change ---------------------------
const TOOLS = '## Available Tools\n\n### read_file\nRead a file.\n\nParameters:\n- path (required): The file.';

test('the tools section is added at the end, replaced in place and removed with the last tool', () => {
  const prompt = SUB_TEMPLATE.replace('[ROLE]', 'You read.');
  const added = applyToolsSection(prompt, TOOLS);
  assert.ok(added.endsWith(`- Do not claim to have read, written or changed anything unless a tool result confirms it.\n\n${TOOLS}\n`));
  assert.equal(toolsSectionText(added), TOOLS);
  assert.equal(applyToolsSection(added, TOOLS), added, 'the same tools change nothing');
  assert.deepEqual(buildSteps(added).map(step => step.heading), buildSteps(prompt).map(step => step.heading), 'it is no build step');

  const other = '## Available Tools\n\n### write_file\nWrite a file.';
  const replaced = applyToolsSection(added, other);
  assert.equal(toolsSectionText(replaced), other);
  assert.equal(replaced.split('## Available Tools').length, 2, 'one tools section');
  assert.equal(applyToolsSection(replaced, ''), applyToolsSection(prompt, ''), 'no tools: no section');
  assert.equal(toolsSectionText(applyToolsSection(replaced, '')), '');

  // A ## Tools section in the middle (made with + Section) is the one the save replaces, in place.
  const middle = '# A\n\n## Role\nR.\n\n## Tools\n[TOOLS]\n\n## Boundaries\n- b\n';
  assert.equal(applyToolsSection(middle, TOOLS), `# A\n\n## Role\nR.\n\n${TOOLS}\n\n## Boundaries\n- b\n`);
  assert.ok(isToolsHeading('Tools') && isToolsHeading('available tools') && !isToolsHeading('Tool Reminder'));
  assert.equal(applyToolsSection(middle.replace(/\n/g, '\r\n'), TOOLS), `# A\n\n## Role\nR.\n\n${TOOLS}\n\n## Boundaries\n- b\n`.replace(/\n/g, '\r\n'));
});

test('Tidy format leaves the tools section alone and the Lead never gets it in a request', () => {
  const withTools = applyToolsSection(SUB_TEMPLATE.replace('[ROLE]', 'You read.'), `${TOOLS}\n\n- **Note**: \`kept\`.`);
  assert.equal(toolsSectionText(tidyPrompt(withTools)), toolsSectionText(withTools));
  const d = draft();
  const leadPrompt = applyToolsSection(d.lead.prompt, TOOLS);
  const step = buildSteps(leadPrompt)[0];
  const lead = sectionPrompt(leadPrompt, step, { kind: 'lead', squad: { name: 'Research' }, agent: { name: 'Research Lead', tools: [] } });
  // (Its Squad Agents list may still name a member's tools; the tools section itself stays out.)
  assert.ok(!lead.includes('Read a file.') && !lead.includes('Available Tools'));
  const subPrompt = applyToolsSection(d.members[0].prompt, TOOLS);
  const sub = sectionPrompt(subPrompt, buildSteps(subPrompt)[0], { kind: 'subagent', squad: { name: 'Research' }, agent: { name: 'Researcher', tools: [] } });
  assert.ok(sub.includes('## Available Tools'), 'a sub-agent sees its tools section as a later section');
});

// --- Build rules that make the generated prompt use its tools ---------------------------------------
test('a sub-agent\'s working steps name each tool, search first and end with the full result', () => {
  const prompt = SUB_TEMPLATE.replace('[ROLE]', 'You research.').replace('[PURPOSE]', 'Find facts.');
  const step = buildSteps(prompt).find(item => item.heading === 'Instructions');
  const ctx = tools => ({ kind: 'subagent', squad: { name: 'Planner' }, agent: { name: 'Filler', tools: tools.map(name => ({ name, description: '' })) } });

  const withKnowledge = sectionPrompt(prompt, step, ctx(['search_knowledge_branch', 'read_knowledge_branch_document']));
  assert.match(withKnowledge, /Every tool listed under Agent setup gets a step that names it exactly/);
  assert.match(withKnowledge, /Start with a step that searches the knowledge base \(search_knowledge_branch\)/);
  assert.match(withKnowledge, /Do not add steps that save the result to the scratchpad or read it back/);
  assert.match(withKnowledge, /End with a step that says what the reply must contain: the full result itself/);
  assert.match(withKnowledge, /Never tell the agent to report, confirm or verify success, or to reply with a function call/);
  assert.ok(!/ask_user_window/.test(withKnowledge));

  const asking = sectionPrompt(prompt, step, ctx(['ask_user_window']));
  assert.match(asking, /calls ask_user_window with a JSON object of two to four short questions/);
  assert.ok(!/searches the knowledge base/.test(asking));

  const none = sectionPrompt(prompt, step, ctx([]));
  assert.match(none, /This agent has no tools: do not describe searching, reading files or calling any tool/);

  const role = sectionPrompt(prompt, buildSteps(prompt.replace('You research.', '[ROLE]'))[0], ctx(['search_knowledge_branch']));
  assert.match(role, /Never tell the agent to report, confirm or verify success/);
  assert.ok(!/names it exactly/.test(role), 'only the working steps list the tool rules');
});

test('the Lead\'s requests follow the pipeline and know it only delegates or finishes', () => {
  const d = draft();
  const step = buildSteps(d.lead.prompt)[0];
  const request = sectionPrompt(d.lead.prompt, step, {
    kind: 'lead', squad: { name: 'Research' }, agent: { name: 'Research Lead', tools: [] },
    pipeline: 'START → Ask the user (questionnaire) → Researcher (researcher) → FINISH', askStep: true,
  });
  assert.match(request, /The Lead only gives one agent its next task, or finishes\. It cannot ask the user, search, read or write anything itself/);
  assert.match(request, /Follow the order of execution given below: name the agents in that order/);
  assert.match(request, /delegates to the Ask the user step and writes the questions in its task, one per line/);
  assert.match(request, /Order of execution \(the pipeline the Lead must follow\):\nSTART → Ask the user \(questionnaire\) → Researcher \(researcher\) → FINISH/);
  const plain = sectionPrompt(d.lead.prompt, step, { kind: 'lead', squad: { name: 'Research' }, agent: { name: 'L', tools: [] } });
  assert.ok(!/Order of execution/.test(plain) && !/Ask the user step/.test(plain));
  const saving = sectionPrompt(d.lead.prompt, step, { kind: 'lead', squad: { name: 'Research' }, agent: { name: 'L', tools: [] }, saveStep: true });
  assert.match(saving, /delegates to the Save to file step right after the agent that wrote it/);
  assert.ok(!/Save to file step/.test(plain));
});


test('the "## Micro Agents" section is written before the tools, refreshed in place and removed', () => {
  const prompt = '# Writer\n\n## Role\nWrite.\n\n## Available Tools\n\n### factual_lookup\nLook.\n';
  const defs = { 'fact-checker': { name: 'Fact checker', role: 'checker', focus: 'Check claims.' } };
  const one = applyMicroSection(prompt, microSectionText(['fact-checker'], defs));
  assert.ok(one.indexOf('## Micro Agents') < one.indexOf('## Available Tools'));
  assert.ok(microSectionOf(one).includes('- **Fact checker** (`fact-checker`, checker): Check claims.'));
  assert.ok(microSectionOf(one).includes('Only after your own tools have run, you may call ask_micro_agent with a micro_id above'));
  const two = applyMicroSection(one, microSectionText(['fact-checker', 'editor'], defs));
  assert.equal(two.match(/## Micro Agents/g).length, 1);
  assert.ok(two.includes('- **editor** (`editor`).'));
  assert.ok(two.includes('### factual_lookup\nLook.'), 'the tools section is left alone');
  assert.equal(applyMicroSection(two, ''), prompt, 'no micro agents: the section goes, the prompt is as before');
  assert.equal(microSectionText([['a', 'b']], defs), '', 'Lead pairs are not a sub-agent section');
  const crlf = applyMicroSection(prompt.replace(/\n/g, '\r\n'), microSectionText(['x']));
  assert.ok(!/[^\r]\n/.test(crlf), 'Windows line endings are kept');
});
