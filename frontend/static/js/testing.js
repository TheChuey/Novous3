import { Api } from './api.js';
import { offerInstallForRun, offerInstallBeforeRun, confirmReset } from './sandbox_ui.js';
import { copyText, enableTabIndent, renderCodeLines } from './code_view.js';

function esc(value) {
  return String(value ?? '').replace(/[&<>"']/g, c => ({
    '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;'
  }[c]));
}

export function renderTestingView(container, payload = null) {
  container.replaceChildren();
  return renderToolWorkbench(container, { toolPayload: payload?.type === 'tool' ? payload : null });
}

// `internalModules`/`expectedParameters` come from the Tool Creation Wizard's Step 3/Step 2
// selections (empty for the standalone Workbench); `initialDescription`/`initialModel` let
// the wizard pre-seed Stage 1 from its own structured fields instead of a blank textarea.
export function renderToolWorkbench(container, {
  toolPayload = null, initialDescription = '', initialModel = '', initialCode = '',
  internalModules = [], expectedParameters = [],
} = {}) {
  container.insertAdjacentHTML('beforeend', `
    <section class="card tool-workbench mt-3" aria-labelledby="tool-workbench-title">
      <div class="card-head">
        <div>
          <h3 id="tool-workbench-title">Tool Function Testing Workbench</h3>
          <p class="text-muted small">Tests run on this computer using the local Python interpreter. Only run code you trust: tested code can access files, network, and resources available to your user account. Each run has a 5-second timeout.</p>
        </div>
      </div>
      <h4 class="tool-workbench-stage">Stage 1: Generate Python Function</h4>
      <div class="tool-workbench-grid">
        <label class="tool-workbench-field">
          <span>LLM Model</span>
          <span class="tool-workbench-model">
            <select id="tw-model" class="form-select" aria-label="LLM model">
              <option value="">Loading models…</option>
            </select>
            <button type="button" class="btn btn-sm" id="tw-refresh-models">Refresh</button>
          </span>
        </label>
        <label class="tool-workbench-field">
          <span>Tool Description &amp; Rules</span>
          <textarea id="tw-description" class="form-input" rows="5" placeholder="If this tool is one half of a write/read pair, name the paired tool, state what it returns, and require a read-back to verify the write before relying on it."></textarea>
        </label>
        <div class="tool-workbench-actions tool-workbench-wide">
          <button type="button" class="btn btn-primary" id="tw-generate-fn">Generate Python Function</button>
        </div>
        <div class="tool-workbench-field tool-workbench-wide">
          <span>Python Function Code</span>
          <div class="code-editor">
            <div class="code-editor-bar">
              <span class="code-editor-file">tool_function.py</span>
              <span class="code-editor-actions">
                <button type="button" class="btn btn-sm" id="tw-send-builder" title="Open this code in the Code Builder editor">Send to Code Builder</button>
                <button type="button" class="btn btn-sm" id="tw-edit-code">Edit</button>
                <button type="button" class="btn btn-sm" id="tw-copy-code">Copy</button>
              </span>
            </div>
            <div class="code-view" id="tw-code-view" tabindex="0" aria-label="Python function code (read-only view)"></div>
            <textarea id="tw-code" class="code-input" spellcheck="false" wrap="off" hidden
                      aria-label="Python function code" placeholder="# Generate a function in Stage 1, or paste your own code here"></textarea>
          </div>
        </div>
      </div>
      <h4 class="tool-workbench-stage mt-3">Stage 2: Ask LLM to Use Function</h4>
      <div class="tool-workbench-grid">
        <div class="tool-workbench-field tool-workbench-wide">
          <span>Models to test</span>
          <div id="tw-llm-models" class="tw-model-checks text-muted small">Loading models…</div>
          <label class="small"><input type="checkbox" id="tw-llm-dry"> Check the call only (don't run the tool)</label>
        </div>
        <label class="tool-workbench-field">
          <span>Natural Language Request</span>
          <textarea id="tw-prompt" class="form-input" rows="5"></textarea>
        </label>
        <label class="tool-workbench-field">
          <span>Extracted JSON Arguments</span>
          <textarea id="tw-input" class="tool-workbench-editor" rows="5" spellcheck="false"></textarea>
          <span class="text-muted small">Filled with the arguments the model sends. Edit it to run a Direct Python Test. Cleared if the model makes no tool call.</span>
        </label>
      </div>
      <div class="tool-workbench-actions">
        <button type="button" class="btn btn-primary" id="tw-run-llm">Ask LLM to Use Tool</button>
      </div>
      <div id="tw-llm-matrix" class="tw-llm-matrix" hidden></div>
      <h4 class="tool-workbench-stage mt-3">Stage 3 &amp; 4: Execution &amp; Test Results</h4>
      <div class="tool-workbench-actions">
        <button type="button" class="btn" id="tw-run">Direct Python Test</button>
        <label class="text-muted small" for="tw-timeout">Time limit</label>
        <select id="tw-timeout" class="form-select" style="width:auto" title="Raise this for GUI windows or slow code">
          <option value="5">5 seconds</option>
          <option value="30">30 seconds</option>
          <option value="60">1 minute</option>
          <option value="300">5 minutes</option>
          <option value="600">10 minutes</option>
        </select>
        <button type="button" class="btn" id="tw-save" disabled>Save Test Report (.md)</button>
        <button type="button" class="btn" id="tw-reset">Clear Fields</button>
        <button type="button" class="btn" id="tw-reset-env" title="Remove all packages installed for testing">Reset Environment</button>
        <button type="button" class="btn" id="tw-promote" disabled
                title="Run a successful test before adding a tool">Add Passed Tool to Library</button>
        <span id="tw-status" class="text-muted small" role="status">Ready</span>
      </div>
      <label id="tw-llm-response-section" class="tool-workbench-field" hidden>
        <span>Raw LLM Response</span>
        <pre id="tw-llm-response" class="tool-workbench-output" aria-live="polite"></pre>
      </label>
      <label class="tool-workbench-field">
        <span>Execution Output &amp; Result</span>
        <pre id="tw-output" class="tool-workbench-output" aria-live="polite">Run a test to see its result.</pre>
      </label>
      <p class="text-muted small">Promoted code is trusted application code and will run in the Novous backend when an agent invokes it.</p>
    </section>`);

  const codeField = container.querySelector('#tw-code');
  const descriptionField = container.querySelector('#tw-description');
  const generateButton = container.querySelector('#tw-generate-fn');
  const inputField = container.querySelector('#tw-input');
  const promptField = container.querySelector('#tw-prompt');
  const modelSelect = container.querySelector('#tw-model');
  const runButton = container.querySelector('#tw-run');
  const llmButton = container.querySelector('#tw-run-llm');
  const saveButton = container.querySelector('#tw-save');
  const promoteButton = container.querySelector('#tw-promote');
  const output = container.querySelector('#tw-output');
  const llmResponseSection = container.querySelector('#tw-llm-response-section');
  const llmResponse = container.querySelector('#tw-llm-response');
  const llmModelList = container.querySelector('#tw-llm-models');
  const dryRunBox = container.querySelector('#tw-llm-dry');
  const llmMatrix = container.querySelector('#tw-llm-matrix');
  let llmRows = [];
  let llmContext = null;
  let selectedRow = -1;
  const status = container.querySelector('#tw-status');
  const timeoutSelect = container.querySelector('#tw-timeout');
  const timeoutSeconds = () => Number(timeoutSelect.value) || 5;

  let lastPassed = null;
  let lastTestReport = null;
  let busy = false;
  const codeView = container.querySelector('#tw-code-view');
  const editButton = container.querySelector('#tw-edit-code');

  const HARNESS_START = '# --- Novous test call';
  const renderLines = renderCodeLines;
  function renderCodeView() {
    const source = codeField.value.replace(/\r\n?/g, '\n');
    codeView.innerHTML = source
      ? renderLines(source)
      : '<div class="code-empty">No code yet. Generate a function in Stage 1, or click Edit to paste your own.</div>';
  }
  async function setEditing(editing) {
    if (editing && codeField.value.trim() && !codeField.value.includes(HARNESS_START)) {
      try {
        const { harness } = await Api.getToolTestHarness(codeField.value);
        codeField.value = `${codeField.value.replace(/\s+$/, '')}\n\n\n${harness}`;
      } catch (_) { /* invalid code: edit it without a test call */ }
    }
    codeField.hidden = !editing;
    codeView.hidden = editing;
    editButton.textContent = editing ? 'Done' : 'Edit';
    if (editing) {
      codeField.focus();
    } else {
      renderCodeView();
    }
  }
  function setCode(value) {
    codeField.value = value;
    setEditing(false);
  }
  editButton.addEventListener('click', () => setEditing(codeField.hidden));
  codeView.addEventListener('dblclick', () => setEditing(true));
  setEditing(false);

  container.querySelector('#tw-send-builder').addEventListener('click', () => {
    if (!codeField.value.trim()) {
      status.textContent = 'There is no code to send yet.';
      status.className = 'text-danger small';
      return;
    }
    try {
      localStorage.setItem('novous2.codebuilder.incoming', codeField.value);
    } catch (err) {
      status.textContent = `Could not hand off code: ${err.message}`;
      status.className = 'text-danger small';
      return;
    }
    window.open('/codebuilder', '_blank');
  });

  container.querySelector('#tw-copy-code').addEventListener('click', event =>
    copyText(codeField.value, event.currentTarget));

  function createTestReport(result, context = {}) {
    return {
      tested_at: new Date().toISOString(),
      execution_mode: context.execution_mode || 'local-python',
      model_used: context.model_used || null,
      function_code: context.function_code ?? codeField.value,
      function_input: Object.prototype.hasOwnProperty.call(context, 'function_input')
        ? context.function_input
        : inputField.value,
      prompt: context.prompt ?? '',
      test_output: result
    };
  }

  function markdownCodeBlock(value, language = '') {
    const text = typeof value === 'string' ? value : JSON.stringify(value, null, 2);
    const longestFence = Math.max(2, ...((text.match(/`+/g) || []).map(run => run.length)));
    const fence = '`'.repeat(longestFence + 1);
    return `${fence}${language}\n${text}\n${fence}`;
  }

  function renderTestReport(report) {
    const testOutput = report.test_output || {};
    const execution = testOutput.tool_execution_result || testOutput;
    const passed = testOutput.status === 'SUCCESS';
    const fields = [
      `- **Result:** ${passed ? 'PASS' : 'FAIL'}`,
      `- **Tested at (UTC):** ${report.tested_at}`,
      `- **Execution mode:** ${report.execution_mode}`,
      `- **LLM used:** ${report.model_used || 'No — direct local Python test'}`,
      `- **Function:** ${execution.function_name || 'Not identified'}`,
      `- **Error code:** ${testOutput.error_code || execution.error_code || 'None'}`
    ];
    const sections = [
      '# Tool Function Test Report',
      '',
      ...fields,
      '',
      '## LLM Prompt',
      '',
      report.prompt ? markdownCodeBlock(report.prompt, 'text') : '_No LLM prompt was used._',
      '',
      '## Function Input',
      '',
      markdownCodeBlock(report.function_input, 'json'),
      '',
      '## Function Code',
      '',
      markdownCodeBlock(report.function_code, 'python'),
      '',
      '## Result',
      '',
      `**Status:** ${testOutput.status || 'ERROR'}`,
      ''
    ];

    if (execution.output !== undefined) {
      sections.push('### Function output', '', markdownCodeBlock(execution.output, 'json'), '');
    }
    if (testOutput.llm_text_response) {
      sections.push('### LLM response', '', markdownCodeBlock(testOutput.llm_text_response, 'text'), '');
    }
    if (testOutput.tool_calls_detected?.length) {
      sections.push(
        '### LLM tool calls',
        '',
        markdownCodeBlock(testOutput.tool_calls_detected, 'json'),
        ''
      );
    }
    if (testOutput.message) {
      sections.push('### Failure details', '', markdownCodeBlock(testOutput.message, 'text'), '');
    }
    for (const [label, value] of [
      ['Standard error', execution.stderr],
      ['Standard output', execution.stdout],
      ['Exit code', execution.exit_code]
    ]) {
      if (value !== undefined && value !== null && value !== '') {
        sections.push(`### ${label}`, '', markdownCodeBlock(value, 'text'), '');
      }
    }
    sections.push(
      '## Machine-readable JSON',
      '',
      'The complete report data is included below for reuse or automated processing.',
      '',
      markdownCodeBlock(report, 'json'),
      ''
    );
    return sections.join('\n');
  }

  function parseFunctionInput() {
    const parsed = JSON.parse(inputField.value || '{}');
    if (!parsed || Array.isArray(parsed) || typeof parsed !== 'object') {
      throw new Error('Function input must be a JSON object.');
    }
    return parsed;
  }

  function updatePromotion() {
    const unchangedSincePass = lastPassed &&
      lastPassed.code === codeField.value &&
      lastPassed.input === inputField.value;
    let hasValidInput = true;
    try {
      parseFunctionInput();
    } catch (_) {
      hasValidInput = false;
    }
    promoteButton.disabled = busy || !unchangedSincePass || !hasValidInput;
  }

  function renderOutput(result) {
    const execution = result.tool_execution_result || result;
    const lines = [];
    const add = (text, cls = '') => {
      const span = document.createElement('span');
      if (cls) span.className = cls;
      span.textContent = text.endsWith('\n') ? text : `${text}\n`;
      lines.push(span);
    };
    if (execution.stdout) add(execution.stdout);
    if (execution.stderr) add(execution.stderr, 'tw-out-error');
    if (result.message && !execution.stderr) add(`Error: ${result.message}`, 'tw-out-error');
    if (result.status === 'SUCCESS' && execution.output !== undefined) {
      add(`Result: ${JSON.stringify(execution.output, null, 2)}`, 'tw-out-result');
    }
    if (result.status !== 'SUCCESS') {
      const code = result.error_code || execution.error_code;
      if (code) add(`[${code}]`, 'tw-out-error');
    }
    if (execution.exit_code !== undefined && execution.exit_code !== null) {
      add(`Process exited with code ${execution.exit_code}.`, 'tw-out-meta');
    }
    if (!lines.length) add('Execution completed with no output.', 'tw-out-meta');
    output.replaceChildren(...lines);
  }

  function showResult(result, reportContext) {
    const notRun = {
      CALL_VALID: 'Dry run: the model made a valid call. The tool was not run.',
      UNSUPPORTED: 'This model cannot use tools, so it was not tested.',
    }[result.status];
    if (notRun) {
      output.textContent = result.message || notRun;
    } else {
      renderOutput(result);
    }
    lastTestReport = createTestReport(result, reportContext);
    saveButton.disabled = false;
    const passed = result.status === 'SUCCESS';
    if (notRun) {
      status.textContent = notRun;
      status.className = 'text-muted small';
    } else {
      status.textContent = passed ? 'Test passed' : 'Test failed';
      status.className = passed ? 'text-success small' : 'text-danger small';
    }
    lastPassed = passed
      ? { code: codeField.value, input: inputField.value }
      : null;
    updatePromotion();
  }

  function showLlmResponse(result) {
    const sections = [];
    if (typeof result.llm_text_response === 'string' && result.llm_text_response) {
      sections.push(result.llm_text_response);
    }
    if (result.tool_calls_detected?.length) {
      sections.push(`Tool calls:\n${JSON.stringify(result.tool_calls_detected, null, 2)}`);
    }
    if (!sections.length) {
      sections.push(result.message || 'No response content was returned by the model.');
    }
    llmResponse.textContent = sections.join('\n\n');
    llmResponseSection.hidden = false;
  }

  function selectedLlmModels() {
    return Array.from(llmModelList.querySelectorAll('input[type="checkbox"]:checked')).map(box => box.value);
  }

  // Installed chat models with tool support; models without it are shown but cannot be ticked.
  async function loadLlmModels(preferred) {
    llmModelList.textContent = 'Loading models…';
    try {
      const data = await Api.getModelProfiles();
      const models = (data.models || []).map(item => ({
        name: item.model,
        supportsTools: !item.capabilities?.length || item.capabilities.includes('tools'),
      }));
      if (!models.length) {
        llmModelList.textContent = data.error || 'No chat models installed.';
        return;
      }
      const defaultModel = models.find(item => item.supportsTools && item.name === preferred)
        || models.find(item => item.supportsTools);
      llmModelList.innerHTML = models.map(item => `
        <label class="tw-model-check${item.supportsTools ? '' : ' text-muted'}">
          <input type="checkbox" value="${esc(item.name)}"
                 ${item.supportsTools && item.name === defaultModel?.name ? 'checked' : ''}
                 ${item.supportsTools ? '' : 'disabled'}>
          <span>${esc(item.name)}</span>${item.supportsTools ? '' : ' <em>(no tool support)</em>'}
        </label>`).join('');
    } catch (err) {
      llmModelList.textContent = `Could not load models: ${err.message}`;
    }
  }

  // Ask each selected model in turn (Ollama loads one model at a time); one failing model
  // does not stop the others.
  async function collectLlmRows(models) {
    const rows = [];
    for (const [index, model] of models.entries()) {
      status.textContent = `Asking ${model} (${index + 1} of ${models.length})…`;
      status.className = 'text-muted small';
      try {
        const result = await Api.testToolWithLlm(model, codeField.value, promptField.value, timeoutSeconds(), {
          execute: !dryRunBox.checked, internalModules,
        });
        rows.push({ model, result });
      } catch (err) {
        rows.push({
          model,
          result: {
            status: 'ERROR', error_code: 'ERR_TOOL_TEST_FAILED', message: err.message,
            function_input: null, tool_calls_detected: [], llm_text_response: '',
          },
        });
      }
    }
    return rows;
  }

  function llmArguments(result) {
    if (result.function_input != null) return result.function_input;
    const rawArgs = result.tool_calls_detected?.[0]?.function?.arguments;
    return rawArgs && typeof rawArgs === 'object' ? rawArgs : null;
  }

  // Show one model's answer in the panels, the same way a single LLM test always did.
  function applyLlmRow(index) {
    const row = llmRows[index];
    selectedRow = index;
    showLlmResponse(row.result);
    const extracted = llmArguments(row.result);
    inputField.value = extracted != null ? JSON.stringify(extracted, null, 2) : '';
    showResult(row.result, { ...llmContext, model_used: row.model, function_input: extracted });
    renderLlmMatrix();
    return row.result;
  }

  function renderLlmMatrix() {
    llmMatrix.hidden = !llmRows.length;
    if (!llmRows.length) return;
    const outcome = result => ({
      SUCCESS: '✓ ran',
      CALL_VALID: '✓ valid call',
      UNSUPPORTED: 'no tool support',
    }[result.status] || `✗ ${result.error_code || result.status}`);
    llmMatrix.innerHTML = `
      <table class="tw-llm-table">
        <thead><tr><th>Model</th><th>Result</th><th>Call</th><th>Arguments</th></tr></thead>
        <tbody>${llmRows.map((row, index) => {
          const args = llmArguments(row.result);
          return `<tr data-row="${index}" tabindex="0" class="${index === selectedRow ? 'is-selected' : ''}">
            <td>${esc(row.model)}</td>
            <td>${esc(outcome(row.result))}</td>
            <td>${esc(row.result.origin || '—')}</td>
            <td><code>${esc(args == null ? '' : JSON.stringify(args).slice(0, 120))}</code></td>
          </tr>`;
        }).join('')}</tbody>
      </table>
      <p class="text-muted small">Click a row to see that model's answer and arguments.</p>`;
  }

  llmMatrix.addEventListener('click', event => {
    const row = event.target.closest('tr[data-row]');
    if (row && !busy) applyLlmRow(Number(row.dataset.row));
  });

  async function loadModels() {
    modelSelect.replaceChildren(new Option('Loading models…', ''));
    try {
      const data = await Api.getModels();
      const models = data.models || [];
      modelSelect.replaceChildren();
      if (!models.length) {
        modelSelect.appendChild(new Option(data.error || 'No models found', ''));
        return;
      }
      models.forEach(model => modelSelect.appendChild(new Option(model, model)));
      modelSelect.value = models.includes(data.default) ? data.default : models[0];
      await loadLlmModels(modelSelect.value);
    } catch (err) {
      modelSelect.replaceChildren(new Option(`Could not load models: ${err.message}`, ''));
    }
  }

  async function runTest(useLlm) {
    let functionInput;
    if (!useLlm) {
      try {
        functionInput = parseFunctionInput();
      } catch (err) {
        lastPassed = null;
        renderOutput({
          status: 'ERROR',
          error_code: 'ERR_INVALID_JSON_INPUT',
          message: err.message
        });
        lastTestReport = createTestReport({
          status: 'ERROR',
          error_code: 'ERR_INVALID_JSON_INPUT',
          message: err.message
        });
        saveButton.disabled = false;
        status.textContent = 'Test failed';
        status.className = 'text-danger small';
        updatePromotion();
        return;
      }
    }
    if (useLlm && !codeField.value.trim()) {
      status.textContent = 'Complete Stage 1 first: generate or enter a Python function.';
      status.className = 'text-danger small';
      return;
    }
    const llmModels = useLlm ? selectedLlmModels() : [];
    if (useLlm && !llmModels.length) {
      status.textContent = 'Select at least one installed model to test.';
      status.className = 'text-danger small';
      return;
    }

    await offerInstallBeforeRun(codeField.value);

    let reportInput;
    try {
      reportInput = parseFunctionInput();
    } catch (_) {
      reportInput = inputField.value;
    }
    const reportContext = {
      execution_mode: useLlm ? 'local-llm-tool-call' : 'local-python',
      model_used: useLlm ? llmModels.join(', ') : null,
      function_code: codeField.value,
      function_input: useLlm ? null : reportInput,
      prompt: useLlm ? promptField.value : ''
    };
    busy = true;
    lastPassed = null;
    updatePromotion();
    runButton.disabled = true;
    llmButton.disabled = true;
    status.textContent = useLlm ? 'Requesting local model tool call…' : 'Running with local Python…';
    status.className = 'text-muted small';
    output.textContent = 'Test in progress…';
    llmResponseSection.hidden = true;
    llmResponse.textContent = '';
    let needsInstallCheck = '';
    try {
      let result;
      if (useLlm) {
        llmContext = reportContext;
        selectedRow = -1;
        llmRows = await collectLlmRows(llmModels);
        const firstPassing = llmRows.findIndex(row => row.result.status === 'SUCCESS' || row.result.status === 'CALL_VALID');
        result = applyLlmRow(firstPassing === -1 ? 0 : firstPassing);
      } else {
        result = await Api.executeToolTest(codeField.value, functionInput, timeoutSeconds(), internalModules);
        showResult(result, reportContext);
      }
      const execution = result.tool_execution_result || result;
      const ran = !['SUCCESS', 'CALL_VALID', 'UNSUPPORTED'].includes(result.status);
      needsInstallCheck = ran
        ? `${execution.stderr || ''}\n${execution.stdout || ''}\n${result.message || ''}`
        : '';
    } catch (err) {
      const result = {
        status: 'ERROR',
        error_code: 'ERR_TOOL_TEST_FAILED',
        message: err.message
      };
      if (useLlm) showLlmResponse(result);
      renderOutput(result);
      lastTestReport = createTestReport(result, reportContext);
      saveButton.disabled = false;
      status.textContent = 'Test failed';
      status.className = 'text-danger small';
    } finally {
      busy = false;
      runButton.disabled = false;
      llmButton.disabled = false;
      updatePromotion();
    }
    if (needsInstallCheck && await offerInstallForRun(codeField.value, needsInstallCheck)) {
      await runTest(useLlm);
    }
  }

  runButton.addEventListener('click', () => runTest(false));
  llmButton.addEventListener('click', () => runTest(true));
  generateButton.addEventListener('click', async () => {
    if (!descriptionField.value.trim()) {
      status.textContent = 'Enter a tool description first.';
      status.className = 'text-danger small';
      return;
    }
    if (!modelSelect.value) {
      status.textContent = 'Select an installed model first.';
      status.className = 'text-danger small';
      return;
    }
    busy = true;
    generateButton.disabled = runButton.disabled = llmButton.disabled = true;
    status.textContent = 'Generating Python function…';
    status.className = 'text-muted small';
    try {
      const result = await Api.generateToolFunction(modelSelect.value, descriptionField.value, expectedParameters);
      if (result.status === 'SUCCESS') {
        setCode(result.code);
        lastPassed = null;
        const mismatch = result.parameter_mismatch;
        const mismatchNote = mismatch
          ? ` Parameters differ from Step 2: ${[
              mismatch.missing.length ? `missing ${mismatch.missing.join(', ')}` : '',
              mismatch.extra.length ? `unexpected ${mismatch.extra.join(', ')}` : '',
            ].filter(Boolean).join('; ')}.`
          : '';
        status.textContent = `Generated ${result.function_name}. Next: ask the LLM to use it.${mismatchNote}`;
        status.className = mismatch ? 'text-warning small' : 'text-success small';
      } else {
        status.textContent = `${result.error_code}: ${result.message}`;
        status.className = 'text-danger small';
      }
    } catch (err) {
      status.textContent = `Could not generate function: ${err.message}`;
      status.className = 'text-danger small';
    } finally {
      busy = false;
      generateButton.disabled = runButton.disabled = llmButton.disabled = false;
      updatePromotion();
    }
  });
  container.querySelector('#tw-refresh-models').addEventListener('click', loadModels);
  enableTabIndent(codeField);
  enableTabIndent(inputField);
  codeField.addEventListener('input', () => {
    lastPassed = null;
    updatePromotion();
  });
  inputField.addEventListener('input', () => {
    lastPassed = null;
    updatePromotion();
  });
  saveButton.addEventListener('click', async () => {
    if (!lastTestReport) return;
    const stamp = new Date().toISOString().replace(/[:.]/g, '-');
    try {
      const saved = await Api.saveMarkdown(
        renderTestReport(lastTestReport),
        `novous-tool-test-${stamp}.md`
      );
      if (saved.locationChosen) {
        alert(`Test results saved as ${saved.filename}.`);
      } else {
        alert(`Test results download started: ${saved.filename}`);
      }
    } catch (err) {
      if (err.name !== 'AbortError') {
        alert(`Could not save test results: ${err.message}`);
      }
    }
  });
  promoteButton.addEventListener('click', async () => {
    if (!lastPassed || !confirm(
      'Add this tested function to the tool library? Promoted code runs as trusted code in the Novous backend.'
    )) return;

    try {
      busy = true;
      runButton.disabled = true;
      llmButton.disabled = true;
      updatePromotion();
      status.textContent = 'Verifying test and adding tool…';
      const result = await Api.promoteTestedTool(codeField.value, parseFunctionInput(), timeoutSeconds(), internalModules);
      output.textContent = JSON.stringify(result, null, 2);
      status.textContent = `Added ${result.promoted.name} to the tool library`;
      if (result.requirements_added?.length) {
        status.textContent += `. Added to requirements.txt: ${result.requirements_added.join(', ')} (run pip install -r requirements.txt in the app environment)`;
      }
      status.className = 'text-success small';
      lastPassed = null;
      container.dispatchEvent(new CustomEvent('novous:tool-promoted', {
        bubbles: true, detail: { name: result.promoted.name }
      }));
    } catch (err) {
      output.textContent = JSON.stringify({
        status: 'ERROR',
        error_code: 'ERR_TOOL_PROMOTION_FAILED',
        message: err.message
      }, null, 2);
      status.textContent = 'Could not add tool';
      status.className = 'text-danger small';
    } finally {
      busy = false;
      runButton.disabled = false;
      llmButton.disabled = false;
      updatePromotion();
    }
  });

  container.querySelector('#tw-reset-env').addEventListener('click', async () => {
    try {
      const result = await confirmReset();
      if (!result) return;
      status.textContent = result.output;
      status.className = result.ok ? 'text-success small' : 'text-danger small';
    } catch (err) {
      status.textContent = `Reset failed: ${err.message}`;
      status.className = 'text-danger small';
    }
  });

  container.querySelector('#tw-reset').addEventListener('click', () => {
    setCode('');
    descriptionField.value = '';
    inputField.value = '';
    promptField.value = '';
    output.textContent = 'Run a test to see its result.';
    llmResponse.textContent = '';
    llmResponseSection.hidden = true;
    status.textContent = 'Ready';
    status.className = 'text-muted small';
    lastPassed = null;
    lastTestReport = null;
    saveButton.disabled = true;
    updatePromotion();
  });

  if (initialDescription) descriptionField.value = initialDescription;

  loadModels().then(() => {
    if (initialModel && [...modelSelect.options].some(option => option.value === initialModel)) {
      modelSelect.value = initialModel;
    }
  });
  if (toolPayload) {
    setCode(toolPayload.source);
    inputField.value = toolPayload.input ?? '';
    promptField.value = toolPayload.prompt ?? '';
    status.textContent = `Loaded ${toolPayload.name} from ${toolPayload.path} for testing`;
    container.querySelector('.tool-workbench').scrollIntoView({ block: 'start' });
  } else if (initialCode) {
    setCode(initialCode);
  }

  /** Load a registered tool's code (from Api.getWorkbenchTool) into Stage 1. */
  function loadTool(tool) {
    if (codeField.value.trim() && !confirm(`Replace the current Python Function Code with ${tool.name}?`)) {
      return false;
    }
    setCode(tool.test_source ?? tool.source);
    lastPassed = null;
    updatePromotion();
    status.textContent = `Loaded ${tool.name} from ${tool.path}. Next: write a request in Stage 2.`;
    status.className = 'text-muted small';
    container.querySelector('.tool-workbench').scrollIntoView({ block: 'start' });
    promptField.focus({ preventScroll: true });
    return true;
  }

  return { getCode: () => codeField.value, loadTool };
}
