/**
 * What each prompt section (variable) means and the default instructions an LLM gets to write it.
 * Shared by the Prompt Starter's chain-fill wizard and the Squad Prompt Starter's section builder.
 * Pure data: no DOM, so the squad starter's model and its tests can import it.
 */
// What each standard agent-prompt variable means; sent to the LLM so generated
// text and appended context are understood in their role within the prompt.
export const STARTER_VARIABLE_DESCRIPTIONS = {
  'AGENT NAME': "The agent's display name.",
  'AGENT ID': "The agent's unique file id (lowercase, hyphenated).",
  'DESCRIPTION': 'A short description of what the agent does.',
  'ROLE': 'Who the agent is and its primary responsibility.',
  'PURPOSE': 'The specific goal this agent must accomplish.',
  'RESPONSIBILITIES': 'The list of duties the agent is responsible for.',
  'EXECUTION INSTRUCTIONS': 'Step-by-step instructions the agent follows when performing its task.',
  'BOUNDARIES': 'Restrictions: what the agent must not do.',
  'COMMUNICATION': 'How the agent reports and communicates results.',
  'SUB-AGENT NAME': "The sub-agent's display name.",
  'GOAL': 'The goal the agent works toward.',
  'TASK': 'The task to send to a sub-agent.',
  'OUTPUT FORMAT': 'The format the agent must use for its final answer.',
  'CONDITION': 'When the action should happen.',
  'TOOL REMINDER': "A short reminder appended to the end of the agent's user message every turn, "
    + 'telling it how to correctly use its tools (remind_every_turn in the frontmatter).',
  'SQUAD NAME': 'The name of the squad this Lead coordinates.',
  'SQUAD OBJECTIVE': 'What the squad as a whole must accomplish.',
  'SQUAD AGENTS': "The squad's sub-agents, one line each: name, id, what it does and its tools. "
    + 'It only mentions the agents; Novous starts them, so it never contains call syntax.',
  'INSTRUCTIONS': 'Step-by-step instructions the sub-agent follows for the task the Lead assigns.',
};

// While the Lead template is open, these replace the generic chain-fill pre-prompts.
export const LEAD_VARIABLE_PREPROMPTS = {
  'RESPONSIBILITIES': 'Write the Responsibilities section for a squad Lead: a bullet list of 3-6 duties for '
    + 'coordinating the agents below toward the objective. Do not mention tools, function calls or how agents are invoked.',
  'EXECUTION INSTRUCTIONS': "Write the Execution Instructions section for a squad Lead: a short numbered list describing "
    + "how the Lead reviews each agent's result, chooses the next agent the pipeline allows or decides the objective is met, "
    + 'and when to stop because it cannot be met. Do not mention tools, JSON or how agents are invoked.',
};

// Default pre-prompts the chain-fill wizard starts each variable with.
export const STARTER_VARIABLE_PREPROMPTS = {
  'ROLE': 'Write the Role section for this agent: who the agent is and its primary responsibility, in 2-4 sentences addressed to the agent ("You are…").',
  'PURPOSE': 'Write the Purpose section: the specific goal this agent must accomplish, in 1-3 sentences.',
  'RESPONSIBILITIES': 'Write the Responsibilities section: a bullet list of 3-6 concrete duties this agent is responsible for.',
  'EXECUTION INSTRUCTIONS': 'Write the Execution Instructions section: a short numbered list of steps the agent follows when performing its task.',
  'BOUNDARIES': 'Write the Boundaries section: a bullet list of restrictions describing what the agent must not do.',
  'COMMUNICATION': 'Write the Communication section: a short bullet list of how the agent reports and communicates results.',
  'DESCRIPTION': 'Write a one-sentence description of what this agent does.',
  'OUTPUT FORMAT': 'Write the Output Format section: the exact format the agent must use for its final answer.',
  'INSTRUCTIONS': 'Write the Instructions section: a short numbered list of steps this sub-agent follows to complete '
    + 'the task the Lead assigns, using only its listed tools.',
  'TOOL REMINDER': 'Write ONE short, imperative reminder (1-2 sentences) telling the agent to correctly use '
    + 'its tools every turn, condensed from the Execution Instructions and tool descriptions in context below. '
    + 'Output only the reminder text — no preamble, no quotes, no heading.',
};
