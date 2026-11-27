import assert from 'node:assert/strict';
import test from 'node:test';
import {
  currentToolNames, splitDraftDefinition, withDraftFrontmatter,
} from '../frontend/static/js/starter_draft.js';

const META = { id: 'researcher', name: 'Researcher', description: 'gathers sources', tools: ['read_file', 'read_squad_scratchpad'] };

test('a sub-agent body gets frontmatter with its name, role and tools', () => {
  const text = withDraftFrontmatter('\n# Researcher\n\n## Role\nFind sources.', META);
  assert.equal(text, [
    '---', 'id: researcher', 'name: "Researcher"', 'description: "gathers sources"', 'mode: agent',
    'tools:', '  - read_file', '  - read_squad_scratchpad', '---', '', '# Researcher', '', '## Role', 'Find sources.',
  ].join('\n'));
  assert.deepEqual(currentToolNames(text), ['read_file', 'read_squad_scratchpad'], 'the tool picker can read them');
});

test('splitting gives the builder back exactly what it keeps', () => {
  const body = '# Researcher\n\n## Role\nFind sources.\n\n## Available Tools\n\n### read_file\nReads a file.';
  assert.deepEqual(splitDraftDefinition(withDraftFrontmatter(body, META)), {
    prompt: body, name: 'Researcher', description: 'gathers sources', tools: ['read_file', 'read_squad_scratchpad'],
  });
  const none = withDraftFrontmatter('Body', { id: 'x', name: 'X', description: '', tools: [] });
  assert.match(none, /\ntools: \[\]\n/);
  assert.deepEqual(splitDraftDefinition(none).tools, []);
});

test('an existing frontmatter (the Lead template) is updated in place', () => {
  const template = '---\nid: "[AGENT ID]"\nname: "[AGENT NAME]"\ndescription: ""\nmode: agent\nmodel: qwen2.5-coder:14b\ntools: []\n---\n\n# [AGENT NAME]';
  const text = withDraftFrontmatter(template, { id: 'lead', name: 'Desk Lead', description: 'coordinates', tools: ['calculator'] });
  assert.match(text, /^---\nid: "\[AGENT ID\]"\nname: "Desk Lead"\ndescription: "coordinates"\nmode: agent\nmodel: qwen2\.5-coder:14b\ntools:\n {2}- calculator\n---/);
  assert.equal(splitDraftDefinition(text).prompt, '# [AGENT NAME]');
});

test('text without frontmatter is all prompt; an unclosed one is reported', () => {
  assert.deepEqual(splitDraftDefinition('Just a prompt'), { prompt: 'Just a prompt', name: null, description: null, tools: null });
  assert.throws(() => splitDraftDefinition('---\nname: "X"\n# no closing line'), /no closing "---"/);
});

test('quoted values are read the way YAML writes them', () => {
  const text = "---\nid: a\nname: 'It''s me'\ndescription: \"says \\\"hi\\\"\"\ntools:\n  - read_file\n---\nBody";
  const split = splitDraftDefinition(text);
  assert.equal(split.name, "It's me");
  assert.equal(split.description, 'says "hi"');
  assert.equal(split.prompt, 'Body');
});
