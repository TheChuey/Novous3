/**
 * One colour per micro agent, the same everywhere it is shown: the squad canvas (chip and line),
 * the builder's inspector and the Squad Prompt Starter's roster. The palette avoids the colours the
 * canvas uses for agents, steps and edges.
 */
export const MICRO_COLORS = ['#a371f7', '#f778ba', '#2dd4bf', '#f0883e', '#e3b341', '#56d364', '#ff7b72', '#79c0ff', '#d2a8ff', '#ffa657'];

export function microColor(id) {
  let hash = 0;
  for (const ch of String(id)) hash = (hash * 31 + ch.charCodeAt(0)) >>> 0;
  return MICRO_COLORS[hash % MICRO_COLORS.length];
}
