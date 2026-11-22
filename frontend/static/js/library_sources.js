/**
 * Library sources shared by the editor side panel and the Inventory page: the built-in
 * library/ folder (with its squads/, agents/ and uncategorized/ subfolders) plus the extra
 * folders/files listed in library/library_paths.json. A source supplies .md files as
 * primary agents and .yaml files as sub-agents.
 */
import { Api } from './api.js';

/** Sources with the agents and sub-agents each one contributes, plus both raw scans. */
export async function loadLibrarySources() {
  const [listing, agents, subagents] = await Promise.all([
    Api.getLibrarySources(),
    Api.getLibraryScan('library'),
    Api.getLibraryScan('subagent'),
  ]);
  const sources = (listing.sources || []).map(source => ({ ...source, agentFiles: [], subagentFiles: [] }));
  const byPath = new Map();
  for (const source of sources) if (!byPath.has(source.path)) byPath.set(source.path, source);
  for (const entry of agents.definitions || []) byPath.get(entry.source)?.agentFiles.push(entry);
  for (const entry of subagents.definitions || []) byPath.get(entry.source)?.subagentFiles.push(entry);
  return { sources, errors: listing.errors || [], configs: listing.configs || {}, scans: { library: agents, subagent: subagents } };
}

/** Display name for a definition's source ('' for the built-in folders). */
export function sourceLabel(sources, sourcePath) {
  const source = sources.find(item => item.path === sourcePath);
  if (!source || source.builtin) return '';
  return source.name || source.path;
}

/** "1 agent · 5 sub-agents" (or the reason a source supplies nothing). */
export function sourceSummary(source) {
  if (source.type === 'missing') return 'Not found';
  if (source.type === 'wrong-type') return 'Not a .md or .yaml file';
  const parts = [];
  if (source.agents) parts.push(`${source.agents} agent${source.agents === 1 ? '' : 's'}`);
  if (source.subagents) parts.push(`${source.subagents} sub-agent${source.subagents === 1 ? '' : 's'}`);
  return parts.join(' · ') || 'No agent definitions found';
}

const asEntry = source => (source.name ? { path: source.path, name: source.name } : source.path);

/** Add a source to library/library_paths.json (the server validates the path). */
export async function addLibrarySource(path, name = '') {
  const current = await Api.getLibraryPaths('library');
  const entries = (current.paths || []).map(asEntry);
  return Api.setLibraryPaths('library', [...entries, name ? { path, name } : path]);
}

/** Remove a source from whichever JSON file lists it. */
export async function removeLibrarySource(source) {
  const current = await Api.getLibraryPaths(source.config);
  const entries = current.paths || [];
  const index = entries.findIndex(entry => entry.path === source.path);
  if (index < 0) throw new Error(`${source.path} is no longer listed.`);
  return Api.setLibraryPaths(source.config, entries.filter((_, i) => i !== index).map(asEntry));
}

/** "library/squads/rag-squad/rag-retriever.yaml" -> "squads/rag-squad" ('' at the top level). */
function folderOf(path) {
  const parts = String(path || '').split('/');
  return parts.length > 2 ? parts.slice(1, -1).join('/') : '';
}

/**
 * The built-in library's files grouped by subfolder, in folder order. Every copy of a
 * definition is listed in its own folder (rows for extra copies carry `copy: true`).
 * Group-only folders ("squads", "agents") are skipped unless they hold files; empty real
 * folders such as "uncategorized" are kept so they are visible.
 * Returns [{ folder, files: [{ entry, kind, path, copy }] }].
 */
export function folderGroups(source) {
  const groups = new Map();
  const add = (folder, row) => {
    if (!groups.has(folder)) groups.set(folder, []);
    groups.get(folder).push(row);
  };
  for (const folder of source.folders || []) {
    if (folder.agents || folder.subagents || folder.path.includes('/') || !['squads', 'agents'].includes(folder.path)) {
      groups.set(folder.path, []);
    }
  }
  const rows = [
    ...(source.agentFiles || []).map(entry => [entry, 'agent']),
    ...(source.subagentFiles || []).map(entry => [entry, 'sub-agent']),
  ];
  for (const [entry, kind] of rows) {
    const paths = (entry.copies || []).length ? entry.copies : [entry.path];
    for (const path of paths) add(folderOf(path), { entry, kind, path, copy: path !== entry.path });
  }
  return [...groups.entries()]
    .sort(([left], [right]) => (left === '' ? -1 : right === '' ? 1 : left.localeCompare(right)))
    .map(([folder, files]) => ({ folder, files: files.sort((a, b) => a.path.localeCompare(b.path)) }));
}

/** "1 agent · 1 sub-agent" for one folder group ('empty' when it holds nothing). */
export function folderSummary(files) {
  const agents = files.filter(file => file.kind === 'agent').length;
  const subagents = files.length - agents;
  const parts = [];
  if (agents) parts.push(`${agents} agent${agents === 1 ? '' : 's'}`);
  if (subagents) parts.push(`${subagents} sub-agent${subagents === 1 ? '' : 's'}`);
  return parts.join(' · ') || 'empty';
}
