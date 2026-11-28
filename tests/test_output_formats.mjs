import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import test from 'node:test';
import {
  BUILTIN_FORMATS, OUTPUT_TYPES, SAVED_FORMATS_KEY, allFormats, applyOutputFormat, outputFormatBody, outputFormatText,
  parseSavedFormats, renderSkeleton, savedFormatValues,
} from '../frontend/static/js/squad_starter/output_formats.js';
import { buildSteps, headingFormat, promptSections, readSection } from '../frontend/static/js/squad_starter/squad_starter_model.js';

const SUB_TEMPLATE = readFileSync(new URL('../squad_developement/lead_subagent_prompt.md', import.meta.url), 'utf8')
  .replace(/\r\n/g, '\n');
const HANDOFF = BUILTIN_FORMATS[0];
const REPLY = 'Return your result as your reply: write the full content itself, never a function call such as report_success. Novous saves it to the squad scratchpad for the Lead; you do not need to write it yourself.';

test('the Universal Agent Handoff ships built in, without a bold title', () => {
  assert.equal(HANDOFF.name, 'Universal Agent Handoff');
  assert.match(HANDOFF.template, /^# UNIVERSAL AGENT HANDOFF\n\n## 1\. Handoff Information\n- Sending Agent:/);
  assert.match(HANDOFF.template, /## 11\. Completion Status\n- Status: COMPLETED \/ PARTIAL \/ BLOCKED \/ REVIEW REQUIRED\n- Completion Notes:$/);
  assert.match(HANDOFF.instructions, /^Use the Universal Agent Handoff Format when transferring work/);
  assert.ok(!HANDOFF.instructions.includes('**'));
  assert.deepEqual(OUTPUT_TYPES.map(type => type.id), ['markdown', 'text', 'html']);
});

test('the skeleton is rewritten to match the output type', () => {
  const skeleton = '# REPORT\n\n## 1. Summary\n- Main result:\n- Notes: a < b & c\n\nFree text.';
  assert.equal(renderSkeleton(skeleton, 'markdown'), skeleton);
  assert.equal(renderSkeleton(skeleton, 'html'), [
    '<h1>REPORT</h1>', '', '<h2>1. Summary</h2>', '<ul>', '  <li>Main result:</li>', '  <li>Notes: a &lt; b &amp; c</li>', '</ul>',
    '', '<p>Free text.</p>',
  ].join('\n'));
  assert.equal(renderSkeleton(skeleton, 'text'), 'REPORT\n\n1. SUMMARY\nMain result:\nNotes: a < b & c\n\nFree text.');
});

test('the body names the output type and holds the structure as an indented block', () => {
  assert.equal(outputFormatBody({ type: 'text' }), `### Output type\n${OUTPUT_TYPES[1].plain}`);
  const body = outputFormatBody({ type: 'html', format: HANDOFF });
  assert.match(body, /^### Output type\nWrite your output as an HTML fragment: <h1> for the title/);
  assert.match(body, /\n\n### Structure: Universal Agent Handoff\nUse the Universal Agent Handoff Format/);
  assert.match(body, /\n\nFollow this structure:\n\n {4}<h1>UNIVERSAL AGENT HANDOFF<\/h1>\n\n {4}<h2>1\. Handoff Information<\/h2>\n {4}<ul>\n {6}<li>Sending Agent:<\/li>/);
  const markdown = outputFormatBody({ type: 'markdown', format: HANDOFF });
  assert.match(markdown, /\n {4}# UNIVERSAL AGENT HANDOFF\n\n {4}## 1\. Handoff Information\n {4}- Sending Agent:/);
  assert.ok(!markdown.includes(String.fromCharCode(96)), 'no backticks');
  // The skeleton's # and ## lines stay inside the section, and tidying leaves the format alone.
  const prompt = `## Output Format\n${markdown}\n\n## Boundaries\n- x`;
  assert.deepEqual(promptSections(prompt).map(section => section.heading), ['Output Format', 'Boundaries']);
  assert.equal(headingFormat(markdown), markdown);
  assert.equal(headingFormat(outputFormatBody({ type: 'text', format: HANDOFF })), outputFormatBody({ type: 'text', format: HANDOFF }));
});

test('applying a format fills the placeholder and keeps Novous\'s reply line', () => {
  const body = outputFormatBody({ type: 'markdown', format: HANDOFF });
  const filled = applyOutputFormat(SUB_TEMPLATE, body);
  assert.equal(readSection(filled, 'Output Format'), `${body}\n\n${REPLY}`);
  assert.ok(!buildSteps(filled).some(step => step.heading === 'Output Format'), 'the step is done');
  assert.deepEqual(promptSections(filled).map(section => section.heading), promptSections(SUB_TEMPLATE).map(section => section.heading));
  assert.equal(outputFormatText(SUB_TEMPLATE), '', 'only the placeholder and the reply line');
  assert.equal(outputFormatText(filled), body);

  const again = applyOutputFormat(filled, outputFormatBody({ type: 'text' }));
  assert.equal(readSection(again, 'Output Format'), `${outputFormatBody({ type: 'text' })}\n\n${REPLY}`, 'a new choice replaces the old one');
  assert.equal(readSection(again, 'Boundaries'), readSection(SUB_TEMPLATE, 'Boundaries'));

  const crlf = applyOutputFormat(SUB_TEMPLATE.replace(/\n/g, '\r\n'), body);
  assert.equal(crlf, filled.replace(/\n/g, '\r\n'), 'CRLF is kept');
});

test('a prompt without ## Output Format gets one after Instructions', () => {
  const prompt = '# Lead\n\n## Role\nYou lead.\n\n## Instructions\nDo it.\n\n## Boundaries\n- x\n';
  const result = applyOutputFormat(prompt, outputFormatBody({ type: 'markdown' }));
  assert.deepEqual(promptSections(result).map(section => section.heading), ['Role', 'Instructions', 'Output Format', 'Boundaries']);
});

test('your own formats are kept as store values and listed after the built-in ones', () => {
  const values = savedFormatValues({ name: '  Research   Report ', instructions: 'Fill every part.', template: '# REPORT\n## Summary\n- Result:' });
  assert.equal(values.length, 2);
  assert.deepEqual(values.map(value => JSON.parse(value).part), ['instructions', 'template']);
  const saved = parseSavedFormats([...values, 'not json', JSON.stringify({ name: 'x', part: 'other', text: 'y' })]);
  assert.deepEqual(saved.map(format => [format.id, format.name, format.instructions, format.template]),
    [['saved:Research Report', 'Research Report', 'Fill every part.', '# REPORT\n## Summary\n- Result:']]);
  assert.deepEqual(saved[0].values, values);
  assert.deepEqual(allFormats({ [SAVED_FORMATS_KEY]: values }).map(format => format.name), ['Universal Agent Handoff', 'Research Report']);
  assert.deepEqual(savedFormatValues({ name: 'Short', template: '# T' }).map(value => JSON.parse(value).part), ['template']);

  assert.throws(() => savedFormatValues({ name: '', template: '# T' }), /Give the format a name/);
  assert.throws(() => savedFormatValues({ name: 'universal agent handoff', template: '# T' }), /built-in format/);
  assert.throws(() => savedFormatValues({ name: 'Empty' }), /Write the instructions, the structure, or both/);
  assert.throws(() => savedFormatValues({ name: 'Long', template: '- x\n'.repeat(700) }), /too long to save/);
  assert.ok(values.every(value => value.length <= 2000), 'within the choices store limit');
});
