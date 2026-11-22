/** MCP servers: independent applications whose tools Novous discovers and gives to agents. */
import { Api } from '../api.js';
import { esc } from '../shell.js';

const STATE_BADGE = {
  connected: 'badge-success',
  connecting: 'badge-warning',
  error: 'badge-danger',
  disabled: '',
};

export function renderMcpServersView(container) {
  container.innerHTML = `
    <div class="sq-page">
      <header class="sq-page-head">
        <div>
          <h2>MCP servers</h2>
          <p class="text-muted">Independent applications that expose tools over the Model Context Protocol.
            Their tools appear in the tool library as <code>&lt;prefix&gt;_&lt;tool&gt;</code>.</p>
        </div>
        <div class="root-management-actions">
          <button class="btn" type="button" data-action="refresh-all">Reconnect all</button>
        </div>
      </header>
      <section class="card root-management">
        <h3>Servers</h3>
        <ul class="root-path-list rag-base-list" data-role="servers" aria-label="MCP servers">
          <li class="text-muted small">Loading servers…</li>
        </ul>
        <p class="small" data-role="status" role="status" aria-live="polite"></p>
        <details class="ov-add-source" data-role="form-box">
          <summary data-role="form-title">Add an MCP server</summary>
          <form data-role="server-form">
            <label class="small" for="mcp-name">Name</label>
            <input id="mcp-name" class="form-input" name="name" type="text" required placeholder="My application">
            <label class="small" for="mcp-transport">Transport</label>
            <select id="mcp-transport" class="form-input" name="transport">
              <option value="streamable_http">Streamable HTTP (a running server's URL)</option>
              <option value="stdio">stdio (Novous launches a command)</option>
            </select>
            <label class="small" for="mcp-url" data-for="streamable_http">URL</label>
            <input id="mcp-url" class="form-input" name="url" type="text" data-for="streamable_http"
              placeholder="http://127.0.0.1:8765/mcp">
            <label class="small" for="mcp-command" data-for="stdio">Command</label>
            <input id="mcp-command" class="form-input" name="command" type="text" data-for="stdio" placeholder="python">
            <label class="small" for="mcp-args" data-for="stdio">Arguments (JSON list)</label>
            <input id="mcp-args" class="form-input" name="args" type="text" data-for="stdio" placeholder='["-m", "my_server"]'>
            <label class="small" for="mcp-prefix">Tool prefix</label>
            <input id="mcp-prefix" class="form-input" name="tool_prefix" type="text" placeholder="myapp">
            <label class="small" for="mcp-headers">Headers (JSON object, optional; values may be env:NAME or keyring:service:name)</label>
            <input id="mcp-headers" class="form-input" name="headers" type="text" placeholder='{"Authorization": "env:MY_TOKEN"}'>
            <div class="root-management-actions">
              <button class="btn btn-primary" type="submit" data-role="submit">Save server</button>
              <button class="btn" type="button" data-action="cancel-edit" hidden>Cancel edit</button>
            </div>
          </form>
        </details>
      </section>
      <section class="card root-management" data-role="tools-card" hidden>
        <h3 data-role="tools-title">Tools</h3>
        <ul class="root-path-list" data-role="tools"></ul>
        <h4>Test a tool</h4>
        <div class="root-management-actions">
          <select class="form-input" data-role="tool-select"></select>
          <button class="btn" type="button" data-action="call">Call</button>
        </div>
        <label class="small" for="mcp-call-args" style="display:block;margin-top:0.5rem">Arguments (JSON object)</label>
        <textarea id="mcp-call-args" class="form-input" rows="3" data-role="call-args"
          style="display:block;width:100%;font-family:monospace">{}</textarea>
        <pre class="small" data-role="call-result" style="white-space:pre-wrap;max-height:24rem;overflow:auto"></pre>
      </section>
    </div>`;

  const list = container.querySelector('[data-role="servers"]');
  const status = container.querySelector('[data-role="status"]');
  const form = container.querySelector('[data-role="server-form"]');
  const formBox = container.querySelector('[data-role="form-box"]');
  const formTitle = container.querySelector('[data-role="form-title"]');
  const cancelEdit = container.querySelector('[data-action="cancel-edit"]');
  const toolsCard = container.querySelector('[data-role="tools-card"]');
  const toolsTitle = container.querySelector('[data-role="tools-title"]');
  const toolsList = container.querySelector('[data-role="tools"]');
  const toolSelect = container.querySelector('[data-role="tool-select"]');
  const callArgs = container.querySelector('[data-role="call-args"]');
  const callResult = container.querySelector('[data-role="call-result"]');
  let servers = [];
  let editingId = null;
  let toolsServerId = null;
  let tools = [];

  function showStatus(message, kind = 'muted') {
    status.textContent = message;
    status.className = `small text-${kind}`;
  }

  function syncTransportFields() {
    const transport = form.transport.value;
    form.querySelectorAll('[data-for]').forEach(node => { node.hidden = node.dataset.for !== transport; });
  }

  function render() {
    list.replaceChildren();
    if (!servers.length) {
      list.innerHTML = '<li class="text-muted small">No MCP servers yet. Add one below.</li>';
      return;
    }
    servers.forEach(server => {
      const item = document.createElement('li');
      item.className = 'rag-base-item';
      const where = server.transport === 'stdio' ? server.command : server.url;
      const info = server.server_info && server.server_info.name
        ? ` · ${esc(server.server_info.name)} ${esc(server.server_info.version || '')}` : '';
      item.innerHTML = `
        <strong>${esc(server.name)}
          <span class="badge ${STATE_BADGE[server.state] || ''}" style="margin-left:0.4rem">${esc(server.state)}</span></strong>
        <code>${esc(where || '')}</code>
        <span class="small text-muted">${esc(server.transport)} · prefix <code>${esc(server.tool_prefix || '')}</code>
          · ${server.tools} tool(s)${info}</span>
        ${server.error ? `<span class="small text-danger">${esc(server.error)}</span>` : ''}`;
      const actions = document.createElement('div');
      actions.className = 'root-management-actions';
      const add = (label, handler, danger = false) => {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = `btn${danger ? ' btn-danger' : ''}`;
        button.textContent = label;
        button.addEventListener('click', handler);
        actions.append(button);
      };
      add('Tools', () => showTools(server.id));
      add(server.enabled ? 'Disable' : 'Enable', () => run(
        () => Api.setMcpServerEnabled(server.id, !server.enabled),
        `${server.name} ${server.enabled ? 'disabled' : 'enabled'}.`));
      add('Reconnect', () => run(() => Api.refreshMcpServer(server.id), `Reconnected ${server.name}.`));
      add('Edit', () => startEdit(server));
      add('Remove', () => {
        if (confirm(`Remove the MCP server "${server.name}"? Its tools leave the tool library; the application itself is not touched.`)) {
          run(() => Api.removeMcpServer(server.id), `Removed ${server.name}.`);
        }
      }, true);
      item.append(actions);
      list.append(item);
    });
  }

  async function load() {
    try {
      servers = (await Api.getMcpServers()).servers || [];
      render();
      if (toolsServerId) await showTools(toolsServerId, false);
    } catch (error) {
      showStatus(`Could not load MCP servers: ${error.message}`, 'danger');
    }
  }

  async function run(action, message) {
    showStatus('Working…');
    try {
      const result = await action();
      if (result && result.servers) servers = result.servers;
      render();
      showStatus(message, 'success');
      if (toolsServerId) await showTools(toolsServerId, false);
      return true;
    } catch (error) {
      showStatus(error.message, 'danger');
      return false;
    }
  }

  async function showTools(serverId, scroll = true) {
    toolsServerId = serverId;
    const server = servers.find(item => item.id === serverId);
    tools = (await Api.getMcpTools(serverId)).tools || [];
    toolsCard.hidden = false;
    toolsTitle.textContent = `Tools from ${server ? server.name : serverId}`;
    toolsList.innerHTML = tools.length
      ? tools.map(tool => `<li><strong>${esc(tool.catalog_name)}</strong>
          <span class="small text-muted">${esc(tool.description || '')}</span></li>`).join('')
      : '<li class="text-muted small">No tools (the server is not connected).</li>';
    const selected = toolSelect.value;
    toolSelect.innerHTML = tools.map(tool => `<option value="${esc(tool.name)}">${esc(tool.name)}</option>`).join('');
    if (tools.some(tool => tool.name === selected)) toolSelect.value = selected;
    if (scroll) toolsCard.scrollIntoView({ behavior: 'smooth', block: 'start' });
  }

  function startEdit(server) {
    editingId = server.id;
    formBox.open = true;
    formTitle.textContent = `Edit ${server.name}`;
    cancelEdit.hidden = false;
    fetch(`/api/mcp/servers/${encodeURIComponent(server.id)}`)
      .then(res => res.json()).then(({ server: full }) => {
        form.name.value = full.name || '';
        form.transport.value = full.transport || 'streamable_http';
        form.url.value = full.url || '';
        form.command.value = full.command || '';
        form.args.value = full.args ? JSON.stringify(full.args) : '';
        form.tool_prefix.value = full.tool_prefix || '';
        form.headers.value = full.headers ? JSON.stringify(full.headers) : '';
        syncTransportFields();
      });
  }

  function resetForm() {
    editingId = null;
    form.reset();
    formTitle.textContent = 'Add an MCP server';
    cancelEdit.hidden = true;
    syncTransportFields();
  }

  function readForm() {
    const server = { name: form.name.value.trim(), transport: form.transport.value };
    if (server.transport === 'stdio') {
      server.command = form.command.value.trim();
      if (form.args.value.trim()) server.args = JSON.parse(form.args.value);
    } else {
      server.url = form.url.value.trim();
    }
    if (form.tool_prefix.value.trim()) server.tool_prefix = form.tool_prefix.value.trim();
    if (form.headers.value.trim()) server.headers = JSON.parse(form.headers.value);
    return server;
  }

  form.transport.addEventListener('change', syncTransportFields);
  cancelEdit.addEventListener('click', resetForm);
  form.addEventListener('submit', event => {
    event.preventDefault();
    let server;
    try {
      server = readForm();
    } catch (error) {
      showStatus(`Arguments and headers must be valid JSON: ${error.message}`, 'danger');
      return;
    }
    const id = editingId;
    run(() => (id ? Api.updateMcpServer(id, server) : Api.addMcpServer(server)),
      `${id ? 'Saved' : 'Added'} ${server.name}.`).then(saved => { if (saved) resetForm(); });
  });
  container.querySelector('[data-action="refresh-all"]').addEventListener('click', () =>
    run(() => fetch('/api/mcp/refresh', { method: 'POST' }).then(res => res.json()), 'Reconnected all servers.'));
  container.querySelector('[data-action="call"]').addEventListener('click', async () => {
    let args;
    try {
      args = JSON.parse(callArgs.value || '{}');
    } catch (error) {
      callResult.textContent = `Arguments must be a JSON object: ${error.message}`;
      return;
    }
    callResult.textContent = 'Calling…';
    try {
      const envelope = await Api.callMcpTool(toolsServerId, toolSelect.value, args);
      callResult.textContent = JSON.stringify(envelope, null, 2);
    } catch (error) {
      callResult.textContent = error.message;
    }
  });

  syncTransportFields();
  load();
}
