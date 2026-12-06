import assert from 'node:assert/strict';
import test from 'node:test';
import {
  FINISH, START, addEdge, attachMicro, attachPair, detachMicro, draftFromStored, microProblem, microRows, addLead, addMember, applyOrder, autoLayout, checkDraft, connectProblem, draftFromDetail,
  edgeShape, executionOrder, fillTemplate, insertIntoEdge, layoutOrder, nearestEdge, pipelineDepths, placeInOrder,
  refreshSquadAgents, removeAgent, removeMember, renameAgent, safeLabel, safeLabelEdit, savePayload, squadAgentsText, takeOut,
  toId, toggleSkill, uniqueId, unknownSkills,
} from '../frontend/static/js/squads/pipeline_model.js';
import { squadReadiness } from '../frontend/static/js/squads/readiness_model.js';

function detail() {
  return {
    squad: {
      id: 'research', name: 'Research', description: 'Finds and writes.', objective: 'Answer questions.',
      pattern: 'lead', lead: 'research-lead', members: ['researcher', 'writer'],
      pipeline: {
        nodes: [{ agent: 'researcher', max_calls: 2 }, { agent: 'writer' }],
        edges: [[START, 'researcher'], ['researcher', 'writer'], ['writer', FINISH]],
        limits: { max_cycles: 6 }, layout: { researcher: { x: 300, y: 200 } },
      },
    },
    has_definition: true,
    nodes: {
      'research-lead': { id: 'research-lead', kind: 'agent', name: 'Research Lead', tools: [], model: 'm', prompt: '# Lead\n\n## Squad Agents\nold list\n\n## Responsibilities\nx' },
      researcher: { id: 'researcher', kind: 'subagent', name: 'Researcher', description: 'gathers sources', tools: ['read_file', 'call_subagent'], prompt: '# R' },
      writer: { id: 'writer', kind: 'subagent', name: 'Writer', description: 'writes the report.', tools: [], prompt: '# W' },
    },
  };
}

test('a draft loads the squad, keeps node settings and places every node', () => {
  const draft = draftFromDetail(detail());
  assert.equal(draft.lead.agent_id, 'research-lead');
  assert.equal(draft.lead.exists, true);
  assert.deepEqual(draft.members.map(member => [member.agent_id, member.max_calls]), [['researcher', 2], ['writer', null]]);
  assert.deepEqual(draft.members[0].tools, ['read_file'], 'call_subagent is never offered');
  assert.deepEqual(draft.layout.researcher, { x: 300, y: 200 }, 'saved positions are kept');
  for (const id of ['research-lead', START, 'writer', FINISH]) assert.ok(draft.layout[id], `${id} is placed`);
  assert.deepEqual(checkDraft(draft).errors, []);
});

test('a new folder gets a placeholder Lead and a START -> FINISH pipeline', () => {
  const draft = draftFromDetail({ squad: { id: 'notes', name: 'Notes', members: [] }, nodes: {} });
  assert.equal(draft.lead.agent_id, 'notes-lead');
  assert.equal(draft.lead.exists, false);
  assert.deepEqual(draft.edges, [[START, FINISH]]);
  assert.ok(checkDraft(draft).errors.includes('Lead: a new agent needs a prompt.'));
});

test('edges follow the pipeline rules', () => {
  const draft = draftFromDetail(detail());
  assert.match(connectProblem(draft, 'writer', START), /into START/);
  assert.match(connectProblem(draft, FINISH, 'writer'), /follow FINISH/);
  assert.match(connectProblem(draft, 'research-lead', 'writer'), /Lead is not part/);
  assert.match(connectProblem(draft, 'researcher', 'writer'), /already exists/);
  assert.equal(addEdge(draft, 'writer', 'researcher'), '', 'a rework edge is allowed');
  assert.deepEqual(draft.edges.at(-1), ['writer', 'researcher']);
});

test('a new member must be connected and given a prompt before saving', () => {
  const draft = draftFromDetail(detail());
  const member = addMember(draft, 'Fact Checker');
  assert.equal(member.agent_id, 'fact-checker');
  assert.equal(uniqueId(draft, 'Fact Checker'), 'fact-checker-2');
  const { errors } = checkDraft(draft);
  assert.ok(errors.includes('Not reachable from START: fact-checker.'));
  assert.ok(errors.includes('Member "fact-checker": a new agent needs a prompt.'));
  addEdge(draft, 'researcher', 'fact-checker');
  addEdge(draft, 'fact-checker', 'writer');
  member.prompt = '# Fact Checker\n\n## Role\n[ROLE]';
  const checked = checkDraft(draft);
  assert.deepEqual(checked.errors, []);
  assert.deepEqual(checked.warnings, ['Member "fact-checker": the prompt still has [ROLE].']);
});

test('removing or renaming a member updates its edges and position', () => {
  const draft = draftFromDetail(detail());
  renameAgent(draft, 'writer', 'author');
  assert.ok(draft.edges.some(([from, to]) => from === 'researcher' && to === 'author'));
  assert.ok(draft.layout.author && !draft.layout.writer);
  removeMember(draft, 'author');
  assert.deepEqual(draft.edges, [[START, 'researcher'], ['researcher', FINISH]], 'the steps around it are joined');
  assert.deepEqual(checkDraft(draft).errors, []);
});

test('deleting a saved sub-agent joins its neighbours and keeps its id from being reused', () => {
  const draft = draftFromDetail(detail());
  draft.edges.push(['writer', 'researcher']);
  assert.equal(removeAgent(draft, 'researcher').agent_id, 'researcher');
  assert.deepEqual(draft.edges, [[START, 'writer'], ['writer', FINISH]], 'its rework edge goes with it');
  assert.deepEqual(draft.removed, ['researcher']);
  assert.equal(addMember(draft, 'Researcher').agent_id, 'researcher-2');
  assert.equal(removeAgent(draft, 'nobody'), null);
  const fresh = draftFromDetail(detail());
  removeAgent(fresh, addMember(fresh, 'Temp').agent_id);
  assert.deepEqual(fresh.removed, [], 'an agent that was never saved leaves nothing to clean up');
});

test('the Lead can be deleted and replaced', () => {
  const draft = draftFromDetail(detail());
  const spot = { ...draft.layout['research-lead'] };
  removeAgent(draft, 'research-lead');
  assert.equal(draft.lead, null);
  assert.deepEqual(draft.removed, ['research-lead']);
  assert.ok(checkDraft(draft).errors.includes('The squad needs a Lead: click "+ Add Lead" on the canvas.'));
  assert.equal(savePayload(draft).lead, null);
  assert.equal(connectProblem(draft, 'writer', 'researcher'), '', 'edges still work without a Lead');
  autoLayout(draft, true);
  const lead = addLead(draft);
  assert.equal(lead.agent_id, 'research-lead-2', 'the deleted id is free only after saving');
  assert.equal(lead.name, 'Research Lead');
  assert.equal(lead.exists, false);
  assert.deepEqual(draft.layout[lead.agent_id], spot, "the new Lead takes the old one's place");
  assert.equal(addLead(draft), lead, 'a squad has one Lead');
  assert.ok(checkDraft(draft).errors.includes('Lead: a new agent needs a prompt.'));
});

test('the order of execution reflects the pipeline', () => {
  const draft = draftFromDetail(detail());
  assert.deepEqual(executionOrder(draft), { order: ['researcher', 'writer'], loose: [], straight: true });
  draft.edges.push(['writer', 'researcher']);
  assert.equal(executionOrder(draft).straight, true, 'rework edges do not count');
  const member = addMember(draft, 'Editor');
  assert.deepEqual(executionOrder(draft).loose, [member.agent_id]);
  draft.edges.push([START, 'writer']);
  assert.equal(executionOrder(draft).straight, false, 'a skip makes it branch');
});

test('changing the order rebuilds the line and keeps rework edges that still point back', () => {
  const draft = draftFromDetail(detail());
  const editor = addMember(draft, 'Editor');
  placeInOrder(draft, editor.agent_id, 1);
  assert.deepEqual(draft.edges, [[START, 'researcher'], ['researcher', 'editor'], ['editor', 'writer'], ['writer', FINISH]]);
  draft.edges.push(['writer', 'researcher']);
  placeInOrder(draft, 'editor', 0);
  assert.deepEqual(executionOrder(draft).order, ['editor', 'researcher', 'writer']);
  assert.ok(draft.edges.some(([from, to]) => from === 'writer' && to === 'researcher'), 'rework still points back');
  placeInOrder(draft, 'researcher', 99);
  assert.deepEqual(executionOrder(draft).order, ['editor', 'writer', 'researcher']);
  assert.equal(draft.edges.filter(([from, to]) => from === 'writer' && to === 'researcher').length, 1,
    'a rework edge that now points forward becomes the chain edge, not a duplicate');
  applyOrder(draft, ['writer']);
  assert.deepEqual(draft.edges, [[START, 'writer'], ['writer', FINISH]]);
  assert.deepEqual(executionOrder(draft).loose, ['researcher', 'editor']);
});

test('taking a step out joins the steps around it', () => {
  const draft = draftFromDetail(detail());
  takeOut(draft, 'researcher');
  assert.deepEqual(draft.edges, [[START, 'writer'], ['writer', FINISH]]);
  takeOut(draft, 'writer');
  assert.deepEqual(draft.edges, [[START, FINISH]], 'with no steps left, START leads straight to FINISH');
  const branched = draftFromDetail(detail());
  branched.edges.push([START, 'writer']);
  takeOut(branched, 'researcher');
  assert.deepEqual(branched.edges, [['writer', FINISH], [START, 'writer']], 'no START -> FINISH while START has an edge');
});

test('a loose agent dropped on an arrow is inserted there', () => {
  const draft = draftFromDetail(detail());
  const member = addMember(draft, 'Editor');
  const target = draft.edges.findIndex(([from, to]) => from === 'researcher' && to === 'writer');
  assert.equal(insertIntoEdge(draft, member.agent_id, target), '');
  assert.deepEqual(executionOrder(draft).order, ['researcher', 'editor', 'writer']);
  assert.match(insertIntoEdge(draft, 'editor', 0), /already connected/);
  assert.match(insertIntoEdge(draft, 'research-lead', 0), /not a sub-agent/);
  assert.match(insertIntoEdge(draft, 'editor', 42), /no longer exists/);
});

test('edges are found where they are drawn', () => {
  const draft = draftFromDetail(detail());
  Object.assign(draft.layout, {
    [START]: { x: 60, y: 290 }, researcher: { x: 300, y: 290 }, writer: { x: 540, y: 290 }, [FINISH]: { x: 780, y: 290 },
  });
  draft.edges.push(['writer', 'researcher']);
  const depth = pipelineDepths(draft.edges);
  assert.equal(edgeShape(draft, ['writer', 'researcher'], depth), 'rework');
  assert.equal(edgeShape(draft, ['researcher', 'writer'], depth), 'line');
  assert.equal(nearestEdge(draft, { x: 420, y: 296 }), 1, 'the straight researcher -> writer arrow');
  assert.equal(nearestEdge(draft, { x: 420, y: 328 }), 3, 'the rework arc bends below the row');
  assert.equal(nearestEdge(draft, { x: 420, y: 470 }), -1);
  assert.equal(nearestEdge(draft, { x: 420, y: 296 }, { skip: 'writer' }), -1);
  const late = draftFromDetail(detail());
  late.edges.push([START, 'writer']);
  assert.equal(edgeShape(late, ['writer', FINISH]), 'line', 'an edge into FINISH is never rework');
});

test('the ordered steps can be lined up', () => {
  const draft = layoutOrder(draftFromDetail(detail()));
  const xs = [START, 'researcher', 'writer', FINISH].map(id => draft.layout[id].x);
  assert.deepEqual([...xs].sort((a, b) => a - b), xs);
  assert.ok([START, 'researcher', 'writer', FINISH].every(id => draft.layout[id].y === 290));
});

test('the Lead prompt mentions the agents without call syntax and stays current', () => {
  const draft = draftFromDetail(detail());
  assert.equal(squadAgentsText(draft),
    '- **Researcher** (`researcher`): gathers sources. Tools: read_file.\n- **Writer** (`writer`): writes the report.');
  const refreshed = refreshSquadAgents(draft.lead.prompt, draft);
  assert.match(refreshed, /## Squad Agents\n- \*\*Researcher\*\*/);
  assert.match(refreshed, /\n## Responsibilities\nx$/);
  assert.doesNotMatch(refreshed, /old list|call_subagent/);
  assert.match(refreshSquadAgents('A\n[SQUAD AGENTS]\nB', draft), /^A\n- \*\*Researcher\*\*.*\nB$/s);
  const filled = fillTemplate('# [AGENT NAME]\nfor [SQUAD NAME]: [SQUAD OBJECTIVE]\n[RESPONSIBILITIES]', draft, draft.lead);
  assert.equal(filled, '# Research Lead\nfor Research: Answer questions.\n[RESPONSIBILITIES]');
});

test('the save body matches the PUT /api/squads/{id} contract', () => {
  const draft = draftFromDetail(detail());
  draft.limits.run_timeout_s = 900;
  draft.limits.lead_timeout_s = null;
  const body = savePayload(draft);
  assert.deepEqual(Object.keys(body), ['name', 'description', 'objective', 'knowledge_branch', 'lead', 'members', 'pipeline']);
  assert.equal(body.knowledge_branch, '', 'no squad branch: the selected one is used');
  assert.deepEqual(body.lead, { agent_id: 'research-lead', name: 'Research Lead', description: '', model: 'm', tools: [], prompt: draft.lead.prompt });
  assert.deepEqual(body.pipeline.nodes, [{ agent: 'researcher', max_calls: 2 }, { agent: 'writer' }]);
  assert.deepEqual(body.pipeline.limits, { max_cycles: 6, run_timeout_s: 900 });
  assert.ok(Object.values(body.pipeline.layout).every(point => Number.isInteger(point.x) && Number.isInteger(point.y)));
});

test('helpers', () => {
  assert.equal(toId('  My Great Squad! '), 'my-great-squad');
  const draft = autoLayout(draftFromDetail(detail()), true);
  assert.ok(draft.layout[START].x < draft.layout.researcher.x);
  assert.ok(draft.layout.researcher.x < draft.layout.writer.x);
  assert.ok(draft.layout.writer.x < draft.layout[FINISH].x);
});

test('unsaved work kept on the server is restored over the saved squad', async () => {
  const { draftFromStored, storedDraftData } = await import('../frontend/static/js/squads/pipeline_model.js');
  const saved = draftFromDetail(detail());
  const editor = addMember(saved, 'Editor');
  editor.prompt = '# Editor\n\nHalf written.';
  editor.tools = ['read_squad_scratchpad', 'call_subagent'];
  placeInOrder(saved, editor.agent_id, 1);
  saved.objective = 'A new objective';
  removeAgent(saved, 'writer');
  saved.readOnly = true;  // the server's facts win over whatever the draft says
  const data = storedDraftData(saved);
  assert.notEqual(data, saved);

  const restored = draftFromStored(detail(), { saved_at: '2026-11-27T10:00:00+00:00', base: 'abc', data });
  assert.equal(restored.objective, 'A new objective');
  assert.deepEqual(restored.members.map(member => member.agent_id), ['researcher', 'editor']);
  const restoredEditor = restored.members[1];
  assert.equal(restoredEditor.prompt, '# Editor\n\nHalf written.');
  assert.equal(restoredEditor.exists, false, 'no file yet, so it is still new');
  assert.deepEqual(restoredEditor.tools, ['read_squad_scratchpad'], 'call_subagent never comes back');
  assert.equal(restored.members[0].exists, true, 'the researcher has its file');
  assert.equal(restored.readOnly, false);
  assert.deepEqual(restored.removed, ['writer']);
  assert.deepEqual(executionOrder(restored).order, ['researcher', 'editor']);
  assert.equal(draftFromStored(detail(), null).objective, 'Answer questions.', 'no draft: the saved squad');
});

test('labels are made safe to save: curly quotes, one line, no backslashes', async () => {
  const { draftFromStored, storedDraftData } = await import('../frontend/static/js/squads/pipeline_model.js');
  assert.equal(safeLabel('Coordinates the "organizer" squad'), 'Coordinates the “organizer” squad');
  assert.equal(safeLabel('"Quoted" at the start, ("in brackets")'), '“Quoted” at the start, (“in brackets”)');
  assert.equal(safeLabel('two\r\n  lines\nand\rmore'), 'two lines and more');
  assert.equal(safeLabel('C:\\path'), 'C:/path');
  assert.equal(safeLabel('Already safe. Keeps ’ and spaces  '), 'Already safe. Keeps ’ and spaces  ');
  assert.equal(safeLabel(null), '');
  assert.equal(safeLabelEdit('plain'), null, 'nothing to change');
  assert.deepEqual(safeLabelEdit('say "hi" now', 5), { value: 'say “hi” now', caret: 5 });
  assert.deepEqual(safeLabelEdit('a\r\nb', 3), { value: 'a b', caret: 2 }, 'the caret moves back with a removed character');

  const saved = draftFromDetail(detail());
  saved.lead.name = 'The "Lead"';
  saved.lead.description = 'Coordinates the "organizer" squad\nwell.';
  const restored = draftFromStored(detail(), { saved_at: '2026-11-27T10:00:00+00:00', base: 'abc', data: storedDraftData(saved) });
  assert.equal(restored.lead.name, 'The “Lead”');
  assert.equal(restored.lead.description, 'Coordinates the “organizer” squad well.');
  assert.ok(!checkDraft(restored).errors.some(error => /double quotes/.test(error)), 'a restored draft saves');
  saved.lead.description = 'Has a "quote"';
  assert.ok(checkDraft(saved).errors.includes('Lead: names and descriptions cannot contain double quotes, backslashes or line breaks.'));
});

test('a saved agent in the squad folder can be renamed; the save renames its file', async () => {
  const { draftFromStored, idLockReason, idTaken, storedDraftData } = await import('../frontend/static/js/squads/pipeline_model.js');
  const inFolder = () => {
    const value = detail();
    Object.values(value.nodes).forEach(node => { node.in_folder = true; });
    return value;
  };
  const draft = draftFromDetail(inFolder());
  const researcher = draft.members[0];
  assert.equal(idLockReason(draft, researcher), '');
  assert.match(idLockReason(draftFromDetail(detail()), draftFromDetail(detail()).members[0]), /outside this squad/);
  assert.match(idLockReason({ ...draft, builtin: true }, researcher), /Built-in squads keep their agent ids/);
  assert.equal(idLockReason(draft, addMember(draftFromDetail(detail()), 'Fresh')), '', 'new agents are always free to rename');

  renameAgent(draft, 'researcher', 'scout');
  assert.equal(researcher.renamedFrom, 'researcher');
  assert.deepEqual(draft.edges, [[START, 'scout'], ['scout', 'writer'], ['writer', FINISH]]);
  renameAgent(draft, 'scout', 'finder');
  assert.equal(researcher.renamedFrom, 'researcher', 'the first saved id is what the file has');
  assert.equal(idTaken(draft, 'researcher'), true, 'the old file still has the id until the save');
  assert.equal(idTaken(draft, 'researcher', researcher), false, 'it can take its saved id back');
  assert.equal(idTaken(draft, 'writer', researcher), true);
  assert.equal(idTaken(draft, 'editor', researcher), false);
  assert.notEqual(uniqueId(draft, 'researcher'), 'researcher', 'a new agent does not take the old id');

  const payload = savePayload(draft);
  assert.equal(payload.members[0].agent_id, 'finder');
  assert.equal(payload.members[0].renamed_from, 'researcher');
  assert.equal(payload.members[1].renamed_from, undefined);
  assert.deepEqual(payload.pipeline.edges, [[START, 'finder'], ['finder', 'writer'], ['writer', FINISH]]);

  // Kept as a draft and restored: still the saved agent, renamed.
  const restored = draftFromStored(inFolder(), { saved_at: 'now', base: 'abc', data: storedDraftData(draft) });
  assert.deepEqual([restored.members[0].agent_id, restored.members[0].renamedFrom, restored.members[0].exists], ['finder', 'researcher', true]);
  const gone = inFolder();
  delete gone.nodes.researcher;
  const orphan = draftFromStored(gone, { saved_at: 'now', base: 'abc', data: storedDraftData(draft) }).members[0];
  assert.deepEqual([orphan.agent_id, orphan.renamedFrom, orphan.exists], ['finder', undefined, false], 'no file left: a new agent');

  renameAgent(draft, 'finder', 'researcher');
  assert.equal(researcher.renamedFrom, undefined, 'taking the saved id back forgets the rename');
  assert.equal(savePayload(draft).members[0].renamed_from, undefined);

  renameAgent(draft, 'researcher', 'scout');
  removeAgent(draft, 'scout');
  assert.deepEqual(draft.removed, ['researcher'], 'deleting a renamed agent removes the file it has');
});

test('Novous steps and the squad knowledge branch go into the draft and the save', async () => {
  const { NOVOUS_STEPS, addNovousStep, draftFromStored, storedDraftData } = await import('../frontend/static/js/squads/pipeline_model.js');
  const draft = draftFromDetail({ ...detail(), squad: { ...detail().squad, knowledge_branch: 'abc123' } });
  assert.equal(draft.knowledgeBranch, 'abc123');
  const ask = addNovousStep(draft, 'questionnaire');
  assert.deepEqual([ask.name, ask.programmatic, ask.exists, ask.tools], ['Ask the user', true, true, []]);
  assert.match(ask.description, /questions the Lead writes in its task/);
  addNovousStep(draft, 'rag-retriever');
  assert.throws(() => addNovousStep(draft, 'questionnaire'), /already has the Ask the user step/);
  assert.throws(() => addNovousStep(draft, 'nope'), /Unknown Novous step/);
  assert.deepEqual(Object.keys(NOVOUS_STEPS), ['questionnaire', 'rag-retriever', 'save-file', 'build-references', 'check-citations']);
  const save = addNovousStep(draft, 'save-file');
  assert.deepEqual([save.name, save.programmatic, save.tools], ['Save to file', true, []]);
  assert.match(save.description, /saves the previous step’s full result as a \.txt file/);
  assert.ok(!checkDraft(draft).errors.some(error => /prompt/.test(error)), 'Novous steps need no prompt');
  assert.match(squadAgentsText(draft), /- \*\*Ask the user\*\* \(`questionnaire`\): Novous step: asks the user/);

  const body = savePayload(draft);
  assert.equal(body.knowledge_branch, 'abc123');
  const step = body.members.find(member => member.agent_id === 'questionnaire');
  assert.deepEqual([step.tools, step.prompt], [[], null]);
  const restored = draftFromStored(detail(), { saved_at: 'now', base: 'x', data: { ...storedDraftData(draft), knowledgeBranch: 'def456' } });
  assert.equal(restored.knowledgeBranch, 'def456');
});

test('tool-use settings load from the nodes and are saved for sub-agents once set or changed', () => {
  const base = detail();
  base.nodes.researcher = { ...base.nodes.researcher, remind_every_turn: true, tool_reminder: 'Call read_file now.',
    require_tool_call: true };
  const draft = draftFromDetail(base);
  const researcher = draft.members.find(member => member.agent_id === 'researcher');
  assert.deepEqual([researcher.remindEveryTurn, researcher.toolReminder, researcher.requireToolCall],
    [true, 'Call read_file now.', true]);
  const body = savePayload(draft);
  const saved = body.members.find(member => member.agent_id === 'researcher');
  assert.deepEqual([saved.remind_every_turn, saved.tool_reminder, saved.require_tool_call], [true, 'Call read_file now.', true]);
  // An untouched agent with everything off sends nothing, so its file keeps its keys as they are.
  const writer = body.members.find(member => member.agent_id === 'writer');
  assert.ok(!('remind_every_turn' in writer) && !('require_tool_call' in writer) && !('tool_reminder' in writer));
  // Turning a setting off is sent once it was changed.
  const writerDraft = draft.members.find(member => member.agent_id === 'writer');
  writerDraft.toolSettingsTouched = true;
  const off = savePayload(draft).members.find(member => member.agent_id === 'writer');
  assert.deepEqual([off.remind_every_turn, off.tool_reminder, off.require_tool_call], [false, '', false]);
  // The Lead never sends them.
  draft.lead.requireToolCall = true;
  assert.ok(!('require_tool_call' in savePayload(draft).lead));
});


test('micro agents attach to sub-agents and in pairs to the Lead, follow renames and are saved', () => {
  const draft = draftFromDetail(detail());
  assert.deepEqual(draft.micro, {});
  attachMicro(draft, 'writer', 'fact-checker');
  attachMicro(draft, 'writer', 'tool-call-tester');
  assert.equal(microProblem(draft, 'writer', 'fact-checker'), 'It is already attached to this sub-agent.');
  assert.equal(microProblem(draft, 'research-lead', 'x'), 'The Lead takes micro agents in pairs.');
  assert.throws(() => attachMicro(draft, 'nobody', 'x'), /Select a sub-agent first/);
  attachPair(draft, 'fact-checker', 'editor');
  assert.throws(() => attachPair(draft, 'a', ''), /needs two micro agents/);
  assert.deepEqual(microRows(draft).map(row => [row.target, row.index, row.pair, row.ids.join('+')]), [
    ['writer', 0, false, 'fact-checker'], ['writer', 1, false, 'tool-call-tester'],
    ['research-lead', 0, true, 'fact-checker+editor']]);
  renameAgent(draft, 'writer', 'author');
  assert.deepEqual(draft.micro.author, ['fact-checker', 'tool-call-tester']);
  assert.equal(draft.micro.writer, undefined);
  detachMicro(draft, 'author', 0);
  assert.deepEqual(savePayload(draft).pipeline.micro, {
    author: ['tool-call-tester'], 'research-lead': [['fact-checker', 'editor']]});
  const reloaded = draftFromDetail({ ...detail(), squad: { ...detail().squad, pipeline: {
    ...detail().squad.pipeline, micro: { writer: ['editor'] } } } });
  assert.deepEqual(reloaded.micro, { writer: ['editor'] });
  assert.deepEqual(draftFromStored(detail(), { data: { micro: { writer: ['fact-checker'] } } }).micro, { writer: ['fact-checker'] });
  removeAgent(draft, 'author');
  assert.deepEqual(Object.keys(draft.micro), ['research-lead']);
  for (let i = 0; i < 3; i += 1) if (i) attachPair(draft, 'a', 'b');
  assert.throws(() => attachPair(draft, 'a', 'b'), /at most 3 micro pairs/);
});


test('squad skills load from the nodes, toggle, are saved for sub-agents and checked', () => {
  const base = detail();
  base.nodes.researcher = { ...base.nodes.researcher, skills: ['files/project-assets'] };
  const draft = draftFromDetail(base);
  const researcher = draft.members.find(member => member.agent_id === 'researcher');
  assert.deepEqual(researcher.skills, ['files/project-assets']);
  assert.deepEqual(toggleSkill(researcher, 'code-checks/python-project', true), ['files/project-assets', 'code-checks/python-project']);
  assert.deepEqual(toggleSkill(researcher, 'files/project-assets', false), ['code-checks/python-project']);
  toggleSkill(researcher, 'code-checks/python-project', true);
  assert.deepEqual(researcher.skills, ['code-checks/python-project'], 'each skill once');
  const body = savePayload(draft);
  assert.deepEqual(body.members.find(member => member.agent_id === 'researcher').skills, ['code-checks/python-project']);
  assert.deepEqual(body.members.find(member => member.agent_id === 'writer').skills, [], 'an empty list removes them');
  assert.ok(!('skills' in body.lead), 'the Lead never sends skills');
  // Skills the library does not have are found, and the readiness list warns about them.
  toggleSkill(researcher, 'gone/away', true);
  assert.deepEqual(unknownSkills(draft, ['code-checks/python-project']), [{ agent: 'researcher', skill: 'gone/away' }]);
  const issues = squadReadiness(draft, { toolNames: ['read_file'], skillIds: ['code-checks/python-project'] });
  assert.ok(issues.some(issue => issue.agentId === 'researcher' && issue.code === 'unknown-skill' && issue.text.includes('gone/away')));
  assert.ok(!squadReadiness(draft, { toolNames: ['read_file'] }).some(issue => issue.code === 'unknown-skill'),
    'without the library list, skills are not checked');
  // A Lead with skills is an error.
  draft.lead.skills = ['files/project-assets'];
  assert.ok(checkDraft(draft).errors.some(error => error.startsWith('Lead: the Lead decides the steps')));
});
