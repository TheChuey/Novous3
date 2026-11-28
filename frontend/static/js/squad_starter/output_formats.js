/**
 * Standard output formats for a prompt's ## Output Format section (Squad Prompt Starter). Pure, no DOM.
 *
 * A format is an output type (plain text, Markdown or HTML) and, optionally, a structure: instructions
 * plus a skeleton written in Markdown (# title, ## parts, - fields). The skeleton is rewritten to match
 * the output type and goes into the prompt as an indented block, so its # and ## lines never become
 * prompt sections. The user's own structures are kept in the Prompt Starter choices store.
 */
import { promptSections, writeSection } from './squad_starter_model.js';

const lf = text => String(text ?? '').replace(/\r\n/g, '\n');
const sameHeading = (a, b) => String(a).trim().replace(/\s+/g, ' ').toLowerCase()
  === String(b).trim().replace(/\s+/g, ' ').toLowerCase();

export const OUTPUT_HEADING = 'Output Format';
export const OUTPUT_TOKEN = 'OUTPUT FORMAT';
/** Where a missing ## Output Format section goes: after the first of these the prompt has. */
export const OUTPUT_PLACEMENT = ['Instructions', 'Purpose', 'Role'];
// The sub-agent template's own line about the reply; it stays at the end of the section.
const REPLY_LINE = /^Return your result as your reply\b/;

/** The choices-store key for saved structures; each value is JSON { name, part, text }. */
export const SAVED_FORMATS_KEY = 'OUTPUT FORMATS';
/** The choices store keeps values of at most 2000 characters. */
const VALUE_LIMIT = 2000;

export const OUTPUT_TYPES = [
  {
    id: 'markdown', label: 'Markdown',
    plain: 'Write your output as Markdown: # and ## headings for structure, - bullets for lists, no HTML.',
    structured: 'Write your output as Markdown: # for the title, ## for each part, and one - bullet per field written as Label: value.',
  },
  {
    id: 'text', label: 'Text',
    plain: 'Write your output as plain text: no Markdown, no HTML, no code formatting.',
    structured: 'Write your output as plain text with no Markdown or HTML: put the title and each part name on a line '
      + 'of their own in capitals, and write each field on its own line as Label: value.',
  },
  {
    id: 'html', label: 'HTML',
    plain: 'Write your output as an HTML fragment: headings, paragraphs and lists only; no <html>, <head> or <body> '
      + 'wrapper, no CSS or scripts.',
    structured: 'Write your output as an HTML fragment: <h1> for the title, <h2> for each part, and a <ul> with one '
      + '<li> per field written as Label: value. No <html>, <head> or <body> wrapper, no CSS or scripts.',
  },
];

export const BUILTIN_FORMATS = [
  {
    id: 'builtin:universal-agent-handoff',
    name: 'Universal Agent Handoff',
    builtin: true,
    instructions: [
      'Use the Universal Agent Handoff Format when transferring work to another agent or the lead agent.',
      '',
      'Report only information relevant to the assignment and receiving agent. Preserve important findings, '
        + 'completed work, decisions, evidence, and unresolved issues.',
      '',
      'Clearly distinguish confirmed information from assumptions and recommendations. Never invent missing '
        + 'information or claim that a task was completed without verification.',
      '',
      'Do not repeat completed work unless instructed. Identify remaining tasks and clearly explain what the '
        + 'receiving agent is expected to do next.',
      '',
      'Use concise, specific language. Omit sections that are genuinely not applicable, and explicitly identify '
        + 'missing or unavailable information when relevant.',
      '',
      'The handoff must allow the receiving agent to understand the current state of the work and continue '
        + 'without unnecessarily repeating previous steps.',
    ].join('\n'),
    template: `# UNIVERSAL AGENT HANDOFF

## 1. Handoff Information
- Sending Agent:
- Receiving Agent:
- Task ID:
- Handoff Purpose:

## 2. Assignment Context
- Original Objective:
- Instructions:
- Relevant Context:

## 3. Work Completed
- Actions Performed:
- Tasks Completed:

## 4. Results and Findings
- Main Results:
- Key Findings:
- Deliverables:

## 5. Supporting Evidence
- Evidence:
- Sources / References:
- Verification:

## 6. Decisions Made
- Decision:
- Reasoning:

## 7. Issues and Limitations
- Identified Issues:
- Uncertainties:
- Missing Information:
- Unresolved Problems:

## 8. Remaining Work
- Pending Tasks:
- Dependencies:
- Required Follow-up:

## 9. Recommendations
- Suggested Actions:
- Proposed Improvements:

## 10. Receiving Agent Instructions
- Expected Action:
- Required Output:
- Important Considerations:

## 11. Completion Status
- Status: COMPLETED / PARTIAL / BLOCKED / REVIEW REQUIRED
- Completion Notes:`,
  },
];

const escapeHtml = text => String(text).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');

/**
 * A Markdown skeleton (# title, ## parts, ### sub-parts, - fields, other lines as text) in the output
 * type: Markdown as written, HTML tags, or plain text lines with headings in capitals.
 */
export function renderSkeleton(template, type) {
  const lines = lf(template).trim().split('\n').map(line => line.trimEnd());
  if (type === 'markdown') return lines.join('\n');
  const out = [];
  let list = false;
  const closeList = () => { if (list) { out.push('</ul>'); list = false; } };
  for (const line of lines) {
    const heading = /^\s*(#{1,6})\s+(.*)$/.exec(line);
    const item = /^\s*[-*+]\s+(.*)$/.exec(line);
    if (type === 'html') {
      if (heading) { closeList(); out.push(`<h${heading[1].length}>${escapeHtml(heading[2])}</h${heading[1].length}>`); }
      else if (item) { if (!list) { out.push('<ul>'); list = true; } out.push(`  <li>${escapeHtml(item[1])}</li>`); }
      else if (!line.trim()) { closeList(); out.push(''); }
      else { closeList(); out.push(`<p>${escapeHtml(line.trim())}</p>`); }
    } else if (heading) out.push(heading[2].toUpperCase());
    else if (item) out.push(item[1]);
    else out.push(line.trim());
  }
  closeList();
  return out.join('\n').replace(/\n{3,}/g, '\n\n').trim();
}

/**
 * The body for ## Output Format: "### Output type" and its line, then (with a structure)
 * "### Structure: <name>", its instructions and the skeleton as an indented block.
 */
export function outputFormatBody({ type = 'markdown', format = null } = {}) {
  const kind = OUTPUT_TYPES.find(item => item.id === type) || OUTPUT_TYPES[0];
  const lines = ['### Output type', format ? kind.structured : kind.plain];
  if (format) {
    lines.push('', `### Structure: ${format.name}`);
    if (String(format.instructions || '').trim()) lines.push(lf(format.instructions).trim());
    if (String(format.template || '').trim()) {
      const skeleton = renderSkeleton(format.template, kind.id).split('\n').map(line => (line ? `    ${line}` : ''));
      lines.push('', 'Follow this structure:', '', ...skeleton);
    }
  }
  return lines.join('\n');
}

/** What ## Output Format holds besides Novous's reply line ('' when only that line or a placeholder). */
export function outputFormatText(prompt) {
  const section = promptSections(prompt).find(item => sameHeading(item.heading, OUTPUT_HEADING));
  if (!section) return '';
  return section.body.split('\n').filter(line => !REPLY_LINE.test(line.trim())).join('\n')
    .replace(`[${OUTPUT_TOKEN}]`, '').trim();
}

/**
 * Write a format into ## Output Format: in place of its [OUTPUT FORMAT] placeholder, else in place of
 * what the section says, keeping Novous's reply line at the end. A missing section is added after
 * Instructions (else Purpose, else Role).
 */
export function applyOutputFormat(prompt, body) {
  const source = String(prompt ?? '');
  const crlf = source.includes('\r\n');
  const text = lf(source);
  const value = lf(body).trim();
  const section = promptSections(text).find(item => sameHeading(item.heading, OUTPUT_HEADING));
  let result;
  if (!section) {
    result = writeSection(text, OUTPUT_HEADING, value, { after: OUTPUT_PLACEMENT });
  } else {
    const region = text.slice(section.bodyStart, section.end);
    const at = region.indexOf(`[${OUTPUT_TOKEN}]`);
    if (at >= 0) {
      const after = region.slice(at + OUTPUT_TOKEN.length + 2);
      // One blank line between the format and the text the section keeps after the placeholder.
      const rest = after.trim() && !after.startsWith('\n\n') ? `\n${after}` : after;
      result = `${text.slice(0, section.bodyStart)}${region.slice(0, at)}${value}${rest}${text.slice(section.end)}`;
    } else {
      const reply = section.body.split('\n').filter(line => REPLY_LINE.test(line.trim())).join('\n');
      result = writeSection(text, section.heading, reply ? `${value}\n\n${reply}` : value);
    }
  }
  return crlf ? result.replace(/\r?\n/g, '\r\n') : result;
}

// --- The user's own structures (choices store) ----------------------------------------------------

/** Saved structures from the store's values: [{ id, name, instructions, template, builtin: false, values }]. */
export function parseSavedFormats(values = []) {
  const byName = new Map();
  for (const value of values || []) {
    let item;
    try { item = JSON.parse(value); } catch { continue; }
    if (!item || typeof item.name !== 'string' || !item.name.trim() || typeof item.text !== 'string') continue;
    if (!['instructions', 'template'].includes(item.part)) continue;
    const name = item.name.trim();
    const entry = byName.get(name) || { id: `saved:${name}`, name, instructions: '', template: '', builtin: false, values: [] };
    entry[item.part] = item.text;
    entry.values.push(value);
    byName.set(name, entry);
  }
  return [...byName.values()].filter(entry => entry.instructions.trim() || entry.template.trim());
}

/** The built-in structures, then the saved ones. */
export function allFormats(choices = {}) {
  return [...BUILTIN_FORMATS, ...parseSavedFormats(choices?.[SAVED_FORMATS_KEY])];
}

/** The store values for a structure (one per part that has text). Throws a readable error when it cannot be kept. */
export function savedFormatValues({ name, instructions = '', template = '' }) {
  const label = String(name || '').trim().replace(/\s+/g, ' ');
  if (!label) throw new Error('Give the format a name.');
  if (label.length > 60) throw new Error('Keep the name to 60 characters.');
  if (BUILTIN_FORMATS.some(format => sameHeading(format.name, label))) {
    throw new Error(`"${label}" is a built-in format; choose another name.`);
  }
  const parts = { instructions: lf(instructions).trim(), template: lf(template).trim() };
  if (!parts.instructions && !parts.template) throw new Error('Write the instructions, the structure, or both.');
  return Object.entries(parts).filter(([, text]) => text).map(([part, text]) => {
    const value = JSON.stringify({ name: label, part, text });
    if (value.length > VALUE_LIMIT) {
      throw new Error(`The ${part === 'template' ? 'structure' : 'instructions'} are too long to save (about 1,800 characters at most).`);
    }
    return value;
  });
}
