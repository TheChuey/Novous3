/**
 * Small helpers for read-only Python code views: syntax highlighting with line numbers,
 * copy-to-clipboard and Tab indentation in plain textareas. Shared by the Tool Workbench
 * and the tool dialog.
 */

const PY_KEYWORDS = new Set(['and', 'as', 'assert', 'async', 'await', 'break', 'class', 'continue', 'def', 'del', 'elif', 'else', 'except', 'finally', 'for', 'from', 'global', 'if', 'import', 'in', 'is', 'lambda', 'nonlocal', 'not', 'or', 'pass', 'raise', 'return', 'try', 'while', 'with', 'yield', 'None', 'True', 'False']);
const PY_BUILTINS = new Set(['str', 'int', 'float', 'bool', 'list', 'dict', 'set', 'tuple', 'bytes', 'len', 'range', 'print', 'round', 'sum', 'min', 'max', 'abs', 'sorted', 'enumerate', 'zip', 'map', 'filter', 'isinstance', 'any', 'all', 'self', 'Any', 'Optional', 'List', 'Dict']);
const PY_TOKEN = /("""[\s\S]*?(?:"""|$)|'''[\s\S]*?(?:'''|$))|(#[^\n]*)|((?:[rbfRBF]{1,2})?(?:"(?:\\.|[^"\\\n])*"?|'(?:\\.|[^'\\\n])*'?))|(@[A-Za-z_][\w.]*)|(\b\d[\d_]*\.?\d*(?:[eE][+-]?\d+)?\b)|([A-Za-z_]\w*)/g;

function escapeHtml(text) {
  return text.replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;');
}

export function highlightPython(source) {
  let html = '';
  let last = 0;
  let previousWord = '';
  for (const match of source.matchAll(PY_TOKEN)) {
    html += escapeHtml(source.slice(last, match.index));
    const [text, triple, comment, string, decorator, number, word] = match;
    // Close and reopen the span at each newline so every line is self-contained.
    const wrap = (cls) => text.split('\n')
      .map(part => part ? `<span class="${cls}">${escapeHtml(part)}</span>` : '')
      .join('\n');
    if (triple || string) html += wrap('tok-str');
    else if (comment) html += wrap('tok-com');
    else if (decorator) html += wrap('tok-dec');
    else if (number) html += wrap('tok-num');
    else if (word && PY_KEYWORDS.has(word)) html += wrap('tok-kw');
    else if (word && (previousWord === 'def' || previousWord === 'class')) html += wrap('tok-fn');
    else if (word && PY_BUILTINS.has(word)) html += wrap('tok-bi');
    else html += escapeHtml(text);
    if (word) previousWord = word;
    else if (!/^\s+$/.test(text)) previousWord = '';
    last = match.index + text.length;
  }
  return html + escapeHtml(source.slice(last));
}

/** Highlighted source as numbered `.code-line` rows for a `.code-view`. */
export function renderCodeLines(source) {
  return highlightPython(source).split('\n').map((line, index) =>
    `<div class="code-line"><span class="code-ln">${index + 1}</span><span class="code-text">${line || ' '}</span></div>`
  ).join('');
}

export async function copyText(text, button) {
  try {
    await navigator.clipboard.writeText(text);
    button.textContent = 'Copied!';
  } catch (_) {
    const scratch = document.createElement('textarea');
    scratch.value = text;
    scratch.style.position = 'fixed';
    scratch.style.opacity = '0';
    (button.closest('dialog') || document.body).appendChild(scratch);
    scratch.select();
    const ok = document.execCommand('copy');
    scratch.remove();
    button.textContent = ok ? 'Copied!' : 'Copy failed';
  }
  setTimeout(() => { button.textContent = 'Copy'; }, 1500);
}

/** Tab inserts four spaces instead of moving focus. */
export function enableTabIndent(field) {
  field.addEventListener('keydown', event => {
    if (event.key !== 'Tab') return;
    event.preventDefault();
    const start = field.selectionStart;
    const end = field.selectionEnd;
    field.value = field.value.slice(0, start) + '    ' + field.value.slice(end);
    field.selectionStart = field.selectionEnd = start + 4;
    field.dispatchEvent(new Event('input'));
  });
}
