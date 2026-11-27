/**
 * Prompt Starter definition helpers (pure, no DOM): the YAML frontmatter's tool list and fields,
 * and the squad builder's draft envelope. The squad builder edits a sub-agent's prompt body plus
 * its name, role and tools; in the Prompt Starter that becomes a definition with frontmatter, so
 * the tool picker and the "## Available Tools" section work, and is split back when handed back.
 */

// Finds the `tools:` block-list in YAML frontmatter, if any.
// Returns { end, toolsIndex, blockEnd } where toolsIndex/blockEnd mark the
// list items' line range, or null if there's no frontmatter, no `tools:`
// key, or the field isn't a plain empty-list/block-list.
function findToolsBlock(lines) {
  if (lines[0]?.trim() !== '---') return null;
  const end = lines.findIndex((line, index) => index > 0 && line.trim() === '---');
  if (end < 0) return null;
  const toolsIndex = lines.findIndex((line, index) => index > 0 && index < end && /^tools\s*:/.test(line));
  if (toolsIndex < 0) return { end, toolsIndex: -1, blockEnd: -1 };
  const toolsLine = lines[toolsIndex].trim();
  if (/^tools\s*:\s*\[\s*\]$/.test(toolsLine)) return { end, toolsIndex, blockEnd: toolsIndex + 1 };
  if (!/^tools\s*:\s*$/.test(toolsLine)) return null;
  let blockEnd = toolsIndex + 1;
  while (blockEnd < end && (!lines[blockEnd].trim() || /^\s+-\s/.test(lines[blockEnd]))) blockEnd += 1;
  if (blockEnd < end && /^\s/.test(lines[blockEnd])) return null;
  return { end, toolsIndex, blockEnd };
}

// Reads the real tool names currently listed under YAML frontmatter `tools:`.
// Tolerant: returns [] for missing/malformed frontmatter instead of throwing,
// and drops any stale `[TOOL N]`-style bracket entry left over from a
// template saved before tool names were written directly.
export function currentToolNames(text) {
  const lines = text.replace(/\r\n/g, '\n').split('\n');
  const found = findToolsBlock(lines);
  if (!found || found.toolsIndex < 0) return [];
  const names = [];
  for (let i = found.toolsIndex + 1; i < found.blockEnd; i++) {
    const match = lines[i].match(/^\s*-\s*"?([^"\r\n]*?)"?\s*$/);
    const name = match?.[1]?.trim();
    if (name && !/^\[.*\]$/.test(name)) names.push(name);
  }
  return names;
}

export function replaceToolVariables(text, toolNames) {
  const lines = text.replace(/\r\n/g, '\n').split('\n');
  if (lines[0]?.trim() !== '---') throw new Error('Add tools only to an agent definition with YAML frontmatter.');
  let end = lines.findIndex((line, index) => index > 0 && line.trim() === '---');
  if (end < 0) throw new Error('The agent definition is missing its YAML frontmatter closing delimiter.');
  let toolsIndex = lines.findIndex((line, index) => index > 0 && index < end && /^tools\s*:/.test(line));
  if (toolsIndex < 0) {
    lines.splice(end, 0, toolNames.length ? 'tools:' : 'tools: []');
    if (!toolNames.length) return lines.join('\n');
    toolsIndex = end;
    end += 1;
  }
  const toolsLine = lines[toolsIndex].trim();
  if (/^tools\s*:\s*\[\s*\]$/.test(toolsLine)) {
    if (!toolNames.length) return lines.join('\n');
    lines[toolsIndex] = 'tools:';
  } else if (!/^tools\s*:\s*$/.test(toolsLine)) {
    throw new Error('The tools field must be an empty list or a block list before adding a tool.');
  }
  let blockEnd = toolsIndex + 1;
  while (blockEnd < end && (!lines[blockEnd].trim() || /^\s+-\s/.test(lines[blockEnd]))) blockEnd += 1;
  if (blockEnd < end && /^\s/.test(lines[blockEnd])) {
    throw new Error('The tools field contains an unsupported YAML entry.');
  }
  lines.splice(toolsIndex + 1, blockEnd - toolsIndex - 1, ...toolNames.map(name => `  - ${name}`));
  if (!toolNames.length) lines[toolsIndex] = 'tools: []';
  return lines.join('\n');
}

// Sets or inserts top-level scalar fields (e.g. remind_every_turn, tool_reminder) in
// YAML frontmatter. Updates an existing `key: ...` line in place, or appends a new
// one just before the closing `---` when the key isn't present yet.
export function setFrontmatterFields(text, fields) {
  const lines = text.replace(/\r\n/g, '\n').split('\n');
  if (lines[0]?.trim() !== '---') throw new Error('This definition has no YAML frontmatter to update.');
  let end = lines.findIndex((line, index) => index > 0 && line.trim() === '---');
  if (end < 0) throw new Error('The agent definition is missing its YAML frontmatter closing delimiter.');
  for (const [key, rawValue] of fields) {
    const line = `${key}: ${rawValue}`;
    const existingIndex = lines.findIndex((entry, index) =>
      index > 0 && index < end && new RegExp(`^${key}\\s*:`).test(entry));
    if (existingIndex >= 0) {
      lines[existingIndex] = line;
    } else {
      lines.splice(end, 0, line);
      end += 1;
    }
  }
  return lines.join('\n');
}

function frontmatterBounds(lines) {
  if (lines[0]?.trim() !== '---') return -1;
  return lines.findIndex((line, index) => index > 0 && line.trim() === '---');
}

function yamlScalar(raw) {
  const value = String(raw ?? '').trim();
  if (value.startsWith('"') && value.endsWith('"') && value.length >= 2) {
    try { return JSON.parse(value); } catch { return value.slice(1, -1); }
  }
  if (value.startsWith("'") && value.endsWith("'") && value.length >= 2) return value.slice(1, -1).replace(/''/g, "'");
  return value;
}

/**
 * Split a Prompt Starter definition into what the squad builder keeps: the prompt body (the text after
 * the frontmatter) and the frontmatter's name, description and tools. Text without frontmatter is all
 * prompt, with null for the rest. Throws when the frontmatter is not closed.
 */
export function splitDraftDefinition(text) {
  const normalized = String(text ?? '').replace(/\r\n/g, '\n');
  const lines = normalized.split('\n');
  if (lines[0]?.trim() !== '---') return { prompt: normalized, name: null, description: null, tools: null };
  const end = frontmatterBounds(lines);
  if (end < 0) throw new Error('The frontmatter at the top has no closing "---" line.');
  const field = key => {
    const line = lines.slice(1, end).find(entry => new RegExp(`^${key}\s*:`).test(entry));
    return line === undefined ? null : yamlScalar(line.slice(line.indexOf(':') + 1));
  };
  return {
    prompt: lines.slice(end + 1).join('\n').replace(/^\n+/, ''),
    name: field('name'),
    description: field('description'),
    tools: currentToolNames(normalized),
  };
}

/**
 * Give a draft the frontmatter that mirrors the builder's `meta` ({ id, name, description, tools }):
 * prepended when the text has none, otherwise its name, description and tools are set in place.
 */
export function withDraftFrontmatter(text, meta) {
  const normalized = String(text ?? '').replace(/\r\n/g, '\n').replace(/^\n+/, '');
  const tools = (meta.tools || []).filter(Boolean);
  if (normalized.split('\n')[0]?.trim() === '---' && frontmatterBounds(normalized.split('\n')) > 0) {
    const fields = setFrontmatterFields(normalized, [
      ['name', JSON.stringify(String(meta.name || meta.id || ''))],
      ['description', JSON.stringify(String(meta.description || ''))],
    ]);
    return replaceToolVariables(fields, tools);
  }
  const head = [
    '---',
    `id: ${meta.id}`,
    `name: ${JSON.stringify(String(meta.name || meta.id || ''))}`,
    `description: ${JSON.stringify(String(meta.description || ''))}`,
    'mode: agent',
    ...(tools.length ? ['tools:', ...tools.map(tool => `  - ${tool}`)] : ['tools: []']),
    '---',
  ];
  return `${head.join('\n')}\n\n${normalized}`;
}
